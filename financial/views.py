from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.utils import timezone
from django.db.models import Sum, Q, Count, F, ExpressionWrapper, DecimalField, Value, Case, When
from django.db.models.functions import ExtractHour
from .models import DailyShift, Transaction, Account, ShiftEmailLog
from .forms import StartShiftForm, CloseShiftForm, TransactionForm, AccountForm
from decimal import Decimal
from sales.models import Order, OrderItem, ReturnInvoice
from products.models import Product
from django.core.paginator import Paginator
from django.template.loader import render_to_string
from django.core.mail import EmailMessage
from django.core.mail.backends.smtp import EmailBackend
from django.conf import settings
from settings.models import SystemSetting
import logging
import re
from datetime import timedelta

logger = logging.getLogger(__name__)


def _get_shift_orders(shift):
    linked_orders = shift.orders.all().order_by('-created_at')
    if linked_orders.exists():
        return linked_orders

    # Fallback 1: derive order IDs from SALE transactions bound to this shift
    sale_tx = shift.transactions.filter(transaction_type='SALE').only('description')
    ids = []
    for t in sale_tx:
        m = re.search(r'#(\d+)', t.description or '')
        if m:
            ids.append(int(m.group(1)))
    if ids:
        q = Order.objects.filter(id__in=ids).order_by('-created_at')
        if q.exists():
            return q

    # Fallback 2: time range with a small grace window for edge timing issues
    end_t = shift.end_time if shift.end_time else timezone.now()
    start_t = shift.start_time - timedelta(minutes=5)
    return Order.objects.filter(created_at__range=(start_t, end_t)).select_related('customer').order_by('-created_at')


