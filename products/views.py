from django.shortcuts import render, redirect, get_object_or_404
from django.db.models import Sum, Count, F, Q
from decimal import Decimal, InvalidOperation
from django.contrib.auth.decorators import login_required
from accounts.permissions import require_permission
from django.http import JsonResponse , HttpResponse
from django.views.decorators.http import require_POST
from django.core.paginator import Paginator
from django.db import transaction as db_transaction
from django.contrib import messages
import json
import csv


from .models import Product, Category, Supplier, StockTransaction, Warehouse, WarehouseStock, PurchaseInvoice, SupplierPayment
from financial.models import Account, Transaction, DailyShift
from django.utils import timezone
from .forms import ProductForm, CategoryForm, StockTransactionForm, SupplierForm, WarehouseForm, StockTransferForm
from settings.models import SystemSetting


def to_decimal(value, default=0):
    """
    Safely convert any numeric-like value to Decimal.
    In production we still rely on form validation; this is mainly
    to normalize types and avoid float/Decimal mixing.
    """
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return Decimal(str(default))

def notify_price_changes(request, changes, price_type_label="أسعار المنتجات"):
    if not changes:
        return
        
    try:
        from django.contrib.auth.models import User
        from notifications.models import Notification
        from sales.email_utils import send_alert_email
        from django.template.loader import render_to_string
        from django.utils.timezone import localtime
        
        user_name = request.user.get_full_name() or request.user.username
        
        # 1. In-App Notification
        superusers = User.objects.filter(is_superuser=True)
        message_lines = [f"{c['name']}: {c['old']} -> {c['new']} ({c['type']})" for c in changes[:5]]
        if len(changes) > 5:
            message_lines.append("...والمزيد")
        msg_str = "\n".join(message_lines)
        
        for su in superusers:
            Notification.objects.create(
                recipient=su,
                title=f"تعديل {price_type_label}",
                message=f"قام {user_name} بتعديل الأسعار:\n{msg_str}",
                created_by=request.user
            )
            
        # 2. Email Alert
        html_body = render_to_string('emails/price_changed.html', {
            'user_name': user_name,
            'timestamp': localtime().strftime('%Y-%m-%d %H:%M:%S'),
            'price_type_label': price_type_label,
            'changes': changes
        })
        send_alert_email("تنبيه: تعديل أسعار منتجات", html_body)
    except Exception as e:
        import logging
        logging.getLogger(__name__).exception("Failed to send price change notifications: %s", str(e))





def get_filtered_products(request):
    queryset = Product.objects.all().order_by('-created_at')

    search_query = request.GET.get('search', '')
    category_id = request.GET.get('category', '')
    supplier_id = request.GET.get('supplier', '')
    stock_status = request.GET.get('stock_status', '')
    is_active = request.GET.get('is_active', '')

    if search_query:
        queryset = queryset.filter(
            Q(name__icontains=search_query) | 
            Q(sku__icontains=search_query)
        )
    if category_id:
        queryset = queryset.filter(category_id=category_id)
    if supplier_id:
        queryset = queryset.filter(supplier_id=supplier_id)
    if is_active:
        queryset = queryset.filter(is_active=(is_active == '1'))

    if stock_status == 'low':
        queryset = queryset.filter(stock_quantity__lte=F('low_stock_threshold'), stock_quantity__gt=0)
    elif stock_status == 'out':
        queryset = queryset.filter(stock_quantity__lte=0)
    elif stock_status == 'ok':
        queryset = queryset.filter(stock_quantity__gt=F('low_stock_threshold'))

    return queryset


# ==========================================
# NEW FEATURE 1: Public Product Page
# ==========================================
def public_product_detail(request, sku):
    product = get_object_or_404(Product, sku=sku, is_active=True)
    # Get base URL to ensure QR points exactly here, but for rendering page we just need product
    return render(request, 'products/product_public.html', {
        'product': product, 
        'title': product.name,
        'public_url': request.build_absolute_uri()
    })


# ==========================================
# NEW FEATURE 2: Print QR Codes (A4)
# ==========================================
@login_required
@require_permission('products', 'view')
def print_product_qrs(request):
    # This uses the same filtering as the list, meaning it can print "by category"
    queryset = get_filtered_products(request)
    
    # If explicit IDs were selected (for "custom selection" printing)
    selected_ids = request.GET.get('ids', '')
    if selected_ids:
        id_list = [int(i) for i in selected_ids.split(',') if i.isdigit()]
        queryset = queryset.filter(id__in=id_list)

    # Get the base host URL to generate full QR code links
    base_url = request.build_absolute_uri('/')[:-1]

    return render(request, 'products/print_qrs.html', {
        'products': queryset, 
        'base_url': base_url,
        'title': 'طباعة QR للمنتجات'
    })


# ==========================================
# NEW FEATURE 3: Bulk Price Management
# ==========================================
@login_required
@require_permission('products', 'view')
def bulk_price_manage(request):
    categories = Category.objects.all()
    products = get_filtered_products(request)
    
    return render(request, 'products/bulk_price_manage.html', {
        'products': products,
        'categories': categories,
        'title': 'الإدارة المجمعة للأسعار',
        'query_params': request.GET.copy()
    })

@login_required
@require_permission('products', 'view')
@require_POST
def bulk_price_save_api(request):
    try:
        data = json.loads(request.body)
        items = data.get('items', [])
        
        if not items:
            return JsonResponse({'success': False, 'error': 'لا توجد بيانات للتحديث'})

        with db_transaction.atomic():
            changes = []
            for item in items:
                try:
                    product = Product.objects.get(id=item.get('id'))
                    old_r = Decimal(str(product.price_retail))
                    old_s = Decimal(str(product.price_semi_wholesale))
                    old_w = Decimal(str(product.price_wholesale))
                    
                    product.price_retail = Decimal(str(item.get('price_retail', product.price_retail)))
                    product.price_semi_wholesale = Decimal(str(item.get('price_semi_wholesale', product.price_semi_wholesale)))
                    product.price_wholesale = Decimal(str(item.get('price_wholesale', product.price_wholesale)))
                    
                    if old_r != product.price_retail:
                        changes.append({'name': product.name, 'type': 'قطاعي', 'old': old_r, 'new': product.price_retail})
                    if old_s != product.price_semi_wholesale:
                        changes.append({'name': product.name, 'type': 'نصف جملة', 'old': old_s, 'new': product.price_semi_wholesale})
                    if old_w != product.price_wholesale:
                        changes.append({'name': product.name, 'type': 'جملة', 'old': old_w, 'new': product.price_wholesale})
                        
                    product.save(update_fields=['price_retail', 'price_semi_wholesale', 'price_wholesale'])
                except (Product.DoesNotExist, ValueError, TypeError):
                    continue # Skip invalid items
            
            if changes:
                notify_price_changes(request, changes, 'أسعار البيع')

        return JsonResponse({'success': True, 'message': f'تم تحديث أسعار {len(items)} منتج بنجاح.'})

    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)})


# ==========================================
# NEW FEATURE 3.5: Bulk Cost Price Management
# ==========================================
@login_required
@require_permission('products', 'view')
def bulk_cost_price_manage(request):
    categories = Category.objects.all()
    products = get_filtered_products(request)
    
    return render(request, 'products/bulk_cost_price_manage.html', {
        'products': products,
        'categories': categories,
        'title': 'تعديل أسعار التكلفة',
        'query_params': request.GET.copy()
    })

@login_required
@require_permission('products', 'view')
@require_POST
def bulk_cost_price_save_api(request):
    try:
        data = json.loads(request.body)
        items = data.get('items', [])
        
        if not items:
            return JsonResponse({'success': False, 'error': 'لا توجد بيانات للتحديث'})

        with db_transaction.atomic():
            changes = []
            for item in items:
                try:
                    product = Product.objects.get(id=item.get('id'))
                    new_cost = Decimal(str(item.get('cost_price', product.cost_price)))
                    if new_cost < 0:
                        continue # Skip negative prices
                        
                    old_cost = Decimal(str(product.cost_price))
                    if old_cost != new_cost:
                        product.cost_price = new_cost
                        product.save(update_fields=['cost_price'])
                        changes.append({'name': product.name, 'type': 'تكلفة', 'old': old_cost, 'new': new_cost})
                        
                except (Product.DoesNotExist, ValueError, TypeError):
                    continue # Skip invalid items
                    
            if changes:
                notify_price_changes(request, changes, 'سعر التكلفة')

        return JsonResponse({'success': True, 'message': f'تم تحديث أسعار التكلفة لـ {len(items)} منتج بنجاح.'})

    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)})


