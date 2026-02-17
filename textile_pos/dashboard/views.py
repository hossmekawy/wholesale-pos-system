from django.shortcuts import render, resolve_url
from django.db.models import Sum, F, Q, DecimalField, Value
from django.db.models.functions import Coalesce
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth.models import User
from products.models import Product, Supplier, StockTransaction
from django.utils import timezone
from datetime import datetime, timedelta
import json

# --- Helper Function for Permissions ---
def is_manager(user):
    return user.is_superuser or user.groups.filter(name='Managers').exists()

@login_required
@user_passes_test(is_manager)
def dashboard(request):
    # --- Date Filters ---
    date_from = request.GET.get('date_from')
    date_to = request.GET.get('date_to')

    # Base Filter for Sales Queries (Global Stats)
    sales_filter = Q(transaction_type='OUT')
    if date_from:
        sales_filter &= Q(created_at__date__gte=date_from)
    if date_to:
        sales_filter &= Q(created_at__date__lte=date_to)

    # 1. Basic Counters (Current System Status - Not Filtered by Date)
    total_products = Product.objects.count()
    total_suppliers = Supplier.objects.count()
    low_stock_count = Product.objects.filter(stock_quantity__lte=F('low_stock_threshold')).count()
    total_users = User.objects.count()
    
    stock_value = Product.objects.aggregate(
        total_value=Sum(F('stock_quantity') * F('cost_price'))
    )['total_value'] or 0

    # 2. Sales Stats (Filtered by Date)
    sales_qs = StockTransaction.objects.filter(sales_filter)
    total_sales_ops = sales_qs.count()
    total_items_sold = sales_qs.aggregate(total=Sum('quantity'))['total'] or 0
    
    revenue = 0
    for sale in sales_qs:
        revenue += sale.total_price

    # Recent Transactions (Filtered by Date if provided, else last 5)
    recent_qs = StockTransaction.objects.select_related('product').order_by('-created_at')
    
    if date_from or date_to:
        # If filtering, show transactions matching the date filter (Global IN/OUT/RET)
        general_filter = Q()
        if date_from: general_filter &= Q(created_at__date__gte=date_from)
        if date_to: general_filter &= Q(created_at__date__lte=date_to)
        recent_transactions = recent_qs.filter(general_filter)[:50] # Show more if filtering
    else:
        recent_transactions = recent_qs[:5]

    # 3. Product Analytics for Swipe Widget (Filtered by Date)
    # Annotation Filter for Product Sales
    annotation_filter = Q(transactions__transaction_type='OUT')
    if date_from:
        annotation_filter &= Q(transactions__created_at__date__gte=date_from)
    if date_to:
        annotation_filter &= Q(transactions__created_at__date__lte=date_to)

    products_qs = Product.objects.annotate(
        total_sold=Coalesce(
            Sum('transactions__quantity', filter=annotation_filter), 
            Value(0, output_field=DecimalField())
        ),
        total_revenue_val=Coalesce(
            Sum(
                (F('transactions__quantity') * F('transactions__unit_price')) - F('transactions__discount'),
                filter=annotation_filter,
                output_field=DecimalField()
            ), 
            Value(0, output_field=DecimalField())
        )
    ).order_by('-total_sold')

    # Prepare History Data for Sparklines
    # Logic: Show breakdown of the last 7 days ending at 'date_to' (if provided) or Today.
    end_date = timezone.now().date()
    if date_to:
        try:
            end_date = datetime.strptime(date_to, '%Y-%m-%d').date()
        except ValueError:
            pass
            
    start_date = end_date - timedelta(days=6) # 7 days window
    
    # Fetch history data
    history_data = StockTransaction.objects.filter(
        transaction_type='OUT', 
        created_at__date__range=[start_date, end_date]
    ).values('product_id', 'created_at__date', 'quantity')

    sales_map = {}
    for item in history_data:
        pid = item['product_id']
        d_str = item['created_at__date'].strftime('%Y-%m-%d')
        if pid not in sales_map:
            sales_map[pid] = {}
        sales_map[pid][d_str] = sales_map[pid].get(d_str, 0) + float(item['quantity'])

    # Build JSON
    products_widget_data = []
    
    # Date labels for the graph
    date_labels = []
    for i in range(7):
        d = (end_date - timedelta(days=6-i)).strftime('%Y-%m-%d')
        date_labels.append(d)

    for p in products_qs:
        p_history = []
        p_map = sales_map.get(p.id, {})
        for d in date_labels:
            p_history.append(p_map.get(d, 0))

        products_widget_data.append({
            'id': p.id,
            'name': p.name,
            'sku': p.sku,
            'stock': float(p.stock_quantity),
            'sold': float(p.total_sold),
            'revenue': float(p.total_revenue_val),
            'history': p_history,
            'url': resolve_url('product_detail', pk=p.id) # Add URL for navigation
        })

    context = {
        'total_products': total_products,
        'total_suppliers': total_suppliers,
        'low_stock_count': low_stock_count,
        'stock_value': stock_value,
        'total_sales_ops': total_sales_ops,
        'total_items_sold': total_items_sold,
        'revenue': revenue,
        'total_users': total_users,
        'recent_transactions': recent_transactions,
        'products_widget_json': json.dumps(products_widget_data),
        'title': 'لوحة التحكم',
        # Pass back filters to template
        'date_from': date_from,
        'date_to': date_to,
    }
    return render(request, 'dashboard.html', context)