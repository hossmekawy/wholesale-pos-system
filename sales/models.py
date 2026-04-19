from django.db import models
from django.contrib.auth.models import User
from products.models import Product, Warehouse
from crm.models import Customer
from decimal import Decimal

class Order(models.Model):
    # Payment methods for backward compatibility or primary method
    PAYMENT_METHODS = [
        ('cash', 'نقدي (Cash)'),
        ('visa', 'فيزا (Visa)'),
        ('wallet', 'محفظة (Wallet)'),
        ('instapay', 'InstaPay'),
        ('cod', 'دفع عند الاستلام (COD)'),
        ('bank', 'تحويل بنكي (Bank Transfer)'),
        ('custom', 'مختلط/أخرى'), # New for split payments
    ]

    # Tailoring Statuses
    TAILORING_STATUS_CHOICES = [
        ('pending', 'لم يرسل بعد'),
        ('sent', 'تم الإرسال للترزي'),
        ('arrived', 'وصل من الترزي'),
        ('delivered', 'تم التسليم للعميل'),
    ]

    DISCOUNT_TYPE_CHOICES = [
        ('fixed', 'مبلغ ثابت'),
        ('percent', 'نسبة مئوية'),
    ]

    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, verbose_name="الموظف")
    shift = models.ForeignKey('financial.DailyShift', on_delete=models.SET_NULL, null=True, blank=True, related_name='orders', verbose_name="الشيفت")
    customer = models.ForeignKey(Customer, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="العميل")
    warehouse = models.ForeignKey(Warehouse, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="المخزن")
    
    # Financials
    subtotal_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0.00, verbose_name="المجموع الفرعي")
    discount = models.DecimalField(max_digits=10, decimal_places=2, default=0.00, verbose_name="الخصم")
    discount_type = models.CharField(max_length=10, choices=DISCOUNT_TYPE_CHOICES, default='fixed', verbose_name="نوع الخصم")
    delivery_cost = models.DecimalField(max_digits=10, decimal_places=2, default=0.00, verbose_name="تكلفة التوصيل")
    total_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0.00, verbose_name="الإجمالي النهائي")
    received_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0.00, verbose_name="المبلغ المدفوع")
    payment_method = models.CharField(max_length=20, choices=PAYMENT_METHODS, default='cash', verbose_name="طريقة الدفع الرئيسية")
    
    # --- New Split Payment Fields ---
    cash_paid = models.DecimalField(max_digits=10, decimal_places=2, default=0.00, verbose_name="مدفوع نقدي")
    wallet_paid = models.DecimalField(max_digits=10, decimal_places=2, default=0.00, verbose_name="مدفوع محفظة")
    instapay_paid = models.DecimalField(max_digits=10, decimal_places=2, default=0.00, verbose_name="مدفوع InstaPay")

    # Tailoring Info
    is_tailoring = models.BooleanField(default=False, verbose_name="طلب تفصيل")
    tailoring_type = models.CharField(max_length=200, blank=True, verbose_name="نوع التفصيل")
    tailoring_cost = models.DecimalField(max_digits=10, decimal_places=2, default=0.00, verbose_name="تكلفة التفصيل")
    notes = models.TextField(blank=True, verbose_name="ملاحظات / مقاسات")
    
    tailoring_status = models.CharField(max_length=20, choices=TAILORING_STATUS_CHOICES, default='pending', verbose_name="حالة التفصيل")
    tailor_name = models.CharField(max_length=100, blank=True, verbose_name="اسم الترزي")
    
    shipping_address = models.TextField(blank=True, verbose_name="عنوان التوصيل/التفصيل")
    
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="تاريخ الفاتورة")
    is_completed = models.BooleanField(default=True, verbose_name="تم الدفع")

    # Flag for Online Orders
    is_online_order = models.BooleanField(default=False, verbose_name="طلب أونلاين")

    def __str__(self):
        return f"فاتورة #{self.id} - {self.created_at.strftime('%Y-%m-%d')}"

    @property
    def remaining_amount(self):
        # Remaining amount to be paid (COD or Debt)
        return self.total_amount - self.received_amount

    @property
    def total_pieces(self):
        """Calculates total quantity of all items in the order."""
        return sum(item.quantity for item in self.items.all())

    @property
    def payment_details_display(self):
        """Returns a string describing the payment breakdown."""
        if self.payment_method != 'custom':
            return self.get_payment_method_display()
        
        parts = []
        if self.cash_paid > 0:
            parts.append(f"نقدي: {self.cash_paid:g}")
        if self.wallet_paid > 0:
            parts.append(f"محفظة: {self.wallet_paid:g}")
        if self.instapay_paid > 0:
            parts.append(f"Instapay: {self.instapay_paid:g}")
        
        return " / ".join(parts) if parts else self.get_payment_method_display()




