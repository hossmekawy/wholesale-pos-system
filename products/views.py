from django.shortcuts import render, redirect, get_object_or_404
from django.db.models import Sum, Count, F, Q
from decimal import Decimal, InvalidOperation
from io import BytesIO
import base64
from django.contrib.auth.decorators import login_required
from accounts.permissions import require_permission
from django.http import JsonResponse , HttpResponse
from django.views.decorators.http import require_POST
from django.core.paginator import Paginator
from django.db import transaction as db_transaction
from django.contrib import messages
import json
import csv
from PIL import Image


from .models import (
    Product, Category, Kind, Size, UnitOfMeasure,
    Supplier, StockTransaction, Warehouse, WarehouseStock,
    PurchaseInvoice, SupplierPayment, ProductImage,
    PurchaseOrder, PurchaseOrderItem,
)
from financial.models import Account, Transaction, DailyShift
from django.utils import timezone
from .forms import (
    ProductForm, CategoryForm, KindForm, SizeForm, UnitOfMeasureForm,
    StockTransactionForm, SupplierForm, WarehouseForm, StockTransferForm,
    PurchaseOrderForm,
)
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
    barcode_search = request.GET.get('barcode_search', '')
    category_id = request.GET.get('category', '')
    supplier_id = request.GET.get('supplier', '')
    stock_status = request.GET.get('stock_status', '')
    is_active = request.GET.get('is_active', '')

    if search_query:
        queryset = queryset.filter(
            Q(name__icontains=search_query) | 
            Q(sku__icontains=search_query) |
            Q(barcode__icontains=search_query)
        )
    if barcode_search:
        queryset = queryset.filter(barcode=barcode_search)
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


# ==========================================
# PRODUCTS IMPORT / EXPORT — full round-trip
# ==========================================
# Single source of truth for column layout shared by xlsx/csv export,
# import template, and the importer. (key, arabic_label).
PRODUCT_EXPORT_HEADERS = [
    ('id',                   'ID (لا تعدّل)'),
    ('sku',                  'SKU (كود المنتج)'),
    ('name',                 'اسم المنتج'),
    ('barcode',              'الباركود (EAN-13) — اتركه فارغاً للتوليد التلقائي'),
    ('category',             'القسم'),
    ('kind',                 'النوع'),
    ('supplier',             'المورد'),
    ('sizes',                'المقاسات (مفصولة بفاصلة)'),
    ('material',             'الخامة'),
    ('pattern',              'النقشة'),
    ('color',                'اللون'),
    ('unit_measure',         'وحدة القياس (MTR/YRD/ROLL/PCS/KG)'),
    ('cost_price',           'سعر التكلفة'),
    ('price_retail',         'سعر القطاعي'),
    ('price_semi_wholesale', 'سعر نصف الجملة'),
    ('price_wholesale',      'سعر الجملة'),
    ('low_stock_threshold',  'حد التنبيه للنواقص'),
    ('pieces_per_package',   'قطع في الشيكارة'),
    ('is_active',            'نشط (1/0)'),
    ('stock_quantity',       'الرصيد الكلي (للقراءة فقط)'),
]

# Arabic unit labels → model code, for tolerant parsing of unit_measure.
_UNIT_LABEL_TO_CODE = {label: code for code, label in Product.UNIT_CHOICES}
_UNIT_LABEL_TO_CODE.update({code: code for code, _ in Product.UNIT_CHOICES})


def _serialize_product_row(product):
    """Return a dict {key: cell_value} for one product, using the export schema."""
    sizes_str = ', '.join(s.name for s in product.sizes.all())
    return {
        'id':                   product.id,
        'sku':                  product.sku or '',
        'name':                 product.name or '',
        'barcode':              product.barcode or '',
        'category':             product.category.name if product.category else '',
        'kind':                 product.kind.name if product.kind else '',
        'supplier':             product.supplier.name if product.supplier else '',
        'sizes':                sizes_str,
        'material':             product.material or '',
        'pattern':              product.pattern or '',
        'color':                product.color or '',
        'unit_measure':         product.unit_measure or '',
        'cost_price':           product.cost_price,
        'price_retail':         product.price_retail,
        'price_semi_wholesale': product.price_semi_wholesale,
        'price_wholesale':      product.price_wholesale,
        'low_stock_threshold':  product.low_stock_threshold,
        'pieces_per_package':   product.pieces_per_package,
        'is_active':            1 if product.is_active else 0,
        'stock_quantity':       product.stock_quantity,
    }


def _to_decimal_or_none(value):
    if value is None or value == '':
        return None
    try:
        return Decimal(str(value).strip().replace(',', ''))
    except (InvalidOperation, TypeError, ValueError):
        return None


def _to_bool(value, default=True):
    if value is None or value == '':
        return default
    s = str(value).strip().lower()
    if s in ('1', 'true', 'yes', 'y', 'نعم', 'نشط'):
        return True
    if s in ('0', 'false', 'no', 'n', 'لا', 'غير نشط'):
        return False
    return default


def _generate_ean13_from_sku(sku):
    if not sku:
        return ''
    digits = ''.join(filter(str.isdigit, sku)).zfill(12)[-12:]
    s = sum(int(d) * (1 if i % 2 == 0 else 3) for i, d in enumerate(digits))
    return digits + str((10 - (s % 10)) % 10)


def _next_auto_sku():
    """Mirror the next-SKU logic from product_create."""
    last_product = Product.objects.order_by('id').last()
    candidate = "10001"
    if last_product and last_product.sku and last_product.sku.isdigit():
        try:
            candidate = str(int(last_product.sku) + 1)
        except ValueError:
            pass
    while Product.objects.filter(sku=candidate).exists():
        try:
            candidate = str(int(candidate) + 1)
        except ValueError:
            candidate = candidate + '_1'
            break
    return candidate


