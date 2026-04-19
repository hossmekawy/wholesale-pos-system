from django.db import models

class SystemSetting(models.Model):
    shop_name = models.CharField(max_length=200, default="تكس تايل POS", verbose_name="اسم المحل")
    address = models.TextField(blank=True, default="العنوان الافتراضي", verbose_name="العنوان")
    phone = models.CharField(max_length=50, blank=True, default="01000000000", verbose_name="أرقام الهاتف")
    
    # Logo stored as Base64 string
    logo_base64 = models.TextField(blank=True, null=True, verbose_name="كود اللوجو (Base64)")
    
    # Receipt Footer
    return_policy = models.TextField(blank=True, default="البضاعة المباعة ترد وتستبدل خلال 14 يوم", verbose_name="سياسة الاسترجاع")
    thank_you_text = models.CharField(max_length=200, default="شكراً لزيارتكم", verbose_name="رسالة الشكر")
    
    # QR Options
    show_qr = models.BooleanField(default=True, verbose_name="إظهار QR Code")
    qr_link = models.CharField(max_length=255, blank=True, verbose_name="رابط QR Code (اختياري)")

    # Printer Settings (Added)
    printer_name = models.CharField(max_length=255, blank=True, null=True, verbose_name="اسم الطابعة الأساسية (Direct Print)")
    
    # Notification Sound (New)
    notification_sound = models.FileField(upload_to='sounds/', blank=True, null=True, verbose_name="صوت التنبيه (MP3)")

    # Email Settings
    gmail_sender_email = models.EmailField(blank=True, default='', verbose_name="بريد Gmail المرسل")
    gmail_app_password = models.CharField(max_length=64, blank=True, default='', verbose_name="كلمة مرور التطبيق")
    email_recipients = models.TextField(blank=True, default='', verbose_name="المستلمون (مفصولين بفواصل)")
    
    def save(self, *args, **kwargs):
        # ضمان وجود ID=1 دائماً (Singleton)
        self.pk = 1
        super(SystemSetting, self).save(*args, **kwargs)

    def __str__(self):
        return "إعدادات النظام"