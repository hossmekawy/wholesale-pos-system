from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.utils import timezone
from django.db.models import Sum, Q, Count
from .models import DailyShift, Transaction, Account
from .forms import StartShiftForm, CloseShiftForm, TransactionForm
from decimal import Decimal
from sales.models import Order # Need Order model for detailed invoice list
from django.core.paginator import Paginator # For pagination


@login_required
def financial_dashboard(request):
    """
    لوحة التحكم المالية: تعرض الأرصدة الحالية وحالة الشيفت
    """
    accounts = Account.objects.all()
    
    # حسابات مجمعة للعرض السريع
    total_cash = accounts.filter(account_type__in=['CASH_DRAWER', 'SAFE']).aggregate(Sum('balance'))['balance__sum'] or 0
    total_vodafone = accounts.filter(account_type='VODAFONE_CASH').aggregate(Sum('balance'))['balance__sum'] or 0
    total_instapay = accounts.filter(account_type='INSTAPAY').aggregate(Sum('balance'))['balance__sum'] or 0

    # التحقق من وجود شيفت مفتوح
    # نعرض أي شيفت مفتوح في النظام (Global) سواء للموظف أو غيره
    current_shift = DailyShift.objects.filter(is_closed=False).last()
    
    recent_transactions = Transaction.objects.all().order_by('-created_at')[:20]

    context = {
        'accounts': accounts,
        'total_cash': total_cash,
        'total_vodafone': total_vodafone,
        'total_instapay': total_instapay,
        'current_shift': current_shift,
        'recent_transactions': recent_transactions,
    }
    return render(request, 'financial/dashboard.html', context)


@login_required
def all_transactions(request):
    """
    صفحة عرض جميع العمليات المالية مع إحصائيات شاملة وفلترة.
    """
    transactions = Transaction.objects.all().order_by('-created_at')
    accounts = Account.objects.all()

    # --- Filtering ---
    date_from = request.GET.get('date_from')
    date_to = request.GET.get('date_to')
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

    # --- Statistics ---
    stats = transactions.aggregate(
        total_income=Sum('amount', filter=Q(transaction_type__in=['INCOME', 'DEPOSIT', 'SALE'])),
        total_expense=Sum('amount', filter=Q(transaction_type__in=['EXPENSE', 'WITHDRAWAL'])),
        count_total=Count('id'),
        count_sales=Count('id', filter=Q(transaction_type='SALE')),
        count_expense=Count('id', filter=Q(transaction_type='EXPENSE')),
        count_income=Count('id', filter=Q(transaction_type__in=['INCOME', 'DEPOSIT'])),
    )
    
    total_income = stats['total_income'] or 0
    total_expense = stats['total_expense'] or 0
    net_flow = total_income - total_expense

    paginator = Paginator(transactions, 50)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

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
    """
    عرض مخصص لطباعة تقرير العمليات (A4 و Thermal).
    """
    transactions = Transaction.objects.all().order_by('-created_at')
    
    # --- Filtering ---
    date_from = request.GET.get('date_from')
    date_to = request.GET.get('date_to')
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

    # --- Stats ---
    stats = transactions.aggregate(
        total_income=Sum('amount', filter=Q(transaction_type__in=['INCOME', 'DEPOSIT', 'SALE'])),
        total_expense=Sum('amount', filter=Q(transaction_type__in=['EXPENSE', 'WITHDRAWAL'])),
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
        'user': request.user
    }
    return render(request, 'financial/print_transactions.html', context)

@login_required
def start_shift(request):
    """
    بدء شيفت جديد
    """
    # Prevent duplicate shifts globally. If ANY shift is open, do not allow opening another.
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
                    Transaction.objects.create(
                        shift=shift,
                        account=cash_drawer,
                        transaction_type='DEPOSIT' if diff > 0 else 'WITHDRAWAL',
                        amount=abs(diff),
                        description=f"تسوية افتتاحية للشيفت (فرق {diff} ج.م)",
                        created_by=request.user
                    )
            
            messages.success(request, "تم فتح الشيفت بنجاح.")
            return redirect('financial:dashboard')
    else:
        cash_drawer = Account.objects.filter(account_type='CASH_DRAWER').first()
        start_bal = cash_drawer.balance if cash_drawer else Decimal('0.00')
        initial = {'start_balance': start_bal}
        form = StartShiftForm(initial=initial)

    return render(request, 'financial/shift_form.html', {'form': form})

