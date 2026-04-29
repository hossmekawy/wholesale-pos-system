from django.db import models
from django.db.models import Sum
from decimal import Decimal
from django.contrib.auth.models import User

class Category(models.Model):
    name = models.CharField(max_length=100, verbose_name="اسم القسم")
    description = models.TextField(blank=True, null=True, verbose_name="وصف القسم")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="تاريخ الإنشاء")

    class Meta:
        verbose_name_plural = "الأقسام"
        verbose_name = "قسم"

    def __str__(self):
        return self.name

class Supplier(models.Model):
    name = models.CharField(max_length=200, verbose_name="اسم الشركة/المورد")
    contact_name = models.CharField(max_length=100, blank=True, verbose_name="اسم المسؤول")
    phone = models.CharField(max_length=20, verbose_name="رقم الهاتف")
    email = models.EmailField(blank=True, verbose_name="البريد الإلكتروني")
    address = models.TextField(blank=True, verbose_name="العنوان")

    class Meta:
        verbose_name_plural = "الموردين"
        verbose_name = "مورد"

    def __str__(self):
        return self.name

    @property
    def total_purchases(self):
        from django.db.models import Sum
        return self.invoices.aggregate(total=Sum('net_amount'))['total'] or Decimal('0.00')

    @property
    def total_payments(self):
        from django.db.models import Sum
        payments = self.payments.aggregate(total=Sum('amount'))['total'] or Decimal('0.00')
        invoice_paid = self.invoices.aggregate(total=Sum('paid_amount'))['total'] or Decimal('0.00')
        return payments + invoice_paid
        
    @property
    def outstanding_balance(self):
        return self.total_purchases - self.total_payments

class PurchaseInvoice(models.Model):
    supplier = models.ForeignKey(Supplier, on_delete=models.CASCADE, related_name='invoices', verbose_name="المورد")
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, verbose_name="المسؤول")
    invoice_number = models.CharField(max_length=50, blank=True, verbose_name="رقم الفاتورة (الورقية)")
    total_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'), verbose_name="إجمالي الفاتورة")
    discount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'), verbose_name="الخصم")
    net_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'), verbose_name="الصافي")
    paid_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'), verbose_name="المدفوع من الفاتورة مباشرة")
    notes = models.TextField(blank=True, verbose_name="ملاحظات")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="تاريخ الفاتورة")

    class Meta:
        verbose_name = "فاتورة مشتريات"
        verbose_name_plural = "فواتير المشتريات"

    def __str__(self):
        return f"فاتورة شراء #{self.id} - {self.supplier.name}"

    def save(self, *args, **kwargs):
        self.net_amount = self.total_amount - self.discount
        super().save(*args, **kwargs)

class SupplierPayment(models.Model):
    supplier = models.ForeignKey(Supplier, on_delete=models.CASCADE, related_name='payments', verbose_name="المورد")
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, verbose_name="المسؤول")
    amount = models.DecimalField(max_digits=12, decimal_places=2, verbose_name="المبلغ")
    payment_method = models.CharField(max_length=50, default='cash', verbose_name="طريقة الدفع")
    notes = models.TextField(blank=True, verbose_name="ملاحظات/رقم الإيصال")
    date = models.DateTimeField(auto_now_add=True, verbose_name="التاريخ")
    
    class Meta:
        verbose_name = "سند دفع لمورد"
        verbose_name_plural = "سندات الموردين"

    def __str__(self):
        return f"سند دفع لـ {self.supplier.name} - {self.amount}"

class Product(models.Model):
    UNIT_CHOICES = [
        ('MTR', 'متر'),
        ('YRD', 'ياردة'),
        ('ROLL', 'رول / توب'),
        ('PCS', 'قطعة'),
        ('KG', 'كيلوجرام'),
    ]

    name = models.CharField(max_length=200, verbose_name="اسم المنتج")
    sku = models.CharField(max_length=50, unique=True, help_text="الباركود أو كود المنتج الفريد", verbose_name="كود المنتج / SKU")
    category = models.ForeignKey(Category, on_delete=models.SET_NULL, null=True, related_name='products', verbose_name="القسم")
    supplier = models.ForeignKey(Supplier, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="المورد")
    
    # Textile specific fields
    material = models.CharField(max_length=100, blank=True, help_text="مثال: قطن، حرير، بوليستر", verbose_name="الخامة")
    pattern = models.CharField(max_length=100, blank=True, help_text="مثال: كاروهات، مشجر، سادة", verbose_name="النقشة")
    color = models.CharField(max_length=50, blank=True, verbose_name="اللون")
    
    # Pricing Tiers
    cost_price = models.DecimalField(max_digits=10, decimal_places=2, help_text="سعر الشراء من المورد", verbose_name="سعر التكلفة")
    
    price_retail = models.DecimalField(max_digits=10, decimal_places=2, verbose_name="سعر قطاعي")
    price_semi_wholesale = models.DecimalField(max_digits=10, decimal_places=2, verbose_name="سعر نص جملة")
    price_wholesale = models.DecimalField(max_digits=10, decimal_places=2, verbose_name="سعر جملة")

    # Stock (Global Total - Computed from Warehouses)
    stock_quantity = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'), verbose_name="إجمالي الكمية (كل المخازن)")
    
    unit_measure = models.CharField(max_length=4, choices=UNIT_CHOICES, default='MTR', verbose_name="وحدة القياس")
    
    low_stock_threshold = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('10.00'), verbose_name="حد التنبيه للنواقص")
    pieces_per_package = models.PositiveIntegerField(default=48, verbose_name="قطع في الشيكارة", help_text="عدد القطع في كل شيكارة (الافتراضي: 48)")
    is_active = models.BooleanField(default=True, verbose_name="نشط (متاح للبيع)")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="تاريخ الإضافة")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="آخر تحديث")

    class Meta:
        verbose_name_plural = "المنتجات"
        verbose_name = "منتج"

    def __str__(self):
        return f"{self.name} ({self.sku})"

    @property
    def is_low_stock(self):
        return self.stock_quantity <= self.low_stock_threshold
    
    def calculate_total_stock(self):
        """Recalculates total stock from all warehouses"""
        total = self.warehouse_stocks.aggregate(total=Sum('quantity'))['total'] or 0
        self.stock_quantity = total
        self.save(update_fields=['stock_quantity'])


