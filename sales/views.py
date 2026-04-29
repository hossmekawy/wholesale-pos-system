from django.shortcuts import render, get_object_or_404, redirect
from django.http import JsonResponse, HttpResponse
from django.contrib.auth.decorators import login_required
from django.views.decorators.csrf import csrf_exempt
from django.db import transaction
from django.db.models import Sum, Q, Count
from django.utils import timezone
from django.contrib.auth.models import User
from django.contrib import messages
from decimal import Decimal
import json
from datetime import datetime
from django.template.loader import render_to_string

# --- Models ---
from products.models import Product, Category, StockTransaction, Warehouse, WarehouseStock
from crm.models import Customer
from settings.models import SystemSetting
from .models import Order, OrderItem, Expense, ReturnInvoice, ReturnItem, OtherIncome, CashSettlement, Draft
from .forms import ExpenseForm, OtherIncomeForm, CashSettlementForm
from shipping.models import Shipment 

# --- Financial Integration Imports ---
from .utils import record_sale_transaction, get_active_shift, get_or_create_active_shift
from financial.models import Account, Transaction, DailyShift

# --- Printer Import ---
from .printer_utils import print_html_to_backend

# --- PDF Generation Import (WeasyPrint) ---
# FIXED: Now catches OSError to prevent server crash if GTK is missing
try:
    from weasyprint import HTML, CSS
except (ImportError, OSError):
    HTML = None # Handle gracefully if not installed or libraries missing

# --- Notification Import ---
try:
    from notifications.models import Notification
except ImportError:
    Notification = None

