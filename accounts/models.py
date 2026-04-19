from django.db import models
from django.contrib.auth.models import User
from django.utils import timezone

class Role(models.Model):
    """
    يمثل دور أو وظيفة مخصصة، ويحتوي على صلاحيات مقسمة حسب الوحدات والأفعال
    مثال للصلاحيات: 
    {
        "sales": ["view", "create"],
        "financial": ["view"],
        ...
    }
    """
    name = models.CharField(max_length=100, unique=True, verbose_name="اسم الدور")
    description = models.TextField(blank=True, null=True, verbose_name="وصف الدور")
    permissions = models.JSONField(default=dict, verbose_name="الصلاحيات (JSON)")
    created_at = models.DateTimeField(auto_now_add=True)
    
    def __str__(self):
        return self.name

class UserProfile(models.Model):
    """
    بيانات إضافية للمستخدم (الملف الشخصي) وربط بالأدوار المخصصة (Roles)
    """
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='profile')
    roles = models.ManyToManyField(Role, blank=True, related_name='users', verbose_name="الأدوار")
    
    # Onboarding Data
    phone = models.CharField(max_length=20, blank=True, null=True, verbose_name="رقم الهاتف")
    department = models.CharField(max_length=100, blank=True, null=True, verbose_name="القسم")
    job_title = models.CharField(max_length=100, blank=True, null=True, verbose_name="المسمى الوظيفي")
    branch = models.CharField(max_length=100, blank=True, null=True, verbose_name="الفرع")
    profile_photo = models.ImageField(upload_to='profiles/', blank=True, null=True, verbose_name="الصورة الشخصية")
    
    # Preferences & System tracking
    preferred_lang = models.CharField(max_length=10, default='ar', verbose_name="لغة الواجهة")
    timezone = models.CharField(max_length=50, default='Africa/Cairo', verbose_name="المنطقة الزمنية")
    
    onboarding_completed = models.BooleanField(default=False, verbose_name="أكمل التهيئة؟")
    last_known_ip = models.GenericIPAddressField(null=True, blank=True, verbose_name="آخر IP مسجل")
    
    def __str__(self):
        return f"ملف {self.user.username}"
    
    def get_all_permissions(self):
        """
        تقوم بدمج كل الصلاحيات من جميع الأدوار المحددة للمستخدم
        إرجاع قاموس مدمج: {'module': set('action1', 'action2')}
        """
        # Admin / Superuser has full bypass in decorators, but here we can just return empty or all.
        perms = {}
        for role in self.roles.all():
            for module, actions in role.permissions.items():
                if module not in perms:
                    perms[module] = set()
                perms[module].update(actions)
        return perms

class UserActivityLog(models.Model):
    """
    جدول لتسجيل (أوديت) جميع حركات المستخدمين في النظام
    """
    ACTION_CHOICES = [
        ('LOGIN', 'تسجيل دخول'),
        ('LOGOUT', 'تسجيل خروج'),
        ('CREATE', 'إنشاء'),
        ('UPDATE', 'تعديل'),
        ('DELETE', 'حذف'),
        ('EXPORT', 'تصدير'),
        ('OTHER', 'أخرى'),
    ]

    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='activity_logs')
    action_type = models.CharField(max_length=20, choices=ACTION_CHOICES, verbose_name="نوع الحركة")
    module = models.CharField(max_length=50, verbose_name="الوحدة (Module)") # e.g., 'sales', 'financial', 'products'
    description = models.TextField(verbose_name="وصف الحركة") # e.g., 'أضاف منتج جديد: تفاح'
    
    ip_address = models.GenericIPAddressField(null=True, blank=True, verbose_name="عنوان الـ IP")
    user_agent = models.TextField(null=True, blank=True, verbose_name="المتصفح والجهاز")
    
    # Data Tracking
    before_data = models.JSONField(null=True, blank=True, verbose_name="البيانات قبل التعديل")
    after_data = models.JSONField(null=True, blank=True, verbose_name="البيانات بعد التعديل")
    
    timestamp = models.DateTimeField(default=timezone.now, verbose_name="وقت الحركة")

    def __str__(self):
        return f"{self.user} - {self.get_action_type_display()} - {self.timestamp}"
        
class UserIPHistory(models.Model):
    """
    تتبع عناوين الـ IP الخاصة بالمستخدم بمرور الوقت
    """
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='ip_history')
    ip_address = models.GenericIPAddressField(verbose_name="عنوان الـ IP")
    
    is_flagged = models.BooleanField(default=False, verbose_name="مشبوه (Flagged)")
    is_whitelisted = models.BooleanField(default=False, verbose_name="في القائمة البيضاء")
    is_blacklisted = models.BooleanField(default=False, verbose_name="في القائمة السوداء")
    
    first_seen = models.DateTimeField(default=timezone.now, verbose_name="أول ظهور")
    last_seen = models.DateTimeField(auto_now=True, verbose_name="آخر ظهور")

    class Meta:
        unique_together = ('user', 'ip_address')

    def __str__(self):
        return f"{self.ip_address} ({self.user.username})"

class SystemError(models.Model):
    """
    سجل الأخطاء التقنية (500 Errors) التي تحدث في النظام لتسهيل تتبعها وحلها
    """
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='system_errors')
    path = models.CharField(max_length=255, verbose_name="المسار (URL)")
    exception_type = models.CharField(max_length=255, verbose_name="نوع الخطأ")
    message = models.TextField(verbose_name="رسالة الخطأ")
    traceback = models.TextField(verbose_name="تفاصيل الخطأ (Traceback)")
    
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.TextField(null=True, blank=True)
    
    ERROR_SOURCE_CHOICES = [
        ('BACKEND', 'خلفية النظام (Django)'),
        ('FRONTEND', 'واجهة النظام (JavaScript)'),
    ]
    source = models.CharField(max_length=20, choices=ERROR_SOURCE_CHOICES, default='BACKEND', verbose_name="مصدر الخطأ")
    
    timestamp = models.DateTimeField(auto_now_add=True, verbose_name="وقت الحدوث")
    is_resolved = models.BooleanField(default=False, verbose_name="تم الحل؟")

    class Meta:
        ordering = ['-timestamp']

    def __str__(self):
        return f"{self.exception_type} at {self.path} ({self.timestamp})"