def send_shift_report_email(shift, base_url):
    try:
        settings_obj = SystemSetting.objects.first()
        if not settings_obj:
            ShiftEmailLog.objects.create(shift=shift, success=False, error_message='SystemSetting not found')
            return

        sender = (settings_obj.gmail_sender_email or '').strip()
        app_password = (settings_obj.gmail_app_password or '').strip()
        recipients = [e.strip() for e in (settings_obj.email_recipients or '').split(',') if e.strip()][:5]

        if not sender or not app_password or not recipients:
            ShiftEmailLog.objects.create(shift=shift, success=False, error_message='Missing sender/app password/recipients')
            return

        start_t = shift.start_time
        end_t = shift.end_time or timezone.now()
        orders = _get_shift_orders(shift).select_related('customer')
        order_ids = list(orders.values_list('id', flat=True))

        returns = ReturnInvoice.objects.filter(created_at__range=(start_t, end_t)).select_related('customer', 'original_order').order_by('-created_at')
        expenses_withdrawals = Transaction.objects.filter(
            shift=shift,
            transaction_type__in=['EXPENSE', 'WITHDRAWAL']
        ).order_by('-created_at')

        # Manual / other transactions (transfers, deposits, income, supplier payments)
        manual_transactions = Transaction.objects.filter(
            shift=shift,
            transaction_type__in=['TRANSFER', 'DEPOSIT', 'INCOME', 'SUPPLIER_PAYMENT']
        ).select_related('account', 'to_account', 'created_by').order_by('-created_at')

        totals = orders.aggregate(
            sales_count=Count('id'),
            sales_total=Sum('total_amount'),
            cash_total=Sum('cash_paid'),
            wallet_total=Sum('wallet_paid'),
            instapay_total=Sum('instapay_paid'),
        )
        sales_count = totals.get('sales_count') or 0
        other_total = (totals.get('wallet_total') or Decimal('0.00')) + (totals.get('instapay_total') or Decimal('0.00'))

        refund_cash_total = Transaction.objects.filter(
            shift=shift,
            transaction_type='REFUND'
        ).aggregate(v=Sum('amount'))['v'] or Decimal('0.00')

        # SECTION 6: TOP PRODUCTS
        item_revenue_expr = ExpressionWrapper(F('quantity') * F('price'), output_field=DecimalField(max_digits=14, decimal_places=2))
        top_products = (
            OrderItem.objects
            .filter(order_id__in=order_ids)
            .values('product__name', 'product__id')
            .annotate(total_qty=Sum('quantity'), total_revenue=Sum(item_revenue_expr))
            .order_by('-total_qty')[:10]
        ) if order_ids else []

        # SECTION 7: RUSH HOURS
        rush_hours = (
            orders
            .annotate(hour=ExtractHour('created_at'))
            .values('hour')
            .annotate(invoice_count=Count('id'), total_sales=Sum('total_amount'))
            .order_by('-invoice_count', 'hour')[:5]
        ) if sales_count > 0 else []
        rush_hours = list(rush_hours)
        max_rush_count = max([r.get('invoice_count') or 0 for r in rush_hours], default=0)
        for row in rush_hours:
            hour = int(row.get('hour') or 0)
            suffix = 'ص' if hour < 12 else 'م'
            hour12 = hour % 12
            if hour12 == 0:
                hour12 = 12
            row['hour_label'] = f"{hour12:02d}:00 {suffix}"
            count_val = row.get('invoice_count') or 0
            row['bar_width'] = int((count_val / max_rush_count) * 200) if max_rush_count > 0 else 0

        # SECTION 8: LOW / OUT OF STOCK
        try:
            Product._meta.get_field('min_stock_alert')
            low_stock = Product.objects.filter(
                stock_quantity__gt=0,
                stock_quantity__lte=F('min_stock_alert')
            ).order_by('stock_quantity')[:30]
        except Exception:
            if any(f.name == 'low_stock_threshold' for f in Product._meta.fields):
                low_stock = Product.objects.filter(
                    stock_quantity__gt=0,
                    stock_quantity__lte=F('low_stock_threshold')
                ).order_by('stock_quantity')[:30]
            else:
                low_threshold = getattr(settings, 'LOW_STOCK_THRESHOLD', 5)
                low_stock = Product.objects.filter(
                    stock_quantity__gt=0,
                    stock_quantity__lte=low_threshold
                ).order_by('stock_quantity')[:30]

        out_of_stock = Product.objects.filter(stock_quantity__lte=0).order_by('name')[:30]

        # SECTION 9: PROFIT ANALYSIS
        profit_analysis = []
        winners = []
        losers = []
        products_missing_cost = 0
        profit_summary = {
            'total_revenue': Decimal('0.00'),
            'total_cost': Decimal('0.00'),
            'total_profit': Decimal('0.00'),
            'margin_percent': Decimal('0.00'),
        }

        if sales_count > 0 and order_ids:
            base_items = OrderItem.objects.filter(order_id__in=order_ids)
            products_missing_cost = (
                base_items
                .filter(Q(product__cost_price__isnull=True) | Q(product__cost_price__lte=0))
                .values('product_id')
                .distinct()
                .count()
            )

            valid_items = base_items.filter(product__cost_price__gt=0)
            profit_qs = (
                valid_items
                .values('product__name', 'product__id')
                .annotate(
                    total_qty=Sum('quantity'),
                    total_revenue=Sum(item_revenue_expr),
                    total_cost=Sum(ExpressionWrapper(F('quantity') * F('product__cost_price'), output_field=DecimalField(max_digits=14, decimal_places=2))),
                )
                .annotate(
                    total_profit=ExpressionWrapper(F('total_revenue') - F('total_cost'), output_field=DecimalField(max_digits=14, decimal_places=2)),
                    profit_margin=Case(
                        When(total_revenue__gt=0, then=ExpressionWrapper((F('total_revenue') - F('total_cost')) * Value(100.0) / F('total_revenue'), output_field=DecimalField(max_digits=7, decimal_places=2))),
                        default=Value(0),
                        output_field=DecimalField(max_digits=7, decimal_places=2),
                    )
                )
                .order_by('-total_profit')
            )
            profit_analysis = list(profit_qs)
            winners = profit_analysis[:5]
            losers = list(profit_qs.order_by('total_profit')[:5])

            if profit_analysis:
                total_revenue = sum([(p.get('total_revenue') or Decimal('0.00')) for p in profit_analysis], Decimal('0.00'))
                total_cost = sum([(p.get('total_cost') or Decimal('0.00')) for p in profit_analysis], Decimal('0.00'))
                total_profit = total_revenue - total_cost
                margin_percent = (total_profit * Decimal('100') / total_revenue) if total_revenue > 0 else Decimal('0.00')
                profit_summary = {
                    'total_revenue': total_revenue,
                    'total_cost': total_cost,
                    'total_profit': total_profit,
                    'margin_percent': margin_percent,
                }

            for row in winners:
                margin = row.get('profit_margin') or Decimal('0')
                row['margin_bar'] = min(abs(float(margin)), 100.0)
            for row in losers:
                margin = row.get('profit_margin') or Decimal('0')
                row['margin_bar'] = min(abs(float(margin)), 100.0)

        # --- Prepare logo CID for email embedding ---
        logo_cid = ''
        logo_data = None
        logo_mime = 'image/png'
        if settings_obj.logo_base64:
            try:
                import base64 as b64
                raw = settings_obj.logo_base64
                # Strip data URI prefix: "data:image/png;base64,AAAA..."
                if ',' in raw:
                    header_part, b64_part = raw.split(',', 1)
                    if 'jpeg' in header_part or 'jpg' in header_part:
                        logo_mime = 'image/jpeg'
                    else:
                        logo_mime = 'image/png'
                    logo_data = b64.b64decode(b64_part)
                    logo_cid = 'cid:shift_logo'
            except Exception:
                logo_cid = ''
                logo_data = None

        context = {
            'BASE_URL': base_url.rstrip('/'),
            'system_settings': settings_obj,
            'shift': shift,
            'logo_cid': logo_cid,
            'cash_returns_total': refund_cash_total,
            'sales_count': sales_count,
            'sales_total': totals.get('sales_total') or Decimal('0.00'),
            'cash_total': totals.get('cash_total') or Decimal('0.00'),
            'card_total': totals.get('wallet_total') or Decimal('0.00'),
            'other_total': other_total,
            'expenses_withdrawals': expenses_withdrawals,
            'manual_transactions': manual_transactions,
            'returns': returns,
            'invoices': orders,
            'top_products': top_products,
            'low_stock': low_stock,
            'out_of_stock': out_of_stock,
            'rush_hours': rush_hours,
            'max_rush_count': max_rush_count,
            'winners': winners,
            'losers': losers,
            'profit_analysis': profit_analysis,
            'products_missing_cost': products_missing_cost,
            'profit_summary': profit_summary,
            'shift_has_sales': sales_count > 0,
        }

        html_body = render_to_string('emails/shift_report.html', context)

        subject = f"تقرير إغلاق الشيفت #{shift.id} - {shift.start_time.date()}"
        backend = EmailBackend(
            host='smtp.gmail.com',
            port=587,
            username=sender,
            password=app_password,
            use_tls=True,
            fail_silently=False
        )
        msg = EmailMessage(subject, html_body, sender, recipients, connection=backend)
        msg.content_subtype = 'html'

        # Embed logo as CID attachment so email clients render it inline
        if logo_data and logo_cid:
            from email.mime.image import MIMEImage
            mime_img = MIMEImage(logo_data, _subtype=logo_mime.split('/')[-1])
            mime_img.add_header('Content-ID', '<shift_logo>')
            mime_img.add_header('Content-Disposition', 'inline', filename='logo.png')
            msg.attach(mime_img)
            msg.mixed_subtype = 'related'

        msg.send()
        ShiftEmailLog.objects.create(shift=shift, success=True, error_message='')
    except Exception as exc:
        ShiftEmailLog.objects.create(shift=shift, success=False, error_message=str(exc))
        logger.exception("Shift email failed for shift %s: %s", shift.id, str(exc))