# --- Helper: Arabic Tafqeet (Python Version for PDF & Backend) ---
def tafqeet_ar(number):
    """
    Converts a number to Arabic words (Simple implementation for currency).
    """
    if number == 0: return "صفر"
    
    units = ["", "واحد", "اثنان", "ثلاثة", "أربعة", "خمسة", "ستة", "سبعة", "ثمانية", "تسعة", "عشرة", 
             "أحد عشر", "اثنا عشر", "ثلاثة عشر", "أربعة عشر", "خمسة عشر", "ستة عشر", "سبعة عشر", "ثمانية عشر", "تسعة عشر"]
    tens = ["", "", "عشرون", "ثلاثون", "أربعون", "خمسون", "ستون", "سبعون", "ثمانون", "تسعون"]
    hundreds = ["", "مائة", "مائتان", "ثلاثمائة", "أربعمائة", "خمسمائة", "ستمائة", "سبعمائة", "ثمانمائة", "تسعمائة"]
    
    def convert_group(n):
        if n == 0: return ""
        if n < 20: return units[n]
        if n < 100: return tens[n // 10] + ((" و" + units[n % 10]) if n % 10 != 0 else "")
        if n < 1000: return hundreds[n // 100] + ((" و" + convert_group(n % 100)) if n % 100 != 0 else "")
        return ""

    # Handle float/decimal properly
    val_str = "{:.2f}".format(float(number))
    parts = val_str.split('.')
    whole = int(parts[0])
    decimal = int(parts[1])
    
    result = ""
    
    if whole < 1000:
        result = convert_group(whole)
    elif whole < 1000000:
        th = whole // 1000
        rem = whole % 1000
        if th == 1: th_str = "ألف"
        elif th == 2: th_str = "ألفان"
        elif 3 <= th <= 10: th_str = convert_group(th) + " آلاف"
        else: th_str = convert_group(th) + " ألف"
        result = th_str + ((" و" + convert_group(rem)) if rem != 0 else "")
    elif whole < 1000000000:
        mil = whole // 1000000
        rem = whole % 1000000
        if mil == 1: mil_str = "مليون"
        elif mil == 2: mil_str = "مليونان"
        else: mil_str = convert_group(mil) + " مليون"
        
        # Process remainder (thousands part)
        if rem > 0:
            th = rem // 1000
            rem_units = rem % 1000
            
            th_str = ""
            if th > 0:
                if th == 1: th_str = "ألف"
                elif th == 2: th_str = "ألفان"
                elif 3 <= th <= 10: th_str = convert_group(th) + " آلاف"
                else: th_str = convert_group(th) + " ألف"
            
            unit_str = convert_group(rem_units)
            
            mil_str += (" و" + th_str) if th_str else ""
            mil_str += (" و" + unit_str) if unit_str else ""
            
        result = mil_str
    else:
        result = str(whole) # Fallback for extremely large numbers

    result += " جنيهاً"
    if decimal > 0:
        result += " و " + convert_group(decimal) + " قرشاً"
        
    return result + " لا غير"

@login_required
def pos_view(request):
    """
    Main Point of Sale (POS) View.
    Handles GET for the UI. POST requests for orders are now handled by submit_order_ajax.
    Allows selecting a specific warehouse via 'warehouse_id' GET parameter.
    """
    # GET Request: Render POS UI
    categories = Category.objects.all()
    customers = Customer.objects.all()
    sys_settings = SystemSetting.objects.first()
    
    # --- WAREHOUSE SELECTION LOGIC ---
    # Fetch all active sales point warehouses
    warehouses = Warehouse.objects.filter(is_active=True, is_sales_point=True)
    
    # Determine Active Warehouse
    active_warehouse = None
    warehouse_id = request.GET.get('warehouse_id')
    
    if warehouse_id:
        active_warehouse = warehouses.filter(id=warehouse_id).first()
    
    # Fallback to first available if not selected or invalid
    if not active_warehouse and warehouses.exists():
        active_warehouse = warehouses.first()
    
    products_data = []
    if active_warehouse:
        # Fetch products and annotate with stock from the SELECTED warehouse
        active_products = Product.objects.filter(is_active=True)
        for p in active_products:
            # Get stock for this specific warehouse
            ws = WarehouseStock.objects.filter(product=p, warehouse=active_warehouse).first()
            qty = ws.quantity if ws else 0
            
            # Only show if there is stock in THIS warehouse (or if you want to show all, remove check)
            if qty > 0:
                p.stock_quantity = qty # OVERRIDE the global stock with local stock for the POS display
                products_data.append(p)
    else:
        # Fallback if no warehouse set up yet
        products_data = Product.objects.filter(is_active=True, stock_quantity__gt=0)
    # ---------------------------------

    # Shift Info for POS Header — GLOBAL shift
    current_shift = get_active_shift()
    shift_start_time = None
    shift_invoices_count = 0
    
    if current_shift:
        shift_start_time = current_shift.start_time.isoformat()
        # Count sales transactions in this shift
        shift_invoices_count = Transaction.objects.filter(
            shift=current_shift, 
            transaction_type='SALE'
        ).count()
    
    # --- ORDER EDITING LOGIC ---
    editing_order_data = None
    order_id = request.GET.get('order_id')
    if order_id:
        order = Order.objects.filter(id=order_id).first()
        if order:
            editing_order_data = {
                'id': order.id,
                'customer_id': order.customer.id if order.customer else None,
                'customer_name': f"{order.customer.first_name} {order.customer.last_name}" if order.customer else "عميل نقدي",
                'discount': float(order.discount),
                'discount_type': order.discount_type,
                'delivery_cost': float(order.delivery_cost),
                'notes': order.notes,
                'warehouse_id': order.warehouse.id if order.warehouse else (active_warehouse.id if active_warehouse else None),
                # --- FIX #1: Include payment split so frontend can pre-fill the payment modal ---
                'payment_method': order.payment_method,
                'cash_paid': float(order.cash_paid),
                'wallet_paid': float(order.wallet_paid),
                'instapay_paid': float(order.instapay_paid),
                'received_amount': float(order.received_amount),
                # ----------------------------------------------------------------------------------
                'items': [
                    {
                        'id': item.product.id,
                        'name': item.product.name,
                        'qty': float(item.quantity),
                        'price': float(item.price),
                    } for item in order.items.all()
                ]
            }
    # ---------------------------

    # ALL active products for transfer/movement modals (not filtered by warehouse stock)
    all_active_products = Product.objects.filter(is_active=True).order_by('name')
    # ALL active warehouses for transfer (not just sales points)
    all_warehouses = Warehouse.objects.filter(is_active=True)

    context = {
        'categories': categories,
        'products': products_data,
        'all_products': all_active_products, # For transfer/movement product pickers
        'customers': customers,
        'title': 'نقطة البيع (POS)',
        'sys_settings': sys_settings,
        'current_shift': current_shift,
        'shift_start_time': shift_start_time,
        'shift_invoices_count': shift_invoices_count,
        'warehouses': warehouses, # List of sales-point warehouses for the POS dropdown
        'all_warehouses': all_warehouses, # All active warehouses for transfers
        'active_warehouse': active_warehouse, # The currently selected warehouse
        'editing_order': editing_order_data, # For template logic
        'editing_order_json': json.dumps(editing_order_data),  # json.dumps(None) → "null" (safe JS); never Python None
    }
    return render(request, 'sales/pos.html', context)

@login_required
def pos_mobile(request):
    """
    Mobile-Specific POS View.
    Allows selecting a specific warehouse via 'warehouse_id' GET parameter.
    """
    categories = Category.objects.all()
    customers = Customer.objects.all()
    sys_settings = SystemSetting.objects.first()
    
    # --- WAREHOUSE SELECTION LOGIC ---
    warehouses = Warehouse.objects.filter(is_active=True, is_sales_point=True)
    
    active_warehouse = None
    warehouse_id = request.GET.get('warehouse_id')
    
    if warehouse_id:
        active_warehouse = warehouses.filter(id=warehouse_id).first()
    
    if not active_warehouse and warehouses.exists():
        active_warehouse = warehouses.first()

    products_data = []
    if active_warehouse:
        active_products = Product.objects.filter(is_active=True)
        for p in active_products:
            ws = WarehouseStock.objects.filter(product=p, warehouse=active_warehouse).first()
            qty = ws.quantity if ws else 0
            if qty > 0:
                p.stock_quantity = qty 
                products_data.append(p)
    else:
        products_data = Product.objects.filter(is_active=True, stock_quantity__gt=0)
    # ----------------------------------

    # Simple Shift Check — GLOBAL
    current_shift = get_active_shift()
    
    # ALL active products for transfer/movement modals (not filtered by warehouse stock)
    all_active_products = Product.objects.filter(is_active=True).order_by('name')
    all_warehouses = Warehouse.objects.filter(is_active=True)

    context = {
        'categories': categories,
        'products': products_data,
        'all_products': all_active_products,
        'customers': customers,
        'title': 'موبايل كاشير',
        'sys_settings': sys_settings,
        'current_shift': current_shift,
        'warehouses': warehouses,
        'all_warehouses': all_warehouses,
        'active_warehouse': active_warehouse,
    }
    return render(request, 'sales/pos_mobile.html', context)


def _serialize_cart_items(raw_items):
    serialized_items = []
    for item in raw_items or []:
        product_id = item.get('id') or item.get('product_id')
        if not product_id:
            continue
            
        qty = float(item.get('quantity', 0) or 0)
        if qty.is_integer():
            qty = int(qty)
            
        serialized_items.append({
            'id': int(product_id),
            'name': item.get('name', ''),
            'quantity': qty,
            'price': float(item.get('price', 0) or 0),
            'discount': float(item.get('discount', 0) or 0),
        })
    return serialized_items


@csrf_exempt
@login_required
@transaction.atomic
def save_draft_ajax(request):
    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'message': 'Invalid request method'}, status=405)

    try:
        data = json.loads(request.body or '{}')
        draft_id = data.get('draft_id')
        customer_id = data.get('customer_id')
        warehouse_id = data.get('warehouse_id')
        if not warehouse_id:
            return JsonResponse({'status': 'error', 'message': 'يجب تحديد مخزن المسودة'}, status=400)

        warehouse = Warehouse.objects.filter(id=warehouse_id, is_active=True).first()
        if not warehouse:
            return JsonResponse({'status': 'error', 'message': 'المخزن غير صالح'}, status=400)

        customer = None
        if customer_id:
            customer = Customer.objects.filter(id=customer_id).first()

        cart_data = _serialize_cart_items(data.get('items', []))
        if not cart_data:
            return JsonResponse({'status': 'error', 'message': 'لا يمكن حفظ مسودة فارغة'}, status=400)

        discount = Decimal(str(data.get('discount', 0) or 0))
        delivery_cost = Decimal(str(data.get('delivery_cost', 0) or 0))
        notes = data.get('notes', '')

        if draft_id:
            draft = Draft.objects.filter(id=draft_id, user=request.user, status=Draft.STATUS_OPEN).first()
            if not draft:
                return JsonResponse({'status': 'error', 'message': 'المسودة غير موجودة'}, status=404)
        else:
            draft = Draft(user=request.user)

        draft.customer = customer
        draft.warehouse = warehouse
        draft.cart_data = cart_data
        draft.discount = discount
        draft.delivery_cost = delivery_cost
        draft.notes = notes
        draft.status = Draft.STATUS_OPEN
        draft.save()

        return JsonResponse({
            'status': 'success',
            'message': 'تم حفظ المسودة بنجاح',
            'draft': draft.to_payload(),
            'summary': draft.to_summary(),
        })
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=500)


