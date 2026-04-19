from django.db import models, transaction as db_transaction
from django.contrib.auth.models import User
from django.utils import timezone
from django.db.models import Sum, F
from decimal import Decimal

class Account(models.Model):
    """
    يمثل وعاء للأموال (درج الكاشير، خزنة، فودافون كاش، إنستا باي)
    """
    ACCOUNT_TYPES = (
        ('CASH_DRAWER', 'درج الكاشير'),
        ('SAFE', 'الخزنة الرئيسية'),
        ('BANK', 'حساب بنكي'),
        ('VODAFONE_CASH', 'فودافون كاش'),
        ('INSTAPAY', 'إنستا باي'),
    )
    
    name = models.CharField(max_length=100, verbose_name="اسم الحساب")
    account_type = models.CharField(max_length=20, choices=ACCOUNT_TYPES, verbose_name="نوع الحساب")
    balance = models.DecimalField(max_digits=12, decimal_places=2, default=0.00, verbose_name="الرصيد الحالي")
    is_active = models.BooleanField(default=True, verbose_name="نشط")

    def __str__(self):
        return f"{self.name} ({self.get_account_type_display()}) - {self.balance} EGP"

class DailyShift(models.Model):
    """
    يمثل شيفت العمل اليومي. 
    يتم ربط كل المعاملات المالية بهذا الشيفت.
    """
    employee = models.ForeignKey(User, on_delete=models.PROTECT, verbose_name="الموظف المسؤول")
    start_time = models.DateTimeField(default=timezone.now, verbose_name="وقت البداية")
    end_time = models.DateTimeField(null=True, blank=True, verbose_name="وقت النهاية")
    
    start_balance = models.DecimalField(max_digits=10, decimal_places=2, default=0, verbose_name="رصيد البداية (في الدرج)")
    
    # الأرقام عند الإغلاق
    total_sales_cash = models.DecimalField(max_digits=10, decimal_places=2, default=0, verbose_name="مبيعات الكاش (نظام)")
    total_sales_visa = models.DecimalField(max_digits=10, decimal_places=2, default=0, verbose_name="مبيعات فيزا (نظام)")
    total_expenses = models.DecimalField(max_digits=10, decimal_places=2, default=0, verbose_name="إجمالي المصروفات")
    total_withdrawals = models.DecimalField(max_digits=10, decimal_places=2, default=0, verbose_name="إجمالي المسحوبات")
    
    expected_closing_balance = models.DecimalField(max_digits=10, decimal_places=2, default=0, verbose_name="المفروض يكون في الدرج")
    actual_closing_balance = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True, verbose_name="العد الفعلي (الجرد)")
    difference = models.DecimalField(max_digits=10, decimal_places=2, default=0, verbose_name="العجز / الزيادة")
    
    notes = models.TextField(blank=True, null=True, verbose_name="ملاحظات الإغلاق")
    is_closed = models.BooleanField(default=False, verbose_name="تم الإغلاق")

    def __str__(self):
        return f"Shift #{self.id} - {self.employee.username} - {self.start_time.date()}"

    def calculate_expected_balance(self):
        """
        دالة لحساب الرصيد المتوقع بناءً على:
        1. رصيد البداية
        2. مبيعات الأوردرات (الكاش فقط)
        3. المعاملات المالية (مصروفات، إيداعات، مسحوبات)
        """
        # استيراد Order هنا لتجنب Circular Import
        try:
            from sales.models import Order
        except ImportError:
            Order = None

        end_t = self.end_time if self.end_time else timezone.now()
        
        # 1. Transactions: المعاملات المالية المسجلة (إيداع/سحب/مصروف)
        transactions = self.transactions.all()
        
        # نجمع فقط ما يؤثر على الكاش (CASH_DRAWER)
        # نستثني 'SALE' من هنا لأننا سنحسبها بدقة من جدول الأوردرات
        # إلا لو كنت تسجل مبيعات يدوية كـ Transaction
        
        added_money_trans = transactions.filter(
            transaction_type__in=['DEPOSIT', 'INCOME'],
            account__account_type='CASH_DRAWER'
        ).aggregate(Sum('amount'))['amount__sum'] or Decimal('0.00')
        
        removed_money_trans = transactions.filter(
            transaction_type__in=['EXPENSE', 'WITHDRAWAL', 'SUPPLIER_PAYMENT'],
            account__account_type='CASH_DRAWER'
        ).aggregate(Sum('amount'))['amount__sum'] or Decimal('0.00')
        
        # 2. Orders: مبيعات الكاش من جدول الأوردرات
        sales_cash_orders = Decimal('0.00')
        if Order:
            sales_cash_orders = Order.objects.filter(
                user=self.employee, # أو يمكن إزالتها لحساب كل مبيعات الفترة
                created_at__range=(self.start_time, end_t)
            ).aggregate(Sum('cash_paid'))['cash_paid__sum'] or Decimal('0.00')

        # رصيد البداية
        start_bal = self.start_balance if self.start_balance is not None else Decimal('0.00')
        
        # المعادلة النهائية:
        # المتوقع = رصيد البداية + مبيعات الكاش (أوردرات) + إيرادات خارجية (معاملات) - مصروفات ومسحوبات (معاملات)
        expected = start_bal + sales_cash_orders + added_money_trans - removed_money_trans
        
        return expected, sales_cash_orders