# ─────────────────────────────────────────────
#  FINANCIAL DASHBOARD
# ─────────────────────────────────────────────

@login_required
def financial_dashboard(request):
    """
    لوحة التحكم المالية: تعرض الأرصدة الحالية وحالة الشيفت
    """
    accounts = Account.objects.filter(is_active=True)

    total_cash = accounts.filter(account_type__in=['CASH_DRAWER', 'SAFE']).aggregate(Sum('balance'))['balance__sum'] or 0
    total_vodafone = accounts.filter(account_type='VODAFONE_CASH').aggregate(Sum('balance'))['balance__sum'] or 0
    total_instapay = accounts.filter(account_type='INSTAPAY').aggregate(Sum('balance'))['balance__sum'] or 0

    # GLOBAL shift (not per-user)
    current_shift = DailyShift.objects.filter(is_closed=False).last()

    recent_transactions = Transaction.objects.select_related('account', 'created_by').all().order_by('-created_at')[:20]

    context = {
        'accounts': accounts,
        'total_cash': total_cash,
        'total_vodafone': total_vodafone,
        'total_instapay': total_instapay,
        'current_shift': current_shift,
        'recent_transactions': recent_transactions,
    }
    return render(request, 'financial/dashboard.html', context)


# ─────────────────────────────────────────────
#  ACCOUNT MANAGEMENT (CRUD)
# ─────────────────────────────────────────────