@login_required
def list_drafts_ajax(request):
    drafts = Draft.objects.filter(user=request.user, status=Draft.STATUS_OPEN).select_related('customer')
    return JsonResponse({'status': 'success', 'drafts': [draft.to_summary() for draft in drafts]})


@login_required
def get_draft_ajax(request, pk):
    draft = get_object_or_404(Draft, id=pk, user=request.user)
    if draft.status != Draft.STATUS_OPEN:
        return JsonResponse({'status': 'error', 'message': 'المسودة غير متاحة'}, status=404)
    return JsonResponse({'status': 'success', 'draft': draft.to_payload()})


@csrf_exempt
@login_required
@transaction.atomic
def delete_draft_ajax(request, pk):
    if request.method not in ['DELETE', 'POST']:
        return JsonResponse({'status': 'error', 'message': 'Invalid request method'}, status=405)
    draft = get_object_or_404(Draft, id=pk, user=request.user, status=Draft.STATUS_OPEN)
    draft.status = Draft.STATUS_CLOSED
    draft.save(update_fields=['status', 'updated_at'])
    return JsonResponse({'status': 'success', 'message': 'تم حذف المسودة'})


@login_required
def draft_invoice_view(request, pk):
    draft = get_object_or_404(Draft.objects.select_related('user', 'customer', 'warehouse'), id=pk, user=request.user)
    if draft.status != Draft.STATUS_OPEN:
        return HttpResponse("Draft not found", status=404)

    style = request.GET.get('style', 'thermal')
    if style not in ['thermal', 'a4', 'a5']:
        style = 'thermal'

    draft_items = []
    for item in draft.cart_data or []:
        qty = Decimal(str(item.get('quantity', 0) or 0))
        price = Decimal(str(item.get('price', 0) or 0))
        discount = Decimal(str(item.get('discount', 0) or 0))
        line_total = (qty * price) - discount
        draft_items.append({
            'name': item.get('name', ''),
            'quantity': qty,
            'price': price,
            'discount': discount,
            'subtotal': line_total if line_total > 0 else Decimal('0'),
        })

    context = {
        'draft': draft,
        'draft_items': draft_items,
        'print_style': style,
        'sys_settings': SystemSetting.objects.first(),
        'is_draft_invoice': True,
        'draft_total': draft.total_amount,
        'draft_subtotal': draft.subtotal_amount,
    }
    if style == 'thermal':
        return render(request, 'sales/draft_invoice.html', context)
    return render(request, 'sales/draft_invoice_a4.html', context)

@csrf_exempt
@login_required
def submit_order_ajax(request):
    """
    API View to handle order submission from POS via AJAX.
    Now supports explicit warehouse selection.
    """
    if request.method == 'POST':
        try:
            data = json.loads(request.body)
            
            # 1. Parse Basic Data
            customer_id = data.get('customer_id')
            cart_items = data.get('items', [])
            discount = Decimal(str(data.get('discount', 0)))
            discount_type = data.get('discount_type', 'fixed')
            delivery_cost = Decimal(str(data.get('delivery_cost', 0)))
            notes = data.get('notes', '')
            
            # 2. Parse Split Payments
            cash_paid = Decimal(str(data.get('cash_paid', 0)))
            wallet_paid = Decimal(str(data.get('wallet_paid', 0)))
            instapay_paid = Decimal(str(data.get('instapay_paid', 0)))
            
            # Total received is the sum of all payments
            received_amount = cash_paid + wallet_paid + instapay_paid
            
            # Determine primary payment method for display purposes
            payment_method = 'custom'
            if wallet_paid == 0 and instapay_paid == 0 and cash_paid > 0:
                payment_method = 'cash'
            elif cash_paid == 0 and instapay_paid == 0 and wallet_paid > 0:
                payment_method = 'wallet'
            elif cash_paid == 0 and wallet_paid == 0 and instapay_paid > 0:
                payment_method = 'instapay'
            
            # Online Order Flag
            is_online = data.get('is_online', False)
            linked_draft_id = data.get('linked_draft_id')
            
            # Customer handling
            customer = None
            if customer_id:
                customer = Customer.objects.filter(id=customer_id).first()

            # --- IDENTIFY WAREHOUSE ---
            # Try to get warehouse_id from the payload
            warehouse_id = data.get('warehouse_id')
            warehouse = None
            
            if warehouse_id:
                 warehouse = Warehouse.objects.filter(id=warehouse_id, is_active=True).first()
            
            # Fallback if not provided (though frontend should provide it)
            if not warehouse:
                warehouse = Warehouse.objects.filter(is_active=True, is_sales_point=True).first()
                
            if not warehouse:
                return JsonResponse({'status': 'error', 'message': 'لا يوجد مخزن بيع محدد أو نشط'})
            # --------------------------

            with transaction.atomic():
                active_shift, _ = get_or_create_active_shift(request.user)
                # Create Order
                order = Order(
                    user=request.user,
                    shift=active_shift,
                    customer=customer,
                    discount=discount,
                    discount_type=discount_type,
                    delivery_cost=delivery_cost,
                    notes=notes,
                    # Payment info
                    payment_method=payment_method,
                    received_amount=received_amount,
                    cash_paid=cash_paid,
                    wallet_paid=wallet_paid,
                    instapay_paid=instapay_paid,
                    is_online_order=is_online,
                    # Tailoring (if any)
                    is_tailoring=data.get('is_tailoring', False),
                    tailoring_type=data.get('tailoring_type', ''),
                    tailoring_cost=Decimal(str(data.get('tailoring_cost', 0))),
                    tailoring_status='pending' if data.get('is_tailoring') else 'delivered'
                )
                order.save()

                subtotal = Decimal(0)
                
                # Process Items
                for item in cart_items:
                    # Handle both 'id' (POS) and 'product_id' (API) keys if mixed usage
                    prod_id = item.get('id') or item.get('product_id')
                    product = Product.objects.get(id=prod_id)
                    qty = Decimal(str(item.get('quantity') or item.get('qty', 1)))
                    price = Decimal(str(item.get('price', 0))) 
                    
                    # --- WAREHOUSE STOCK CHECK ---
                    wh_stock, created = WarehouseStock.objects.get_or_create(warehouse=warehouse, product=product)
                    
                    if wh_stock.quantity < qty:
                        raise Exception(f"الكمية غير متوفرة في {warehouse.name} للصنف: {product.name} (المتاح: {wh_stock.quantity})")
                    
                    # Deduct Stock from Warehouse
                    wh_stock.quantity -= qty
                    wh_stock.save() # This triggers the signal to update Product.stock_quantity (global)
                    # -----------------------------

                    # Create OrderItem
                    OrderItem.objects.create(
                        order=order,
                        product=product,
                        quantity=qty,
                        price=price
                    )
                    
                    # Log Transaction (Linked to Warehouse)
                    StockTransaction.objects.create(
                        product=product,
                        warehouse=warehouse, # LINKED
                        transaction_type='OUT',
                        quantity=qty,
                        unit_price=price,
                        reference_number=str(order.id),
                        note=f"فاتورة مبيعات #{order.id}"
                    )
                    
                    subtotal += qty * price

                # Finalize Order Totals (Recalculate to be safe)
                order.subtotal_amount = subtotal
                order.total_amount = subtotal - discount + delivery_cost + order.tailoring_cost
                
                # Completion Status
                if order.remaining_amount <= 0:
                    order.is_completed = True
                else:
                    order.is_completed = False # Means there is debt/COD
                
                order.save()

                # If it's an online order, automatically create a Shipment record
                if is_online:
                    Shipment.objects.get_or_create(
                        order=order,
                        defaults={
                            'status': 'new',
                            'delivery_type': 'shipping',
                            'shipping_address': customer.address if customer and customer.address else (order.shipping_address or 'عنوان غير مسجل')
                        }
                    )
                
                # --- Financial Integration: Record Sale Transaction ---
                record_sale_transaction(order, request.user)

                # --- Create Notifications ---
                if Notification:
                    # Notify all active users EXCEPT the one who made the invoice
                    recipients = User.objects.filter(is_active=True).exclude(id=request.user.id)
                    notif_title = f"فاتورة جديدة #{order.id}"
                    notif_msg = f"تم إنشاء فاتورة بقيمة {order.total_amount} ج.م بواسطة {request.user.first_name}"
                    notif_link = f"/sales/invoice/{order.id}/" # Matches your invoice URL pattern

                    notifications_to_create = [
                        Notification(
                            recipient=user,
                            title=notif_title,
                            message=notif_msg,
                            link=notif_link,
                            created_by=request.user
                        ) for user in recipients
                    ]
                    Notification.objects.bulk_create(notifications_to_create)
                # ---------------------------------

                # Close linked draft if order was created from it.
                if linked_draft_id:
                    Draft.objects.filter(
                        id=linked_draft_id,
                        user=request.user,
                        status=Draft.STATUS_OPEN
                    ).update(status=Draft.STATUS_CLOSED)

            return JsonResponse({'status': 'success', 'order_id': order.id})

        except Exception as e:
            # Important: Print error to console to debug why order might fail
            print(f"Order Processing Error: {e}")
            return JsonResponse({'status': 'error', 'message': str(e)})
    
    return JsonResponse({'status': 'error', 'message': 'Invalid Request Method'})