@login_required
def close_shift(request, pk):
    """
    إغلاق الشيفت وحساب العجز/الزيادة
    """
    shift = get_object_or_404(DailyShift, pk=pk)
    
    # --- PRO CALCULATION LOGIC ---
    # We calculate expected balance HERE to ensure Orders are included correctly.
    
    end_t = shift.end_time if shift.end_time else timezone.now()
    
    # 1. Calculate Cash Sales from Orders (The missing part in your previous error)
    # We filter orders by the shift time and employee (or global if needed, but per shift is standard)
    orders = Order.objects.filter(
        created_at__range=(shift.start_time, end_t)
    )
    # If using single global shift, we might want ALL orders in that timeframe regardless of user
    # But filtering by 'user=shift.employee' is safer if multiple users exist. 
    # However, for 'Global Shift' logic, we often want all sales. 
    # Let's stick to the shift duration.
    
    total_sales_amount = orders.aggregate(Sum('total_amount'))['total_amount__sum'] or Decimal('0.00')
    
    # IMPORTANT: Cash Sales specifically for the expected balance
    sales_cash = orders.aggregate(Sum('cash_paid'))['cash_paid__sum'] or Decimal('0.00')
    
    # Other payments
    total_collected_wallet = orders.aggregate(Sum('wallet_paid'))['wallet_paid__sum'] or 0
    total_collected_instapay = orders.aggregate(Sum('instapay_paid'))['instapay_paid__sum'] or 0
    total_collected = orders.aggregate(Sum('received_amount'))['received_amount__sum'] or 0
    total_deferred = total_sales_amount - total_collected

    # 2. Expenses & Deposits (Transactions) linked to this shift affecting CASH DRAWER
    shift_transactions = Transaction.objects.filter(shift=shift, account__account_type='CASH_DRAWER')
    
    added_money = shift_transactions.filter(
        transaction_type__in=['DEPOSIT', 'INCOME']
    ).aggregate(Sum('amount'))['amount__sum'] or Decimal('0.00')
    
    removed_money = shift_transactions.filter(
        transaction_type__in=['EXPENSE', 'WITHDRAWAL']
    ).aggregate(Sum('amount'))['amount__sum'] or Decimal('0.00')

    # 3. Final Expected Balance Formula
    # Expected = Start Balance + Sales(Cash) + Deposits - Expenses
    start_bal = shift.start_balance or Decimal('0.00')
    expected_balance = start_bal + sales_cash + added_money - removed_money
    
    # Assign calculated values for view
    cash_sales = sales_cash
    
    # Expenses for display (Total expenses regardless of account, for summary)
    all_expenses = Transaction.objects.filter(shift=shift, transaction_type='EXPENSE')
    total_expenses = all_expenses.aggregate(Sum('amount'))['amount__sum'] or 0
    
    # Other transactions for display
    other_transactions = Transaction.objects.filter(shift=shift).exclude(transaction_type__in=['SALE', 'EXPENSE'])

    if request.method == 'POST':
        # Allow closing if it's the active shift (Global check) or Superuser
        # We relax the restriction to allow Admin to close ANY open shift
        if not request.user.is_superuser and shift.employee != request.user:
             messages.error(request, "لا يمكنك إغلاق شيفت مستخدم آخر إلا بصلاحيات المدير.")
             return redirect('financial:dashboard')

        form = CloseShiftForm(request.POST, instance=shift)
        if form.is_valid():
            final_shift = form.save(commit=False)
            final_shift.end_time = timezone.now()
            final_shift.expected_closing_balance = expected_balance
            final_shift.total_sales_cash = cash_sales
            
            actual = final_shift.actual_closing_balance or Decimal('0.00')
            expected = final_shift.expected_closing_balance or Decimal('0.00')
            
            # The Difference Formula
            final_shift.difference = actual - expected
            
            final_shift.is_closed = True
            final_shift.save()
            
            messages.success(request, f"تم إغلاق الشيفت. الفرق: {final_shift.difference} ج.م")
            return redirect('financial:close_shift', pk=shift.pk)
    else:
        form = CloseShiftForm(instance=shift)

    context = {
        'form': form,
        'shift': shift,
        'expected_balance': expected_balance,
        'cash_sales': cash_sales,
        'orders': orders,
        'total_sales_amount': total_sales_amount,
        'total_collected_cash': sales_cash,
        'total_collected_wallet': total_collected_wallet,
        'total_collected_instapay': total_collected_instapay,
        'total_collected': total_collected,
        'total_deferred': total_deferred,
        'expenses': all_expenses,
        'total_expenses': total_expenses,
        'other_transactions': other_transactions,
    }
    return render(request, 'financial/close_shift.html', context)

@login_required
def print_shift_summary(request, pk):
    shift = get_object_or_404(DailyShift, pk=pk)
    end_t = shift.end_time if shift.end_time else timezone.now()
    
    orders = Order.objects.filter(
        created_at__range=(shift.start_time, end_t)
    ).order_by('-created_at')

    total_sales_amount = orders.aggregate(Sum('total_amount'))['total_amount__sum'] or 0
    total_collected_cash = orders.aggregate(Sum('cash_paid'))['cash_paid__sum'] or 0
    total_collected = orders.aggregate(Sum('received_amount'))['received_amount__sum'] or 0
    total_deferred = total_sales_amount - total_collected

    expenses = Transaction.objects.filter(shift=shift, transaction_type='EXPENSE')
    total_expenses = expenses.aggregate(Sum('amount'))['amount__sum'] or 0

    other_transactions = Transaction.objects.filter(shift=shift).exclude(transaction_type__in=['SALE', 'EXPENSE'])

    style = request.GET.get('style', 'thermal')

    context = {
        'shift': shift,
        'orders': orders,
        'total_sales_amount': total_sales_amount,
        'total_collected_cash': total_collected_cash,
        'total_collected': total_collected,
        'total_deferred': total_deferred,
        'expenses': expenses,
        'total_expenses': total_expenses,
        'other_transactions': other_transactions,
        'style': style,
    }
    return render(request, 'financial/print_shift_summary.html', context)

@login_required
def add_transaction(request):
    """
    إضافة عملية مالية (مصروف، سحب، تحويل)
    """
    # Always link to the currently OPEN shift in the system (The Main Shift)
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

    return render(request, 'financial/transaction_form.html', {'form': form})

@login_required
def shift_history(request):
    shifts_list = DailyShift.objects.all().order_by('-start_time')
    
    search_query = request.GET.get('q')
    if search_query:
        shifts_list = shifts_list.filter(
            Q(employee__username__icontains=search_query) |
            Q(id__icontains=search_query)
        )

    date_from = request.GET.get('date_from')
    date_to = request.GET.get('date_to')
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
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    context = {
        'page_obj': page_obj,
        'search_query': search_query,
        'date_from': date_from,
        'date_to': date_to,
        'status': status,
    }
    return render(request, 'financial/shift_history.html', context)