class Transaction(models.Model):
    """
    سجل لكل حركة مالية (مصروف، سحب، إيداع، تحويل، مبيعات)
    """
    TRANSACTION_TYPES = (
        ('SALE', 'إيراد مبيعات (أوردر)'),
        ('INCOME', 'إيراد خارجي (غير مبيعات)'),
        ('EXPENSE', 'مصروفات تشغيل'),
        ('WITHDRAWAL', 'سحب مالك / مسحوبات'),
        ('REFUND', 'مرتجع بيع'),
        ('DEPOSIT', 'إيداع في الخزنة'),
        ('TRANSFER', 'تحويل بين الحسابات'),
        ('SUPPLIER_PAYMENT', 'سند صرف مورد'),
    )

    shift = models.ForeignKey(DailyShift, related_name='transactions', on_delete=models.SET_NULL, null=True, blank=True, verbose_name="الشيفت")
    account = models.ForeignKey(Account, on_delete=models.PROTECT, verbose_name="الحساب المتأثر")
    transaction_type = models.CharField(max_length=20, choices=TRANSACTION_TYPES, verbose_name="نوع الحركة")
    amount = models.DecimalField(max_digits=10, decimal_places=2, verbose_name="المبلغ")
    description = models.CharField(max_length=255, verbose_name="الوصف")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="وقت الحركة")
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, verbose_name="قام بالحركة", null=True, blank=True)

    # في حالة التحويل فقط
    to_account = models.ForeignKey(Account, related_name='incoming_transfers', on_delete=models.PROTECT, null=True, blank=True, verbose_name="إلى حساب (في حالة التحويل)")

    def save(self, *args, **kwargs):
        is_new = self.pk is None
        # Wrap save + balance update atomically to prevent phantom transactions
        with db_transaction.atomic():
            super().save(*args, **kwargs)
            
            # تحديث رصيد الحساب باستخدام select_for_update + F expressions
            if is_new:
                if self.transaction_type in ['EXPENSE', 'WITHDRAWAL', 'SUPPLIER_PAYMENT', 'REFUND']:
                    Account.objects.select_for_update().filter(pk=self.account_id).update(
                        balance=F('balance') - self.amount
                    )
                
                elif self.transaction_type in ['INCOME', 'DEPOSIT', 'SALE']:
                    Account.objects.select_for_update().filter(pk=self.account_id).update(
                        balance=F('balance') + self.amount
                    )
                
                elif self.transaction_type == 'TRANSFER' and self.to_account:
                    Account.objects.select_for_update().filter(pk=self.account_id).update(
                        balance=F('balance') - self.amount
                    )
                    Account.objects.select_for_update().filter(pk=self.to_account_id).update(
                        balance=F('balance') + self.amount
                    )

    def __str__(self):
        return f"{self.get_transaction_type_display()} - {self.amount}"


class ShiftEmailLog(models.Model):
    shift = models.ForeignKey(DailyShift, on_delete=models.CASCADE, related_name='email_logs', verbose_name="الشيفت")
    sent_at = models.DateTimeField(auto_now_add=True, verbose_name="وقت الإرسال")
    success = models.BooleanField(default=False, verbose_name="تم الإرسال بنجاح")
    error_message = models.TextField(blank=True, default='', verbose_name="رسالة الخطأ")

    class Meta:
        verbose_name = "سجل إرسال إيميل الشيفت"
        verbose_name_plural = "سجلات إرسال إيميلات الشيفت"
        ordering = ['-sent_at']

    def __str__(self):
        status = "نجاح" if self.success else "فشل"
        return f"Shift #{self.shift_id} - {status} - {self.sent_at:%Y-%m-%d %H:%M}"