@csrf_exempt
@login_required
def create_customer_ajax(request):
    """
    AJAX view to create a new customer directly from POS.
    """
    if request.method == 'POST':
        try:
            data = json.loads(request.body)
            first_name = data.get('first_name')
            last_name = data.get('last_name', '')
            phone = data.get('phone')
            address = data.get('address', '') 
            customer_type = data.get('customer_type', 'retail')

            if not first_name or not phone:
                return JsonResponse({'status': 'error', 'message': 'الاسم ورقم الهاتف مطلوبان'})

            if Customer.objects.filter(phone=phone).exists():
                return JsonResponse({'status': 'error', 'message': 'رقم الهاتف مسجل بالفعل لعميل آخر'})

            customer = Customer.objects.create(
                first_name=first_name,
                last_name=last_name,
                phone=phone,
                address=address, 
                customer_type=customer_type
            )

            return JsonResponse({
                'status': 'success',
                'customer': {
                    'id': customer.id,
                    'name': f"{customer.first_name} {customer.last_name}",
                    'phone': customer.phone,
                    'type': customer.customer_type,
                    'display_type': customer.get_customer_type_display(),
                    'address': customer.address 
                }
            })
        except Exception as e:
            return JsonResponse({'status': 'error', 'message': str(e)})
    
    return JsonResponse({'status': 'error', 'message': 'Invalid request method'})

@csrf_exempt
@login_required
def update_tailoring_status_ajax(request):
    """
    AJAX view to update tailoring status.
    """
    if request.method == 'POST':
        try:
            data = json.loads(request.body)
            order_id = data.get('order_id')
            new_status = data.get('status')
            
            order = Order.objects.get(id=order_id)
            order.tailoring_status = new_status
            order.save()
            
            return JsonResponse({'status': 'success'})
        except Exception as e:
            return JsonResponse({'status': 'error', 'message': str(e)})
    return JsonResponse({'status': 'error', 'message': 'Invalid Method'})

@login_required
def order_list(request):
    orders = Order.objects.all().order_by('-created_at')
    
    # Date Filter
    date_from = request.GET.get('date_from')
    date_to = request.GET.get('date_to')
    if date_from in [None, '', 'None', 'undefined']: date_from = None
    if date_to in [None, '', 'None', 'undefined']: date_to = None

    if date_from:
        orders = orders.filter(created_at__date__gte=date_from)
    if date_to:
        orders = orders.filter(created_at__date__lte=date_to)

    # User Filter
    user_id = request.GET.get('user')
    if user_id:
        orders = orders.filter(user_id=user_id)

    # Search Filter
    q = request.GET.get('q')
    if q:
        orders = orders.filter(
            Q(id__icontains=q) |
            Q(customer__first_name__icontains=q) |
            Q(customer__phone__icontains=q)
        )

    # Stats
    orders_total = orders.aggregate(Sum('total_amount'))['total_amount__sum'] or 0
    orders_collected = orders.aggregate(Sum('received_amount'))['received_amount__sum'] or 0 
    orders_count = orders.count()
    # Calculate debt (madiuniya) here to avoid TemplateSyntaxError in the template
    orders_debt = float(orders_total) - float(orders_collected)

    users = User.objects.all()

    context = {
        'orders': orders,
        'orders_total': orders_total,
        'orders_collected': orders_collected,
        'orders_debt': orders_debt,
        'orders_count': orders_count,
        'users': users,
        'sys_settings': SystemSetting.objects.first(),
        'date_from': date_from,
        'date_to': date_to,
        'user_filter': user_id,
        'search_query': q,
    }
    return render(request, 'sales/order_list.html', context)


@login_required
def order_report(request):
    orders = Order.objects.all().order_by('-created_at')
    
    date_from = request.GET.get('date_from')
    date_to = request.GET.get('date_to')
    if date_from in [None, '', 'None', 'undefined']: date_from = None
    if date_to in [None, '', 'None', 'undefined']: date_to = None

    if date_from: orders = orders.filter(created_at__date__gte=date_from)
    if date_to: orders = orders.filter(created_at__date__lte=date_to)
    
    user_id = request.GET.get('user')
    if user_id: orders = orders.filter(user_id=user_id)

    total_sales = orders.aggregate(Sum('total_amount'))['total_amount__sum'] or 0
    
    context = {
        'orders': orders,
        'total_sales': total_sales,
        'date_from': date_from,
        'date_to': date_to,
        'sys_settings': SystemSetting.objects.first()
    }
    return render(request, 'sales/order_report.html', context)

