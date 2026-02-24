from django.urls import path
from . import views

urlpatterns = [
    path('', views.customer_list, name='customer_list'),
    path('print-all/', views.customer_list_print, name='customer_list_print'), # رابط جديد
    path('add/', views.customer_create, name='customer_create'),
    path('<int:pk>/', views.customer_detail, name='customer_detail'),
    path('<int:pk>/edit/', views.customer_update, name='customer_update'),
    path('<int:pk>/delete/', views.customer_delete, name='customer_delete'),
    path('<int:pk>/pay/', views.customer_pay_debt, name='customer_pay_debt'),
    path('payment-receipt/<int:order_id>/', views.payment_receipt, name='payment_receipt'),
    path('<int:pk>/report/', views.customer_report, name='customer_report'),
]