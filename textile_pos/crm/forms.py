from django import forms
from .models import Customer

TAILWIND_INPUT_CLASS = 'w-full px-4 py-2 mt-2 text-gray-700 bg-white border border-gray-300 rounded-md focus:border-teal-500 focus:outline-none focus:ring focus:ring-teal-300 focus:ring-opacity-40'

class CustomerForm(forms.ModelForm):
    class Meta:
        model = Customer
        fields = ['first_name', 'last_name', 'phone', 'address', 'customer_type']
        widgets = {
            'first_name': forms.TextInput(attrs={'class': TAILWIND_INPUT_CLASS, 'placeholder': 'الاسم الأول'}),
            'last_name': forms.TextInput(attrs={'class': TAILWIND_INPUT_CLASS, 'placeholder': 'الاسم الثاني أو العائلة'}),
            'phone': forms.TextInput(attrs={'class': TAILWIND_INPUT_CLASS, 'placeholder': 'رقم الهاتف'}),
            'address': forms.Textarea(attrs={'class': TAILWIND_INPUT_CLASS, 'rows': 3, 'placeholder': 'العنوان (اختياري)'}),
            'customer_type': forms.Select(attrs={'class': TAILWIND_INPUT_CLASS}),
        }