# --- Sold Items List (Dashboard View) ---
@login_required
@require_permission('products', 'view')
def sold_items_list(request):
    queryset = StockTransaction.objects.filter(transaction_type='OUT').select_related('product')
    
    search_query = request.GET.get('search', '')
    date_from = request.GET.get('date_from', '')
    date_to = request.GET.get('date_to', '')
    
    if search_query:
        queryset = queryset.filter(
            Q(product__name__icontains=search_query) |
            Q(product__sku__icontains=search_query) |
            Q(reference_number__icontains=search_query)
        )
    
    if date_from:
        queryset = queryset.filter(created_at__date__gte=date_from)
    if date_to:
        queryset = queryset.filter(created_at__date__lte=date_to)
        
    queryset = queryset.order_by('-created_at')
    
    total_quantity = 0
    total_revenue = 0
    for item in queryset:
        total_quantity += item.quantity
        total_revenue += item.total_price

    context = {
        'sold_items': queryset,
        'title': 'سجل مبيعات الأصناف',
        'total_quantity': total_quantity,
        'total_revenue': total_revenue,
        'filter_params': {
            'search': search_query,
            'date_from': date_from,
            'date_to': date_to,
        }
    }
    return render(request, 'products/sold_items_list.html', context)

# --- Sold Items Report ---
@login_required
@require_permission('products', 'view')
def sold_items_report(request):
    queryset = StockTransaction.objects.filter(transaction_type='OUT').select_related('product')
    
    search_query = request.GET.get('search', '')
    date_from = request.GET.get('date_from', '')
    date_to = request.GET.get('date_to', '')
    
    if search_query:
        queryset = queryset.filter(
            Q(product__name__icontains=search_query) |
            Q(product__sku__icontains=search_query) |
            Q(reference_number__icontains=search_query)
        )
    
    if date_from:
        queryset = queryset.filter(created_at__date__gte=date_from)
    if date_to:
        queryset = queryset.filter(created_at__date__lte=date_to)
        
    queryset = queryset.order_by('-created_at')
    
    total_quantity = 0
    total_revenue = 0
    for item in queryset:
        total_quantity += item.quantity
        total_revenue += item.total_price

    sys_settings = SystemSetting.objects.first()

    context = {
        'sold_items': queryset,
        'title': 'تقرير مبيعات الأصناف',
        'total_quantity': total_quantity,
        'total_revenue': total_revenue,
        'sys_settings': sys_settings,
        'date_from': date_from,
        'date_to': date_to,
    }
    return render(request, 'products/sold_items_report.html', context)

@login_required
@require_permission('products', 'view')
def product_list(request):
    queryset = get_filtered_products(request)

    all_products = Product.objects.all()
    stats = {
        'total_count': all_products.count(),
        'low_stock_count': all_products.filter(stock_quantity__lte=F('low_stock_threshold'), stock_quantity__gt=0).count(),
        'out_of_stock_count': all_products.filter(stock_quantity__lte=0).count(),
        'total_value': all_products.aggregate(total=Sum(F('stock_quantity') * F('cost_price')))['total'] or 0,
    }

    paginator = Paginator(queryset, 15)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    categories = Category.objects.all()
    suppliers = Supplier.objects.all()

    context = {
        'products': page_obj,
        'stats': stats,
        'categories': categories,
        'suppliers': suppliers,
        'title': 'إدارة المنتجات',
        'query_params': request.GET.copy()
    }
    return render(request, 'products/product_list.html', context)


@login_required
@require_permission('products', 'view')
def export_products_excel(request):
    queryset = get_filtered_products(request)
    response = HttpResponse(content_type='text/csv; charset=utf-8-sig')
    response['Content-Disposition'] = 'attachment; filename="products_export.csv"'
    
    # Write BOM for Arabic Excel Support
    response.write('\ufeff'.encode('utf8'))
    writer = csv.writer(response)
    
    writer.writerow(['الباركود (SKU)', 'اسم المنتج', 'القسم', 'سعر الجملة', 'سعر القطاعي', 'سعر التكلفة', 'الرصيد الكلي'])
    
    for product in queryset:
        writer.writerow([
            product.sku,
            product.name,
            product.category.name if product.category else '',
            product.price_wholesale,
            product.price_retail,
            product.cost_price,
            product.stock_quantity
        ])
    return response

@login_required
@require_permission('products', 'view')
def export_products_pdf(request):
    products = get_filtered_products(request).prefetch_related('warehouse_stocks')
    warehouses = Warehouse.objects.filter(is_active=True).order_by('id')
    
    # تحضير أرصدة كل منتج في كل مخزن على حدة
    for product in products:
        stock_dict = {ws.warehouse_id: ws.quantity for ws in product.warehouse_stocks.all()}
        # إنشاء قائمة بالكميات تترتب بنفس ترتيب المخازن
        product.warehouse_quantities = [stock_dict.get(wh.id, 0) for wh in warehouses]

    return render(request, 'products/print_pdf.html', {
        'products': products, 
        'warehouses': warehouses, 
        'title': 'طباعة المنتجات'
    })

@login_required
@require_permission('products', 'view')
def export_products_barcode(request):
    products = get_filtered_products(request)
    return render(request, 'products/print_barcodes.html', {'products': products})

@login_required
@require_permission('products', 'view')
def download_import_template(request):
    response = HttpResponse(content_type='text/csv; charset=utf-8-sig')
    response['Content-Disposition'] = 'attachment; filename="import_template.csv"'
    response.write('\ufeff'.encode('utf8'))
    writer = csv.writer(response)
    writer.writerow(['SKU (كود المنتج)', 'Name (اسم المنتج)', 'Category (القسم)', 'Wholesale Price (سعر الجملة)', 'Retail Price (سعر القطاعي)', 'Cost Price (سعر التكلفة)'])
    return response

@login_required
@require_permission('products', 'view')
@require_POST
def import_products_excel(request):
    excel_file = request.FILES.get('excel_file')
    if not excel_file:
        messages.error(request, 'الرجاء اختيار ملف')
        return redirect('product_list')

    try:
        # 1. Try treating it as CSV First
        decoded_file = excel_file.read().decode('utf-8-sig').splitlines()
        reader = csv.reader(decoded_file)
        next(reader, None) # Skip header
        
        count = 0
        for row in reader:
            if len(row) < 2 or not row[0] or not row[1]: continue
            
            sku = str(row[0]).strip()
            name = str(row[1]).strip()
            cat_name = str(row[2]).strip() if len(row) > 2 else ''
            wholesale = Decimal(str(row[3])) if len(row) > 3 and row[3] else Decimal('0')
            retail = Decimal(str(row[4])) if len(row) > 4 and row[4] else Decimal('0')
            cost = Decimal(str(row[5])) if len(row) > 5 and row[5] else Decimal('0')

            category = None
            if cat_name:
                category, _ = Category.objects.get_or_create(name=cat_name)

            Product.objects.update_or_create(
                sku=sku,
                defaults={'name': name, 'category': category, 'price_wholesale': wholesale, 'price_retail': retail, 'cost_price': cost}
            )
            count += 1
        messages.success(request, f'تم استيراد/تحديث {count} منتج بنجاح.')

    except UnicodeDecodeError:
        # 2. If it's binary, try treating it as actual .xlsx using openpyxl
        try:
            import openpyxl
            excel_file.seek(0)
            wb = openpyxl.load_workbook(excel_file)
            sheet = wb.active
            count = 0
            
            for row in sheet.iter_rows(min_row=2, values_only=True):
                if not row or len(row) < 2 or not row[0] or not row[1]: continue
                
                sku = str(row[0]).strip()
                name = str(row[1]).strip()
                cat_name = str(row[2]).strip() if len(row) > 2 and row[2] else ''
                wholesale = Decimal(str(row[3])) if len(row) > 3 and row[3] else Decimal('0')
                retail = Decimal(str(row[4])) if len(row) > 4 and row[4] else Decimal('0')
                cost = Decimal(str(row[5])) if len(row) > 5 and row[5] else Decimal('0')

                category = None
                if cat_name:
                    category, _ = Category.objects.get_or_create(name=cat_name)

                Product.objects.update_or_create(
                    sku=sku,
                    defaults={'name': name, 'category': category, 'price_wholesale': wholesale, 'price_retail': retail, 'cost_price': cost}
                )
                count += 1
            messages.success(request, f'تم استيراد/تحديث {count} منتج بنجاح.')
        except ImportError:
            messages.error(request, 'لم يتم العثور على مكتبة openpyxl لدعم ملفات Excel. يرجى استخدام صيغة CSV.')
        except Exception as e:
            messages.error(request, f'حدث خطأ في ملف Excel: {str(e)}')
    except Exception as e:
        messages.error(request, f'حدث خطأ: {str(e)}')

    return redirect('product_list')



