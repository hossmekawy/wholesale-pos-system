from django.db import models
from django.db.models import Sum
from decimal import Decimal
from django.contrib.auth.models import User


# ──────────────────────────────────────────────
#  MODULE 3 — MASTER DATA
# ──────────────────────────────────────────────

class Category(models.Model):
    name = models.CharField(max_length=100, verbose_name="اسم القسم")
    description = models.TextField(blank=True, null=True, verbose_name="وصف القسم")
    is_active = models.BooleanField(default=True, verbose_name="نشط")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="تاريخ الإنشاء")

    class Meta:
        verbose_name_plural = "الأقسام"
        verbose_name = "قسم"
        ordering = ['name']

    def __str__(self):
        return self.name

    @property
    def product_count(self):
        return self.products.filter(is_active=True).count()


class Kind(models.Model):
    """أنواع/تصنيفات داخل كل قسم — مثال: قسم القمصان → نوع رجالي / نسائي"""
    category = models.ForeignKey(
        Category, on_delete=models.CASCADE,
        related_name='kinds', verbose_name="القسم"
    )
    name = models.CharField(max_length=100, verbose_name="اسم النوع")
    is_active = models.BooleanField(default=True, verbose_name="نشط")

    class Meta:
        unique_together = ('category', 'name')
        verbose_name = "نوع"
        verbose_name_plural = "الأنواع"
        ordering = ['category__name', 'name']

    def __str__(self):
        return f"{self.category.name} ← {self.name}"


class Size(models.Model):
    """مقاسات المنتجات — حروف أو أرقام أو مخصص"""
    SIZE_TYPES = [
        ('alpha', 'حروف (S/M/L)'),
        ('numeric', 'أرقام'),
        ('custom', 'مخصص'),
    ]
    name = models.CharField(max_length=20, unique=True, verbose_name="المقاس")
    size_type = models.CharField(
        max_length=10, choices=SIZE_TYPES, default='alpha', verbose_name="نوع المقاس"
    )
    sort_order = models.PositiveIntegerField(default=0, verbose_name="ترتيب العرض")
    is_active = models.BooleanField(default=True, verbose_name="نشط")

    class Meta:
        verbose_name = "مقاس"
        verbose_name_plural = "المقاسات"
        ordering = ['sort_order', 'name']

    def __str__(self):
        return self.name


class UnitOfMeasure(models.Model):
    """وحدات القياس — قائمة مرجعية فقط (الحقل unit_measure في Product يبقى CharField)"""
    name = models.CharField(max_length=50, verbose_name="اسم الوحدة")          # متر
    abbreviation = models.CharField(max_length=10, verbose_name="الاختصار")     # MTR
    is_active = models.BooleanField(default=True, verbose_name="نشط")

    class Meta:
        verbose_name = "وحدة قياس"
        verbose_name_plural = "وحدات القياس"
        ordering = ['name']

    def __str__(self):
        return f"{self.name} ({self.abbreviation})"


# ──────────────────────────────────────────────
#  SUPPLIERS
# ──────────────────────────────────────────────

class Supplier(models.Model):
    SUPPLIER_TYPES = [
        ('RAW', 'مورد خامات'),
        ('FINISHED', 'مورد منتج نهائي'),
        ('BOTH', 'كلاهما'),
    ]

    name = models.CharField(max_length=200, verbose_name="اسم الشركة/المورد")
    contact_name = models.CharField(max_length=100, blank=True, verbose_name="اسم المسؤول")
    phone = models.CharField(max_length=20, verbose_name="رقم الهاتف")
    email = models.EmailField(blank=True, verbose_name="البريد الإلكتروني")
    address = models.TextField(blank=True, verbose_name="العنوان")
    supplier_type = models.CharField(
        max_length=10, choices=SUPPLIER_TYPES, default='FINISHED',
        verbose_name="نوع المورد"
    )
    opening_balance = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal('0.00'),
        verbose_name="رصيد افتتاحي"
    )
    credit_limit = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal('0.00'),
        verbose_name="حد الائتمان"
    )
    notes = models.TextField(blank=True, verbose_name="ملاحظات")
    is_active = models.BooleanField(default=True, verbose_name="نشط")

    class Meta:
        verbose_name_plural = "الموردين"
        verbose_name = "مورد"
        ordering = ['name']

    def __str__(self):
        return self.name

    @property
    def total_purchases(self):
        return self.invoices.aggregate(total=Sum('net_amount'))['total'] or Decimal('0.00')

    @property
    def total_payments(self):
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