def _write_xlsx_response(filename, products):
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Products'
    ws.sheet_view.rightToLeft = True

    header_font = Font(bold=True, color='FFFFFF')
    header_fill = PatternFill(start_color='0F766E', end_color='0F766E', fill_type='solid')
    header_align = Alignment(horizontal='center', vertical='center', wrap_text=True)

    for col_idx, (_, label) in enumerate(PRODUCT_EXPORT_HEADERS, start=1):
        cell = ws.cell(row=1, column=col_idx, value=label)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = header_align

    for row_idx, product in enumerate(products, start=2):
        data = _serialize_product_row(product)
        for col_idx, (key, _) in enumerate(PRODUCT_EXPORT_HEADERS, start=1):
            value = data[key]
            if isinstance(value, Decimal):
                value = float(value)
            ws.cell(row=row_idx, column=col_idx, value=value)

    col_widths = [8, 16, 30, 20, 18, 18, 20, 20, 16, 16, 14, 18,
                  14, 14, 18, 14, 18, 18, 12, 18]
    for i, w in enumerate(col_widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = 'A2'

    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    wb.save(response)
    return response


def _write_csv_response(filename, products):
    response = HttpResponse(content_type='text/csv; charset=utf-8-sig')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    response.write('\ufeff'.encode('utf8'))
    writer = csv.writer(response)

    writer.writerow([label for _, label in PRODUCT_EXPORT_HEADERS])
    for product in products:
        data = _serialize_product_row(product)
        writer.writerow([data[key] for key, _ in PRODUCT_EXPORT_HEADERS])
    return response


@login_required
@require_permission('products', 'view')
def export_products_excel(request):
    """Export filtered products to Excel (.xlsx) or CSV based on ?format=."""
    fmt = (request.GET.get('format', 'xlsx') or 'xlsx').lower()
    queryset = get_filtered_products(request).prefetch_related('sizes').select_related(
        'category', 'kind', 'supplier'
    )
    if fmt == 'csv':
        return _write_csv_response('products_export.csv', queryset)
    return _write_xlsx_response('products_export.xlsx', queryset)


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

import json

@login_required
@require_permission('products', 'view')
def barcode_generator_view(request):
    """
    Advanced Barcode Generator: Live preview, multiple formats (Thermal/A4), custom text.
    Accepts specific product IDs via '?ids=1,2,3' or falls back to filtered list.
    """
    ids_param = request.GET.get('ids', '')
    if ids_param:
        try:
            id_list = [int(i.strip()) for i in ids_param.split(',') if i.strip().isdigit()]
            products = Product.objects.filter(id__in=id_list, is_active=True).prefetch_related('sizes', 'category')
        except ValueError:
            products = Product.objects.none()
    else:
        products = get_filtered_products(request).prefetch_related('sizes', 'category')
    
    product_data = []
    for p in products:
        product_data.append({
            'id': p.id,
            'name': p.name,
            'sku': p.sku,
            'barcode': p.barcode or p.sku,
            'price': float(p.price_retail),
            'category': p.category.name if p.category else 'عام',
            'sizes': [{'id': s.id, 'name': s.name} for s in p.sizes.all()]
        })
        
    return render(request, 'products/barcode_generator.html', {
        'products_json': json.dumps(product_data),
        'title': 'مولد الباركود المتقدم'
    })

@login_required
@require_permission('products', 'view')
def download_import_template(request):
    """Download import template pre-filled with current products as editable example."""
    fmt = (request.GET.get('format', 'xlsx') or 'xlsx').lower()
    queryset = get_filtered_products(request).prefetch_related('sizes').select_related(
        'category', 'kind', 'supplier'
    )
    if fmt == 'csv':
        return _write_csv_response('products_template.csv', queryset)
    return _write_xlsx_response('products_template.xlsx', queryset)


def _read_uploaded_rows(uploaded_file):
    """Yield list-of-strings rows from .csv/.xlsx/.xls file. First row = headers."""
    name = (uploaded_file.name or '').lower()

    if name.endswith('.csv'):
        decoded = uploaded_file.read().decode('utf-8-sig', errors='replace').splitlines()
        for row in csv.reader(decoded):
            yield row
        return

    import openpyxl
    uploaded_file.seek(0)
    wb = openpyxl.load_workbook(uploaded_file, data_only=True, read_only=True)
    sheet = wb.active
    for row in sheet.iter_rows(values_only=True):
        yield ['' if v is None else v for v in row]


def _build_header_index_map(header_row):
    """Map schema key → column index based on the uploaded header row.

    Tolerant: matches by Arabic label OR by the schema key itself, case-
    insensitive, ignoring everything after the first '(' or '—'.
    """
    def norm(s):
        s = str(s or '').strip().lower()
        for sep in ('(', '—', '-'):
            if sep in s:
                s = s.split(sep, 1)[0]
        return s.strip()

    label_lookup = {}
    for key, label in PRODUCT_EXPORT_HEADERS:
        label_lookup[norm(label)] = key
        label_lookup[norm(key)] = key

    mapping = {}
    for idx, cell in enumerate(header_row):
        key = label_lookup.get(norm(cell))
        if key and key not in mapping:
            mapping[key] = idx
    return mapping


def _cell(row, header_map, key):
    idx = header_map.get(key)
    if idx is None or idx >= len(row):
        return ''
    val = row[idx]
    return '' if val is None else str(val).strip()


@login_required
@require_permission('products', 'view')
@require_POST
def import_products_excel(request):
    """
    Import products from xlsx/csv. Match rows by ID, then SKU.
    Empty both → create new product (auto-SKU + auto-EAN13).
    """
    uploaded = request.FILES.get('excel_file')
    if not uploaded:
        messages.error(request, 'الرجاء اختيار ملف')
        return redirect('product_list')

    try:
        rows_iter = _read_uploaded_rows(uploaded)
    except ImportError:
        messages.error(request, 'لم يتم العثور على مكتبة openpyxl لدعم ملفات Excel. يرجى استخدام صيغة CSV.')
        return redirect('product_list')
    except Exception as e:
        messages.error(request, f'تعذر قراءة الملف: {str(e)}')
        return redirect('product_list')

    rows = list(rows_iter)
    if not rows:
        messages.error(request, 'الملف فارغ.')
        return redirect('product_list')

    header_row = rows[0]
    header_map = _build_header_index_map(header_row)

    if 'sku' not in header_map and 'id' not in header_map and 'name' not in header_map:
        messages.error(
            request,
            'تعذر التعرف على أعمدة الملف. تأكد من استخدام القالب الجديد (الأعمدة: ID/SKU/الاسم...).'
        )
        return redirect('product_list')

    created = updated = skipped = 0
    errors = []

    try:
        with db_transaction.atomic():
            for line_no, row in enumerate(rows[1:], start=2):
                if not any(str(c).strip() for c in row if c is not None):
                    continue

                row_id = _cell(row, header_map, 'id')
                sku = _cell(row, header_map, 'sku')
                name = _cell(row, header_map, 'name')

                product = None
                if row_id and row_id.isdigit():
                    product = Product.objects.filter(id=int(row_id)).first()
                if product is None and sku:
                    product = Product.objects.filter(sku=sku).first()

                is_new = product is None
                if is_new:
                    if not name:
                        errors.append(f'سطر {line_no}: اسم المنتج مطلوب لإنشاء منتج جديد.')
                        skipped += 1
                        continue
                    product = Product(name=name)
                    product.sku = sku or _next_auto_sku()
                else:
                    if name:
                        product.name = name
                    if sku and sku != product.sku:
                        if Product.objects.filter(sku=sku).exclude(pk=product.pk).exists():
                            errors.append(
                                f'سطر {line_no}: SKU "{sku}" مستخدم لمنتج آخر — تم تخطي السطر.'
                            )
                            skipped += 1
                            continue
                        product.sku = sku

                barcode = _cell(row, header_map, 'barcode')
                if barcode:
                    product.barcode = barcode
                elif not product.barcode:
                    product.barcode = _generate_ean13_from_sku(product.sku)

                cat_name = _cell(row, header_map, 'category')
                if cat_name:
                    product.category, _c = Category.objects.get_or_create(name=cat_name)
                elif 'category' in header_map:
                    product.category = None

                kind_name = _cell(row, header_map, 'kind')
                if kind_name and product.category:
                    product.kind, _c = Kind.objects.get_or_create(
                        category=product.category, name=kind_name
                    )
                elif 'kind' in header_map and not kind_name:
                    product.kind = None

                supplier_name = _cell(row, header_map, 'supplier')
                if supplier_name:
                    product.supplier = Supplier.objects.filter(name=supplier_name).first()
                elif 'supplier' in header_map:
                    product.supplier = None

                if 'material' in header_map:
                    product.material = _cell(row, header_map, 'material')
                if 'pattern' in header_map:
                    product.pattern = _cell(row, header_map, 'pattern')
                if 'color' in header_map:
                    product.color = _cell(row, header_map, 'color')

                unit_raw = _cell(row, header_map, 'unit_measure')
                if unit_raw:
                    product.unit_measure = _UNIT_LABEL_TO_CODE.get(
                        unit_raw, _UNIT_LABEL_TO_CODE.get(unit_raw.upper(), 'MTR')
                    )
                elif is_new:
                    product.unit_measure = product.unit_measure or 'MTR'

                for field in ('cost_price', 'price_retail', 'price_semi_wholesale', 'price_wholesale'):
                    val = _to_decimal_or_none(_cell(row, header_map, field))
                    if val is not None:
                        setattr(product, field, val)
                    elif is_new:
                        setattr(product, field, Decimal('0.00'))

                threshold = _to_decimal_or_none(_cell(row, header_map, 'low_stock_threshold'))
                if threshold is not None:
                    product.low_stock_threshold = threshold
                elif is_new:
                    product.low_stock_threshold = Decimal('10.00')

                pieces_raw = _cell(row, header_map, 'pieces_per_package')
                if pieces_raw:
                    try:
                        product.pieces_per_package = max(1, int(Decimal(pieces_raw)))
                    except (InvalidOperation, ValueError):
                        pass

                if 'is_active' in header_map:
                    active_raw = _cell(row, header_map, 'is_active')
                    if active_raw != '' or is_new:
                        product.is_active = _to_bool(active_raw, default=True)

                product.save()

                sizes_raw = _cell(row, header_map, 'sizes')
                if 'sizes' in header_map:
                    if sizes_raw:
                        size_objs = []
                        for token in sizes_raw.replace('،', ',').split(','):
                            token = token.strip()
                            if not token:
                                continue
                            size_obj, _c = Size.objects.get_or_create(
                                name=token, defaults={'size_type': 'custom'}
                            )
                            size_objs.append(size_obj)
                        product.sizes.set(size_objs)
                    elif not is_new:
                        product.sizes.clear()

                if is_new:
                    created += 1
                else:
                    updated += 1
    except Exception as e:
        messages.error(request, f'حدث خطأ أثناء الاستيراد، تم التراجع عن جميع التغييرات: {str(e)}')
        return redirect('product_list')

    summary = f'تم الاستيراد بنجاح — جديد: {created}، محدّث: {updated}، تم تخطيه: {skipped}.'
    if errors:
        summary += ' أول الأخطاء: ' + ' | '.join(errors[:10])
        if len(errors) > 10:
            summary += f' (+{len(errors) - 10} أخطاء أخرى)'
        messages.warning(request, summary)
    else:
        messages.success(request, summary)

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

    all_sizes = list(Size.objects.filter(is_active=True).values('id', 'name', 'sort_order'))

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
            # Auto-generate barcode from SKU if not provided
            if not product.barcode and product.sku:
                digits = ''.join(filter(str.isdigit, product.sku)).zfill(12)[-12:]
                s = sum(int(d) * (1 if i % 2 == 0 else 3) for i, d in enumerate(digits))
                product.barcode = digits + str((10 - (s % 10)) % 10)
            product.save()

            # Save sizes (from chip selection)
            sizes_str = request.POST.get('sizes_selected', '')
            if sizes_str:
                size_ids = [int(x) for x in sizes_str.split(',') if x.strip().isdigit()]
                product.sizes.set(size_ids)

            # Save images (base64)
            import json as _json
            images_raw = request.POST.get('images_b64', '[]')
            try:
                images_list = _json.loads(images_raw)
                for i, img_b64 in enumerate(images_list[:5]):
                    if img_b64 and img_b64.startswith('data:image'):
                        ProductImage.objects.create(product=product, image_data=img_b64, order=i)
            except Exception:
                pass

            messages.success(request, f'تم إضافة المنتج "{product.name}" بنجاح')
            return redirect('product_list')
    else:
        form = ProductForm()

    return render(request, 'products/product_form.html', {
        'form': form,
        'title': 'إضافة منتج جديد',
        'next_sku': next_sku,
        'all_sizes_json': json.dumps(all_sizes),
    })

@login_required
@require_permission('products', 'view')
def product_update(request, pk):
    product = get_object_or_404(Product, pk=pk)
    all_sizes = list(Size.objects.filter(is_active=True).values('id', 'name', 'sort_order'))

    if request.method == 'POST':
        old_retail = Decimal(str(product.price_retail))
        old_semi = Decimal(str(product.price_semi_wholesale))
        old_wholesale = Decimal(str(product.price_wholesale))
        old_cost = Decimal(str(product.cost_price))

        form = ProductForm(request.POST, instance=product)
        if form.is_valid():
            saved_product = form.save(commit=False)
            # Auto-generate barcode from SKU if missing
            if not saved_product.barcode and saved_product.sku:
                digits = ''.join(filter(str.isdigit, saved_product.sku)).zfill(12)[-12:]
                s = sum(int(d) * (1 if i % 2 == 0 else 3) for i, d in enumerate(digits))
                saved_product.barcode = digits + str((10 - (s % 10)) % 10)
            saved_product.save()

            # Update sizes
            sizes_str = request.POST.get('sizes_selected', '')
            if sizes_str:
                size_ids = [int(x) for x in sizes_str.split(',') if x.strip().isdigit()]
                saved_product.sizes.set(size_ids)
            else:
                saved_product.sizes.clear()

            # Handle images
            import json as _json
            images_raw = request.POST.get('images_b64', '[]')
            try:
                images_list = _json.loads(images_raw)
                if images_list:
                    saved_product.images.all().delete()
                    for i, img_b64 in enumerate(images_list[:5]):
                        if img_b64 and img_b64.startswith('data:image'):
                            ProductImage.objects.create(product=saved_product, image_data=img_b64, order=i)
            except Exception:
                pass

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

            messages.success(request, f'تم تعديل المنتج "{saved_product.name}"')
            return redirect('product_list')
    else:
        form = ProductForm(instance=product)
    return render(request, 'products/product_form.html', {
        'form': form, 'title': 'تعديل منتج',
        'next_sku': product.sku,
        'all_sizes_json': json.dumps(all_sizes),
    })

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
    kinds = Kind.objects.select_related('category').order_by('category__name', 'name')
    sizes = Size.objects.filter(is_active=True).order_by('sort_order', 'name')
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
        'kinds': kinds,
        'sizes': sizes,
        'suppliers': suppliers,
        'warehouses': warehouses,
        'start_sku': start_sku,
        'title': 'إضافة منتجات متعددة (Bulk Add)'
    }
    return render(request, 'products/bulk_product_add.html', context)

