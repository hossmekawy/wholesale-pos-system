from django.urls import path
from . import views

app_name = 'financial'

urlpatterns = [
    path('', views.financial_dashboard, name='dashboard'),
    path('transactions/', views.all_transactions, name='all_transactions'),
    path('transactions/print/', views.print_all_transactions, name='print_all_transactions'), # New Print URL
    path('history/', views.shift_history, name='shift_history'),
    path('shift/start/', views.start_shift, name='start_shift'),
    path('shift/close/<int:pk>/', views.close_shift, name='close_shift'),
    path('shift/print/<int:pk>/', views.print_shift_summary, name='print_shift_summary'),
    path('transaction/add/', views.add_transaction, name='add_transaction'),
]