@login_required
@require_permission('products', 'view')
def product_detail(request, pk):
    product = get_object_or_404(Product, pk=pk)
    stocks = WarehouseStock.objects.filter(product=product)

    # Fetch all OrderItems for this product, with related Order and Customer
    from sales.models import OrderItem
    sale_items = (
        OrderItem.objects
        .filter(product=product)
        .select_related('order', 'order__customer')
        .order_by('-order__created_at')[:100]
    )

    # Compute totals for the footer
    total_sold_qty = sum(item.quantity for item in sale_items)
    total_sold_revenue = sum(item.subtotal for item in sale_items)

    return render(request, 'products/product_detail.html', {
        'product': product,
        'stocks': stocks,
        'sale_items': sale_items,
        'total_sold_qty': total_sold_qty,
        'total_sold_revenue': total_sold_revenue,
        'title': product.name,
    })

# ==========================================
# Product Report: PDF (print-ready HTML)
# ==========================================
@login_required
@require_permission('products', 'view')
def product_report_pdf(request, pk):
    product = get_object_or_404(Product, pk=pk)
    stocks = WarehouseStock.objects.filter(product=product).select_related('warehouse')

    from sales.models import OrderItem
    sale_items = (
        OrderItem.objects
        .filter(product=product)
        .select_related('order', 'order__customer')
        .order_by('-order__created_at')[:200]
    )

    total_sold_qty = sum(item.quantity for item in sale_items)
    total_sold_revenue = sum(item.subtotal for item in sale_items)
    sys_settings = SystemSetting.objects.first()

    return render(request, 'products/product_report.html', {
        'product': product,
        'stocks': stocks,
        'sale_items': sale_items,
        'total_sold_qty': total_sold_qty,
        'total_sold_revenue': total_sold_revenue,
        'sys_settings': sys_settings,
        'print_date': timezone.now(),
        'title': f'تقرير منتج - {product.name}',
    })