def _compress_uploaded_image_to_base64(uploaded_file, max_width=1280, quality=70):
    """
    Compress uploaded image server-side and return data:image/jpeg;base64,...
    """
    with Image.open(uploaded_file) as img:
        if img.mode in ('RGBA', 'P'):
            img = img.convert('RGB')
        width, height = img.size
        if width > max_width:
            new_height = int((max_width / float(width)) * height)
            img = img.resize((max_width, new_height), Image.LANCZOS)

        out = BytesIO()
        img.save(out, format='JPEG', quality=quality, optimize=True)
        encoded = base64.b64encode(out.getvalue()).decode('utf-8')
        return f'data:image/jpeg;base64,{encoded}'

@login_required
@require_permission('products', 'view')
@require_POST
def bulk_product_save_ajax(request):
    """API Endpoint to save a single product from the bulk table"""
    try:
        data = request.POST.dict() if request.POST else json.loads(request.body)
        
        # 1. Extract Data
        sku = (data.get('sku') or '').strip()
        name = (data.get('name') or '').strip()
        barcode = (data.get('barcode') or '').strip()
        category_id = data.get('category')
        kind_id = data.get('kind')
        supplier_id = data.get('supplier')
        material = (data.get('material') or '').strip()
        pattern = (data.get('pattern') or '').strip()
        color = (data.get('color') or '').strip()
        unit_measure = (data.get('unit_measure') or 'PCS').strip()
        sizes_selected = (data.get('sizes_selected') or '').strip()

        cost_price = to_decimal(data.get('cost_price', 0), 0)
        retail_price = to_decimal(data.get('price_retail', data.get('sell_price', 0)), 0)
        semi_wholesale_price = to_decimal(data.get('price_semi_wholesale', retail_price), retail_price)
        wholesale_price = to_decimal(data.get('price_wholesale', retail_price), retail_price)

        quantity = to_decimal(data.get('quantity', 0), 0)
        low_stock_threshold = to_decimal(data.get('low_stock_threshold', 48), 48)
        try:
            pieces_per_package = int(data.get('pieces_per_package', 48) or 48)
        except (TypeError, ValueError):
            pieces_per_package = 48
        is_active = str(data.get('is_active', '1')).strip().lower() in ('1', 'true', 'yes', 'on', 'نعم')
        warehouse_id = data.get('warehouse_id')

        # 2. Validation
        if not sku:
            return JsonResponse({'success': False, 'error': 'كود المنتج (SKU) مطلوب'})
        if Product.objects.filter(sku=sku).exists():
            return JsonResponse({'success': False, 'error': f'كود المنتج {sku} موجود مسبقاً!'})
        
        if not name:
             return JsonResponse({'success': False, 'error': 'اسم المنتج مطلوب'})

        if not barcode and sku:
            barcode = _generate_ean13_from_sku(sku)

        # 3. Create Product
        product = Product(
            name=name,
            sku=sku,
            barcode=barcode,
            material=material,
            pattern=pattern,
            color=color,
            cost_price=cost_price,
            price_retail=retail_price,
            price_semi_wholesale=semi_wholesale_price,
            price_wholesale=wholesale_price,
            stock_quantity=0,               # Will be updated by signal/logic later
            unit_measure=unit_measure if unit_measure in dict(Product.UNIT_CHOICES) else 'PCS',
            low_stock_threshold=low_stock_threshold,
            pieces_per_package=max(1, pieces_per_package),
            is_active=is_active
        )
        
        if category_id:
            product.category_id = category_id
        if kind_id:
            product.kind_id = kind_id
        if supplier_id:
            product.supplier_id = supplier_id
            
        product.save()

        # 3.1 Handle sizes many-to-many
        if sizes_selected:
            size_ids = [int(x) for x in sizes_selected.split(',') if x.strip().isdigit()]
            if size_ids:
                product.sizes.set(size_ids)

        # 3.2 Handle image uploads (up to 5 images), compress on backend
        uploaded_images = request.FILES.getlist('images')
        for idx, img_file in enumerate(uploaded_images[:5]):
            try:
                img_b64 = _compress_uploaded_image_to_base64(img_file)
                ProductImage.objects.create(
                    product=product,
                    image_data=img_b64,
                    order=idx
                )
            except Exception:
                continue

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