@login_required
def order_invoice(request, pk):
    """
    Renders invoice. Switches template based on 'style' param (thermal, a4, a5).
    """
    order = get_object_or_404(Order, pk=pk)
    sys_settings = SystemSetting.objects.first()
    
    # Get print style (thermal, a4, a5)
    print_style = request.GET.get('style', 'thermal')
    
    # Calculate Arabic text for the browser view too
    arabic_total_text = tafqeet_ar(order.total_amount)

    context = {
        'order': order,
        'sys_settings': sys_settings,
        'print_style': print_style,
        'arabic_total_text': arabic_total_text
    }
    
    # Route to new template for A4/A5
    if print_style in ['a4', 'a5']:
        return render(request, 'sales/invoice_a4.html', context)
    else:
        # Default/Thermal
        return render(request, 'sales/invoice.html', context)

@login_required
def factory_list(request):
    orders = Order.objects.filter(is_tailoring=True).order_by('-created_at')
    
    status = request.GET.get('status')
    if status:
        orders = orders.filter(tailoring_status=status)
        
    context = {
        'orders': orders,
        'status_choices': Order.TAILORING_STATUS_CHOICES
    }
    return render(request, 'sales/factory_list.html', context)

@login_required
def factory_invoice(request, pk):
    order = get_object_or_404(Order, pk=pk)
    sys_settings = SystemSetting.objects.first()
    return render(request, 'sales/factory_invoice.html', {'order': order, 'sys_settings': sys_settings})

# --- NEW: AJAX Endpoint to fetch Order Details for Refund ---
@login_required
def get_order_details_ajax(request):
    """
    Fetch order items to populate the Refund Form.
    """
    order_id = request.GET.get('id')
    if not order_id:
        return JsonResponse({'status': 'error', 'message': 'رقم الفاتورة مطلوب'})
    
    order = Order.objects.filter(id=order_id).first()
    if not order:
        return JsonResponse({'status': 'error', 'message': 'الفاتورة غير موجودة'})

    items = []
    for item in order.items.all():
        items.append({
            'product_id': item.product.id,
            'name': item.product.name,
            'qty': item.quantity,
            'price': item.price, # Original selling price
            'max_qty': item.quantity # To validate on frontend
        })
    
    customer_name = f"{order.customer.first_name} {order.customer.last_name}" if order.customer else "عميل نقدي"
    
    return JsonResponse({
        'status': 'success',
        'items': items,
        'customer_name': customer_name,
        'customer_id': order.customer.id if order.customer else None
    })

@login_required
def refund_view(request):
    """
    Robust Refund View:
    1. Handles JSON data from the modern frontend.
    2. Validates Invoice ID.
    3. Restocks Warehouse (Specific or Main).
    4. Records Financial Expense.
    """
    if request.method == 'POST':
        try:
            # 1. Parse Data
            # The frontend now sends a JSON string in 'refund_items'
            refund_items_json = request.POST.get('refund_items')
            invoice_id = request.POST.get('invoice_id')
            reason = request.POST.get('reason', '')
            customer_id = request.POST.get('customer')
            
            # --- WAREHOUSE SELECTION FOR REFUND ---
            warehouse_id = request.POST.get('warehouse_id')
            warehouse = None
            if warehouse_id:
                warehouse = Warehouse.objects.filter(id=warehouse_id, is_active=True).first()
            if not warehouse:
                warehouse = Warehouse.objects.filter(is_active=True, is_sales_point=True).first()
            # --------------------------------------

            if not refund_items_json:
                messages.error(request, "لم يتم اختيار منتجات للاسترجاع")
                return redirect('refund_view')
            
            refund_items = json.loads(refund_items_json)
            
            with transaction.atomic():
                original_order = None
                customer = None
                
                # Try to link to Original Order
                if invoice_id:
                    original_order = Order.objects.filter(id=invoice_id).first()
                    if original_order:
                        customer = original_order.customer
                
                # If no order customer, try manual customer selection
                if not customer and customer_id:
                    customer = Customer.objects.filter(id=customer_id).first()

                # 3. Create Return Invoice Record
                return_invoice = ReturnInvoice.objects.create(
                    original_order=original_order,
                    customer=customer,
                    user=request.user,
                    reason=reason
                )

                total_refund = Decimal(0)

                # 4. Process Each Returned Item
                for item in refund_items:
                    product_id = item.get('product_id')
                    qty = Decimal(str(item.get('quantity', 0)))
                    price = Decimal(str(item.get('price', 0))) # Refund price

                    if qty > 0:
                        product = Product.objects.get(id=product_id)
                        
                        # A. Restock to Warehouse
                        if warehouse:
                            ws, _ = WarehouseStock.objects.get_or_create(warehouse=warehouse, product=product)
                            ws.quantity += qty
                            ws.save()
                        
                        # B. Log Stock Transaction
                        StockTransaction.objects.create(
                            product=product,
                            warehouse=warehouse,
                            transaction_type='RET',
                            quantity=qty,
                            note=f"مرتجع فاتورة #{original_order.id if original_order else 'عام'} - {return_invoice.id} (إلى {warehouse.name if warehouse else 'عام'})"
                        )

                        # C. Save Return Item Details
                        ReturnItem.objects.create(
                            return_invoice=return_invoice,
                            product=product,
                            quantity=qty,
                            refund_price=price
                        )
                        
                        total_refund += qty * price
                
                return_invoice.total_refund_amount = total_refund
                return_invoice.save()

                # 5. Financial Transaction (Deduct from Drawer)
                if total_refund > 0:
                    try:
                        account = Account.objects.filter(account_type='CASH_DRAWER').first()
                        if account:
                            current_shift = get_active_shift()
                            Transaction.objects.create(
                                shift=current_shift,
                                account=account,
                                transaction_type='REFUND',  # FIX #7: use REFUND not EXPENSE
                                amount=total_refund,
                                description=f"مرتجع فاتورة #{return_invoice.id} (أصل: {invoice_id or 'بدون'})",
                                created_by=request.user
                            )
                    except Exception as e:
                        print(f"Error creating financial transaction for refund: {e}")

            messages.success(request, f"تم تسجيل المرتجع بنجاح برقم #{return_invoice.id}")
            return redirect('refund_view')

        except Exception as e:
            messages.error(request, f"حدث خطأ أثناء حفظ المرتجع: {str(e)}")
            return redirect('refund_view')

    # GET Request
    # Fetch warehouses for the refund form dropdown
    warehouses = Warehouse.objects.filter(is_active=True, is_sales_point=True)
    
    context = {
        'customers': Customer.objects.all(),
        'products': Product.objects.filter(is_active=True),
        'sys_settings': SystemSetting.objects.first(),
        'title': 'تسجيل مرتجع',
        'warehouses': warehouses
    }
    return render(request, 'sales/refund_form.html', context)