# ──────────────────────────────────────────────
#  MODULE 4 — PRODUCTS & INVENTORY
# ──────────────────────────────────────────────

class Product(models.Model):
    UNIT_CHOICES = [
        ('MTR', 'متر'),
        ('YRD', 'ياردة'),
        ('ROLL', 'رول / توب'),
        ('PCS', 'قطعة'),
        ('KG', 'كيلوجرام'),
    ]

    name = models.CharField(max_length=200, verbose_name="اسم المنتج")
    sku = models.CharField(
        max_length=50, unique=True,
        help_text="كود المنتج الفريد",
        verbose_name="كود المنتج / SKU"
    )
    barcode = models.CharField(
        max_length=20, blank=True,
        verbose_name="الباركود (EAN-13)",
        help_text="يُولَّد تلقائياً من SKU إن تُرك فارغاً"
    )
    category = models.ForeignKey(
        Category, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='products', verbose_name="القسم"
    )
    kind = models.ForeignKey(
        Kind, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='products', verbose_name="النوع"
    )
    sizes = models.ManyToManyField(
        Size, blank=True,
        related_name='products', verbose_name="المقاسات"
    )
    supplier = models.ForeignKey(
        Supplier, on_delete=models.SET_NULL, null=True, blank=True,
        verbose_name="المورد"
    )

    # Textile-specific fields
    material = models.CharField(max_length=100, blank=True, help_text="مثال: قطن، حرير، بوليستر", verbose_name="الخامة")
    pattern = models.CharField(max_length=100, blank=True, help_text="مثال: كاروهات، مشجر، سادة", verbose_name="النقشة")
    color = models.CharField(max_length=50, blank=True, verbose_name="اللون")

    # Pricing Tiers
    cost_price = models.DecimalField(max_digits=10, decimal_places=2, help_text="سعر الشراء من المورد", verbose_name="سعر التكلفة")
    price_retail = models.DecimalField(max_digits=10, decimal_places=2, verbose_name="سعر قطاعي")
    price_semi_wholesale = models.DecimalField(max_digits=10, decimal_places=2, verbose_name="سعر نص جملة")
    price_wholesale = models.DecimalField(max_digits=10, decimal_places=2, verbose_name="سعر جملة")

    # Stock
    stock_quantity = models.DecimalField(
        max_digits=10, decimal_places=2, default=Decimal('0.00'),
        verbose_name="إجمالي الكمية (كل المخازن)"
    )

    unit_measure = models.CharField(max_length=4, choices=UNIT_CHOICES, default='MTR', verbose_name="وحدة القياس")

    low_stock_threshold = models.DecimalField(
        max_digits=10, decimal_places=2, default=Decimal('10.00'),
        verbose_name="حد التنبيه للنواقص"
    )
    pieces_per_package = models.PositiveIntegerField(
        default=48, verbose_name="قطع في الشيكارة",
        help_text="عدد القطع في كل شيكارة (الافتراضي: 48)"
    )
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

    @property
    def profit_margin_retail(self):
        """Profit margin % for retail price"""
        if self.cost_price and self.cost_price > 0:
            return round(((self.price_retail - self.cost_price) / self.cost_price) * 100, 1)
        return 0

    @property
    def thumbnail(self):
        """Returns first image data for thumbnail display"""
        first_img = self.images.first()
        return first_img.image_data if first_img else None