@login_required
@require_permission('products', 'add')
@require_POST
def bulk_quick_add_category_api(request):
    name = (request.POST.get('name') or '').strip()
    if not name:
        return JsonResponse({'success': False, 'error': 'اسم القسم مطلوب'})
    obj, created = Category.objects.get_or_create(name=name, defaults={'is_active': True})
    return JsonResponse({'success': True, 'id': obj.id, 'name': obj.name, 'created': created})

@login_required
@require_permission('products', 'add')
@require_POST
def bulk_quick_add_kind_api(request):
    name = (request.POST.get('name') or '').strip()
    category_id = request.POST.get('category_id')
    if not name or not category_id:
        return JsonResponse({'success': False, 'error': 'اسم النوع والقسم مطلوبان'})
    try:
        category = Category.objects.get(id=category_id)
    except Category.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'القسم غير موجود'})
    obj, created = Kind.objects.get_or_create(category=category, name=name, defaults={'is_active': True})
    return JsonResponse({
        'success': True, 'id': obj.id, 'name': obj.name,
        'category_id': category.id, 'created': created
    })

@login_required
@require_permission('products', 'add')
@require_POST
def bulk_quick_add_size_api(request):
    name = (request.POST.get('name') or '').strip()
    size_type = (request.POST.get('size_type') or 'custom').strip()
    sort_order = request.POST.get('sort_order')
    if not name:
        return JsonResponse({'success': False, 'error': 'اسم المقاس مطلوب'})
    try:
        sort_order = int(sort_order) if sort_order not in (None, '') else 0
    except ValueError:
        sort_order = 0
    if size_type not in dict(Size.SIZE_TYPES):
        size_type = 'custom'
    obj, created = Size.objects.get_or_create(
        name=name,
        defaults={'size_type': size_type, 'sort_order': sort_order, 'is_active': True}
    )
    return JsonResponse({'success': True, 'id': obj.id, 'name': obj.name, 'created': created})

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
            return JsonResponse({'status': 'error', 'message': str(e)}, status=500)
            
    return JsonResponse({'status': 'error', 'message': 'Invalid request method'}, status=405)