class Draft(models.Model):
    STATUS_OPEN = 'open'
    STATUS_CLOSED = 'closed'
    STATUS_CHOICES = [
        (STATUS_OPEN, 'مفتوحة'),
        (STATUS_CLOSED, 'مغلقة'),
    ]

    name = models.CharField(max_length=255, blank=True, verbose_name="اسم المسودة")
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='pos_drafts', verbose_name="الموظف")
    customer = models.ForeignKey(Customer, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="العميل")
    warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT, verbose_name="المخزن")
    cart_data = models.JSONField(default=list, verbose_name="بيانات السلة")
    delivery_cost = models.DecimalField(max_digits=10, decimal_places=2, default=0.00, verbose_name="تكلفة التوصيل")
    discount = models.DecimalField(max_digits=10, decimal_places=2, default=0.00, verbose_name="الخصم")
    notes = models.TextField(blank=True, verbose_name="ملاحظات")
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STATUS_OPEN, verbose_name="الحالة")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="تاريخ الإنشاء")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="آخر تحديث")

    class Meta:
        ordering = ['-updated_at', '-id']

    def __str__(self):
        return self.name or f"مسودة #{self.id}"

    def save(self, *args, **kwargs):
        is_new = self.pk is None
        super().save(*args, **kwargs)
        if is_new and not self.name:
            self.name = f"مسودة #{self.id} - {self.created_at.strftime('%d/%m/%Y %H:%M')}"
            super().save(update_fields=['name'])

    @property
    def items_count(self):
        total_items = Decimal('0')
        for item in self.cart_data or []:
            qty = Decimal(str(item.get('quantity', 0) or 0))
            total_items += qty
        return float(total_items)

    @property
    def subtotal_amount(self):
        subtotal = Decimal('0')
        for item in self.cart_data or []:
            qty = Decimal(str(item.get('quantity', 0) or 0))
            price = Decimal(str(item.get('price', 0) or 0))
            subtotal += qty * price
        return subtotal

    @property
    def total_amount(self):
        total = self.subtotal_amount - self.discount + self.delivery_cost
        if total < 0:
            return Decimal('0')
        return total

    def to_summary(self):
        customer_name = "عميل نقدي (قطاعي)"
        if self.customer:
            customer_name = f"{self.customer.first_name} {self.customer.last_name}".strip() or "عميل"
        return {
            'id': self.id,
            'name': self.name,
            'customer_name': customer_name,
            'items_count': self.items_count,
            'total_amount': float(self.total_amount),
            'saved_at': self.updated_at.strftime('%Y-%m-%d %H:%M:%S'),
        }

    def to_payload(self):
        customer_name = "عميل نقدي (قطاعي)"
        customer_type = 'retail'
        customer_address = ''
        if self.customer:
            customer_name = f"{self.customer.first_name} {self.customer.last_name}".strip() or "عميل"
            customer_type = self.customer.customer_type or 'retail'
            customer_address = self.customer.address or ''
        return {
            'id': self.id,
            'name': self.name,
            'customer_id': self.customer_id,
            'customer_name': customer_name,
            'customer_type': customer_type,
            'customer_address': customer_address,
            'warehouse_id': self.warehouse_id,
            'warehouse_name': self.warehouse.name if self.warehouse_id else '',
            'cart_data': self.cart_data or [],
            'delivery_cost': float(self.delivery_cost),
            'discount': float(self.discount),
            'notes': self.notes or '',
            'status': self.status,
            'created_at': self.created_at.strftime('%Y-%m-%d %H:%M:%S'),
            'updated_at': self.updated_at.strftime('%Y-%m-%d %H:%M:%S'),
            'total_amount': float(self.total_amount),
            'subtotal_amount': float(self.subtotal_amount),
            'items_count': self.items_count,
        }

