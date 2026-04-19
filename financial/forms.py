from django import forms
from .models import DailyShift, Transaction, Account


class StartShiftForm(forms.ModelForm):
    class Meta:
        model = DailyShift
        fields = ['start_balance']
        widgets = {
            'start_balance': forms.NumberInput(attrs={'class': 'form-control', 'step': 'any'}),
        }


class CloseShiftForm(forms.ModelForm):
    class Meta:
        model = DailyShift
        fields = ['actual_closing_balance', 'notes']
        widgets = {
            'actual_closing_balance': forms.NumberInput(attrs={
                'class': 'form-control',
                'step': 'any',
                'placeholder': 'أدخل المبلغ الموجود فعلياً في الدرج'
            }),
            'notes': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3,
                'placeholder': 'أي ملاحظات عن العجز أو الزيادة...'
            }),
        }


class TransactionForm(forms.ModelForm):
    class Meta:
        model = Transaction
        fields = ['account', 'transaction_type', 'amount', 'description', 'to_account']
        widgets = {
            'account': forms.Select(attrs={'class': 'form-select'}),
            'transaction_type': forms.Select(attrs={'class': 'form-select', 'id': 'trans_type'}),
            'amount': forms.NumberInput(attrs={'class': 'form-control', 'step': 'any', 'min': '0.01'}),
            'description': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'وصف العملية...'}),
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

        if t_type == 'TRANSFER' and account and to_acc and account == to_acc:
            raise forms.ValidationError("لا يمكن التحويل من حساب لنفسه!")

        if account and amount:
            # FIX: Include SUPPLIER_PAYMENT in balance check
            if t_type in ['EXPENSE', 'WITHDRAWAL', 'TRANSFER', 'SUPPLIER_PAYMENT', 'REFUND']:
                if account.balance < amount:
                    raise forms.ValidationError(
                        f"رصيد الحساب ({account.balance} ج.م) لا يكفي لإتمام هذه العملية ({amount} ج.م)."
                    )

        if amount and amount <= 0:
            raise forms.ValidationError("يجب أن يكون المبلغ أكبر من صفر.")

        return cleaned_data


class AccountForm(forms.ModelForm):
    """Form for creating/editing financial accounts"""
    class Meta:
        model = Account
        fields = ['name', 'account_type', 'balance', 'is_active']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'اسم الحساب'}),
            'account_type': forms.Select(attrs={'class': 'form-select'}),
            'balance': forms.NumberInput(attrs={'class': 'form-control', 'step': 'any', 'placeholder': '0.00'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }
        labels = {
            'name': 'اسم الحساب',
            'account_type': 'نوع الحساب',
            'balance': 'الرصيد الابتدائي',
            'is_active': 'نشط',
        }
        help_texts = {
            'balance': 'يُستخدم عند إنشاء الحساب فقط. لاحقاً تتغير الأرصدة عبر المعاملات.',
        }