@csrf_exempt
@login_required
@require_permission('products', 'edit')
def update_price_api(request):
    """
    AJAX API to update a product's retail price.
    """
    if request.method == 'POST':
        product_id = request.POST.get('product_id')
        new_price = request.POST.get('new_price')
        
        try:
            product = Product.objects.get(id=product_id)
            old_price = Decimal(str(product.price_retail))
            new_price_decimal = Decimal(str(new_price))
            
            if old_price != new_price_decimal:
                product.price_retail = new_price_decimal
                # Also adjust wholesale prices if needed or just retail? User only specified current -> suggested.
                product.save(update_fields=['price_retail', 'updated_at'])
                
                # Optional notification if you have it
                try:
                    changes = [{'name': product.name, 'type': 'سعر القطاعي', 'old': old_price, 'new': new_price_decimal}]
                    notify_price_changes(request, changes, 'تحديث سعر البيع')
                except Exception:
                    pass
                
            return JsonResponse({'status': 'success', 'message': 'تم تحديث السعر بنجاح'})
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


# ══════════════════════════════════════════════
# MODULE 3 — MASTER DATA VIEWS
# ══════════════════════════════════════════════

# ── KINDS ──
@login_required
@require_permission('products', 'view')
def kind_list(request):
    kinds = Kind.objects.select_related('category').order_by('category__name', 'name')
    categories = Category.objects.filter(is_active=True)
    return render(request, 'products/kind_list.html', {
        'kinds': kinds, 'categories': categories, 'title': 'الأنواع'
    })

@login_required
@require_permission('products', 'view')
def kind_create(request):
    if request.method == 'POST':
        form = KindForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, 'تم إضافة النوع بنجاح')
            return redirect('kind_list')
    else:
        form = KindForm()
    return render(request, 'products/kind_form.html', {'form': form, 'title': 'إضافة نوع'})

@login_required
@require_permission('products', 'view')
def kind_update(request, pk):
    kind = get_object_or_404(Kind, pk=pk)
    if request.method == 'POST':
        form = KindForm(request.POST, instance=kind)
        if form.is_valid():
            form.save()
            messages.success(request, 'تم التعديل بنجاح')
            return redirect('kind_list')
    else:
        form = KindForm(instance=kind)
    return render(request, 'products/kind_form.html', {'form': form, 'title': 'تعديل نوع', 'kind': kind})

@login_required
@require_permission('products', 'view')
@require_POST
def kind_delete(request, pk):
    kind = get_object_or_404(Kind, pk=pk)
    kind.delete()
    messages.success(request, 'تم الحذف')
    return redirect('kind_list')

# API: kinds filtered by category
@login_required
def api_kinds_by_category(request):
    cat_id = request.GET.get('category_id')
    qs = Kind.objects.filter(is_active=True)
    if cat_id:
        qs = qs.filter(category_id=cat_id)
    data = list(qs.values('id', 'name'))
    return JsonResponse({'kinds': data})

# ── SIZES ──
@login_required
@require_permission('products', 'view')
def size_list(request):
    sizes = Size.objects.all()
    return render(request, 'products/size_list.html', {'sizes': sizes, 'title': 'المقاسات'})

@login_required
@require_permission('products', 'view')
@require_POST
def size_create(request):
    name = request.POST.get('name', '').strip()
    size_type = request.POST.get('size_type', 'custom')
    if not name:
        messages.error(request, 'اسم المقاس مطلوب')
        return redirect('size_list')
    Size.objects.get_or_create(name=name, defaults={'size_type': size_type, 'sort_order': Size.objects.count()})
    messages.success(request, f'تم إضافة المقاس "{name}"')
    return redirect('size_list')

