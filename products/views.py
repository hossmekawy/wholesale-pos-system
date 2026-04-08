from django.shortcuts import render, redirect, get_object_or_404
from django.db.models import Sum, Count, F, Q
from django.contrib.auth.decorators import login_required, user_passes_test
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

# --- Helper Function for Permissions ---
def is_manager(user):
    return user.is_superuser or user.groups.filter(name='Managers').exists()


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
@user_passes_test(is_manager)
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
@user_passes_test(is_manager)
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
@user_passes_test(is_manager)
@require_POST
def bulk_price_save_api(request):
    try:
        data = json.loads(request.body)
        items = data.get('items', [])
        
        if not items:
            return JsonResponse({'success': False, 'error': 'لا توجد بيانات للتحديث'})

        with db_transaction.atomic():
            for item in items:
                try:
                    product = Product.objects.get(id=item.get('id'))
                    product.price_retail = float(item.get('price_retail', product.price_retail))
                    product.price_semi_wholesale = float(item.get('price_semi_wholesale', product.price_semi_wholesale))
                    product.price_wholesale = float(item.get('price_wholesale', product.price_wholesale))
                    product.save(update_fields=['price_retail', 'price_semi_wholesale', 'price_wholesale'])
                except (Product.DoesNotExist, ValueError, TypeError):
                    continue # Skip invalid items

        return JsonResponse({'success': True, 'message': f'تم تحديث أسعار {len(items)} منتج بنجاح.'})

    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)})


# ==========================================
# NEW FEATURE 3.5: Bulk Cost Price Management
# ==========================================
@login_required
@user_passes_test(is_manager)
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
@user_passes_test(is_manager)
@require_POST
def bulk_cost_price_save_api(request):
    try:
        data = json.loads(request.body)
        items = data.get('items', [])
        
        if not items:
            return JsonResponse({'success': False, 'error': 'لا توجد بيانات للتحديث'})

        with db_transaction.atomic():
            for item in items:
                try:
                    product = Product.objects.get(id=item.get('id'))
                    new_cost = float(item.get('cost_price', product.cost_price))
                    if new_cost < 0:
                        continue # Skip negative prices
                    product.cost_price = new_cost
                    product.save(update_fields=['cost_price'])
                except (Product.DoesNotExist, ValueError, TypeError):
                    continue # Skip invalid items

        return JsonResponse({'success': True, 'message': f'تم تحديث أسعار التكلفة لـ {len(items)} منتج بنجاح.'})

    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)})


# --- Sold Items List (Dashboard View) ---
@login_required
@user_passes_test(is_manager)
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
@user_passes_test(is_manager)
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
@user_passes_test(is_manager)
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
@user_passes_test(is_manager)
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
@user_passes_test(is_manager)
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
@user_passes_test(is_manager)
def export_products_barcode(request):
    products = get_filtered_products(request)
    return render(request, 'products/print_barcodes.html', {'products': products})

@login_required
@user_passes_test(is_manager)
def download_import_template(request):
    response = HttpResponse(content_type='text/csv; charset=utf-8-sig')
    response['Content-Disposition'] = 'attachment; filename="import_template.csv"'
    response.write('\ufeff'.encode('utf8'))
    writer = csv.writer(response)
    writer.writerow(['SKU (كود المنتج)', 'Name (اسم المنتج)', 'Category (القسم)', 'Wholesale Price (سعر الجملة)', 'Retail Price (سعر القطاعي)', 'Cost Price (سعر التكلفة)'])
    return response

@login_required
@user_passes_test(is_manager)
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
            wholesale = float(row[3]) if len(row) > 3 and row[3] else 0
            retail = float(row[4]) if len(row) > 4 and row[4] else 0
            cost = float(row[5]) if len(row) > 5 and row[5] else 0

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
                wholesale = float(row[3]) if len(row) > 3 and row[3] else 0
                retail = float(row[4]) if len(row) > 4 and row[4] else 0
                cost = float(row[5]) if len(row) > 5 and row[5] else 0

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
@user_passes_test(is_manager)
def product_detail(request, pk):
    product = get_object_or_404(Product, pk=pk)
    stocks = WarehouseStock.objects.filter(product=product)
    return render(request, 'products/product_detail.html', {'product': product, 'stocks': stocks, 'title': product.name})