@login_required
def account_list(request):
    """إدارة حسابات النظام المالية"""
    accounts = Account.objects.all().order_by('account_type', 'name')
    total_balance = accounts.filter(is_active=True).aggregate(Sum('balance'))['balance__sum'] or 0
    context = {
        'accounts': accounts,
        'total_balance': total_balance,
    }
    return render(request, 'financial/account_list.html', context)


@login_required
def account_create(request):
    """إنشاء حساب مالي جديد"""
    if request.method == 'POST':
        form = AccountForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, "تم إنشاء الحساب بنجاح.")
            return redirect('financial:account_list')
    else:
        form = AccountForm()
    return render(request, 'financial/account_form.html', {'form': form, 'title': 'إضافة حساب جديد'})


@login_required
def account_edit(request, pk):
    """تعديل حساب مالي"""
    account = get_object_or_404(Account, pk=pk)
    if request.method == 'POST':
        form = AccountForm(request.POST, instance=account)
        if form.is_valid():
            form.save()
            messages.success(request, "تم تحديث الحساب بنجاح.")
            return redirect('financial:account_list')
    else:
        form = AccountForm(instance=account)
    return render(request, 'financial/account_form.html', {'form': form, 'title': f'تعديل: {account.name}', 'account': account})


@login_required
def account_detail(request, pk):
    """عرض تفاصيل حساب وسجل معاملاته"""
    account = get_object_or_404(Account, pk=pk)
    transactions_list = Transaction.objects.filter(
        Q(account=account) | Q(to_account=account)
    ).select_related('created_by', 'shift').order_by('-created_at')

    # Date filter
    date_from = request.GET.get('date_from')
    date_to = request.GET.get('date_to')
    if date_from in [None, '', 'None', 'undefined']: date_from = None
    if date_to in [None, '', 'None', 'undefined']: date_to = None

    if date_from:
        transactions_list = transactions_list.filter(created_at__date__gte=date_from)
    if date_to:
        transactions_list = transactions_list.filter(created_at__date__lte=date_to)

    stats = transactions_list.aggregate(
        total_in=Sum('amount', filter=Q(account=account, transaction_type__in=['INCOME', 'DEPOSIT', 'SALE'])),
        total_out=Sum('amount', filter=Q(account=account, transaction_type__in=['EXPENSE', 'WITHDRAWAL', 'SUPPLIER_PAYMENT', 'REFUND'])),
    )

    paginator = Paginator(transactions_list, 30)
    page_obj = paginator.get_page(request.GET.get('page'))

    context = {
        'account': account,
        'page_obj': page_obj,
        'stats': stats,
        'date_from': date_from,
        'date_to': date_to,
    }
    return render(request, 'financial/account_detail.html', context)


# ─────────────────────────────────────────────
#  ALL TRANSACTIONS
# ─────────────────────────────────────────────

@login_required
def all_transactions(request):
    """صفحة عرض جميع العمليات المالية مع إحصائيات شاملة وفلترة."""
    transactions = Transaction.objects.select_related('account', 'created_by').all().order_by('-created_at')
    accounts = Account.objects.all()

    # --- Filtering ---
    date_from = request.GET.get('date_from')
    date_to = request.GET.get('date_to')
    if date_from in [None, '', 'None', 'undefined']: date_from = None
    if date_to in [None, '', 'None', 'undefined']: date_to = None

    if date_from:
        transactions = transactions.filter(created_at__date__gte=date_from)
    if date_to:
        transactions = transactions.filter(created_at__date__lte=date_to)

    trans_type = request.GET.get('type')
    if trans_type:
        transactions = transactions.filter(transaction_type=trans_type)

    account_id = request.GET.get('account')
    if account_id:
        transactions = transactions.filter(account_id=account_id)

    # --- Statistics (FIX: include SUPPLIER_PAYMENT and REFUND in expenses) ---
    stats = transactions.aggregate(
        total_income=Sum('amount', filter=Q(transaction_type__in=['INCOME', 'DEPOSIT', 'SALE'])),
        total_expense=Sum('amount', filter=Q(transaction_type__in=['EXPENSE', 'WITHDRAWAL', 'SUPPLIER_PAYMENT', 'REFUND'])),
        count_total=Count('id'),
        count_sales=Count('id', filter=Q(transaction_type='SALE')),
        count_expense=Count('id', filter=Q(transaction_type='EXPENSE')),
        count_income=Count('id', filter=Q(transaction_type__in=['INCOME', 'DEPOSIT'])),
        count_withdrawal=Count('id', filter=Q(transaction_type='WITHDRAWAL')),
        count_refund=Count('id', filter=Q(transaction_type='REFUND')),
    )

    total_income = stats['total_income'] or 0
    total_expense = stats['total_expense'] or 0
    net_flow = total_income - total_expense

    paginator = Paginator(transactions, 50)
    page_obj = paginator.get_page(request.GET.get('page'))

    context = {
        'page_obj': page_obj,
        'accounts': accounts,
        'stats': stats,
        'net_flow': net_flow,
        'total_income': total_income,
        'total_expense': total_expense,
        'date_from': date_from,
        'date_to': date_to,
        'selected_type': trans_type,
        'selected_account': int(account_id) if account_id else None,
        'transaction_types': Transaction.TRANSACTION_TYPES,
    }
    return render(request, 'financial/all_transactions.html', context)