@login_required
@require_permission('products', 'view')
@require_POST
def size_reorder(request):
    try:
        data = json.loads(request.body)
        for item in data.get('order', []):
            Size.objects.filter(pk=item['id']).update(sort_order=item['order'])
        return JsonResponse({'success': True})
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)})

@login_required
@require_permission('products', 'view')
@require_POST
def size_delete(request, pk):
    size = get_object_or_404(Size, pk=pk)
    size.delete()
    messages.success(request, 'تم الحذف')
    return redirect('size_list')

# ── UNITS ──
@login_required
@require_permission('products', 'view')
def unit_list(request):
    units = UnitOfMeasure.objects.all()
    form = UnitOfMeasureForm()
    return render(request, 'products/unit_list.html', {'units': units, 'form': form, 'title': 'وحدات القياس'})

@login_required
@require_permission('products', 'view')
@require_POST
def unit_create(request):
    form = UnitOfMeasureForm(request.POST)
    if form.is_valid():
        form.save()
        messages.success(request, 'تمت الإضافة بنجاح')
    return redirect('unit_list')

@login_required
@require_permission('products', 'view')
@require_POST
def unit_delete(request, pk):
    unit = get_object_or_404(UnitOfMeasure, pk=pk)
    unit.delete()
    messages.success(request, 'تم الحذف')
    return redirect('unit_list')

# ── CATEGORIES — enhanced ──
@login_required
@require_permission('products', 'view')
def category_list(request):
    cats = Category.objects.annotate(product_count=Count('products')).order_by('name')
    return render(request, 'products/category_list.html', {'categories': cats, 'title': 'الأقسام'})

@login_required
@require_permission('products', 'view')
def category_create(request):
    if request.method == 'POST':
        form = CategoryForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, 'تمت إضافة القسم')
            return redirect('category_list')
    else:
        form = CategoryForm()
    return render(request, 'products/category_form.html', {'form': form, 'title': 'إضافة قسم'})

@login_required
@require_permission('products', 'view')
def category_update(request, pk):
    cat = get_object_or_404(Category, pk=pk)
    if request.method == 'POST':
        form = CategoryForm(request.POST, instance=cat)
        if form.is_valid():
            form.save()
            messages.success(request, 'تم التعديل')
            return redirect('category_list')
    else:
        form = CategoryForm(instance=cat)
    return render(request, 'products/category_form.html', {'form': form, 'title': 'تعديل قسم', 'cat': cat})

@login_required
@require_permission('products', 'view')
def category_delete(request, pk):
    cat = get_object_or_404(Category, pk=pk)
    if request.method == 'POST':
        if cat.products.exists():
            messages.error(request, 'لا يمكن الحذف: يوجد منتجات مرتبطة بهذا القسم')
            return redirect('category_list')
        cat.delete()
        messages.success(request, 'تم الحذف')
        return redirect('category_list')
    return render(request, 'products/product_confirm_delete.html', {'object': cat, 'title': 'حذف قسم'})


# ══════════════════════════════════════════════
# MODULE 4 — PRODUCT IMAGES API
# ══════════════════════════════════════════════

@login_required
@require_POST
def product_image_upload(request, pk):
    """Accepts base64-encoded images (up to 5) for a product"""
    product = get_object_or_404(Product, pk=pk)
    try:
        data = json.loads(request.body)
        images_data = data.get('images', [])
        # Remove old images if replacing all
        if data.get('replace_all', False):
            product.images.all().delete()
        # Enforce max 5
        current_count = product.images.count()
        for i, img_b64 in enumerate(images_data[:max(0, 5 - current_count)]):
            ProductImage.objects.create(
                product=product,
                image_data=img_b64,
                order=current_count + i
            )
        return JsonResponse({'success': True, 'count': product.images.count()})
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)})

@login_required
@require_POST
def product_image_delete(request, pk, img_pk):
    img = get_object_or_404(ProductImage, pk=img_pk, product_id=pk)
    img.delete()
    return JsonResponse({'success': True})

@login_required
def product_images_list(request, pk):
    product = get_object_or_404(Product, pk=pk)
    imgs = list(product.images.values('id', 'order', 'image_data'))
    return JsonResponse({'images': imgs})


# ══════════════════════════════════════════════
# MODULE 4 — STOCK ALERTS
# ══════════════════════════════════════════════

@login_required
@require_permission('products', 'view')
def stock_alerts(request):
    low_stock = Product.objects.filter(
        is_active=True,
        stock_quantity__gt=0,
        stock_quantity__lte=F('low_stock_threshold')
    ).select_related('category', 'supplier').order_by('stock_quantity')

    out_of_stock = Product.objects.filter(
        is_active=True,
        stock_quantity__lte=0
    ).select_related('category', 'supplier').order_by('name')

    return render(request, 'products/stock_alerts.html', {
        'low_stock': low_stock,
        'out_of_stock': out_of_stock,
        'title': 'تنبيهات المخزون',
        'low_count': low_stock.count(),
        'out_count': out_of_stock.count(),
    })


# ══════════════════════════════════════════════
# MODULE 5 — MANUFACTURING TRANSACTIONS
# ══════════════════════════════════════════════

@login_required
@require_permission('products', 'view')
@require_POST
def create_manufacturing_transaction(request):
    try:
        data = json.loads(request.body)
        raw_product = get_object_or_404(Product, pk=data['raw_product_id'])
        raw_warehouse = get_object_or_404(Warehouse, pk=data['raw_warehouse_id'])
        finished_product = get_object_or_404(Product, pk=data['finished_product_id'])
        finished_warehouse = get_object_or_404(Warehouse, pk=data['finished_warehouse_id'])
        raw_qty = Decimal(str(data['raw_qty']))
        finished_qty = Decimal(str(data['finished_qty']))

        with db_transaction.atomic():
            debit = StockTransaction.objects.create(
                product=raw_product, warehouse=raw_warehouse,
                transaction_type='MFG', quantity=raw_qty,
                note='تصنيع — خصم خامات', unit_price=raw_product.cost_price
            )
            credit = StockTransaction.objects.create(
                product=finished_product, warehouse=finished_warehouse,
                transaction_type='MFG_OUT', quantity=finished_qty,
                note='تصنيع — إضافة منتج نهائي', linked_transaction=debit,
                unit_price=finished_product.cost_price
            )
            debit.linked_transaction = credit
            debit.save(update_fields=['linked_transaction'])

            raw_stock = WarehouseStock.objects.get(product=raw_product, warehouse=raw_warehouse)
            raw_stock.quantity = max(raw_stock.quantity - raw_qty, Decimal('0'))
            raw_stock.save()

            finished_stock, _ = WarehouseStock.objects.get_or_create(
                product=finished_product, warehouse=finished_warehouse,
                defaults={'quantity': Decimal('0')}
            )
            finished_stock.quantity += finished_qty
            finished_stock.save()

            raw_product.calculate_total_stock()
            finished_product.calculate_total_stock()

        return JsonResponse({'success': True, 'message': 'تم تسجيل عملية التصنيع بنجاح'})
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)})