# ==========================================
# Product Report: Excel (.xlsx)
# ==========================================
@login_required
@require_permission('products', 'view')
def product_report_excel(request, pk):
    import openpyxl
    from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
    from openpyxl.utils import get_column_letter

    product = get_object_or_404(Product, pk=pk)
    stocks = WarehouseStock.objects.filter(product=product).select_related('warehouse')

    from sales.models import OrderItem
    sale_items = (
        OrderItem.objects
        .filter(product=product)
        .select_related('order', 'order__customer')
        .order_by('-order__created_at')[:500]
    )

    sys_settings = SystemSetting.objects.first()
    shop_name = sys_settings.shop_name if sys_settings else 'MR MEKAWY'

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'تقرير المنتج'
    ws.sheet_view.rightToLeft = True  # RTL layout

    # Styles
    header_font = Font(name='Arial', bold=True, size=18, color='1F4E79')
    section_font = Font(name='Arial', bold=True, size=13, color='FFFFFF')
    section_fill = PatternFill(start_color='1F4E79', end_color='1F4E79', fill_type='solid')
    label_font = Font(name='Arial', bold=True, size=11, color='555555')
    value_font = Font(name='Arial', size=11)
    money_font = Font(name='Arial', bold=True, size=12, color='047857')
    table_header_font = Font(name='Arial', bold=True, size=10, color='FFFFFF')
    table_header_fill = PatternFill(start_color='374151', end_color='374151', fill_type='solid')
    total_fill = PatternFill(start_color='ECFDF5', end_color='ECFDF5', fill_type='solid')
    thin_border = Border(
        left=Side(style='thin', color='CCCCCC'),
        right=Side(style='thin', color='CCCCCC'),
        top=Side(style='thin', color='CCCCCC'),
        bottom=Side(style='thin', color='CCCCCC'),
    )
    right_align = Alignment(horizontal='right', vertical='center')
    center_align = Alignment(horizontal='center', vertical='center')

    row = 1

    # --- Title ---
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=6)
    title_cell = ws.cell(row=row, column=1, value=f'{shop_name} — تقرير منتج')
    title_cell.font = header_font
    title_cell.alignment = center_align
    row += 1
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=6)
    date_cell = ws.cell(row=row, column=1, value=f'تاريخ التقرير: {timezone.now().strftime("%Y-%m-%d %H:%M")}')
    date_cell.font = Font(name='Arial', size=10, color='888888')
    date_cell.alignment = center_align
    row += 2

    # Helper: write section header
    def write_section(title):
        nonlocal row
        for col in range(1, 7):
            cell = ws.cell(row=row, column=col)
            cell.fill = section_fill
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=6)
        ws.cell(row=row, column=1, value=title).font = section_font
        ws.cell(row=row, column=1).alignment = right_align
        row += 1

    # Helper: write label-value pair
    def write_pair(label, value, col_label=1, col_value=2):
        nonlocal row
        ws.cell(row=row, column=col_label, value=label).font = label_font
        ws.cell(row=row, column=col_value, value=str(value)).font = value_font
        ws.cell(row=row, column=col_label).alignment = right_align
        ws.cell(row=row, column=col_value).alignment = right_align

    # --- Section: Product Info ---
    write_section('📋 بيانات المنتج')
    write_pair('اسم المنتج:', product.name)
    write_pair('كود المنتج (SKU):', product.sku, 4, 5)
    row += 1
    write_pair('القسم:', product.category.name if product.category else '—')
    write_pair('المورد:', product.supplier.name if product.supplier else '—', 4, 5)
    row += 1
    write_pair('وحدة القياس:', product.get_unit_measure_display())
    write_pair('الحالة:', 'نشط' if product.is_active else 'غير نشط', 4, 5)
    row += 1

    # Specs
    if product.material or product.pattern or product.color:
        write_pair('الخامة:', product.material or '—')
        write_pair('النقشة:', product.pattern or '—', 3, 4)
        write_pair('اللون:', product.color or '—', 5, 6)
        row += 1

    row += 1

    # --- Section: Pricing ---
    write_section('💰 الأسعار')
    for col_idx, (lbl, val) in enumerate([
        ('سعر التكلفة', float(product.cost_price)),
        ('سعر الجملة', float(product.price_wholesale)),
        ('نص جملة', float(product.price_semi_wholesale)),
        ('سعر قطاعي', float(product.price_retail)),
    ], start=1):
        cell_label = ws.cell(row=row, column=col_idx, value=lbl)
        cell_label.font = label_font
        cell_label.alignment = center_align
        cell_val = ws.cell(row=row + 1, column=col_idx, value=val)
        cell_val.font = money_font
        cell_val.alignment = center_align
        cell_val.number_format = '#,##0.00'
    row += 3

    # --- Section: Inventory ---
    write_section('📦 أرصدة المخزون')
    ws.cell(row=row, column=1, value='إجمالي المخزون الكلي:').font = label_font
    total_stock_cell = ws.cell(row=row, column=2, value=float(product.stock_quantity))
    total_stock_cell.font = Font(name='Arial', bold=True, size=14, color='047857')
    total_stock_cell.number_format = '#,##0.##'
    ws.cell(row=row, column=3, value=product.get_unit_measure_display()).font = value_font
    row += 1

    if stocks:
        for stock in stocks:
            ws.cell(row=row, column=1, value=f'🏭 {stock.warehouse.name}').font = value_font
            qty_cell = ws.cell(row=row, column=2, value=float(stock.quantity))
            qty_cell.font = Font(name='Arial', bold=True, size=11)
            qty_cell.number_format = '#,##0.##'
            row += 1
    row += 1

    # --- Section: Sales History ---
    write_section('📊 سجل المبيعات')
    if sale_items:
        # Table Header
        headers = ['رقم الفاتورة', 'التاريخ', 'العميل', 'الكمية', 'سعر الوحدة', 'الإجمالي']
        for col_idx, header in enumerate(headers, start=1):
            cell = ws.cell(row=row, column=col_idx, value=header)
            cell.font = table_header_font
            cell.fill = table_header_fill
            cell.alignment = center_align
            cell.border = thin_border
        row += 1

        # Table Data
        for item in sale_items:
            customer_name = 'عميل نقدي'
            if item.order.customer:
                customer_name = f'{item.order.customer.first_name} {item.order.customer.last_name}'.strip()

            data = [
                f'#{item.order.id}',
                item.order.created_at.strftime('%Y-%m-%d'),
                customer_name,
                float(item.quantity),
                float(item.price),
                float(item.subtotal),
            ]
            for col_idx, val in enumerate(data, start=1):
                cell = ws.cell(row=row, column=col_idx, value=val)
                cell.font = value_font
                cell.alignment = center_align
                cell.border = thin_border
                if col_idx in (4, 5, 6):
                    cell.number_format = '#,##0.00'
            row += 1

        # Totals
        total_sold_qty = sum(float(item.quantity) for item in sale_items)
        total_sold_revenue = sum(float(item.subtotal) for item in sale_items)

        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=3)
        total_label = ws.cell(row=row, column=1, value='الإجمالي')
        total_label.font = Font(name='Arial', bold=True, size=11)
        total_label.alignment = center_align
        total_label.fill = total_fill
        for col in range(1, 7):
            ws.cell(row=row, column=col).fill = total_fill
            ws.cell(row=row, column=col).border = thin_border

        qty_total = ws.cell(row=row, column=4, value=total_sold_qty)
        qty_total.font = Font(name='Arial', bold=True, size=11, color='1F4E79')
        qty_total.number_format = '#,##0.##'
        qty_total.alignment = center_align

        rev_total = ws.cell(row=row, column=6, value=total_sold_revenue)
        rev_total.font = Font(name='Arial', bold=True, size=12, color='047857')
        rev_total.number_format = '#,##0.00'
        rev_total.alignment = center_align
    else:
        ws.cell(row=row, column=1, value='لا توجد مبيعات مسجلة لهذا المنتج').font = Font(name='Arial', color='999999')
    row += 2

    # Column widths
    col_widths = [20, 18, 25, 14, 16, 18]
    for i, w in enumerate(col_widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w

    # Write to response
    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    safe_name = product.sku or product.name[:20]
    response['Content-Disposition'] = f'attachment; filename="product_report_{safe_name}.xlsx"'
    wb.save(response)
    return response


@login_required
@require_permission('products', 'view')
def product_create(request):
    # --- 1. Calculate Next SKU Logic ---
    last_product = Product.objects.order_by('id').last()
    next_sku = "10001"
    if last_product and last_product.sku and last_product.sku.isdigit():
        try:
            next_sku = str(int(last_product.sku) + 1)
        except ValueError:
            pass

    if request.method == 'POST':
        form = ProductForm(request.POST)
        if form.is_valid():
            product = form.save(commit=False)
            if not product.sku:
                product.sku = next_sku
                while Product.objects.filter(sku=product.sku).exists():
                    try:
                        product.sku = str(int(product.sku) + 1)
                    except ValueError:
                        break
            product.save()
            return redirect('product_list')
    else:
        form = ProductForm()
    
    return render(request, 'products/product_form.html', {
        'form': form, 
        'title': 'إضافة منتج جديد', 
        'next_sku': next_sku 
    })

@login_required
@require_permission('products', 'view')
def product_update(request, pk):
    product = get_object_or_404(Product, pk=pk)
    if request.method == 'POST':
        old_retail = Decimal(str(product.price_retail))
        old_semi = Decimal(str(product.price_semi_wholesale))
        old_wholesale = Decimal(str(product.price_wholesale))
        old_cost = Decimal(str(product.cost_price))
        
        form = ProductForm(request.POST, instance=product)
        if form.is_valid():
            saved_product = form.save()
            
            changes = []
            if old_retail != Decimal(str(saved_product.price_retail)):
                changes.append({'name': saved_product.name, 'type': 'قطاعي', 'old': old_retail, 'new': saved_product.price_retail})
            if old_semi != Decimal(str(saved_product.price_semi_wholesale)):
                changes.append({'name': saved_product.name, 'type': 'نصف جملة', 'old': old_semi, 'new': saved_product.price_semi_wholesale})
            if old_wholesale != Decimal(str(saved_product.price_wholesale)):
                changes.append({'name': saved_product.name, 'type': 'جملة', 'old': old_wholesale, 'new': saved_product.price_wholesale})
            if old_cost != Decimal(str(saved_product.cost_price)):
                changes.append({'name': saved_product.name, 'type': 'تكلفة', 'old': old_cost, 'new': saved_product.cost_price})
                
            if changes:
                notify_price_changes(request, changes, 'السعر / التكلفة (تعديل فردي)')
                
            return redirect('product_list')
    else:
        form = ProductForm(instance=product)
    return render(request, 'products/product_form.html', {'form': form, 'title': 'تعديل منتج'})

@login_required
@require_permission('products', 'view')
def product_delete(request, pk):
    product = get_object_or_404(Product, pk=pk)
    if request.method == 'POST':
        product.delete()
        return redirect('product_list')
    return render(request, 'products/product_confirm_delete.html', {'object': product, 'title': 'حذف منتج'})

# --- Warehouses CRUD ---

@login_required
@require_permission('products', 'view')
def warehouse_list(request):
    warehouses = Warehouse.objects.all()
    # Calculate total value/items per warehouse for display
    for wh in warehouses:
        wh.total_items = WarehouseStock.objects.filter(warehouse=wh).aggregate(Sum('quantity'))['quantity__sum'] or 0
    
    return render(request, 'products/warehouse_list.html', {'warehouses': warehouses, 'title': 'المخازن'})

@login_required
@require_permission('products', 'view')
def warehouse_detail(request, pk):
    from django.db.models import Count, Q, Sum

    warehouse = get_object_or_404(Warehouse, pk=pk)
    stocks = WarehouseStock.objects.filter(warehouse=warehouse).select_related('product').order_by('product__name')
    
    # Search functionality within warehouse detail
    search_query = request.GET.get('search', '')
    if search_query:
        stocks = stocks.filter(
            Q(product__name__icontains=search_query) |
            Q(product__sku__icontains=search_query)
        )
        
    transactions = StockTransaction.objects.filter(warehouse=warehouse).select_related('product').order_by('-created_at')[:50]
    
    top_products = Product.objects.filter(
        transactions__warehouse=warehouse
    ).annotate(
        trans_count=Count('transactions', filter=Q(transactions__warehouse=warehouse))
    ).order_by('-trans_count')[:5]

    top_sold_items = Product.objects.filter(
        orderitem__order__warehouse=warehouse
    ).annotate(
        sold_qty=Sum('orderitem__quantity')
    ).exclude(sold_qty=None).order_by('-sold_qty')[:5]

    return render(request, 'products/warehouse_detail.html', {
        'warehouse': warehouse, 
        'stocks': stocks,
        'transactions': transactions,
        'top_products': top_products,
        'top_sold_items': top_sold_items,
        'title': f'تفاصيل مخزن: {warehouse.name}'
    })

@login_required
@require_permission('products', 'view')
def warehouse_create(request):
    if request.method == 'POST':
        form = WarehouseForm(request.POST)
        if form.is_valid():
            form.save()
            return redirect('warehouse_list')
    else:
        form = WarehouseForm()
    return render(request, 'products/warehouse_form.html', {'form': form, 'title': 'إضافة مخزن جديد'})

@login_required
@require_permission('products', 'view')
def warehouse_update(request, pk):
    wh = get_object_or_404(Warehouse, pk=pk)
    if request.method == 'POST':
        form = WarehouseForm(request.POST, instance=wh)
        if form.is_valid():
            form.save()
            return redirect('warehouse_list')
    else:
        form = WarehouseForm(instance=wh)
    return render(request, 'products/warehouse_form.html', {'form': form, 'title': 'تعديل مخزن'})

@login_required
@require_permission('products', 'view')
def warehouse_delete(request, pk):
    wh = get_object_or_404(Warehouse, pk=pk)
    if request.method == 'POST':
        wh.delete()
        return redirect('warehouse_list')
    return render(request, 'products/product_confirm_delete.html', {'object': wh, 'title': 'حذف مخزن'})

# --- Stock Transfer (Single - Old View) ---

@login_required
@require_permission('products', 'view')
def stock_transfer(request):
    if request.method == 'POST':
        form = StockTransferForm(request.POST)
        if form.is_valid():
            from_wh = form.cleaned_data['from_warehouse']
            to_wh = form.cleaned_data['to_warehouse']
            product = form.cleaned_data['product']
            qty = to_decimal(form.cleaned_data['quantity'])
            note = form.cleaned_data['note']

            with db_transaction.atomic():
                src_stock = WarehouseStock.objects.select_for_update().get(warehouse=from_wh, product=product)
                src_stock.quantity = to_decimal(src_stock.quantity)
                src_stock.quantity -= qty
                src_stock.save()

                dest_stock, created = WarehouseStock.objects.select_for_update().get_or_create(
                    warehouse=to_wh,
                    product=product,
                    defaults={'quantity': Decimal('0')}
                )
                dest_stock.quantity = to_decimal(dest_stock.quantity)
                dest_stock.quantity += qty
                dest_stock.save()

                StockTransaction.objects.create(
                    product=product, warehouse=from_wh, transaction_type='TRN', 
                    quantity=qty, note=f"تحويل صادر إلى {to_wh.name} - {note}"
                )
                StockTransaction.objects.create(
                    product=product, warehouse=to_wh, transaction_type='TRN', 
                    quantity=qty, note=f"تحويل وارد من {from_wh.name} - {note}"
                )
            
            return redirect('warehouse_list')
    else:
        form = StockTransferForm()
    return render(request, 'products/stock_transfer.html', {'form': form, 'title': 'تحويل مخزون'})

# --- NEW: Bulk Stock Transfer ---

@login_required
@require_permission('products', 'view')
def bulk_transfer_view(request):
    warehouses = Warehouse.objects.filter(is_active=True)
    products = Product.objects.filter(is_active=True).select_related('category')
    return render(request, 'products/bulk_stock_transfer.html', {
        'warehouses': warehouses,
        'products': products,
        'title': 'تحويل مخزون مجمع'
    })

@login_required
@require_permission('products', 'view')
@require_POST
def bulk_transfer_save_api(request):
    try:
        data = json.loads(request.body)
        from_wh_id = data.get('from_warehouse_id')
        to_wh_id = data.get('to_warehouse_id')
        items = data.get('items', [])
        note_global = data.get('note', '')

        if not from_wh_id or not to_wh_id:
            return JsonResponse({'success': False, 'error': 'يجب تحديد المخزن المحول منه والمحول إليه'})
        
        if from_wh_id == to_wh_id:
            return JsonResponse({'success': False, 'error': 'لا يمكن التحويل لنفس المخزن'})

        if not items:
            return JsonResponse({'success': False, 'error': 'لا توجد أصناف للتحويل'})

        with db_transaction.atomic():
            from_wh = Warehouse.objects.get(id=from_wh_id)
            to_wh = Warehouse.objects.get(id=to_wh_id)

            for item in items:
                product_id = item.get('product_id')
                qty = to_decimal(item.get('quantity', 0))
                
                if not product_id:
                    raise ValueError('بيانات صنف غير مكتملة')
                if qty <= 0:
                    raise ValueError('الكمية يجب أن تكون أكبر من صفر')

                product = Product.objects.get(id=product_id)
                
                # Check Stock
                src_stock = WarehouseStock.objects.filter(warehouse=from_wh, product=product).select_for_update().first()
                current_qty = to_decimal(src_stock.quantity if src_stock else Decimal('0'))

                if current_qty < qty:
                    raise ValueError(f"الرصيد غير كافي للصنف {product.name}. المتاح: {current_qty}")

                # Update Stocks
                if src_stock:
                    src_stock.quantity = to_decimal(src_stock.quantity)
                    src_stock.quantity -= qty
                    src_stock.save()

                dest_stock, _ = WarehouseStock.objects.select_for_update().get_or_create(
                    warehouse=to_wh,
                    product=product,
                    defaults={'quantity': Decimal('0')}
                )
                dest_stock.quantity = to_decimal(dest_stock.quantity)
                dest_stock.quantity += qty
                dest_stock.save()

                # Create Transactions
                StockTransaction.objects.create(
                    product=product, warehouse=from_wh, transaction_type='TRN', 
                    quantity=qty, note=f"تحويل صادر إلى {to_wh.name} - {note_global}",
                    unit_price=product.cost_price 
                )
                StockTransaction.objects.create(
                    product=product, warehouse=to_wh, transaction_type='TRN', 
                    quantity=qty, note=f"تحويل وارد من {from_wh.name} - {note_global}",
                    unit_price=product.cost_price
                )

        return JsonResponse({'success': True, 'message': 'تم التحويل بنجاح'})

    except ValueError as e:
        return JsonResponse({'success': False, 'error': str(e)})
    except Exception as e:
        return JsonResponse({'success': False, 'error': f"خطأ غير متوقع: {str(e)}"})

@login_required
@require_permission('products', 'view')
@require_POST
def pos_bulk_transfer_api(request):
    """
    Handles bulk transfers from POS with per-item source and destination warehouses.
    Expects JSON: { items: [{product_id, from_wh_id, to_wh_id, quantity, note}, ...] }
    """
    try:
        data = json.loads(request.body)
        items = data.get('items', [])

        if not items:
            return JsonResponse({'success': False, 'error': 'لا توجد بيانات للتحويل'})

        with db_transaction.atomic():
            for entry in items:
                try:
                    product_id = entry.get('product_id')
                    from_wh_id = entry.get('from_warehouse_id')
                    to_wh_id = entry.get('to_warehouse_id')
                    qty = to_decimal(entry.get('quantity', 0))
                    note = entry.get('note', '')

                    if not product_id or not from_wh_id or not to_wh_id:
                        raise ValueError("بيانات التحويل غير مكتملة في أحد الأسطر")
                    
                    if from_wh_id == to_wh_id:
                        raise ValueError(f"لا يمكن التحويل لنفس المخزن في أحد الأسطر")

                    if qty <= 0:
                        raise ValueError("الكمية يجب أن تكون أكبر من صفر")

                    product = Product.objects.get(id=product_id)
                    from_wh = Warehouse.objects.get(id=from_wh_id)
                    to_wh = Warehouse.objects.get(id=to_wh_id)

                    # Check Stock
                    src_stock = WarehouseStock.objects.filter(warehouse=from_wh, product=product).select_for_update().first()
                    current_qty = to_decimal(src_stock.quantity if src_stock else Decimal('0'))

                    if current_qty < qty:
                        raise ValueError(f"الرصيد غير كافي للصنف {product.name} في مخزن {from_wh.name}")

                    # Update Stocks
                    src_stock.quantity = to_decimal(src_stock.quantity)
                    src_stock.quantity -= qty
                    src_stock.save()

                    dest_stock, _ = WarehouseStock.objects.select_for_update().get_or_create(
                        warehouse=to_wh,
                        product=product,
                        defaults={'quantity': Decimal('0')}
                    )
                    dest_stock.quantity = to_decimal(dest_stock.quantity)
                    dest_stock.quantity += qty
                    dest_stock.save()

                    # Create Transactions
                    StockTransaction.objects.create(
                        product=product, warehouse=from_wh, transaction_type='TRN', 
                        quantity=qty, note=f"تحويل صادر إلى {to_wh.name} (من POS) - {note}",
                        unit_price=product.cost_price 
                    )
                    StockTransaction.objects.create(
                        product=product, warehouse=to_wh, transaction_type='TRN', 
                        quantity=qty, note=f"تحويل وارد من {from_wh.name} (من POS) - {note}",
                        unit_price=product.cost_price
                    )
                except (Product.DoesNotExist, Warehouse.DoesNotExist):
                    raise ValueError(f"أحد المنتجات أو المخازن غير موجود")

        return JsonResponse({'success': True, 'message': 'تم تنفيذ جميع عمليات التحويل بنجاح'})

    except ValueError as e:
        return JsonResponse({'success': False, 'error': str(e)})
    except Exception as e:
        return JsonResponse({'success': False, 'error': f"خطأ غير متوقع: {str(e)}"})

@login_required
@require_permission('products', 'view')
@require_POST
def pos_stock_movement_api(request):
    """
    Handles single-item stock movement (IN/OUT) from POS.
    Expects JSON: { product_id, warehouse_id, transaction_type, quantity, note }
    """
    try:
        data = json.loads(request.body)
        product_id = data.get('product_id')
        warehouse_id = data.get('warehouse_id')
        transaction_type = data.get('transaction_type') # 'IN' or 'OUT'
        qty = Decimal(str(data.get('quantity', 0)))
        note = data.get('note', 'حركة سريعة من الموبايل')

        if not product_id or not warehouse_id or not transaction_type or qty <= 0:
            return JsonResponse({'success': False, 'error': 'بيانات غير مكتملة'})

        if transaction_type not in ['IN', 'OUT']:
            return JsonResponse({'success': False, 'error': 'نوع حركة غير صالح'})

        product = Product.objects.get(id=product_id)
        warehouse = Warehouse.objects.get(id=warehouse_id)

        with db_transaction.atomic():
            ws, created = WarehouseStock.objects.get_or_create(warehouse=warehouse, product=product)
            
            if transaction_type == 'OUT' and ws.quantity < qty:
                return JsonResponse({'success': False, 'error': f"الرصيد غير كافي. المتوفر: {ws.quantity}"})

            if transaction_type == 'IN':
                ws.quantity += qty
            else:
                ws.quantity -= qty
            
            ws.save()

            StockTransaction.objects.create(
                product=product,
                warehouse=warehouse,
                transaction_type=transaction_type,
                quantity=qty,
                note=note,
                unit_price=product.cost_price
            )

        return JsonResponse({'success': True, 'message': 'تم تسجيل الحركة بنجاح'})

    except Product.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'المنتج غير موجود'})
    except Warehouse.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'المخزن غير موجود'})
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)})