@login_required
def print_all_transactions(request):
    """عرض مخصص لطباعة تقرير العمليات."""
    transactions = Transaction.objects.all().order_by('-created_at')

    date_from = request.GET.get('date_from')
    date_to = request.GET.get('date_to')
    if date_from in [None, '', 'None', 'undefined']: date_from = None
    if date_to in [None, '', 'None', 'undefined']: date_to = None

    if date_from:
        transactions = transactions.filter(created_at__date__gte=date_from)
    if date_to:
        transactions = transactions.filter(created_at__date__lte=date_to)

    trans_type = request.GET.get('type')
    if trans_type:
        transactions = transactions.filter(transaction_type=trans_type)

    account_id = request.GET.get('account')
    if account_id:
        transactions = transactions.filter(account_id=account_id)

    stats = transactions.aggregate(
        total_income=Sum('amount', filter=Q(transaction_type__in=['INCOME', 'DEPOSIT', 'SALE'])),
        total_expense=Sum('amount', filter=Q(transaction_type__in=['EXPENSE', 'WITHDRAWAL', 'SUPPLIER_PAYMENT', 'REFUND'])),
        count_total=Count('id')
    )
    total_income = stats['total_income'] or 0
    total_expense = stats['total_expense'] or 0
    net_flow = total_income - total_expense

    style = request.GET.get('style', 'a4')
    context = {
        'transactions': transactions,
        'stats': stats,
        'total_income': total_income,
        'total_expense': total_expense,
        'net_flow': net_flow,
        'date_from': date_from,
        'date_to': date_to,
        'style': style,
        'generated_at': timezone.now(),
        'user': request.user,
    }
    return render(request, 'financial/print_transactions.html', context)


# ─────────────────────────────────────────────
#  SHIFT MANAGEMENT
# ─────────────────────────────────────────────

@login_required
def start_shift(request):
    """بدء شيفت جديد"""
    # منع أي شيفت مكرر — التحقق عالمياً
    if DailyShift.objects.filter(is_closed=False).exists():
        messages.warning(request, "يوجد شيفت مفتوح بالفعل في النظام! يرجى إغلاقه أولاً لضمان دقة الحسابات.")
        return redirect('financial:dashboard')

    if request.method == 'POST':
        form = StartShiftForm(request.POST)
        if form.is_valid():
            shift = form.save(commit=False)
            shift.employee = request.user
            shift.start_time = timezone.now()
            start_balance = shift.start_balance or Decimal('0.00')
            shift.save()

            # ضبط رصيد الدرج مع بداية الشيفت
            cash_drawer, created = Account.objects.get_or_create(
                account_type='CASH_DRAWER',
                defaults={'name': 'درج الكاشير', 'balance': start_balance}
            )

            if not created:
                system_balance = cash_drawer.balance
                diff = start_balance - system_balance
                if diff != 0:
                    # FIX #10: عجز = مصروف إداري (ليس سحب). زيادة = إيداع.
                    if diff > 0:
                        t_type = 'DEPOSIT'
                        t_desc = f"تسوية افتتاحية للشيفت — زيادة نقدية ({diff:+.2f} ج.م)"
                    else:
                        t_type = 'EXPENSE'
                        t_desc = f"عجز افتتاحي في الشيفت ({diff:.2f} ج.م) — يستوجب المراجعة"

                    Transaction.objects.create(
                        shift=shift,
                        account=cash_drawer,
                        transaction_type=t_type,
                        amount=abs(diff),
                        description=t_desc,
                        created_by=request.user
                    )

            messages.success(request, "تم فتح الشيفت بنجاح.")
            return redirect('financial:dashboard')
    else:
        # FIX #9: احسب رصيد البداية من آخر شيفت مغلق (actual_closing_balance)
        last_closed = DailyShift.objects.filter(is_closed=True).order_by('-end_time').first()
        if last_closed and last_closed.actual_closing_balance is not None:
            start_bal = last_closed.actual_closing_balance
        else:
            # احتياطي: رصيد الدرج الحالي
            cash_drawer = Account.objects.filter(account_type='CASH_DRAWER').first()
            start_bal = cash_drawer.balance if cash_drawer else Decimal('0.00')

        form = StartShiftForm(initial={'start_balance': start_bal})

    return render(request, 'financial/shift_form.html', {'form': form})