# ══════════════════════════════════════════════
# MODULE 6 — PURCHASE ORDERS
# ══════════════════════════════════════════════

@login_required
@require_permission('products', 'view')
def purchase_order_list(request):
    orders = PurchaseOrder.objects.select_related('supplier', 'destination_warehouse').order_by('-created_at')
    status_filter = request.GET.get('status', '')
    if status_filter:
        orders = orders.filter(status=status_filter)
    supplier_filter = request.GET.get('supplier', '')
    if supplier_filter:
        orders = orders.filter(supplier_id=supplier_filter)
    paginator = Paginator(orders, 20)
    page_obj = paginator.get_page(request.GET.get('page'))
    suppliers = Supplier.objects.filter(is_active=True)
    return render(request, 'products/purchase_order_list.html', {
        'orders': page_obj, 'suppliers': suppliers,
        'status_choices': PurchaseOrder.STATUS_CHOICES,
        'current_status': status_filter, 'title': 'أوامر الشراء',
    })

@login_required
@require_permission('products', 'view')
def purchase_order_create(request):
    if request.method == 'POST':
        form = PurchaseOrderForm(request.POST)
        if form.is_valid():
            po = form.save(commit=False)
            po.created_by = request.user
            po.save()
            # Save line items from JSON
            items_json = request.POST.get('items_json', '[]')
            try:
                items = json.loads(items_json)
                total = Decimal('0')
                for item in items:
                    if not item.get('product_id'):
                        continue
                    qty = Decimal(str(item.get('quantity', 0)))
                    price = Decimal(str(item.get('unit_price', 0)))
                    disc = Decimal(str(item.get('discount', 0)))
                    poi = PurchaseOrderItem.objects.create(
                        purchase_order=po,
                        product_id=item['product_id'],
                        size_id=item.get('size_id') or None,
                        ordered_quantity=qty,
                        unit_price=price,
                        discount=disc,
                    )
                    total += poi.line_total
                po.total_amount = total
                po.save(update_fields=['total_amount'])
            except Exception:
                pass
            messages.success(request, f'تم إنشاء أمر الشراء {po.po_number}')
            return redirect('purchase_order_detail', pk=po.pk)
    else:
        form = PurchaseOrderForm()
    products = Product.objects.filter(is_active=True).values('id', 'name', 'sku', 'cost_price')
    sizes = Size.objects.filter(is_active=True).values('id', 'name')
    return render(request, 'products/purchase_order_form.html', {
        'form': form, 'title': 'إنشاء أمر شراء جديد',
        'products_json': json.dumps(list(products), default=str),
        'sizes_json': json.dumps(list(sizes)),
    })

@login_required
@require_permission('products', 'view')
def purchase_order_detail(request, pk):
    po = get_object_or_404(PurchaseOrder, pk=pk)
    items = po.items.select_related('product', 'size')
    return render(request, 'products/purchase_order_detail.html', {
        'po': po, 'items': items, 'title': f'أمر الشراء {po.po_number}'
    })

@login_required
@require_permission('products', 'view')
@require_POST
def purchase_order_confirm(request, pk):
    po = get_object_or_404(PurchaseOrder, pk=pk)
    if po.status == 'DRAFT':
        po.status = 'CONFIRMED'
        po.save(update_fields=['status'])
        messages.success(request, 'تم تأكيد أمر الشراء')
    return redirect('purchase_order_detail', pk=pk)

@login_required
@require_permission('products', 'view')
@require_POST
def purchase_order_cancel(request, pk):
    po = get_object_or_404(PurchaseOrder, pk=pk)
    if po.status in ('DRAFT', 'CONFIRMED'):
        po.status = 'CANCELLED'
        po.save(update_fields=['status'])
        messages.success(request, 'تم إلغاء أمر الشراء')
    return redirect('purchase_order_detail', pk=pk)

@login_required
@require_permission('products', 'view')
def purchase_order_receive(request, pk):
    po = get_object_or_404(PurchaseOrder, pk=pk)
    if po.status not in ('CONFIRMED', 'PARTIAL'):
        messages.error(request, 'لا يمكن الاستلام بهذه الحالة')
        return redirect('purchase_order_detail', pk=pk)

    if request.method == 'POST':
        try:
            with db_transaction.atomic():
                items_data = json.loads(request.POST.get('items_json', '[]'))
                for item_data in items_data:
                    item = get_object_or_404(PurchaseOrderItem, pk=item_data['id'], purchase_order=po)
                    qty = Decimal(str(item_data.get('received_qty', 0)))
                    if qty <= 0:
                        continue
                    remaining = item.ordered_quantity - item.received_quantity
                    qty = min(qty, remaining)
                    item.received_quantity += qty
                    item.save(update_fields=['received_quantity'])

                    StockTransaction.objects.create(
                        product=item.product,
                        warehouse=po.destination_warehouse,
                        transaction_type='IN', quantity=qty,
                        unit_price=item.unit_price,
                        reference_number=po.po_number,
                        note=f'استلام من أمر شراء {po.po_number}'
                    )
                    stock, _ = WarehouseStock.objects.get_or_create(
                        product=item.product, warehouse=po.destination_warehouse,
                        defaults={'quantity': Decimal('0')}
                    )
                    stock.quantity += qty
                    stock.save()
                    item.product.calculate_total_stock()

                all_items = po.items.all()
                if all(i.is_fully_received for i in all_items):
                    po.status = 'RECEIVED'
                else:
                    po.status = 'PARTIAL'
                po.save(update_fields=['status'])

                PurchaseInvoice.objects.create(
                    supplier=po.supplier,
                    user=request.user,
                    total_amount=po.total_amount,
                    net_amount=po.total_amount,
                    notes=f'من أمر شراء {po.po_number}'
                )
            messages.success(request, 'تم تسجيل الاستلام بنجاح')
        except Exception as e:
            messages.error(request, f'خطأ: {str(e)}')
        return redirect('purchase_order_detail', pk=pk)

    items = po.items.select_related('product', 'size')
    return render(request, 'products/purchase_order_receive.html', {
        'po': po, 'items': items, 'title': f'استلام بضاعة — {po.po_number}'
    })

