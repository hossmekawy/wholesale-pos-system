from django.contrib import admin
from django.contrib.auth.models import User, Group
from django.contrib.auth.admin import UserAdmin, GroupAdmin

# تعريب عناوين لوحة التحكم الرئيسية
admin.site.site_header = "إدارة نظام تكس تايل POS"
admin.site.site_title = "تكس تايل POS"
admin.site.index_title = "لوحة التحكم الرئيسية"

# يمكننا إلغاء تسجيل النماذج الافتراضية وإعادة تسجيلها إذا أردنا تخصيصها مستقبلاً
# حالياً سنتركها كما هي ولكن العناوين أعلاه ستغير واجهة الدخول والقائمة الرئيسية