@login_required
def close_shift(request, pk):
    """إغلاق الشيفت وحساب العجز/الزيادة"""
    shift = get_object_or_404(DailyShift, pk=pk)

    end_t = shift.end_time if shift.end_time else timezone.now()

    # 1. مبيعات الفترة (كل المبيعات خلال وقت الشيفت — لا يُقيَّد بمستخدم)
    orders = _get_shift_orders(shift)

    total_sales_amount = orders.aggregate(Sum('total_amount'))['total_amount__sum'] or Decimal('0.00')
    sales_cash = orders.aggregate(Sum('cash_paid'))['cash_paid__sum'] or Decimal('0.00')
    total_collected_wallet = orders.aggregate(Sum('wallet_paid'))['wallet_paid__sum'] or 0
    total_collected_instapay = orders.aggregate(Sum('instapay_paid'))['instapay_paid__sum'] or 0
    total_collected = orders.aggregate(Sum('received_amount'))['received_amount__sum'] or 0
    total_deferred = total_sales_amount - total_collected

    # 2. معاملات الشيفت على درج الكاشير
    shift_transactions = Transaction.objects.filter(shift=shift, account__account_type='CASH_DRAWER')

    added_money = shift_transactions.filter(
        transaction_type__in=['DEPOSIT', 'INCOME']
    ).aggregate(Sum('amount'))['amount__sum'] or Decimal('0.00')

    removed_money = shift_transactions.filter(
        transaction_type__in=['EXPENSE', 'WITHDRAWAL', 'REFUND']
    ).aggregate(Sum('amount'))['amount__sum'] or Decimal('0.00')

    # FIX #11: احسب المسحوبات والمرتجعات منفصلة للعرض
    total_withdrawals_display = shift_transactions.filter(
        transaction_type='WITHDRAWAL'
    ).aggregate(Sum('amount'))['amount__sum'] or Decimal('0.00')

    total_refunds_display = shift_transactions.filter(
        transaction_type='REFUND'
    ).aggregate(Sum('amount'))['amount__sum'] or Decimal('0.00')

    total_expenses_display = shift_transactions.filter(
        transaction_type='EXPENSE'
    ).aggregate(Sum('amount'))['amount__sum'] or Decimal('0.00')

    # 3. الرصيد المتوقع
    start_bal = shift.start_balance or Decimal('0.00')
    expected_balance = start_bal + sales_cash + added_money - removed_money

    # للعرض
    all_expenses = Transaction.objects.filter(shift=shift, transaction_type='EXPENSE')
    all_withdrawals = Transaction.objects.filter(shift=shift, transaction_type='WITHDRAWAL')
    all_refunds = Transaction.objects.filter(shift=shift, transaction_type='REFUND')
    other_transactions = Transaction.objects.filter(shift=shift).exclude(
        transaction_type__in=['SALE', 'EXPENSE', 'WITHDRAWAL', 'REFUND']
    )

    # Accounts available for end-of-shift withdrawal (exclude the cash drawer itself)
    withdrawal_accounts = Account.objects.filter(is_active=True).exclude(account_type='CASH_DRAWER').order_by('account_type', 'name')

    if request.method == 'POST':
        if not request.user.is_superuser and shift.employee != request.user:
            messages.error(request, "لا يمكنك إغلاق شيفت مستخدم آخر إلا بصلاحيات المدير.")
            return redirect('financial:dashboard')

        form = CloseShiftForm(request.POST, instance=shift)
        if form.is_valid():
            final_shift = form.save(commit=False)
            final_shift.end_time = timezone.now()
            final_shift.expected_closing_balance = expected_balance
            final_shift.total_sales_cash = sales_cash

            # FIX #8: احفظ إجمالي المسحوبات
            final_shift.total_withdrawals = total_withdrawals_display
            # احفظ المصروفات والإيرادات
            final_shift.total_expenses = total_expenses_display

            actual = final_shift.actual_closing_balance or Decimal('0.00')
            final_shift.difference = actual - expected_balance
            final_shift.is_closed = True
            final_shift.save()

            # ─── Handle end-of-shift withdrawal/transfer ───
            withdraw_account_id = request.POST.get('withdraw_account_id', '').strip()
            if withdraw_account_id and withdraw_account_id != '0' and actual > 0:
                try:
                    target_account = Account.objects.get(pk=int(withdraw_account_id), is_active=True)
                    cash_drawer = Account.objects.filter(account_type='CASH_DRAWER').first()
                    if cash_drawer and cash_drawer.balance >= actual:
                        Transaction.objects.create(
                            shift=final_shift,
                            account=cash_drawer,
                            to_account=target_account,
                            transaction_type='TRANSFER',
                            amount=actual,
                            description=f"تحويل إغلاق الشيفت #{final_shift.id} إلى {target_account.name}",
                            created_by=request.user,
                        )
                        messages.info(request, f"تم تحويل {actual} ج.م إلى «{target_account.name}».")
                except (Account.DoesNotExist, ValueError):
                    pass  # Invalid account — skip silently

            try:
                base_url = request.build_absolute_uri('/').rstrip('/')
                send_shift_report_email(final_shift, base_url)
            except Exception as exc:
                logger.exception("Failed to send shift report email for shift %s: %s", final_shift.id, str(exc))

            messages.success(request, f"تم إغلاق الشيفت. الفرق: {final_shift.difference} ج.م")
            return redirect('financial:close_shift', pk=shift.pk)
    else:
        form = CloseShiftForm(instance=shift)

    context = {
        'form': form,
        'shift': shift,
        'expected_balance': expected_balance,
        'cash_sales': sales_cash,
        'orders': orders,
        'total_sales_amount': total_sales_amount,
        'total_collected_cash': sales_cash,
        'total_collected_wallet': total_collected_wallet,
        'total_collected_instapay': total_collected_instapay,
        'total_collected': total_collected,
        'total_deferred': total_deferred,
        'expenses': all_expenses,
        'total_expenses': total_expenses_display,
        'withdrawals': all_withdrawals,
        'total_withdrawals': total_withdrawals_display,
        'refunds': all_refunds,
        'total_refunds': total_refunds_display,
        'other_transactions': other_transactions,
        'added_money': added_money,
        'withdrawal_accounts': withdrawal_accounts,
    }
    return render(request, 'financial/close_shift.html', context)


