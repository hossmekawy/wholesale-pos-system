from django.urls import path
from . import views

urlpatterns = [
    # --- Products Management ---
    path('products/', views.product_list, name='product_list'),
    path('products/add/', views.product_create, name='product_create'),
    path('products/<int:pk>/', views.product_detail, name='product_detail'),
    path('products/<int:pk>/edit/', views.product_update, name='product_update'),
    path('products/<int:pk>/delete/', views.product_delete, name='product_delete'),

    # --- Warehouses Management (NEW) ---
    path('warehouses/', views.warehouse_list, name='warehouse_list'),
    path('warehouses/add/', views.warehouse_create, name='warehouse_create'),
    path('warehouses/<int:pk>/edit/', views.warehouse_update, name='warehouse_update'),
    path('warehouses/<int:pk>/delete/', views.warehouse_delete, name='warehouse_delete'),
    path('warehouses/transfer/', views.stock_transfer, name='stock_transfer'),

    # --- Suppliers Management ---
    path('suppliers/', views.supplier_list, name='supplier_list'),
    path('suppliers/add/', views.supplier_create, name='supplier_create'),
    path('suppliers/<int:pk>/edit/', views.supplier_update, name='supplier_update'),
    path('suppliers/<int:pk>/delete/', views.supplier_delete, name='supplier_delete'),
    
    # --- Categories Management ---
    path('categories/', views.category_list, name='category_list'),
    path('categories/add/', views.category_create, name='category_create'),
    path('categories/<int:pk>/edit/', views.category_update, name='category_update'),
    path('categories/<int:pk>/delete/', views.category_delete, name='category_delete'),
    
    # --- Stock Transactions ---
    path('transactions/', views.transaction_list, name='transaction_list'),
    path('transactions/add/', views.transaction_create, name='transaction_create'),
    
    # --- Sales Reports ---
    path('sales/list/', views.sold_items_list, name='sold_items_list'),
    path('sales/report/', views.sold_items_report, name='sold_items_report'),

    # --- Audit System (NEW) ---
    path('audit/', views.bulk_audit_view, name='bulk_audit'),
    path('audit/update/', views.update_product_stock_ajax, name='audit_update_ajax'),
]