class ProductImage(models.Model):
    """Stores up to 5 product images as compressed base64 strings"""
    product = models.ForeignKey(
        Product, on_delete=models.CASCADE,
        related_name='images', verbose_name="المنتج"
    )
    image_data = models.TextField(verbose_name="بيانات الصورة (base64)")
    order = models.PositiveIntegerField(default=0, verbose_name="الترتيب")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['order', 'created_at']
        verbose_name = "صورة منتج"
        verbose_name_plural = "صور المنتجات"

    def __str__(self):
        return f"صورة #{self.order} - {self.product.name}"


# ──────────────────────────────────────────────
#  WAREHOUSES
# ──────────────────────────────────────────────

class Warehouse(models.Model):
    WAREHOUSE_TYPES = [
        ('RAW', 'مخزن خامات'),
        ('FINISHED', 'مخزن منتج نهائي'),
        ('BOTH', 'كلاهما'),
    ]

    name = models.CharField(max_length=100, verbose_name="اسم المخزن")
    address = models.TextField(blank=True, verbose_name="العنوان")
    is_active = models.BooleanField(default=True, verbose_name="نشط")
    is_sales_point = models.BooleanField(default=False, verbose_name="منفذ بيع (يظهر في الكاشير)")
    warehouse_type = models.CharField(
        max_length=10, choices=WAREHOUSE_TYPES, default='FINISHED',
        verbose_name="نوع المخزن"
    )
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


# ──────────────────────────────────────────────
#  MODULE 5 — STOCK TRANSACTIONS
# ──────────────────────────────────────────────

class StockTransaction(models.Model):
    TRANSACTION_TYPES = [
        ('IN', 'استلام شراء'),
        ('OUT', 'بيع'),
        ('RET', 'مرتجع من عميل (قديم)'),
        ('RET_IN', 'مرتجع من عميل'),
        ('RET_OUT', 'مرتجع لمورد'),
        ('TRN', 'تحويل بين مخازن'),
        ('MFG', 'تصنيع — خصم خامات'),
        ('MFG_OUT', 'تصنيع — إضافة منتج نهائي'),
        ('ADJ', 'تسوية جرد'),
    ]

    product = models.ForeignKey(
        Product, on_delete=models.CASCADE,
        related_name='transactions', verbose_name="المنتج"
    )
    warehouse = models.ForeignKey(
        Warehouse, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='transactions', verbose_name="المخزن"
    )
    destination_warehouse = models.ForeignKey(
        Warehouse, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='incoming_transactions',
        verbose_name="المخزن الوجهة (للتحويل/التصنيع)"
    )
    linked_transaction = models.ForeignKey(
        'self', on_delete=models.SET_NULL, null=True, blank=True,
        verbose_name="الحركة المرتبطة (تصنيع)"
    )
    size = models.ForeignKey(
        Size, on_delete=models.SET_NULL, null=True, blank=True,
        verbose_name="المقاس"
    )

    transaction_type = models.CharField(max_length=10, choices=TRANSACTION_TYPES, verbose_name="نوع الحركة")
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


# ──────────────────────────────────────────────
#  MODULE 6 — PURCHASE ORDERS
# ──────────────────────────────────────────────

