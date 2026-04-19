from django.db import models
from django.db.models import Sum, Max, Min, Count

class Customer(models.Model):
    CUSTOMER_TYPES = [
        ('retail', 'قطاعي'),
        ('semi_wholesale', 'نص جملة'),
        ('wholesale', 'جملة'),
    ]

    first_name = models.CharField(max_length=100, verbose_name="الاسم الأول")
    last_name = models.CharField(max_length=100, verbose_name="الاسم الثاني / العائلة")
    phone = models.CharField(max_length=20, unique=True, verbose_name="رقم الهاتف")
    address = models.TextField(blank=True, null=True, verbose_name="العنوان")
    customer_type = models.CharField(max_length=20, choices=CUSTOMER_TYPES, default='retail', verbose_name="نوع العميل")
    
    # حقل جديد للرصيد الافتتاحي (ما قبل النظام)
    opening_balance = models.DecimalField(
        max_digits=12, 
        decimal_places=2, 
        default=0.00, 
        verbose_name="رصيد افتتاحي (مديونية سابقة)",
        help_text="أدخل قيمة موجبة (+) إذا كان عليه فلوس، وقيمة سالبة (-) إذا كان له رصيد"
    )
    
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="تاريخ الإضافة")

    class Meta:
        verbose_name = "عميل"
        verbose_name_plural = "العملاء"
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.first_name} {self.last_name} ({self.get_customer_type_display()})"

    # --- التحليلات المالية ---

    def get_total_spent(self):
        """إجمالي مشتريات العميل"""
        return self.order_set.filter(items__isnull=False).distinct().aggregate(total=Sum('total_amount'))['total'] or 0

    def get_balance(self):
        """رصيد العميل (ما له أو ما عليه)"""
        # نجمع كل المستحق (الفواتير) ونطرح منه كل المدفوع
        total_due = self.order_set.aggregate(total=Sum('total_amount'))['total'] or 0
        total_paid = self.order_set.aggregate(total=Sum('received_amount'))['total'] or 0
        
        # المعادلة الجديدة: (إجمالي المطلوب + الرصيد الافتتاحي) - إجمالي المدفوع
        return (total_due + self.opening_balance) - total_paid

    # --- نظام الشرائح (Tier System) ---

    @property
    def tier(self):
        total = self.get_total_spent()
        if total >= 80000:
            return 'gold'
        elif total >= 10000:
            return 'silver'
        return 'bronze'

    def get_tier_display(self):
        t = self.tier
        if t == 'gold': return 'ذهبي'
        if t == 'silver': return 'فضي'
        return 'برونزي'

    # --- إحصائيات سلوك الشراء ---

    def most_purchased_product(self):
        from sales.models import OrderItem
        # نجمع الكميات لكل منتج في فواتير هذا العميل
        items = OrderItem.objects.filter(order__customer=self)
        if not items.exists():
            return "لا يوجد"
        
        top_product = items.values('product__name').annotate(total_qty=Sum('quantity')).order_by('-total_qty').first()
        return top_product['product__name'] if top_product else "لا يوجد"

    def last_visit_date(self):
        last_order = self.order_set.order_by('-created_at').first()
        return last_order.created_at if last_order else None

    def highest_invoice_amount(self):
        return self.order_set.filter(items__isnull=False).distinct().aggregate(max_val=Max('total_amount'))['max_val'] or 0

    def average_purchase_frequency(self):
        """متوسط الأيام بين الزيارات"""
        # 1. نحسب فقط الفواتير اللي فيها شراء (بدون مديونيات أو سداد)
        orders = self.order_set.filter(items__isnull=False).distinct()
        
        # 2. نستخدم Aggregation للأداء والدقة
        stats = orders.aggregate(
            first_date=Min('created_at'), 
            last_date=Max('created_at'),
            count=Count('id')
        )
        
        count = stats['count']
        
        if count < 2:
            return None # لا يمكن الحساب لزيارة واحدة أو صفر
        
        first = stats['first_date']
        last = stats['last_date']
        
        if not first or not last:
            return None

        total_days = (last - first).days
        
        if total_days < 1:
            return 0 # زيارات متعددة في نفس اليوم (شراء يومي/فوري)
            
        # 3. نقسم المدة الكلية على عدد الفترات
        return int(total_days / (count - 1))