# --- Suppliers CRUD ---
@login_required
@require_permission('products', 'view')
def supplier_list(request):
    suppliers = Supplier.objects.all()
    return render(request, 'products/supplier_list.html', {'suppliers': suppliers, 'title': 'الموردين'})

@login_required
@require_permission('products', 'view')
def supplier_create(request):
    if request.method == 'POST':
        form = SupplierForm(request.POST)
        if form.is_valid():
            form.save()
            return redirect('supplier_list')
    else:
        form = SupplierForm()
    return render(request, 'products/supplier_form.html', {'form': form, 'title': 'إضافة مورد'})

@login_required
@require_permission('products', 'view')
def supplier_update(request, pk):
    supplier = get_object_or_404(Supplier, pk=pk)
    if request.method == 'POST':
        form = SupplierForm(request.POST, instance=supplier)
        if form.is_valid():
            form.save()
            return redirect('supplier_list')
    else:
        form = SupplierForm(instance=supplier)
    return render(request, 'products/supplier_form.html', {'form': form, 'title': 'تعديل مورد'})

@login_required
@require_permission('products', 'view')
def supplier_delete(request, pk):
    supplier = get_object_or_404(Supplier, pk=pk)
    if request.method == 'POST':
        supplier.delete()
        return redirect('supplier_list')
    return render(request, 'products/product_confirm_delete.html', {'object': supplier, 'title': 'حذف مورد'})