class PurchaseOrder(models.Model):
    STATUS_CHOICES = [
        ('DRAFT', 'مسودة'),
        ('CONFIRMED', 'مؤكد'),
        ('PARTIAL', 'مستلم جزئياً'),
        ('RECEIVED', 'مستلم كلياً'),
        ('CANCELLED', 'ملغي'),
    ]

    po_number = models.CharField(max_length=50, unique=True, blank=True, verbose_name="رقم أمر الشراء")
    supplier = models.ForeignKey(
        Supplier, on_delete=models.PROTECT,
        related_name='purchase_orders', verbose_name="المورد"
    )
    destination_warehouse = models.ForeignKey(
        Warehouse, on_delete=models.PROTECT,
        verbose_name="مخزن الاستلام"
    )
    status = models.CharField(
        max_length=10, choices=STATUS_CHOICES, default='DRAFT',
        verbose_name="الحالة"
    )
    order_date = models.DateField(auto_now_add=True, verbose_name="تاريخ الطلب")
    expected_date = models.DateField(null=True, blank=True, verbose_name="تاريخ الاستلام المتوقع")
    total_amount = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal('0.00'),
        verbose_name="إجمالي أمر الشراء"
    )
    notes = models.TextField(blank=True, verbose_name="ملاحظات")
    created_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True,
        verbose_name="أنشأه"
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="تاريخ الإنشاء")

    class Meta:
        verbose_name = "أمر شراء"
        verbose_name_plural = "أوامر الشراء"
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.po_number} - {self.supplier.name}"

    def recalculate_total(self):
        total = sum(item.line_total for item in self.items.all())
        self.total_amount = total
        self.save(update_fields=['total_amount'])


class PurchaseOrderItem(models.Model):
    purchase_order = models.ForeignKey(
        PurchaseOrder, on_delete=models.CASCADE,
        related_name='items', verbose_name="أمر الشراء"
    )
    product = models.ForeignKey(
        Product, on_delete=models.PROTECT,
        verbose_name="المنتج"
    )
    size = models.ForeignKey(
        Size, on_delete=models.SET_NULL, null=True, blank=True,
        verbose_name="المقاس"
    )
    ordered_quantity = models.DecimalField(max_digits=10, decimal_places=2, verbose_name="الكمية المطلوبة")
    received_quantity = models.DecimalField(
        max_digits=10, decimal_places=2, default=Decimal('0.00'),
        verbose_name="الكمية المستلمة"
    )
    unit_price = models.DecimalField(max_digits=10, decimal_places=2, verbose_name="سعر الوحدة")
    discount = models.DecimalField(
        max_digits=10, decimal_places=2, default=Decimal('0.00'),
        verbose_name="الخصم"
    )

    class Meta:
        verbose_name = "صنف في أمر الشراء"
        verbose_name_plural = "أصناف أوامر الشراء"

    def __str__(self):
        return f"{self.product.name} × {self.ordered_quantity}"

    @property
    def line_total(self):
        return (self.ordered_quantity * self.unit_price) - self.discount

    @property
    def is_fully_received(self):
        return self.received_quantity >= self.ordered_quantity

    @property
    def remaining_quantity(self):
        return max(self.ordered_quantity - self.received_quantity, Decimal('0.00'))


# ──────────────────────────────────────────────
#  PRODUCT COSTING (unchanged)
# ──────────────────────────────────────────────

class ProductCosting(models.Model):
    COSTING_MODES = [
        ('RETAIL', 'شراء (قطاعي)'),
        ('MANUFACTURE', 'تصنيع (إنتاج)'),
    ]

    name = models.CharField(max_length=200, verbose_name="اسم المنتج (في الحساب)")
    linked_product = models.ForeignKey(
        Product, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='costings', verbose_name="المنتج المرتبط"
    )
    mode = models.CharField(max_length=20, choices=COSTING_MODES, verbose_name="نوع الحساب")

    total_cost = models.DecimalField(max_digits=12, decimal_places=2, verbose_name="إجمالي التكلفة")
    selling_price = models.DecimalField(max_digits=12, decimal_places=2, verbose_name="سعر البيع المقترح")

    config_json = models.JSONField(verbose_name="بيانات الحساب التفصيلية")

    notes = models.TextField(blank=True, verbose_name="ملاحظات")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="تاريخ الحساب")

    class Meta:
        verbose_name = "حسبة تكاليف"
        verbose_name_plural = "سجل حساب التكاليف"
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.name} - {self.total_cost} ({self.created_at.strftime('%Y-%m-%d')})"