@login_required
@user_passes_test(is_manager)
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
@user_passes_test(is_manager)
def product_update(request, pk):
    product = get_object_or_404(Product, pk=pk)
    if request.method == 'POST':
        form = ProductForm(request.POST, instance=product)
        if form.is_valid():
            form.save()
            return redirect('product_list')
    else:
        form = ProductForm(instance=product)
    return render(request, 'products/product_form.html', {'form': form, 'title': 'تعديل منتج'})

@login_required
@user_passes_test(is_manager)
def product_delete(request, pk):
    product = get_object_or_404(Product, pk=pk)
    if request.method == 'POST':
        product.delete()
        return redirect('product_list')
    return render(request, 'products/product_confirm_delete.html', {'object': product, 'title': 'حذف منتج'})

# --- Warehouses CRUD ---

@login_required
@user_passes_test(is_manager)
def warehouse_list(request):
    warehouses = Warehouse.objects.all()
    # Calculate total value/items per warehouse for display
    for wh in warehouses:
        wh.total_items = WarehouseStock.objects.filter(warehouse=wh).aggregate(Sum('quantity'))['quantity__sum'] or 0
    
    return render(request, 'products/warehouse_list.html', {'warehouses': warehouses, 'title': 'المخازن'})

@login_required
@user_passes_test(is_manager)
def warehouse_detail(request, pk):
    warehouse = get_object_or_404(Warehouse, pk=pk)
    stocks = WarehouseStock.objects.filter(warehouse=warehouse).select_related('product').order_by('product__name')
    
    # Search functionality within warehouse detail
    search_query = request.GET.get('search', '')
    if search_query:
        stocks = stocks.filter(
            Q(product__name__icontains=search_query) |
            Q(product__sku__icontains=search_query)
        )
        
    return render(request, 'products/warehouse_detail.html', {
        'warehouse': warehouse, 
        'stocks': stocks,
        'title': f'تفاصيل مخزن: {warehouse.name}'
    })

@login_required
@user_passes_test(is_manager)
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
@user_passes_test(is_manager)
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
@user_passes_test(is_manager)
def warehouse_delete(request, pk):
    wh = get_object_or_404(Warehouse, pk=pk)
    if request.method == 'POST':
        wh.delete()
        return redirect('warehouse_list')
    return render(request, 'products/product_confirm_delete.html', {'object': wh, 'title': 'حذف مخزن'})

# --- Stock Transfer (Single - Old View) ---

@login_required
@user_passes_test(is_manager)
def stock_transfer(request):
    if request.method == 'POST':
        form = StockTransferForm(request.POST)
        if form.is_valid():
            from_wh = form.cleaned_data['from_warehouse']
            to_wh = form.cleaned_data['to_warehouse']
            product = form.cleaned_data['product']
            qty = form.cleaned_data['quantity']
            note = form.cleaned_data['note']

            with db_transaction.atomic():
                src_stock = WarehouseStock.objects.get(warehouse=from_wh, product=product)
                src_stock.quantity -= qty
                src_stock.save()

                dest_stock, created = WarehouseStock.objects.get_or_create(warehouse=to_wh, product=product)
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
@user_passes_test(is_manager)
def bulk_transfer_view(request):
    warehouses = Warehouse.objects.filter(is_active=True)
    products = Product.objects.filter(is_active=True).select_related('category')
    return render(request, 'products/bulk_stock_transfer.html', {
        'warehouses': warehouses,
        'products': products,
        'title': 'تحويل مخزون مجمع'
    })