# --- Categories CRUD ---
@login_required
@require_permission('products', 'view')
def category_list(request):
    categories = Category.objects.all().order_by('-created_at')
    return render(request, 'products/category_list.html', {'categories': categories, 'title': 'الأقسام'})

@login_required
@require_permission('products', 'view')
def category_create(request):
    if request.method == 'POST':
        form = CategoryForm(request.POST)
        if form.is_valid():
            form.save()
            return redirect('category_list')
    else:
        form = CategoryForm()
    return render(request, 'products/category_form.html', {'form': form, 'title': 'إضافة قسم جديد'})

@login_required
@require_permission('products', 'view')
def category_update(request, pk):
    category = get_object_or_404(Category, pk=pk)
    if request.method == 'POST':
        form = CategoryForm(request.POST, instance=category)
        if form.is_valid():
            form.save()
            return redirect('category_list')
    else:
        form = CategoryForm(instance=category)
    return render(request, 'products/category_form.html', {'form': form, 'title': 'تعديل قسم'})

@login_required
@require_permission('products', 'view')
def category_delete(request, pk):
    category = get_object_or_404(Category, pk=pk)
    if request.method == 'POST':
        category.delete()
        return redirect('category_list')
    return render(request, 'products/product_confirm_delete.html', {'object': category, 'title': 'حذف قسم'})

# --- Stock Transactions CRUD ---

@login_required
@require_permission('products', 'view')
def transaction_list(request):
    queryset = StockTransaction.objects.select_related('product', 'warehouse').all().order_by('-created_at')

    search_query = request.GET.get('search', '')
    trans_type = request.GET.get('type', '')
    date_from = request.GET.get('date_from', '')
    date_to = request.GET.get('date_to', '')
    warehouse_id = request.GET.get('warehouse', '')

    if search_query:
        queryset = queryset.filter(
            Q(product__name__icontains=search_query) |
            Q(product__sku__icontains=search_query) |
            Q(note__icontains=search_query)
        )
    
    if trans_type:
        queryset = queryset.filter(transaction_type=trans_type)

    if warehouse_id:
        queryset = queryset.filter(warehouse_id=warehouse_id)
        
    if date_from:
        queryset = queryset.filter(created_at__date__gte=date_from)
    
    if date_to:
        queryset = queryset.filter(created_at__date__lte=date_to)

    paginator = Paginator(queryset, 20)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)
    
    warehouses = Warehouse.objects.all()

    # Resolve the name of the selected warehouse for the print header
    selected_warehouse_name = ''
    if warehouse_id:
        wh_obj = Warehouse.objects.filter(id=warehouse_id).first()
        if wh_obj:
            selected_warehouse_name = wh_obj.name

    return render(request, 'products/transaction_list.html', {
        'transactions': page_obj,
        'title': 'سجل حركات المخزن',
        'warehouses': warehouses,
        'selected_warehouse_name': selected_warehouse_name,
    })

@login_required
@require_permission('products', 'view')
def transaction_create(request):
    if request.method == 'POST':
        form = StockTransactionForm(request.POST)
        if form.is_valid():
            with db_transaction.atomic():
                trans = form.save(commit=False)

                # Normalize quantity to Decimal to avoid float/Decimal mixing
                qty = to_decimal(trans.quantity, default=0)

                if qty <= 0:
                    form.add_error('quantity', 'يجب أن تكون الكمية أكبر من صفر')
                elif not trans.warehouse:
                    form.add_error('warehouse', 'يجب اختيار المخزن')
                else:
                    stock, created = WarehouseStock.objects.select_for_update().get_or_create(
                        warehouse=trans.warehouse,
                        product=trans.product,
                        defaults={'quantity': Decimal('0.00')},
                    )

                    stock_qty = to_decimal(stock.quantity, default=0)

                    if trans.transaction_type in ['IN', 'RET']:
                        stock_qty += qty
                    elif trans.transaction_type == 'OUT':
                        if stock_qty < qty:
                            form.add_error(
                                'quantity',
                                f'الكمية المطلوبة ({qty}) أكبر من المتاح في المخزن ({stock_qty})'
                            )
                        else:
                            stock_qty -= qty

                    if not form.errors:
                        stock.quantity = stock_qty
                        trans.quantity = qty
                        stock.save()
                        trans.save()

                        # Use a fresh product instance to ensure calculate_total_stock uses up-to-date DB values
                        prod = Product.objects.get(pk=trans.product.pk)
                        prod.calculate_total_stock()

                        messages.success(request, 'تم تسجيل الحركة المخزنية بنجاح.')
                        return redirect('transaction_list')
    else:
        form = StockTransactionForm()

    products_data = list(Product.objects.filter(is_active=True).values('id', 'name', 'sku', 'stock_quantity'))
    avail_warehouses = Warehouse.objects.filter(is_active=True)

    return render(request, 'products/transaction_form.html', {
        'form': form,
        'title': 'تسجيل حركة مخزنية',
        'products_data': products_data,
        'avail_warehouses': avail_warehouses,
    })

# --- Bulk Audit System ---

@login_required
@require_permission('products', 'view')
def bulk_audit_view(request):
    # Fetch all active products
    products = Product.objects.filter(is_active=True).order_by('category', 'name')
    warehouses = Warehouse.objects.filter(is_active=True)
    return render(request, 'products/bulk_audit.html', {'products': products, 'warehouses': warehouses})

@login_required
@require_permission('products', 'view')
def get_warehouse_stocks_ajax(request, pk):
    """API to fetch current system stock for all products in a specific warehouse"""
    try:
        # Check if warehouse exists to avoid 500 error if ID is bad
        if not Warehouse.objects.filter(pk=pk).exists():
             return JsonResponse({'success': False, 'error': 'المخزن غير موجود'})

        stocks = WarehouseStock.objects.filter(warehouse_id=pk).values('product_id', 'quantity')
        # Convert to dictionary for fast lookup: {product_id: quantity}
        stock_map = {item['product_id']: float(item['quantity']) for item in stocks}
        return JsonResponse({'success': True, 'stocks': stock_map})
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)})

@login_required
@require_permission('products', 'view')
@require_POST
def update_product_stock_ajax(request):
    try:
        data = json.loads(request.body)
        product_id = data.get('product_id')
        warehouse_id = data.get('warehouse_id')
        actual_qty_str = data.get('actual_quantity')
        note_text = data.get('note', '')

        if not product_id or not warehouse_id or actual_qty_str is None:
            return JsonResponse({'success': False, 'error': 'Missing data'})

        product = Product.objects.get(id=product_id)
        warehouse = Warehouse.objects.get(id=warehouse_id)
        
        wh_stock, created = WarehouseStock.objects.get_or_create(warehouse=warehouse, product=product)
        system_qty_float = wh_stock.quantity if wh_stock.quantity is not None else 0
        system_qty = Decimal(str(system_qty_float))
        try:
            actual_qty = Decimal(str(actual_qty_str))
        except (ValueError, TypeError, InvalidOperation):
            return JsonResponse({'success': False, 'error': 'Invalid quantity format'})
        
        diff = actual_qty - system_qty

        if abs(diff) > Decimal('0.001'):
            abs_diff = abs(diff)

            StockTransaction.objects.create(
                product=product,
                warehouse=warehouse,
                transaction_type='ADJ',
                quantity=abs_diff,
                unit_price=product.cost_price, 
                note=f"جرد فوري ({warehouse.name}): {note_text}" if note_text else f"جرد فوري ({warehouse.name}) - تسوية تلقائية"
            )

            wh_stock.quantity = actual_qty
            wh_stock.save()
            
            return JsonResponse({
                'success': True, 
                'message': 'تم التحديث', 
                'new_stock': str(actual_qty),
                'diff': diff
            })
        else:
            return JsonResponse({'success': True, 'message': 'لا يوجد تغيير في الكمية'})

    except Product.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'المنتج غير موجود'})
    except Warehouse.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'المخزن غير موجود'})
    except ValueError:
        return JsonResponse({'success': False, 'error': 'قيمة رقمية غير صحيحة'})
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)})

# --- NEW: Bulk Product Add System ---