@login_required
def expense_list(request):
    expenses = Expense.objects.all().order_by('-date')
    if request.method == 'POST':
        form = ExpenseForm(request.POST)
        if form.is_valid():
            exp = form.save(commit=False)
            exp.user = request.user
            exp.save()
            
            # --- Financial Integration: Record Expense Transaction ---
            try:
                # Deduct from Cash Drawer (Or select account?) 
                # Ideally expense form should let you pick account, but for now default to CASH_DRAWER to fix "0 balance"
                account, _ = Account.objects.get_or_create(
                    account_type='CASH_DRAWER', 
                    defaults={'name': 'درج الكاشير', 'balance': 0}
                )
                
                current_shift = get_active_shift()  # FIX #4: global shift
                Transaction.objects.create(
                    shift=current_shift,
                    account=account,
                    transaction_type='EXPENSE',
                    amount=exp.amount,
                    description=f"مصروف: {exp.description or exp.category}",
                    created_by=request.user
                )
            except Exception as e:
                print(f"Error creating financial transaction for expense: {e}")

            return redirect('expense_list')
    else:
        form = ExpenseForm()
    
    return render(request, 'sales/expense_list.html', {'expenses': expenses, 'form': form})

@login_required
def expense_invoice(request, pk):
    expense = get_object_or_404(Expense, pk=pk)
    sys_settings = SystemSetting.objects.first()
    return render(request, 'sales/expense_invoice.html', {'expense': expense, 'sys_settings': sys_settings})

# --- Helper for Financials ---
def calculate_system_cash():
    """
    Calculates expected cash in drawer based on:
    + Cash Sales (from cash_paid or old orders)
    + Other Income
    - Expenses
    - Returns
    """
    # 1. Sales Cash
    sales_cash = Order.objects.aggregate(Sum('cash_paid'))['cash_paid__sum'] or 0
    
    # 2. Other Income
    other_income = OtherIncome.objects.aggregate(Sum('amount'))['amount__sum'] or 0
    
    # 3. Expenses
    expenses = Expense.objects.aggregate(Sum('amount'))['amount__sum'] or 0
    
    # 4. Returns
    returns = ReturnInvoice.objects.aggregate(Sum('total_refund_amount'))['total_refund_amount__sum'] or 0
    
    return (sales_cash + other_income) - (expenses + returns)

@login_required
def financial_statement(request):
    date_from = request.GET.get('date_from')
    date_to = request.GET.get('date_to')
    
    orders = Order.objects.all()
    expenses = Expense.objects.all()
    returns = ReturnInvoice.objects.all()
    other_incomes = OtherIncome.objects.all()
    settlements = CashSettlement.objects.all().order_by('-date')

    if date_from:
        orders = orders.filter(created_at__date__gte=date_from)
        expenses = expenses.filter(date__gte=date_from)
        returns = returns.filter(created_at__date__gte=date_from)
        other_incomes = other_incomes.filter(date__gte=date_from)
    
    if date_to:
        orders = orders.filter(created_at__date__lte=date_to)
        expenses = expenses.filter(date__lte=date_to)
        returns = returns.filter(created_at__date__lte=date_to)
        other_incomes = other_incomes.filter(date__lte=date_to)
        
    # Summaries
    total_income_sales = orders.aggregate(Sum('total_amount'))['total_amount__sum'] or 0
    total_other_income = other_incomes.aggregate(Sum('amount'))['amount__sum'] or 0
    
    total_expenses = expenses.aggregate(Sum('amount'))['amount__sum'] or 0
    total_returns = returns.aggregate(Sum('total_refund_amount'))['total_refund_amount__sum'] or 0
    
    net_profit = (total_income_sales + total_other_income) - (total_expenses + total_returns)
    
    # Current Drawer Status
    current_drawer_balance = calculate_system_cash()

    # Handle Forms
    if request.method == 'POST':
        if 'add_income' in request.POST:
            inc_form = OtherIncomeForm(request.POST)
            if inc_form.is_valid():
                inc = inc_form.save(commit=False)
                inc.user = request.user
                inc.save()
                
                # --- Financial Integration: Record Other Income ---
                try:
                    account, _ = Account.objects.get_or_create(
                        account_type='CASH_DRAWER', 
                        defaults={'name': 'درج الكاشير', 'balance': 0}
                    )
                    
                    current_shift = get_active_shift()  # FIX #4: global shift
                    Transaction.objects.create(
                        shift=current_shift,
                        account=account,
                        transaction_type='INCOME',
                        amount=inc.amount,
                        description=f"إيراد آخر: {inc.title}", # Corrected from .source to .title based on likely model field, or generic fallback
                        created_by=request.user
                    )
                except Exception as e:
                    print(f"Error creating financial transaction for income: {e}")

                return redirect('financial_statement')
        
        elif 'settle_cash' in request.POST:
            set_form = CashSettlementForm(request.POST)
            if set_form.is_valid():
                settle = set_form.save(commit=False)
                settle.user = request.user
                settle.expected_cash = current_drawer_balance
                settle.difference = settle.actual_cash - settle.expected_cash
                settle.save()
                return redirect('financial_statement')

    else:
        inc_form = OtherIncomeForm()
        set_form = CashSettlementForm()

    context = {
        'total_income_sales': total_income_sales,
        'total_other_income': total_other_income,
        'total_expenses': total_expenses,
        'total_returns': total_returns,
        'net_profit': net_profit,
        'current_drawer_balance': current_drawer_balance,
        
        'other_incomes': other_incomes,
        'settlements': settlements,
        
        'inc_form': inc_form,
        'set_form': set_form,
        
        'date_from': date_from,
        'date_to': date_to
    }
    return render(request, 'sales/financial_statement.html', context)

