from django.urls import path
from . import views

urlpatterns = [
    path('', views.dashboard, name='dashboard'),
    path('margin-report/', views.margin_report, name='margin_report'),
    path('sales-profit-report/', views.sales_profit_report, name='sales_profit_report'),
]