@login_required
@require_permission('products', 'view')
def bulk_product_add_view(request):
    """View to render the bulk add page with necessary context"""
    categories = Category.objects.all()
    suppliers = Supplier.objects.all()
    warehouses = Warehouse.objects.filter(is_active=True)
    
    # Calculate suggested start SKU
    last_product = Product.objects.order_by('id').last()
    start_sku = "10001"
    if last_product and last_product.sku and last_product.sku.isdigit():
        try:
            start_sku = str(int(last_product.sku) + 1)
        except ValueError:
            pass

    context = {
        'categories': categories,
        'suppliers': suppliers,
        'warehouses': warehouses,
        'start_sku': start_sku,
        'title': 'إضافة منتجات متعددة (Bulk Add)'
    }
    return render(request, 'products/bulk_product_add.html', context)

@login_required
@require_permission('products', 'view')
@require_POST
def bulk_product_save_ajax(request):
    """API Endpoint to save a single product from the bulk table"""
    try:
        data = json.loads(request.body)
        
        # 1. Extract Data
        sku = data.get('sku')
        name = data.get('name')
        category_id = data.get('category')
        supplier_id = data.get('supplier')
        material = data.get('material', '') # Specs
        cost_price = Decimal(str(data.get('cost_price', 0)))
        sell_price = Decimal(str(data.get('sell_price', 0)))
        quantity = Decimal(str(data.get('quantity', 0)))
        warehouse_id = data.get('warehouse_id')

        # 2. Validation
        if Product.objects.filter(sku=sku).exists():
            return JsonResponse({'success': False, 'error': f'كود المنتج {sku} موجود مسبقاً!'})
        
        if not name:
             return JsonResponse({'success': False, 'error': 'اسم المنتج مطلوب'})

        # 3. Create Product
        product = Product(
            name=name,
            sku=sku,
            material=material,
            cost_price=cost_price,
            price_retail=sell_price,        # Applied to all 3 types as requested
            price_semi_wholesale=sell_price,
            price_wholesale=sell_price,
            stock_quantity=0,               # Will be updated by signal/logic later
            unit_measure='PCS',             # Default: Piece
            low_stock_threshold=48.00,      # Default: 48
            is_active=True
        )
        
        if category_id:
            product.category_id = category_id
        if supplier_id:
            product.supplier_id = supplier_id
            
        product.save()

        # 4. Handle Initial Stock (if quantity > 0 and warehouse selected)
        if quantity > 0 and warehouse_id:
            try:
                warehouse = Warehouse.objects.get(id=warehouse_id)
                StockTransaction.objects.create(
                    product=product,
                    warehouse=warehouse,
                    transaction_type='IN',
                    quantity=quantity,
                    unit_price=cost_price,
                    note="رصيد افتتاحي (إضافة مجمعة)"
                )
                
                # Update Warehouse Stock manually to be safe immediately
                stock, created = WarehouseStock.objects.get_or_create(warehouse=warehouse, product=product)
                stock.quantity += quantity
                stock.save()
                
            except Warehouse.DoesNotExist:
                pass # Should not happen if UI is correct

        return JsonResponse({'success': True, 'message': 'تم الحفظ بنجاح', 'id': product.id})

    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)})

# --- Supplier Financials ---
@login_required
@require_permission('products', 'view')
def supplier_profile(request, pk):
    supplier = get_object_or_404(Supplier, pk=pk)
    invoices = supplier.invoices.all().order_by('-created_at')
    payments = supplier.payments.all().order_by('-date')
    
    try:
        from financial.models import Account
        accounts = Account.objects.filter(is_active=True)
    except ImportError:
        accounts = []
        
    return render(request, 'products/supplier_profile.html', {
        'supplier': supplier,
        'invoices': invoices,
        'payments': payments,
        'accounts': accounts,
        'title': f'كشف حساب المورد: {supplier.name}'
    })

@login_required
@require_permission('products', 'view')
@require_POST
def supplier_add_purchase(request, pk):
    supplier = get_object_or_404(Supplier, pk=pk)
    invoice_number = request.POST.get('invoice_number', '')
    total_amount = request.POST.get('total_amount', 0)
    discount = request.POST.get('discount', 0)
    paid_amount = request.POST.get('paid_amount', 0)
    notes = request.POST.get('notes', '')
    
    PurchaseInvoice.objects.create(
        supplier=supplier,
        user=request.user,
        invoice_number=invoice_number,
        total_amount=total_amount,
        discount=discount,
        paid_amount=paid_amount,
        notes=notes
    )
    messages.success(request, 'تمت إضافة الفاتورة بنجاح')
    return redirect('supplier_profile', pk=supplier.id)

@login_required
@require_permission('products', 'view')
@require_POST
def supplier_add_payment(request, pk):
    supplier = get_object_or_404(Supplier, pk=pk)
    amount = request.POST.get('amount', 0)
    account_id = request.POST.get('account_id')
    notes = request.POST.get('notes', '')
    payment_method = request.POST.get('payment_method', 'cash')
    
    if not account_id:
        messages.error(request, 'يجب اختيار حساب الدفع')
        return redirect('supplier_profile', pk=supplier.id)
        
    try:
        from financial.models import Account, Transaction, DailyShift
        account = get_object_or_404(Account, id=account_id)
        if float(amount) <= 0:
            messages.error(request, 'المبلغ غير صحيح')
            return redirect('supplier_profile', pk=supplier.id)
            
        payment = SupplierPayment.objects.create(
            supplier=supplier,
            user=request.user,
            amount=amount,
            payment_method=payment_method,
            notes=notes
        )
        
        shift = DailyShift.objects.filter(is_closed=False).last()
        Transaction.objects.create(
            shift=shift,
            account=account,
            transaction_type='SUPPLIER_PAYMENT',
            amount=amount,
            description=f"دفعة نقدية لحساب المورد: {supplier.name} - الإيصال: {payment.id} {notes}",
            created_by=request.user
        )
        messages.success(request, 'تم تسجيل الدفعة بنجاح وخصمها من الحساب')
    except ImportError:
        messages.error(request, 'تطبيق الحسابات غير متوفر')
        
    return redirect('supplier_profile', pk=supplier.id)
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt

@login_required
def costing_view(request):
    """
    View for the secure Costing Tool.
    """
    return render(request, 'products/costing.html', {
        'title': 'حساب التكاليف',
        'is_costing_page': True
    })

@csrf_exempt
@login_required
def api_update_product_cost(request):
    """
    AJAX API to update a product's cost_price.
    """
    if request.method == 'POST':
        product_id = request.POST.get('product_id')
        new_cost = request.POST.get('new_cost')
        
        try:
            product = Product.objects.get(id=product_id)
            old_cost = Decimal(str(product.cost_price))
            new_cost_decimal = Decimal(str(new_cost))
            
            if old_cost != new_cost_decimal:
                product.cost_price = new_cost_decimal
                product.save()
                
                changes = [{'name': product.name, 'type': 'تكلفة (سريع)', 'old': old_cost, 'new': new_cost_decimal}]
                notify_price_changes(request, changes, 'سعر التكلفة')
                
            return JsonResponse({'status': 'success', 'message': 'تم تحديث سعر التكلفة بنجاح'})
        except Product.DoesNotExist:
            return JsonResponse({'status': 'error', 'message': 'المنتج غير موجود'}, status=404)
        except Exception as e:
            return JsonResponse({'status': 'error', 'message': str(e)}, status=500)
            
    return JsonResponse({'status': 'error', 'message': 'Invalid request method'}, status=405)

@login_required
def api_search_products(request):
    """
    AJAX API to search products for the costing tool.
    """
    q = request.GET.get('q', '')
    if len(q) < 2:
        return JsonResponse({'products': []})
        
    products = Product.objects.filter(
        Q(name__icontains=q) | Q(sku__icontains=q)
    ).values('id', 'name', 'sku', 'cost_price')[:10]
    
    return JsonResponse({'products': list(products)})

import json
from .models import ProductCosting

@login_required
def costing_list_view(request):
    """
    List all saved costings.
    """
    query = request.GET.get('q', '')
    costings = ProductCosting.objects.all()
    if query:
        costings = costings.filter(name__icontains=query)
    
    return render(request, 'products/costing_list.html', {
        'costings': costings,
        'query': query,
        'title': 'سجل حساب التكاليف'
    })

@csrf_exempt
@login_required
def api_save_costing(request):
    """
    AJAX API to save a costing configuration.
    """
    if request.method == 'POST':
        try:
            data = json.loads(request.body)
            costing = ProductCosting.objects.create(
                name=data.get('name', 'بدون اسم'),
                linked_product_id=data.get('product_id'),
                mode=data.get('mode'),
                total_cost=data.get('total_cost'),
                selling_price=data.get('selling_price'),
                config_json=data.get('config'),
                notes=data.get('notes', '')
            )
            return JsonResponse({'status': 'success', 'id': costing.id, 'message': 'تم حفظ الحسبة بنجاح'})
        except Exception as e:
            return JsonResponse({'status': 'error', 'message': str(e)}, status=500)
    
    return JsonResponse({'status': 'error', 'message': 'Invalid request method'}, status=405)

