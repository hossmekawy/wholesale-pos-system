from django.urls import path
from . import views

urlpatterns = [
    # --- PUBLIC ROUTE ---
    path('p/<str:sku>/', views.public_product_detail, name='public_product_detail'),

    # --- Products Management ---
    path('products/', views.product_list, name='product_list'),
    
    # EXPORT & IMPORT URLS
    path('products/export/excel/', views.export_products_excel, name='export_products_excel'),
    path('products/export/pdf/', views.export_products_pdf, name='export_products_pdf'),
    path('products/export/barcode/', views.export_products_barcode, name='export_products_barcode'),
    path('products/print/qrs/', views.print_product_qrs, name='print_product_qrs'), # NEW: Print QRs
    path('products/import/excel/', views.import_products_excel, name='import_products_excel'),
    path('products/import/template/', views.download_import_template, name='download_import_template'),

    path('products/add/', views.product_create, name='product_create'),
    path('products/bulk-add/', views.bulk_product_add_view, name='bulk_product_add'),
    path('api/products/bulk-save/', views.bulk_product_save_ajax, name='bulk_product_save_ajax'),
    
    # BULK PRICE MANAGEMENT
    path('products/bulk-price/', views.bulk_price_manage, name='bulk_price_manage'),
    path('api/products/bulk-price/save/', views.bulk_price_save_api, name='bulk_price_save_api'),
    
    # BULK COST PRICE MANAGEMENT
    path('products/bulk-cost-price/', views.bulk_cost_price_manage, name='bulk_cost_price_manage'),
    path('api/products/bulk-cost-price/save/', views.bulk_cost_price_save_api, name='bulk_cost_price_save_api'),

    path('products/<int:pk>/', views.product_detail, name='product_detail'),
    path('products/<int:pk>/report/pdf/', views.product_report_pdf, name='product_report_pdf'),
    path('products/<int:pk>/report/excel/', views.product_report_excel, name='product_report_excel'),
    path('products/<int:pk>/edit/', views.product_update, name='product_update'),
    path('products/<int:pk>/delete/', views.product_delete, name='product_delete'),

    # --- Warehouses Management ---
    path('warehouses/', views.warehouse_list, name='warehouse_list'),
    path('warehouses/add/', views.warehouse_create, name='warehouse_create'),
    path('warehouses/transfer/', views.bulk_transfer_view, name='stock_transfer'), 
    path('warehouses/transfer/single/', views.stock_transfer, name='stock_transfer_single'), 
    path('api/warehouses/transfer/save/', views.bulk_transfer_save_api, name='bulk_transfer_save_api'),
    path('warehouses/<int:pk>/', views.warehouse_detail, name='warehouse_detail'),
    path('warehouses/<int:pk>/edit/', views.warehouse_update, name='warehouse_update'),
    path('warehouses/<int:pk>/delete/', views.warehouse_delete, name='warehouse_delete'),
    path('warehouses/<int:pk>/export/excel/', views.warehouse_export_excel, name='warehouse_export_excel'),
    path('warehouses/<int:pk>/print/<str:print_format>/', views.warehouse_print, name='warehouse_print'),

    # --- Suppliers Management ---
    path('suppliers/', views.supplier_list, name='supplier_list'),
    path('suppliers/add/', views.supplier_create, name='supplier_create'),
    path('suppliers/<int:pk>/edit/', views.supplier_update, name='supplier_update'),
    path('suppliers/<int:pk>/delete/', views.supplier_delete, name='supplier_delete'),
    path('suppliers/<int:pk>/profile/', views.supplier_profile, name='supplier_profile'),
    path('suppliers/<int:pk>/add-purchase/', views.supplier_add_purchase, name='supplier_add_purchase'),
    path('suppliers/<int:pk>/add-payment/', views.supplier_add_payment, name='supplier_add_payment'),
    
    # --- Categories Management ---
    path('categories/', views.category_list, name='category_list'),
    path('categories/add/', views.category_create, name='category_create'),
    path('categories/<int:pk>/edit/', views.category_update, name='category_update'),
    path('categories/<int:pk>/delete/', views.category_delete, name='category_delete'),
    
    # --- Stock Transactions ---
    path('transactions/', views.transaction_list, name='transaction_list'),
    path('transactions/add/', views.transaction_create, name='transaction_create'),
    path('transactions/bulk/add/', views.bulk_transaction_create, name='bulk_transaction_create'),
    path('transactions/pos-bulk-transfer/', views.pos_bulk_transfer_api, name='pos_bulk_transfer_api'),
    path('transactions/pos-stock-movement/', views.pos_stock_movement_api, name='pos_stock_movement_api'),
    
    # --- Sales Reports ---
    path('sales/list/', views.sold_items_list, name='sold_items_list'),
    path('sales/report/', views.sold_items_report, name='sold_items_report'),

    # --- Audit System ---
    path('audit/', views.bulk_audit_view, name='bulk_audit'),
    path('audit/get-stocks/<int:pk>/', views.get_warehouse_stocks_ajax, name='get_warehouse_stocks_ajax'),
    path('audit/update/', views.update_product_stock_ajax, name='audit_update_ajax'),

    # --- Costing Tool (تكاليف) ---
    path('costing/', views.costing_view, name='costing_view'),
    path('costing/history/', views.costing_list_view, name='costing_list'),
    path('costing/<int:pk>/print/', views.costing_print_view, name='costing_print'),
    path('api/products/update-cost/', views.api_update_product_cost, name='api_update_product_cost'),
    path('api/products/search-costing/', views.api_search_products, name='api_search_products'),
    path('api/products/save-costing/', views.api_save_costing, name='api_save_costing'),
]