@login_required
@user_passes_test(is_manager)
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
                try:
                    qty = float(item.get('quantity', 0))
                except (ValueError, TypeError):
                    continue
                
                if qty <= 0:
                    continue

                product = Product.objects.get(id=product_id)
                
                # Check Stock
                src_stock = WarehouseStock.objects.filter(warehouse=from_wh, product=product).first()
                current_qty = float(src_stock.quantity) if src_stock else 0.0

                if current_qty < qty:
                    raise ValueError(f"الرصيد غير كافي للصنف {product.name}. المتاح: {current_qty}")

                # Update Stocks
                src_stock.quantity = float(src_stock.quantity) - qty
                src_stock.save()

                dest_stock, _ = WarehouseStock.objects.get_or_create(warehouse=to_wh, product=product)
                dest_stock.quantity = float(dest_stock.quantity) + qty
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

# --- Suppliers CRUD ---
@login_required
@user_passes_test(is_manager)
def supplier_list(request):
    suppliers = Supplier.objects.all()
    return render(request, 'products/supplier_list.html', {'suppliers': suppliers, 'title': 'الموردين'})

@login_required
@user_passes_test(is_manager)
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
@user_passes_test(is_manager)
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
@user_passes_test(is_manager)
def supplier_delete(request, pk):
    supplier = get_object_or_404(Supplier, pk=pk)
    if request.method == 'POST':
        supplier.delete()
        return redirect('supplier_list')
    return render(request, 'products/product_confirm_delete.html', {'object': supplier, 'title': 'حذف مورد'})

# --- Categories CRUD ---
@login_required
@user_passes_test(is_manager)
def category_list(request):
    categories = Category.objects.all().order_by('-created_at')
    return render(request, 'products/category_list.html', {'categories': categories, 'title': 'الأقسام'})

@login_required
@user_passes_test(is_manager)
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
@user_passes_test(is_manager)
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
@user_passes_test(is_manager)
def category_delete(request, pk):
    category = get_object_or_404(Category, pk=pk)
    if request.method == 'POST':
        category.delete()
        return redirect('category_list')
    return render(request, 'products/product_confirm_delete.html', {'object': category, 'title': 'حذف قسم'})

# --- Stock Transactions CRUD ---

@login_required
@user_passes_test(is_manager)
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

    return render(request, 'products/transaction_list.html', {
        'transactions': page_obj, 
        'title': 'سجل حركات المخزن',
        'warehouses': warehouses
    })

@login_required
@user_passes_test(is_manager)
def transaction_create(request):
    if request.method == 'POST':
        form = StockTransactionForm(request.POST)
        if form.is_valid():
            trans = form.save(commit=False)
            
            if trans.warehouse:
                stock, created = WarehouseStock.objects.get_or_create(warehouse=trans.warehouse, product=trans.product)
                if trans.transaction_type in ['IN', 'RET']:
                    stock.quantity += trans.quantity
                elif trans.transaction_type == 'OUT':
                    stock.quantity -= trans.quantity
                stock.save()
            
            trans.save()
            return redirect('transaction_list')
    else:
        form = StockTransactionForm()
        
    products_data = Product.objects.filter(is_active=True).values('id', 'name', 'sku')

    return render(request, 'products/transaction_form.html', {
        'form': form, 
        'title': 'تسجيل حركة مخزنية',
        'products_data': products_data
    })

# --- Bulk Audit System ---

@login_required
@user_passes_test(is_manager)
def bulk_audit_view(request):
    # Fetch all active products
    products = Product.objects.filter(is_active=True).order_by('category', 'name')
    warehouses = Warehouse.objects.filter(is_active=True)
    return render(request, 'products/bulk_audit.html', {'products': products, 'warehouses': warehouses})

@login_required
@user_passes_test(is_manager)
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
@user_passes_test(is_manager)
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
        system_qty = float(wh_stock.quantity)
        actual_qty = float(actual_qty_str)
        
        diff = actual_qty - system_qty

        if abs(diff) > 0.001:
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
                'new_stock': actual_qty,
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
@user_passes_test(is_manager)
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
@user_passes_test(is_manager)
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
        cost_price = float(data.get('cost_price', 0))
        sell_price = float(data.get('sell_price', 0))
        quantity = float(data.get('quantity', 0))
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
@user_passes_test(is_manager)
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
@user_passes_test(is_manager)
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
@user_passes_test(is_manager)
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
        
        shift = DailyShift.objects.filter(employee=request.user, is_closed=False).last()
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