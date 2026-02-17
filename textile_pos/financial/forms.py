from django import forms
from .models import DailyShift, Transaction, Account

class StartShiftForm(forms.ModelForm):
    class Meta:
        model = DailyShift
        fields = ['start_balance']
        widgets = {
            # Changed step from '0.1' to 'any' to allow any decimal precision
            'start_balance': forms.NumberInput(attrs={'class': 'form-control', 'step': 'any'}),
        }

class CloseShiftForm(forms.ModelForm):
    class Meta:
        model = DailyShift
        fields = ['actual_closing_balance', 'notes']
        widgets = {
            # Changed step to 'any' to avoid "nearest valid values" error
            'actual_closing_balance': forms.NumberInput(attrs={
                'class': 'form-control', 
                'step': 'any', 
                'placeholder': 'أدخل المبلغ الموجود فعلياً في الدرج'
            }),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'أي ملاحظات عن العجز أو الزيادة...'}),
        }

class TransactionForm(forms.ModelForm):
    class Meta:
        model = Transaction
        fields = ['account', 'transaction_type', 'amount', 'description', 'to_account']
        widgets = {
            'account': forms.Select(attrs={'class': 'form-select'}),
            'transaction_type': forms.Select(attrs={'class': 'form-select', 'id': 'trans_type'}),
            # Changed step to 'any' for general transactions as well
            'amount': forms.NumberInput(attrs={'class': 'form-control', 'step': 'any'}),
            'description': forms.TextInput(attrs={'class': 'form-control'}),
            'to_account': forms.Select(attrs={'class': 'form-select', 'id': 'to_account_field'}),
        }
    
    def clean(self):
        cleaned_data = super().clean()
        t_type = cleaned_data.get("transaction_type")
        to_acc = cleaned_data.get("to_account")
        account = cleaned_data.get("account")
        amount = cleaned_data.get("amount")

        if t_type == 'TRANSFER' and not to_acc:
            raise forms.ValidationError("يجب اختيار الحساب المحول إليه في حالة التحويل.")
        
        if account and amount:
            if t_type in ['EXPENSE', 'WITHDRAWAL', 'TRANSFER'] and account.balance < amount:
                raise forms.ValidationError("رصيد الحساب لا يكفي لإتمام هذه العملية.")