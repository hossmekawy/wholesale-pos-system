from django.contrib import admin
from django.urls import path, include
from textile_pos.admin_site import CustomAdminSite

# Monkey-patch the default admin.site to use our custom class
# This preserves all existing model registrations from app admin.py files
admin.site.__class__ = CustomAdminSite
admin.site.site_header = "MR MEKAWY | لوحة الإدارة"
admin.site.site_title  = "MR MEKAWY Admin"
admin.site.index_title = "لوحة التحكم الرئيسية"

urlpatterns = [
    path('admin/', admin.site.urls),

    # Authentication & User Management
    path('accounts/', include('accounts.urls')),

    # Dashboard & Inventory (Root URL points here)
    path('', include('dashboard.urls')),
    path('products/', include('products.urls')),

    # CRM (Customer Relationship Management)
    path('crm/', include('crm.urls')),

    # Sales & POS System
    path('sales/', include('sales.urls')),
    path('', include('settings.urls')),
    
    # Search System
    path('search/', include('search_system.urls')),
    
    # camera live
    path('camera/', include('camera_view.urls')),
    
    path('shipping/', include('shipping.urls')),
    
    path('financial/', include('financial.urls', namespace='financial')),
    path('notifications/', include('notifications.urls')),
]