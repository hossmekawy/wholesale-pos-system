from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse, HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.db.models import Q
from django.core.paginator import Paginator
import json
import csv
from decimal import Decimal
from django.utils import timezone

from .models import Customer
from .forms import CustomerForm
from sales.models import Order
from settings.models import SystemSetting

@login_required
def customer_list(request):
    # 1. الاستعلام الأساسي
    customers = Customer.objects.all().order_by('-created_at')
    
    # 2. الفلترة (Filters)
    q = request.GET.get('q')
    customer_type = request.GET.get('customer_type')
    
    if q:
        customers = customers.filter(
            Q(first_name__icontains=q) | 
            Q(last_name__icontains=q) | 
            Q(phone__icontains=q)
        )
        
    if customer_type:
        customers = customers.filter(customer_type=customer_type)

    # 3. التصدير لملف Excel/CSV
    if request.GET.get('export') == 'excel':
        response = HttpResponse(content_type='text/csv; charset=utf-8-sig')
        response['Content-Disposition'] = 'attachment; filename="customers_list.csv"'
        
        writer = csv.writer(response)
        writer.writerow(['الاسم', 'الهاتف', 'العنوان', 'النوع', 'تاريخ الإضافة', 'الرصيد الافتتاحي'])
        
        for cust in customers:
            writer.writerow([
                f"{cust.first_name} {cust.last_name}",
                cust.phone,
                cust.address,
                cust.get_customer_type_display(),
                cust.created_at.strftime('%Y-%m-%d'),
                cust.opening_balance
            ])
        return response

    # 4. التقسيم للصفحات (Pagination)
    paginator = Paginator(customers, 20) # 20 عميل في الصفحة
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)
    
    context = {
        'customers': page_obj, # نرسل كائن الصفحة بدلاً من القائمة الكاملة
        'page_obj': page_obj,
        'title': 'قائمة العملاء',
        'search_query': q,
        'filter_type': customer_type,
        'customer_types': Customer.CUSTOMER_TYPES,
    }
        
    return render(request, 'crm/customer_list.html', context)

@login_required
def customer_list_print(request):
    """عرض قائمة العملاء للطباعة"""
    customers = Customer.objects.all().order_by('first_name')
    
    # تطبيق نفس الفلاتر عند الطباعة
    q = request.GET.get('q')
    customer_type = request.GET.get('customer_type')
    
    if q:
        customers = customers.filter(
            Q(first_name__icontains=q) | 
            Q(last_name__icontains=q) | 
            Q(phone__icontains=q)
        )
    if customer_type:
        customers = customers.filter(customer_type=customer_type)
        
    sys_settings = SystemSetting.objects.first()
    if not sys_settings:
        sys_settings = SystemSetting.objects.create(shop_name="متجري")

    context = {
        'customers': customers,
        'sys_settings': sys_settings,
        'print_type': request.GET.get('type', 'a4'),
        'print_date': timezone.now(),
        'filter_desc': f"بحث: {q}" if q else "الكل"
    }
    return render(request, 'crm/customer_list_print.html', context)

# ... (باقي الدوال كما هي دون تغيير)
@login_required
def customer_detail(request, pk):
    customer = get_object_or_404(Customer, pk=pk)
    
    context = {
        'customer': customer,
        'title': f'ملف العميل: {customer.first_name}',
        'balance': customer.get_balance(),
        'orders': customer.order_set.all().order_by('-created_at'),
        'total_spent': customer.get_total_spent(),
        'most_purchased': customer.most_purchased_product(),
        'last_visit': customer.last_visit_date(),
        'avg_days': customer.average_purchase_frequency(),
        'highest_invoice': customer.highest_invoice_amount(),
    }
    return render(request, 'crm/customer_detail.html', context)