class OrderItem(models.Model):
    order = models.ForeignKey(Order, related_name='items', on_delete=models.CASCADE)
    product = models.ForeignKey(Product, on_delete=models.SET_NULL, null=True)
    quantity = models.DecimalField(max_digits=10, decimal_places=2, default=1)
    price = models.DecimalField(max_digits=10, decimal_places=2)

    @property
    def subtotal(self):
        qty = self.quantity if self.quantity is not None else 0
        prc = self.price if self.price is not None else 0
        return qty * prc

class ReturnInvoice(models.Model):
    original_order = models.ForeignKey(Order, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="الفاتورة الأصلية")
    customer = models.ForeignKey(Customer, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="العميل")
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, verbose_name="الموظف")
    total_refund_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0.00, verbose_name="إجمالي المبلغ المسترد")
    reason = models.TextField(blank=True, verbose_name="سبب الإرجاع")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="تاريخ الإرجاع")

    def __str__(self):
        return f"مرتجع #{self.id}"

class ReturnItem(models.Model):
    return_invoice = models.ForeignKey(ReturnInvoice, related_name='items', on_delete=models.CASCADE)
    product = models.ForeignKey(Product, on_delete=models.SET_NULL, null=True)
    quantity = models.DecimalField(max_digits=10, decimal_places=2)
    refund_price = models.DecimalField(max_digits=10, decimal_places=2)

class Expense(models.Model):
    CATEGORY_CHOICES = [
        ('rent', 'إيجار'),
        ('salary', 'رواتب موظفين'),
        ('electricity', 'كهرباء/مياه/غاز'),
        ('internet', 'إنترنت وتليفون'),
        ('maintenance', 'صيانة وإصلاحات'),
        ('goods', 'نقل ومشال'),
        ('hospitality', 'ضيافة وبوفيه'),
        ('marketing', 'دعاية وإعلان'),
        ('other', 'نثريات / أخرى'),
    ]

    title = models.CharField(max_length=200, verbose_name="بند الصرف")
    category = models.CharField(max_length=50, choices=CATEGORY_CHOICES, verbose_name="التصنيف")
    amount = models.DecimalField(max_digits=10, decimal_places=2, verbose_name="المبلغ")
    description = models.TextField(blank=True, verbose_name="التفاصيل")
    date = models.DateField(auto_now_add=True, verbose_name="التاريخ")
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, verbose_name="المسؤول")

    def __str__(self):
        return f"{self.title} ({self.amount})"

class OtherIncome(models.Model):
    title = models.CharField(max_length=200, verbose_name="مصدر الدخل", help_text="مثال: سداد دين، إيجار، إضافة رصيد")
    amount = models.DecimalField(max_digits=10, decimal_places=2, verbose_name="المبلغ")
    description = models.TextField(blank=True, verbose_name="ملاحظات")
    date = models.DateField(auto_now_add=True, verbose_name="التاريخ")
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, verbose_name="المسؤول")

    def __str__(self):
        return f"{self.title} ({self.amount})"

class CashSettlement(models.Model):
    date = models.DateTimeField(auto_now_add=True, verbose_name="تاريخ الجرد")
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, verbose_name="القائم بالجرد")
    
    expected_cash = models.DecimalField(max_digits=10, decimal_places=2, verbose_name="النقدية المتوقعة (بالنظام)")
    actual_cash = models.DecimalField(max_digits=10, decimal_places=2, verbose_name="النقدية الفعلية (بالدرج)")
    difference = models.DecimalField(max_digits=10, decimal_places=2, verbose_name="العجز / الزيادة")
    
    note = models.TextField(blank=True, verbose_name="ملاحظات التسوية")

    def __str__(self):
        return f"جرد #{self.id} - {self.date}"