# --- NEW DIRECT PRINT VIEW ---
@login_required
def print_receipt_backend(request, pk):
    """
    Generates the invoice HTML internally and sends it to the server's connected printer.
    Now correctly passes base_url to fix CSS/Image loading issues.
    """
    try:
        order = get_object_or_404(Order, pk=pk)
        sys_settings = SystemSetting.objects.first()
        
        if not sys_settings or not sys_settings.printer_name:
            return JsonResponse({'status': 'error', 'message': 'لم يتم تحديد طابعة في الإعدادات'})

        # Render the invoice template to a string
        # Ensure 'print_mode' is True to hide buttons or adjust styles for the physical receipt
        html_content = render_to_string('sales/invoice.html', {
            'order': order,
            'sys_settings': sys_settings,
            'print_mode': True 
        }, request=request)

        # CRITICAL: This gets the full root URL of your site (e.g., http://127.0.0.1:8000/)
        # This allows WeasyPrint to resolve /static/css/style.css to a full absolute path.
        base_url = request.build_absolute_uri('/')

        # Send to printer
        success, message = print_html_to_backend(html_content, sys_settings.printer_name, base_url=base_url)

        if success:
            return JsonResponse({'status': 'success', 'message': message})
        else:
            return JsonResponse({'status': 'error', 'message': message})

    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)})

# --- NEW: PDF DOWNLOAD VIEW (Using WeasyPrint) ---
@login_required
def download_invoice_pdf(request, pk):
    """
    Generates a PDF download for the invoice using WeasyPrint.
    Usage: /sales/invoice/pdf/<pk>/?size=a4 (or a5)
    """
    if not HTML:
        return HttpResponse("WeasyPrint library is not installed on the server.", status=500)

    order = get_object_or_404(Order, pk=pk)
    sys_settings = SystemSetting.objects.first()
    size = request.GET.get('size', 'a4') # Default to A4
    
    # Convert numbers to Arabic words in Python
    arabic_total_text = tafqeet_ar(order.total_amount)
    
    context = {
        'order': order,
        'sys_settings': sys_settings,
        'print_style': size, # 'a4' or 'a5'
        'arabic_total_text': arabic_total_text,
        'is_pdf': True, # Flag to trigger PDF-specific CSS
    }
    
    # Render HTML content using the A4/A5 template
    html_string = render_to_string('sales/invoice_a4.html', context, request=request)
    
    # Create PDF
    # base_url is needed for WeasyPrint to find images and fonts (uses request to get domain)
    html = HTML(string=html_string, base_url=request.build_absolute_uri('/'))
    
    # Generate PDF bytes
    pdf_file = html.write_pdf()
    
    # Return as download
    response = HttpResponse(pdf_file, content_type='application/pdf')
    filename = f"Invoice_{order.id}_{size.upper()}.pdf"
    response['Content-Disposition'] = f'inline; filename="{filename}"' # 'inline' opens in browser, 'attachment' downloads
    return response
@csrf_exempt
@login_required
def delete_order_ajax(request):
    """
    API View to handle order deletion.
    Reverses stock, financials, and logs the action.
    """
    if request.method == 'POST':
        try:
            data = json.loads(request.body)
            order_id = data.get('order_id')
            reason = data.get('reason')
            
            if not reason:
                return JsonResponse({'status': 'error', 'message': 'يجب ذكر سبب الحذف'})
            
            order = get_object_or_404(Order, id=order_id)
            
            with transaction.atomic():
                # 1. Identify Warehouse for Stock Reversal
                warehouse = order.warehouse
                if not warehouse:
                     from products.models import StockTransaction
                     st = StockTransaction.objects.filter(note__icontains=f"#{order.id}").first()
                     if st:
                         warehouse = st.warehouse
                
                if not warehouse:
                    from products.models import Warehouse
                    warehouse = Warehouse.objects.filter(is_active=True, is_sales_point=True).first()
                
                # 2. Reverse Stock
                from products.models import WarehouseStock, StockTransaction
                for item in order.items.all():
                    ws, _ = WarehouseStock.objects.get_or_create(warehouse=warehouse, product=item.product)
                    ws.quantity += item.quantity
                    ws.save()
                    
                    # Delete the original `OUT` transaction so it doesn't show in the sold items list
                    StockTransaction.objects.filter(
                        product=item.product,
                        transaction_type='OUT',
                        note__icontains=f"#{order.id}"
                    ).delete()
                    
                    StockTransaction.objects.create(
                        product=item.product,
                        warehouse=warehouse,
                        transaction_type='RET',
                        quantity=item.quantity,
                        reference_number=str(order.id),
                        note=f"إلغاء فاتورة مبيعات #{order.id} - السبب: {reason}"
                    )
                
                # 3. Reverse Financials
                from .utils import reverse_order_financials
                reverse_order_financials(order, request.user, reason)
                
                # 4. Create Audit Log
                try:
                    from accounts.models import UserActivityLog
                    UserActivityLog.objects.create(
                        user=request.user,
                        action_type='DELETE',
                        module='sales',
                        description=f"حذف فاتورة مبيعات #{order.id} - السبب: {reason}",
                        before_data={
                            'order_id': order.id,
                            'total': float(order.total_amount),
                            'customer': str(order.customer),
                            'items': [{'p': i.product.name, 'q': float(i.quantity)} for i in order.items.all()]
                        }
                    )
                except Exception:
                    pass # Audit log failure shouldn't block deletion
                
                # 5. Notify Superusers
                try:
                    from django.contrib.auth.models import User
                    from notifications.models import Notification
                    superusers = User.objects.filter(is_superuser=True)
                    for su in superusers:
                        Notification.objects.create(
                            recipient=su,
                            title="حذف فاتورة مبيعات",
                            message=f"قام {request.user.first_name} بحذف الفاتورة #{order.id}. السبب: {reason}",
                            created_by=request.user
                        )
                except Exception:
                    pass
                
                # 5b. Send Email Alert
                try:
                    from .email_utils import send_alert_email
                    from django.template.loader import render_to_string
                    from django.utils.timezone import localtime
                    html_body = render_to_string('emails/order_edited.html', {
                        'action': 'DELETE',
                        'order_id': order.id,
                        'customer_name': order.customer.name if order.customer else 'عميل نقدي',
                        'user_name': request.user.get_full_name() or request.user.username,
                        'timestamp': localtime().strftime('%Y-%m-%d %H:%M:%S'),
                        'reason': reason,
                        'total': float(order.total_amount),
                        'items': [{'p': i.product.name, 'q': float(i.quantity)} for i in order.items.all()]
                    })
                    send_alert_email(f"تنبيه حذف فاتورة #{order.id}", html_body)
                except Exception:
                    pass
                
                
                # 6. Delete Order
                order.delete()
                
            return JsonResponse({'status': 'success', 'message': 'تم حذف الفاتورة وعكس الحركات المالية والكميات'})
        except Exception as e:
            return JsonResponse({'status': 'error', 'message': str(e)})
    
    return JsonResponse({'status': 'error', 'message': 'Invalid Request Method'})

