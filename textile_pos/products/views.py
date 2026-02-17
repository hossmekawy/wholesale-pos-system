from django.shortcuts import render, redirect, get_object_or_404
from django.db.models import Sum, Count, F, Q
from django.contrib.auth.decorators import login_required, user_passes_test
from django.http import JsonResponse
from django.views.decorators.http import require_POST
from django.core.paginator import Paginator
from django.db import transaction as db_transaction
import json

from .models import Product, Category, Supplier, StockTransaction, Warehouse, WarehouseStock
from .forms import ProductForm, CategoryForm, StockTransactionForm, SupplierForm, WarehouseForm, StockTransferForm
from settings.models import SystemSetting

# --- Helper Function for Permissions ---
def is_manager(user):
    return user.is_superuser or user.groups.filter(name='Managers').exists()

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

# --- Products CRUD ---
@login_required
@user_passes_test(is_manager)
def product_list(request):
    products = Product.objects.all().order_by('-created_at')
    return render(request, 'products/product_list.html', {'products': products, 'title': 'قائمة المنتجات'})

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
    # Find the last added product to increment its SKU
    last_product = Product.objects.order_by('id').last()
    next_sku = "10001" # Default start
    if last_product and last_product.sku and last_product.sku.isdigit():
        try:
            next_sku = str(int(last_product.sku) + 1)
        except ValueError:
            pass # Keep default if last SKU was text-based

    if request.method == 'POST':
        form = ProductForm(request.POST)
        if form.is_valid():
            product = form.save(commit=False)
            
            # --- 2. Auto-assign SKU if empty ---
            if not product.sku:
                product.sku = next_sku
                # Basic check to avoid duplicates if multiple people add at same time
                while Product.objects.filter(sku=product.sku).exists():
                    try:
                        product.sku = str(int(product.sku) + 1)
                    except ValueError:
                        break # Break to avoid infinite loop if SKU logic changes

            product.save()
            return redirect('product_list')
    else:
        form = ProductForm()
    
    return render(request, 'products/product_form.html', {
        'form': form, 
        'title': 'إضافة منتج جديد', 
        'next_sku': next_sku # Pass this to template for the button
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
    
    # We don't really need next_sku for update, but context safety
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
    return render(request, 'products/warehouse_list.html', {'warehouses': warehouses, 'title': 'المخازن'})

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

# --- Stock Transfer ---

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
                # Deduct from source
                src_stock = WarehouseStock.objects.get(warehouse=from_wh, product=product)
                src_stock.quantity -= qty
                src_stock.save()

                # Add to dest
                dest_stock, created = WarehouseStock.objects.get_or_create(warehouse=to_wh, product=product)
                dest_stock.quantity += qty
                dest_stock.save()

                # Log Transaction (TRN)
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
    products = Product.objects.filter(is_active=True).order_by('category', 'name')
    warehouses = Warehouse.objects.filter(is_active=True)
    return render(request, 'products/bulk_audit.html', {'products': products, 'warehouses': warehouses})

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
            trans_type = 'ADJ'
            trans_type_display = 'IN' if diff > 0 else 'OUT'
            abs_diff = abs(diff)

            StockTransaction.objects.create(
                product=product,
                warehouse=warehouse,
                transaction_type=trans_type_display,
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