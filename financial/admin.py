from django.contrib import admin
from .models import Account, DailyShift, Transaction

@admin.register(Account)
class AccountAdmin(admin.ModelAdmin):
    list_display = ('name', 'account_type', 'balance', 'is_active')
    list_filter = ('account_type', 'is_active')
    search_fields = ('name',)

@admin.register(DailyShift)
class DailyShiftAdmin(admin.ModelAdmin):
    list_display = ('id', 'employee', 'start_time', 'end_time', 'is_closed', 'difference')
    list_filter = ('is_closed', 'start_time')
    search_fields = ('employee__username',)

@admin.register(Transaction)
class TransactionAdmin(admin.ModelAdmin):
    list_display = ('id', 'transaction_type', 'amount', 'account', 'created_by', 'created_at')
    list_filter = ('transaction_type', 'created_at', 'account')
    search_fields = ('description', 'created_by__username')