@login_required
def costing_print_view(request, pk):
    """
    View to render a clean print layout for a saved costing.
    """
    costing = get_object_or_404(ProductCosting, pk=pk)
    print_mode = request.GET.get('mode', 'a4') # a4 or thermal
    
    return render(request, 'products/costing_print.html', {
        'costing': costing,
        'mode': print_mode,
        'title': f'طباعة - {costing.name}'
    })

@login_required
@require_permission('products', 'view')
def bulk_transaction_create(request):
    if request.method == 'POST':
        try:
            data = json.loads(request.body)
            items = data.get('items', [])
            
            if not items:
                return JsonResponse({'success': False, 'error': 'لا توجد حركات للتسجيل'})

            with db_transaction.atomic():
                for index, item in enumerate(items):
                    row_num = index + 1
                    warehouse_id = item.get('warehouse_id')
                    product_id = item.get('product_id')
                    type_code = item.get('transaction_type')
                    qty = item.get('quantity')
                    note = item.get('note', '')

                    # Basic Validation
                    if not warehouse_id:
                        raise ValueError(f"المخزن مطلوب في السطر {row_num}")
                    if not product_id:
                        raise ValueError(f"المنتج مطلوب في السطر {row_num}")
                    if not type_code:
                        raise ValueError(f"نوع الحركة مطلوب في السطر {row_num}")
                    
                    try:
                        qty = Decimal(str(qty))
                    except (ValueError, TypeError, InvalidOperation):
                        raise ValueError(f"الكمية يجب أن تكون رقماً في السطر {row_num}")
                    
                    if qty <= 0:
                        raise ValueError(f"الكمية يجب أن تكون أكبر من صفر في السطر {row_num}")

                    # Fetch Objects
                    try:
                        warehouse = Warehouse.objects.get(id=warehouse_id)
                        product = Product.objects.get(id=product_id)
                    except (Warehouse.DoesNotExist, Product.DoesNotExist):
                        raise ValueError(f"بيانات غيرة صحيحة في السطر {row_num}")

                    # Stock Handling
                    stock, created = WarehouseStock.objects.select_for_update().get_or_create(
                        warehouse=warehouse,
                        product=product,
                        defaults={'quantity': Decimal('0.00')},
                    )
                    stock_qty = Decimal(str(stock.quantity or '0'))

                    if type_code in ['IN', 'RET']:
                        stock_qty += qty
                    elif type_code == 'OUT':
                        if stock_qty < qty:
                            raise ValueError(f"الرصيد غير كافي للصنف {product.name} في المخزن {warehouse.name}. المتاح: {stock_qty}")
                        stock_qty -= qty

                    stock.quantity = stock_qty
                    
                    stock.save()

                    # Create Transaction
                    StockTransaction.objects.create(
                        product=product,
                        warehouse=warehouse,
                        transaction_type=type_code,
                        quantity=qty,
                        note=note or "تسجيل بالجملة"
                    )

                    # Update Global Stock
                    product.calculate_total_stock()

            return JsonResponse({'success': True, 'message': 'تم تسجيل الحركات بنجاح'})

        except ValueError as e:
            return JsonResponse({'success': False, 'error': str(e)})
        except Exception as e:
            return JsonResponse({'success': False, 'error': f"خطأ غير متوقع: {str(e)}"})

    # GET Request
    products_data = list(Product.objects.filter(is_active=True).values('id', 'name', 'sku', 'stock_quantity'))
    avail_warehouses = Warehouse.objects.filter(is_active=True)

    return render(request, 'products/bulk_transaction_form.html', {
        'title': 'تسجيل حركات مخزنية بالجملة',
        'products_data': products_data,
        'avail_warehouses': avail_warehouses,
    })

@login_required
@require_permission('products', 'view')
def warehouse_print(request, pk, print_format):
    from django.db.models import Sum
    from products.models import Warehouse, WarehouseStock, Product
    from settings.models import SystemSetting

    warehouse = get_object_or_404(Warehouse, pk=pk)
    stocks = WarehouseStock.objects.filter(warehouse=warehouse).select_related('product', 'product__category').order_by('product__name')

    top_sold_items = Product.objects.filter(
        orderitem__order__warehouse=warehouse
    ).annotate(
        sold_qty=Sum('orderitem__quantity')
    ).exclude(sold_qty=None).order_by('-sold_qty')[:5]

    sys_settings = SystemSetting.objects.first()

    context = {
        'warehouse': warehouse,
        'stocks': stocks,
        'top_sold_items': top_sold_items,
        'sys_settings': sys_settings,
        'title': f'طباعة رصيد المخزن ({warehouse.name})',
        'print_date': timezone.now()
    }
    
    if print_format == 'a4':
        return render(request, 'products/warehouse_print_a4.html', context)
    elif print_format == 'a5':
        return render(request, 'products/warehouse_print_a5.html', context)
    elif print_format == 'thermal':
        return render(request, 'products/warehouse_print_thermal.html', context)
    else:
        return redirect('warehouse_detail', pk=pk)

@login_required
@require_permission('products', 'view')
def warehouse_export_excel(request, pk):
    import openpyxl
    from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
    from openpyxl.utils import get_column_letter
    from django.db.models import Sum
    from settings.models import SystemSetting

    warehouse = get_object_or_404(Warehouse, pk=pk)
    stocks = WarehouseStock.objects.filter(warehouse=warehouse).select_related('product', 'product__category').order_by('product__name')
    
    top_sold_items = Product.objects.filter(
        orderitem__order__warehouse=warehouse
    ).annotate(
        sold_qty=Sum('orderitem__quantity')
    ).exclude(sold_qty=None).order_by('-sold_qty')[:5]

    sys_settings = SystemSetting.objects.first()
    shop_name = sys_settings.shop_name if sys_settings else 'MR MEKAWY'

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = f'رصيد {warehouse.name}'
    ws.sheet_view.rightToLeft = True

    # Styles
    header_font = Font(name='Arial', bold=True, size=16, color='FFFFFF')
    header_fill = PatternFill(start_color='1F4E79', end_color='1F4E79', fill_type='solid')
    bold_font = Font(name='Arial', bold=True, size=12)
    normal_font = Font(name='Arial', size=11)
    center_align = Alignment(horizontal='center', vertical='center')
    
    row = 1
    # Title
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=4)
    ws.cell(row, 1, f"تقرير رصيد المخزن: {warehouse.name}").font = bold_font
    ws.cell(row, 1).alignment = center_align
    row += 2

    # Top Sold Items
    if top_sold_items:
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=4)
        ws.cell(row, 1, "أكثر 5 أصناف مبيعاً").font = Font(name='Arial', bold=True, size=13, color='047857')
        row += 1
        headers_top = ['م', 'كود الصنف', 'اسم الصنف', 'الكمية المباعة']
        for col, h in enumerate(headers_top, 1):
            cell = ws.cell(row, col, h)
            cell.font = bold_font
            cell.alignment = center_align
        row += 1
        for i, item in enumerate(top_sold_items, 1):
            ws.cell(row, 1, i).alignment = center_align
            ws.cell(row, 2, item.sku).font = normal_font
            ws.cell(row, 2).alignment = center_align
            ws.cell(row, 3, item.name).font = normal_font
            ws.cell(row, 3).alignment = center_align
            ws.cell(row, 4, float(item.sold_qty)).font = bold_font
            ws.cell(row, 4).alignment = center_align
            row += 1
        row += 2
    
    # Stock
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=4)
    ws.cell(row, 1, "الرصيد الحالي").font = Font(name='Arial', bold=True, size=13, color='1F4E79')
    row += 1
    headers_stock = ['م', 'كود الصنف', 'اسم الصنف', 'الرصيد']
    for col, h in enumerate(headers_stock, 1):
        cell = ws.cell(row, col, h)
        cell.font = bold_font
        cell.fill = header_fill
        cell.alignment = center_align
    row += 1
    for i, stock in enumerate(stocks, 1):
        ws.cell(row, 1, i).alignment = center_align
        ws.cell(row, 2, stock.product.sku).font = normal_font
        ws.cell(row, 2).alignment = center_align
        ws.cell(row, 3, stock.product.name).font = normal_font
        ws.cell(row, 3).alignment = center_align
        ws.cell(row, 4, float(stock.quantity)).font = bold_font
        ws.cell(row, 4).alignment = center_align
        row+=1

    for col in range(1, 5):
        ws.column_dimensions[get_column_letter(col)].width = 20
    ws.column_dimensions['C'].width = 40

    response = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response['Content-Disposition'] = f'attachment; filename="warehouse_{warehouse.id}_stock.xlsx"'
    wb.save(response)
    return response