# --- NEW WAREHOUSE MODELS ---

class Warehouse(models.Model):
    name = models.CharField(max_length=100, verbose_name="اسم المخزن")
    address = models.TextField(blank=True, verbose_name="العنوان")
    is_active = models.BooleanField(default=True, verbose_name="نشط")
    is_sales_point = models.BooleanField(default=False, verbose_name="منفذ بيع (يظهر في الكاشير)")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "مخزن"
        verbose_name_plural = "المخازن"

    def __str__(self):
        return self.name

class WarehouseStock(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='warehouse_stocks', verbose_name="المنتج")
    warehouse = models.ForeignKey(Warehouse, on_delete=models.CASCADE, related_name='stocks', verbose_name="المخزن")
    quantity = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'), verbose_name="الكمية")
    
    class Meta:
        unique_together = ('product', 'warehouse')
        verbose_name = "رصيد منتج في مخزن"
        verbose_name_plural = "أرصدة المخازن"

    def __str__(self):
        return f"{self.product.name} - {self.warehouse.name}: {self.quantity}"


class StockTransaction(models.Model):
    TRANSACTION_TYPES = [
        ('IN', 'إضافة للمخزن (شراء)'),
        ('OUT', 'سحب من المخزن (بيع)'),
        ('RET', 'مرتجع من عميل'),
        ('TRN', 'تحويل بين مخازن'), # New Type
        ('ADJ', 'تسوية جرد'), # Adjusted Type
    ]

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='transactions', verbose_name="المنتج")
    warehouse = models.ForeignKey(Warehouse, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="المخزن") # New Field
    
    transaction_type = models.CharField(max_length=3, choices=TRANSACTION_TYPES, verbose_name="نوع الحركة")
    quantity = models.DecimalField(max_digits=10, decimal_places=2, verbose_name="الكمية")
    
    unit_price = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'), verbose_name="سعر الوحدة")
    discount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'), verbose_name="قيمة الخصم")
    reference_number = models.CharField(max_length=50, blank=True, verbose_name="رقم الفاتورة/المرجع")
    
    note = models.TextField(blank=True, verbose_name="ملاحظات")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="تاريخ الحركة")

    class Meta:
        verbose_name_plural = "حركات المخزن"
        verbose_name = "حركة مخزنية"

    def save(self, *args, **kwargs):
        if not self.pk and self.transaction_type == 'OUT' and self.unit_price == 0:
            if self.product:
                self.unit_price = self.product.price_retail
        super().save(*args, **kwargs)

    @property
    def total_price(self):
        return (self.quantity * self.unit_price) - self.discount

    def __str__(self):
        return f"{self.get_transaction_type_display()} - {self.product.name} ({self.quantity})"
class ProductCosting(models.Model):
    COSTING_MODES = [
        ('RETAIL', 'شراء (قطاعي)'),
        ('MANUFACTURE', 'تصنيع (إنتاج)'),
    ]

    name = models.CharField(max_length=200, verbose_name="اسم المنتج (في الحساب)")
    linked_product = models.ForeignKey(Product, on_delete=models.SET_NULL, null=True, blank=True, related_name='costings', verbose_name="المنتج المرتبط")
    mode = models.CharField(max_length=20, choices=COSTING_MODES, verbose_name="نوع الحساب")
    
    total_cost = models.DecimalField(max_digits=12, decimal_places=2, verbose_name="إجمالي التكلفة")
    selling_price = models.DecimalField(max_digits=12, decimal_places=2, verbose_name="سعر البيع المقترح")
    
    # Store complete configuration as JSON (materials, labor, etc)
    config_json = models.JSONField(verbose_name="بيانات الحساب التفصيلية")
    
    notes = models.TextField(blank=True, verbose_name="ملاحظات")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="تاريخ الحساب")

    class Meta:
        verbose_name = "حسبة تكاليف"
        verbose_name_plural = "سجل حساب التكاليف"
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.name} - {self.total_cost} ({self.created_at.strftime('%Y-%m-%d')})"