@login_required
@transaction.atomic
def edit_order_ajax(request):
    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'message': 'Invalid Method'}, status=400)
    
    try:
        data = json.loads(request.body)
        order_id = data.get('order_id')
        if not order_id:
             return JsonResponse({'status': 'error', 'message': 'Order ID missing'}, status=400)
             
        order = Order.objects.select_for_update().get(id=order_id)
        
        # 1. Financial Reversal (Silently revert and destroy old duplicated logs)
        from .utils import record_sale_transaction
        from financial.models import Account, Transaction
        from django.db.models import F, Q

        # FIX #3: Restrict deletion to SALE-type transactions only, and use both
        # description formats to handle legacy orders as well.
        old_trans = Transaction.objects.filter(
            Q(description__contains=f"أوردر رقم #{order.id}") |
            Q(description__contains=f"مبيعات أوردر رقم #{order.id}")
        ).filter(transaction_type='SALE')

        for t in old_trans:
            # SALE transactions increased account balances — reverse them.
            Account.objects.filter(pk=t.account_id).update(balance=F('balance') - t.amount)
            t.delete()
        
        # 2. Stock Restoration
        # Use the order's warehouse or primary warehouse
        old_warehouse = order.warehouse or Warehouse.objects.filter(is_sales_point=True).first()
        for item in order.items.all():
            ws, _ = WarehouseStock.objects.get_or_create(product=item.product, warehouse=old_warehouse)
            ws.quantity += item.quantity
            ws.save()

        # Delete old StockTransactions (OUT & RET) linked to this order to avoid duplication
        StockTransaction.objects.filter(
            transaction_type__in=['OUT', 'RET'],
            reference_number=str(order.id)
        ).delete()
        # 3. Clear Old Items
        order.items.all().delete()
        
        # 4. Update Order Metadata
        customer_id = data.get('customer_id')
        if customer_id:
            order.customer = Customer.objects.get(id=customer_id)
        else:
            order.customer = None
            
        order.discount = Decimal(str(data.get('discount', 0)))
        order.discount_type = data.get('discount_type', 'fixed')
        order.delivery_cost = Decimal(str(data.get('delivery_cost', 0)))
        order.notes = data.get('notes', '')
        order.is_online = data.get('is_online', False)
        
        # Update Payment Fields
        order.cash_paid = Decimal(str(data.get('cash_paid', 0)))
        order.wallet_paid = Decimal(str(data.get('wallet_paid', 0)))
        order.instapay_paid = Decimal(str(data.get('instapay_paid', 0)))

        # FIX #2: Derive and set payment_method based on new split amounts.
        # This ensures record_sale_transaction's fallback path never fires with
        # a stale payment_method value.
        if order.wallet_paid == 0 and order.instapay_paid == 0 and order.cash_paid > 0:
            order.payment_method = 'cash'
        elif order.cash_paid == 0 and order.instapay_paid == 0 and order.wallet_paid > 0:
            order.payment_method = 'wallet'
        elif order.cash_paid == 0 and order.wallet_paid == 0 and order.instapay_paid > 0:
            order.payment_method = 'instapay'
        else:
            order.payment_method = 'custom'
        
        new_wh_id = data.get('warehouse_id')
        if new_wh_id:
            order.warehouse = Warehouse.objects.get(id=new_wh_id)
        
        # 5. Process New Items & Deduct Stock
        total_amount = Decimal('0')
        new_items = data.get('items', [])
        for it in new_items:
            product = Product.objects.get(id=it['id'])
            qty = Decimal(str(it['quantity']))
            price = Decimal(str(it['price']))
            
            OrderItem.objects.create(
                order=order,
                product=product,
                quantity=qty,
                price=price
            )
            total_amount += (qty * price)
            
            # Deduct from (potentially new) warehouse
            new_wh = order.warehouse or old_warehouse
            ws, _ = WarehouseStock.objects.get_or_create(product=product, warehouse=new_wh)
            ws.quantity -= qty
            ws.save()
            StockTransaction.objects.create(
                product=product,
                warehouse=new_wh,
                transaction_type='OUT',
                quantity=qty,
                reference_number=str(order.id),
                note=f"تخصيم تعديل فاتورة #{order.id}"
            )
            
        order.subtotal_amount = total_amount
        final_total = total_amount - order.discount + order.delivery_cost
        if final_total < Decimal('0'):
            final_total = Decimal('0')
        order.total_amount = final_total
        order.received_amount = order.cash_paid + order.wallet_paid + order.instapay_paid
        order.save()

        linked_draft_id = data.get('linked_draft_id')
        if linked_draft_id:
            Draft.objects.filter(
                id=linked_draft_id,
                user=request.user,
                status=Draft.STATUS_OPEN
            ).update(status=Draft.STATUS_CLOSED)
        
        # 6. Record New Financials
        record_sale_transaction(order, request.user)
        
        # 7. Log Activity
        try:
            from accounts.models import UserActivityLog
            UserActivityLog.objects.create(
                user=request.user,
                action_type='UPDATE',
                module='sales',
                description=f"تعديل الفاتورة #{order.id} - الإجمالي الجديد: {total_amount}",
                after_data={
                    'order_id': order.id,
                    'total': float(total_amount),
                    'items': [{'p': it['name'], 'q': float(it['quantity'])} for it in new_items]
                }
            )
        except Exception:
            pass
        
        # 8. Notify Superusers
        try:
            from django.contrib.auth.models import User
            from notifications.models import Notification
            superusers = User.objects.filter(is_superuser=True)
            for su in superusers:
                Notification.objects.create(
                    recipient=su,
                    title="تعديل فاتورة مبيعات",
                    message=f"قام {request.user.first_name} بتعديل الفاتورة #{order.id}. الإجمالي الجديد: {total_amount}",
                    created_by=request.user
                )
        except Exception:
            pass

        # 8b. Send Email Alert
        try:
            from .email_utils import send_alert_email
            from django.template.loader import render_to_string
            from django.utils.timezone import localtime
            html_body = render_to_string('emails/order_edited.html', {
                'action': 'EDIT',
                'order_id': order.id,
                'customer_name': order.customer.name if order.customer else 'عميل نقدي',
                'user_name': request.user.get_full_name() or request.user.username,
                'timestamp': localtime().strftime('%Y-%m-%d %H:%M:%S'),
                'total': float(total_amount),
                'items': [{'p': it['name'], 'q': float(it['quantity'])} for it in new_items]
            })
            send_alert_email(f"تنبيه تعديل فاتورة #{order.id}", html_body)
        except Exception:
            pass
        
        return JsonResponse({'status': 'success', 'message': 'تم تحديث الفاتورة بنجاح', 'order_id': order.id})
        
    except Order.DoesNotExist:
        return JsonResponse({'status': 'error', 'message': 'الفاتورة غير موجودة'}, status=404)
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': f"خطأ: {str(e)}"}, status=500)