@login_required
def print_shift_summary(request, pk):
    """طباعة ملخص الشيفت"""
    shift = get_object_or_404(DailyShift, pk=pk)
    end_t = shift.end_time if shift.end_time else timezone.now()

    orders = _get_shift_orders(shift)

    total_sales_amount = orders.aggregate(Sum('total_amount'))['total_amount__sum'] or 0
    total_collected_cash = orders.aggregate(Sum('cash_paid'))['cash_paid__sum'] or 0
    total_collected_wallet = orders.aggregate(Sum('wallet_paid'))['wallet_paid__sum'] or 0
    total_collected_instapay = orders.aggregate(Sum('instapay_paid'))['instapay_paid__sum'] or 0
    total_collected = orders.aggregate(Sum('received_amount'))['received_amount__sum'] or 0
    total_deferred = total_sales_amount - total_collected

    expenses = Transaction.objects.filter(shift=shift, transaction_type='EXPENSE')
    total_expenses = expenses.aggregate(Sum('amount'))['amount__sum'] or 0

    # FIX #14: إضافة المسحوبات والمرتجعات للطباعة
    withdrawals = Transaction.objects.filter(shift=shift, transaction_type='WITHDRAWAL')
    total_withdrawals = withdrawals.aggregate(Sum('amount'))['amount__sum'] or 0

    refunds = Transaction.objects.filter(shift=shift, transaction_type='REFUND')
    total_refunds = refunds.aggregate(Sum('amount'))['amount__sum'] or 0

    other_transactions = Transaction.objects.filter(shift=shift).exclude(
        transaction_type__in=['SALE', 'EXPENSE', 'WITHDRAWAL', 'REFUND']
    )

    style = request.GET.get('style', 'thermal')

    context = {
        'shift': shift,
        'orders': orders,
        'total_sales_amount': total_sales_amount,
        'total_collected_cash': total_collected_cash,
        'total_collected_wallet': total_collected_wallet,
        'total_collected_instapay': total_collected_instapay,
        'total_collected': total_collected,
        'total_deferred': total_deferred,
        'expenses': expenses,
        'total_expenses': total_expenses,
        'withdrawals': withdrawals,
        'total_withdrawals': total_withdrawals,
        'refunds': refunds,
        'total_refunds': total_refunds,
        'other_transactions': other_transactions,
        'style': style,
    }
    return render(request, 'financial/print_shift_summary.html', context)