@login_required
def customer_report(request, pk):
    """عرض تقرير شامل عن العميل للطباعة"""
    customer = get_object_or_404(Customer, pk=pk)
    report_type = request.GET.get('type', 'a4') # 'thermal' or 'a4'
    
    # تجميع البيانات
    total_spent = customer.get_total_spent()
    balance = customer.get_balance()
    orders = customer.order_set.all().order_by('-created_at')
    
    if report_type == 'thermal':
        orders = orders[:5]
        
    most_purchased = customer.most_purchased_product()
    last_visit = customer.last_visit_date()
    avg_days = customer.average_purchase_frequency()
    
    suggestions = []
    if balance > 0:
        suggestions.append(("warning", "مديونية مستحقة", f"العميل عليه {balance} ج.م. يفضل التذكير بالسداد بلطف."))
    elif balance < 0:
        suggestions.append(("success", "رصيد دائن", f"العميل له رصيد {abs(balance)} ج.م. يمكن استخدامه في الشراء."))
        
    if last_visit:
        days_since_visit = (timezone.now() - last_visit).days
        if days_since_visit > 60:
            suggestions.append(("danger", "عميل خامل", f"لم يزورنا منذ {days_since_visit} يوم. اتصل به لعرض جديد."))
        elif days_since_visit > 30:
            suggestions.append(("info", "تنشيط", "مر شهر على آخر زيارة. أرسل له رسالة عروض."))
            
    if most_purchased != "لا يوجد":
        suggestions.append(("primary", "المنتجات المفضلة", f"يفضل شراء '{most_purchased}'. اعرض عليه المنتجات المكملة."))
        
    if customer.tier == 'gold':
        suggestions.append(("star", "عميل VIP", "عميل ذهبي. يستحق معاملة خاصة أو خصم ولاء."))
    elif customer.tier == 'silver' and total_spent > 8000:
        remaining = 10000 - total_spent
        suggestions.append(("trending_up", "تحفيز", f"باقي له {remaining} ج.م ويصبح ذهبي. شجعه للشراء."))

    sys_settings = SystemSetting.objects.first()
    if not sys_settings:
        sys_settings = SystemSetting.objects.create(shop_name="متجري")

    context = {
        'customer': customer,
        'report_type': report_type,
        'sys_settings': sys_settings,
        'total_spent': total_spent,
        'balance': balance,
        'orders': orders,
        'most_purchased': most_purchased,
        'last_visit': last_visit,
        'avg_days': avg_days,
        'suggestions': suggestions,
        'print_date': timezone.now(),
    }
    return render(request, 'crm/customer_report.html', context)

@login_required
@csrf_exempt
def customer_pay_debt(request, pk):
    if request.method == 'POST':
        try:
            customer = get_object_or_404(Customer, pk=pk)
            data = json.loads(request.body)
            
            amount = Decimal(str(data.get('amount', 0)))
            notes = data.get('notes', '')
            action = data.get('action', 'payment') 
            
            if amount <= 0:
                return JsonResponse({'status': 'error', 'message': 'يجب أن يكون المبلغ أكبر من صفر'}, status=400)

            if action == 'payment':
                order = Order.objects.create(
                    user=request.user,
                    customer=customer,
                    subtotal_amount=0,
                    discount=0,
                    delivery_cost=0,
                    total_amount=0,
                    received_amount=amount,
                    payment_method='cash',  
                    notes=f"عملية إيداع/سداد: {notes}",
                    is_completed=True
                )
            else:
                order = Order.objects.create(
                    user=request.user,
                    customer=customer,
                    subtotal_amount=amount,
                    discount=0,
                    delivery_cost=0,
                    total_amount=amount,
                    received_amount=0,
                    payment_method='cash',  
                    notes=f"مديونية يدوية/سحب: {notes}",
                    is_completed=True
                )
            
            return JsonResponse({
                'status': 'success', 
                'message': 'تم تسجيل العملية بنجاح',
                'order_id': order.id
            })

        except Exception as e:
            return JsonResponse({'status': 'error', 'message': str(e)}, status=500)
    
    return JsonResponse({'status': 'error', 'message': 'Invalid Method'}, status=400)

@login_required
def payment_receipt(request, order_id):
    order = get_object_or_404(Order, pk=order_id)
    sys_settings = SystemSetting.objects.first()
    if not sys_settings:
        sys_settings = SystemSetting.objects.create(shop_name="اسم المحل الافتراضي")

    return render(request, 'crm/payment_receipt.html', {
        'order': order, 
        'customer': order.customer,
        'sys_settings': sys_settings
    })

@login_required
def customer_create(request):
    if request.method == 'POST':
        form = CustomerForm(request.POST)
        if form.is_valid():
            customer = form.save()
            return redirect('customer_detail', pk=customer.pk)
    else:
        form = CustomerForm()
    return render(request, 'crm/customer_form.html', {'form': form, 'title': 'إضافة عميل جديد'})

@login_required
def customer_update(request, pk):
    customer = get_object_or_404(Customer, pk=pk)
    if request.method == 'POST':
        form = CustomerForm(request.POST, instance=customer)
        if form.is_valid():
            form.save()
            return redirect('customer_detail', pk=customer.pk)
    else:
        form = CustomerForm(instance=customer)
    return render(request, 'crm/customer_form.html', {'form': form, 'title': 'تعديل بيانات عميل'})

@login_required
def customer_delete(request, pk):
    customer = get_object_or_404(Customer, pk=pk)
    if request.method == 'POST':
        customer.delete()
        return redirect('customer_list')
    return render(request, 'crm/customer_confirm_delete.html', {'object': customer, 'title': 'حذف عميل'})