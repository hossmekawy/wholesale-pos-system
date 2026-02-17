from django.db import models
from django.contrib.auth.models import User
from products.models import Product
from crm.models import Customer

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

    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, verbose_name="الموظف")
    customer = models.ForeignKey(Customer, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="العميل")
    
    # Financials
    subtotal_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0.00, verbose_name="المجموع الفرعي")
    discount = models.DecimalField(max_digits=10, decimal_places=2, default=0.00, verbose_name="الخصم")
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