@login_required
@require_permission('products', 'view')
def purchase_order_print(request, pk):
    po = get_object_or_404(PurchaseOrder, pk=pk)
    sys_settings = SystemSetting.objects.first()
    return render(request, 'products/purchase_order_print.html', {
        'po': po, 'items': po.items.select_related('product', 'size'),
        'sys_settings': sys_settings, 'print_date': timezone.now(),
    })


# ══════════════════════════════════════════════
# MODULE 6 — SUPPLIER ACCOUNT & STATEMENT
# ══════════════════════════════════════════════

@login_required
@require_permission('products', 'view')
def supplier_account(request, pk):
    supplier = get_object_or_404(Supplier, pk=pk)
    date_from = request.GET.get('from', '')
    date_to = request.GET.get('to', '')

    invoices_qs = supplier.invoices.all()
    payments_qs = supplier.payments.all()
    if date_from:
        invoices_qs = invoices_qs.filter(created_at__date__gte=date_from)
        payments_qs = payments_qs.filter(date__date__gte=date_from)
    if date_to:
        invoices_qs = invoices_qs.filter(created_at__date__lte=date_to)
        payments_qs = payments_qs.filter(date__date__lte=date_to)

    entries = []

    # Opening balance row (always shown even if date filter active)
    if supplier.opening_balance and supplier.opening_balance != 0:
        entries.append({
            'date': supplier.created_at if hasattr(supplier, 'created_at') else timezone.now(),
            'ref': 'رصيد افتتاحي',
            'desc': 'رصيد افتتاحي عند بداية التشغيل',
            'debit': supplier.opening_balance if supplier.opening_balance > 0 else Decimal('0'),
            'credit': abs(supplier.opening_balance) if supplier.opening_balance < 0 else Decimal('0'),
            'type': 'opening',
        })

    for inv in invoices_qs:
        entries.append({
            'date': inv.created_at, 'ref': f'فاتورة #{inv.id}',
            'desc': inv.notes or 'فاتورة مشتريات',
            'debit': inv.net_amount, 'credit': Decimal('0'),
            'type': 'invoice',
        })
    for pay in payments_qs:
        entries.append({
            'date': pay.date, 'ref': f'سند #{pay.id}',
            'desc': pay.notes or 'سند دفع',
            'debit': Decimal('0'), 'credit': pay.amount,
            'type': 'payment',
        })
    # Sort but keep opening first
    other = [e for e in entries if e.get('type') != 'opening']
    other.sort(key=lambda x: x['date'])
    opening = [e for e in entries if e.get('type') == 'opening']
    entries = opening + other

    balance = Decimal('0')
    for e in entries:
        balance += e['debit'] - e['credit']
        e['balance'] = balance

    total_debit = sum(e['debit'] for e in entries)
    total_credit = sum(e['credit'] for e in entries)

    return render(request, 'products/supplier_account.html', {
        'supplier': supplier, 'entries': entries,
        'total_debit': total_debit, 'total_credit': total_credit,
        'closing_balance': balance,
        'date_from': date_from, 'date_to': date_to,
        'title': f'حساب المورد — {supplier.name}',
    })

@login_required
@require_permission('products', 'view')
def supplier_statement_pdf(request, pk):
    supplier = get_object_or_404(Supplier, pk=pk)
    date_from = request.GET.get('from', '')
    date_to = request.GET.get('to', '')

    invoices_qs = supplier.invoices.all()
    payments_qs = supplier.payments.all()
    if date_from:
        invoices_qs = invoices_qs.filter(created_at__date__gte=date_from)
        payments_qs = payments_qs.filter(date__date__gte=date_from)
    if date_to:
        invoices_qs = invoices_qs.filter(created_at__date__lte=date_to)
        payments_qs = payments_qs.filter(date__date__lte=date_to)

    entries = []
    for inv in invoices_qs:
        entries.append({'date': inv.created_at, 'ref': f'فاتورة #{inv.id}',
            'desc': inv.notes or 'فاتورة مشتريات', 'debit': inv.net_amount, 'credit': Decimal('0')})
    for pay in payments_qs:
        entries.append({'date': pay.date, 'ref': f'سند #{pay.id}',
            'desc': pay.notes or 'سند دفع', 'debit': Decimal('0'), 'credit': pay.amount})
    entries.sort(key=lambda x: x['date'])

    balance = Decimal('0')
    for e in entries:
        balance += e['debit'] - e['credit']
        e['balance'] = balance

    sys_settings = SystemSetting.objects.first()
    from django.template.loader import render_to_string
    import weasyprint
    html = render_to_string('products/supplier_statement_pdf.html', {
        'supplier': supplier, 'entries': entries,
        'closing_balance': balance, 'sys_settings': sys_settings,
        'date_from': date_from, 'date_to': date_to,
        'print_date': timezone.now(),
    })
    pdf = weasyprint.HTML(string=html, base_url=request.build_absolute_uri('/')).write_pdf()
    response = HttpResponse(pdf, content_type='application/pdf')
    response['Content-Disposition'] = f'inline; filename="supplier_statement_{supplier.id}.pdf"'
    return response

@login_required
@require_permission('products', 'view')
def bulk_edit_products(request):
    """Bulk edit selected products"""
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'POST required'})
    try:
        data = json.loads(request.body)
        ids = data.get('ids', [])
        field = data.get('field', '')
        value = data.get('value')
        allowed_fields = ['category_id', 'is_active', 'supplier_id', 'kind_id']
        if field not in allowed_fields:
            return JsonResponse({'success': False, 'error': 'حقل غير مسموح'})
        if field == 'is_active':
            value = value in (True, 'true', '1', 1)
        count = Product.objects.filter(id__in=ids).update(**{field: value})
        return JsonResponse({'success': True, 'message': f'تم تعديل {count} منتج'})
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)})