@login_required
def add_transaction(request):
    """إضافة عملية مالية (مصروف، سحب، تحويل، إيداع)"""
    # ربط بالشيفت المفتوح عالمياً
    current_shift = DailyShift.objects.filter(is_closed=False).last()

    initial_type = request.GET.get('type')
    initial_data = {}
    if initial_type:
        initial_data['transaction_type'] = initial_type

    if request.method == 'POST':
        form = TransactionForm(request.POST)
        if form.is_valid():
            trans = form.save(commit=False)
            trans.created_by = request.user
            if current_shift:
                trans.shift = current_shift
            trans.save()
            messages.success(request, "تم تسجيل العملية بنجاح.")
            return redirect('financial:dashboard')
    else:
        form = TransactionForm(initial=initial_data)

    return render(request, 'financial/transaction_form.html', {
        'form': form,
        'current_shift': current_shift,
    })


@login_required
def withdrawal_view(request):
    """صفحة مخصصة لتسجيل المسحوبات (سحب المالك)"""
    current_shift = DailyShift.objects.filter(is_closed=False).last()

    if request.method == 'POST':
        form = TransactionForm(request.POST)
        if form.is_valid():
            trans = form.save(commit=False)
            trans.created_by = request.user
            trans.transaction_type = 'WITHDRAWAL'
            if current_shift:
                trans.shift = current_shift
            trans.save()
            messages.success(request, f"تم تسجيل السحب: {trans.amount} ج.م بنجاح.")
            return redirect('financial:dashboard')
    else:
        # يملأ النوع مسبقاً WITHDRAWAL
        form = TransactionForm(initial={'transaction_type': 'WITHDRAWAL'})

    return render(request, 'financial/withdrawal_form.html', {
        'form': form,
        'current_shift': current_shift,
    })


@login_required
def shift_history(request):
    """سجل الشيفتات"""
    shifts_list = DailyShift.objects.all().order_by('-start_time')

    search_query = request.GET.get('q')
    if search_query:
        from django.db.models import Q as DQ
        shifts_list = shifts_list.filter(
            DQ(employee__username__icontains=search_query) |
            DQ(id__icontains=search_query)
        )

    date_from = request.GET.get('date_from')
    date_to = request.GET.get('date_to')
    if date_from in [None, '', 'None', 'undefined']: date_from = None
    if date_to in [None, '', 'None', 'undefined']: date_to = None

    if date_from:
        shifts_list = shifts_list.filter(start_time__date__gte=date_from)
    if date_to:
        shifts_list = shifts_list.filter(start_time__date__lte=date_to)

    status = request.GET.get('status')
    if status == 'open':
        shifts_list = shifts_list.filter(is_closed=False)
    elif status == 'closed':
        shifts_list = shifts_list.filter(is_closed=True)

    paginator = Paginator(shifts_list, 20)
    page_obj = paginator.get_page(request.GET.get('page'))

    context = {
        'page_obj': page_obj,
        'search_query': search_query,
        'date_from': date_from,
        'date_to': date_to,
        'status': status,
    }
    return render(request, 'financial/shift_history.html', context)