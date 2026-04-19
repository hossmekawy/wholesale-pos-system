from django.urls import path
from . import views

app_name = 'financial'

urlpatterns = [
    # Dashboard
    path('', views.financial_dashboard, name='dashboard'),

    # Transactions
    path('transactions/', views.all_transactions, name='all_transactions'),
    path('transactions/print/', views.print_all_transactions, name='print_all_transactions'),
    path('transaction/add/', views.add_transaction, name='add_transaction'),

    # Withdrawal (سحب) — dedicated page
    path('withdrawal/', views.withdrawal_view, name='withdrawal'),

    # Shift Management
    path('history/', views.shift_history, name='shift_history'),
    path('shift/start/', views.start_shift, name='start_shift'),
    path('shift/close/<int:pk>/', views.close_shift, name='close_shift'),
    path('shift/print/<int:pk>/', views.print_shift_summary, name='print_shift_summary'),

    # Account Management
    path('accounts/', views.account_list, name='account_list'),
    path('accounts/create/', views.account_create, name='account_create'),
    path('accounts/<int:pk>/edit/', views.account_edit, name='account_edit'),
    path('accounts/<int:pk>/', views.account_detail, name='account_detail'),
]