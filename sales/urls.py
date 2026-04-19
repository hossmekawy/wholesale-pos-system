from django.urls import path
from . import views

urlpatterns = [
    # Main POS & Dashboard (Desktop)
    path('pos/', views.pos_view, name='pos_view'),
    path('pos/drafts/save/', views.save_draft_ajax, name='save_draft_ajax'),
    path('pos/drafts/list/', views.list_drafts_ajax, name='list_drafts_ajax'),
    path('pos/drafts/<int:pk>/', views.get_draft_ajax, name='get_draft_ajax'),
    path('pos/drafts/<int:pk>/delete/', views.delete_draft_ajax, name='delete_draft_ajax'),
    path('pos/drafts/<int:pk>/print/', views.draft_invoice_view, name='draft_invoice_view'),

    # Mobile POS
    path('pos/mobile/', views.pos_mobile, name='pos_mobile'),
    
    # Orders Management
    path('orders/', views.order_list, name='order_list'),
    path('orders/report/', views.order_report, name='order_report'),
    
    # Invoice & Details
    path('invoice/<int:pk>/', views.order_invoice, name='order_invoice'),
    path('orders/<int:pk>/', views.order_invoice, name='order_detail'),
    path('orders/<int:pk>/invoice/', views.order_invoice, name='order_invoice_specific'),
    path('invoice/pdf/<int:pk>/', views.download_invoice_pdf, name='download_invoice_pdf'),
    
    # Direct Print (AJAX) - NEW
    path('invoice/print-direct/<int:pk>/', views.print_receipt_backend, name='print_receipt_backend'),

    
    # Factory/Tailoring
    path('factory/', views.factory_list, name='factory_list'),
    path('factory/invoice/<int:pk>/', views.factory_invoice, name='factory_invoice'),
    
    # Refunds & Returns (UPDATED)
    path('refund/', views.refund_view, name='refund_view'),
    path('api/get-order-details/', views.get_order_details_ajax, name='get_order_details_ajax'), # New API
    
    # Expenses
    path('expenses/', views.expense_list, name='expense_list'),
    path('expenses/invoice/<int:pk>/', views.expense_invoice, name='expense_invoice'),
    
    # Financial Statement
    path('financial/', views.financial_statement, name='financial_statement'),

    # AJAX APIs
    path('api/create-customer/', views.create_customer_ajax, name='create_customer_ajax'),
    path('api/submit-order/', views.submit_order_ajax, name='submit_order_ajax'),
    path('api/update-tailoring-status/', views.update_tailoring_status_ajax, name='update_tailoring_status_ajax'),
    path('api/delete-order/', views.delete_order_ajax, name='delete_order_ajax'),
    path('api/edit-order/', views.edit_order_ajax, name='edit_order_ajax'),
]   