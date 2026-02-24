from django import forms
from .models import Product, Category, Supplier, StockTransaction, Warehouse, WarehouseStock

TAILWIND_INPUT_CLASS = 'w-full px-4 py-2 mt-2 text-gray-700 bg-white border border-gray-300 rounded-md focus:border-teal-500 focus:outline-none focus:ring focus:ring-teal-300 focus:ring-opacity-40'
TAILWIND_SELECT_CLASS = 'w-full px-4 py-2 mt-2 text-gray-700 bg-white border border-gray-300 rounded-md focus:border-teal-500 focus:outline-none focus:ring focus:ring-teal-300 focus:ring-opacity-40'
TAILWIND_CHECKBOX_CLASS = 'w-5 h-5 text-teal-600 border-gray-300 rounded focus:ring-teal-500'

class ProductForm(forms.ModelForm):
    # Make SKU optional so the user can leave it empty for auto-generation
    sku = forms.CharField(
        required=False, 
        widget=forms.TextInput(attrs={'class': TAILWIND_INPUT_CLASS, 'placeholder': 'كود المنتج (اتركه فارغاً للتوليد التلقائي)'})
    )

    class Meta:
        model = Product
        fields = [
            'name', 'sku', 'category', 'supplier',
            'material', 'pattern', 'color',
            'cost_price', 'price_retail', 'price_semi_wholesale', 'price_wholesale',
            'unit_measure', 'low_stock_threshold', 'pieces_per_package', 'is_active'
        ]
        # Note: stock_quantity is removed from here because it should be managed via Warehouses
        widgets = {
            'name': forms.TextInput(attrs={'class': TAILWIND_INPUT_CLASS, 'placeholder': 'أدخل اسم المنتج'}),
            # 'sku': widget is now defined in the field definition above
            'category': forms.Select(attrs={'class': TAILWIND_SELECT_CLASS}),
            'supplier': forms.Select(attrs={'class': TAILWIND_SELECT_CLASS}),
            'material': forms.TextInput(attrs={'class': TAILWIND_INPUT_CLASS, 'placeholder': 'مثال: قطن'}),
            'pattern': forms.TextInput(attrs={'class': TAILWIND_INPUT_CLASS, 'placeholder': 'مثال: كاروهات'}),
            'color': forms.TextInput(attrs={'class': TAILWIND_INPUT_CLASS}),
            'cost_price': forms.NumberInput(attrs={'class': TAILWIND_INPUT_CLASS}),
            'price_retail': forms.NumberInput(attrs={'class': TAILWIND_INPUT_CLASS}),
            'price_semi_wholesale': forms.NumberInput(attrs={'class': TAILWIND_INPUT_CLASS}),
            'price_wholesale': forms.NumberInput(attrs={'class': TAILWIND_INPUT_CLASS}),
            'unit_measure': forms.Select(attrs={'class': TAILWIND_SELECT_CLASS}),
            'low_stock_threshold': forms.NumberInput(attrs={'class': TAILWIND_INPUT_CLASS}),
            'pieces_per_package': forms.NumberInput(attrs={'class': TAILWIND_INPUT_CLASS, 'min': '1'}),
            'is_active': forms.CheckboxInput(attrs={'class': TAILWIND_CHECKBOX_CLASS}),
        }

class CategoryForm(forms.ModelForm):
    class Meta:
        model = Category
        fields = ['name', 'description']
        widgets = {
            'name': forms.TextInput(attrs={'class': TAILWIND_INPUT_CLASS, 'placeholder': 'اسم القسم'}),
            'description': forms.Textarea(attrs={'class': TAILWIND_INPUT_CLASS, 'rows': 3, 'placeholder': 'وصف مختصر للقسم'}),
        }

class SupplierForm(forms.ModelForm):
    class Meta:
        model = Supplier
        fields = ['name', 'contact_name', 'phone', 'email', 'address']
        widgets = {
            'name': forms.TextInput(attrs={'class': TAILWIND_INPUT_CLASS, 'placeholder': 'اسم الشركة أو المورد'}),
            'contact_name': forms.TextInput(attrs={'class': TAILWIND_INPUT_CLASS, 'placeholder': 'اسم الشخص المسؤول'}),
            'phone': forms.TextInput(attrs={'class': TAILWIND_INPUT_CLASS, 'placeholder': 'رقم الهاتف'}),
            'email': forms.EmailInput(attrs={'class': TAILWIND_INPUT_CLASS, 'placeholder': 'example@email.com'}),
            'address': forms.Textarea(attrs={'class': TAILWIND_INPUT_CLASS, 'rows': 3, 'placeholder': 'العنوان بالتفصيل'}),
        }

class StockTransactionForm(forms.ModelForm):
    class Meta:
        model = StockTransaction
        fields = ['reference_number', 'warehouse', 'product', 'transaction_type', 'quantity', 'unit_price', 'discount', 'note']
        widgets = {
            'reference_number': forms.TextInput(attrs={'class': TAILWIND_INPUT_CLASS, 'placeholder': 'رقم الفاتورة (اختياري)'}),
            'warehouse': forms.Select(attrs={'class': TAILWIND_SELECT_CLASS}),
            'product': forms.Select(attrs={'class': TAILWIND_SELECT_CLASS}),
            'transaction_type': forms.Select(attrs={'class': TAILWIND_SELECT_CLASS}),
            'quantity': forms.NumberInput(attrs={'class': TAILWIND_INPUT_CLASS, 'placeholder': 'الكمية'}),
            'unit_price': forms.NumberInput(attrs={'class': TAILWIND_INPUT_CLASS, 'placeholder': 'سعر البيع'}),
            'discount': forms.NumberInput(attrs={'class': TAILWIND_INPUT_CLASS, 'placeholder': 'قيمة الخصم'}),
            'note': forms.Textarea(attrs={'class': TAILWIND_INPUT_CLASS, 'rows': 2, 'placeholder': 'ملاحظات...'}),
        }

class WarehouseForm(forms.ModelForm):
    class Meta:
        model = Warehouse
        fields = ['name', 'address', 'is_active', 'is_sales_point']
        widgets = {
            'name': forms.TextInput(attrs={'class': TAILWIND_INPUT_CLASS, 'placeholder': 'اسم المخزن'}),
            'address': forms.Textarea(attrs={'class': TAILWIND_INPUT_CLASS, 'rows': 2, 'placeholder': 'عنوان المخزن'}),
            'is_active': forms.CheckboxInput(attrs={'class': TAILWIND_CHECKBOX_CLASS}),
            'is_sales_point': forms.CheckboxInput(attrs={'class': TAILWIND_CHECKBOX_CLASS}),
        }

class StockTransferForm(forms.Form):
    from_warehouse = forms.ModelChoiceField(
        queryset=Warehouse.objects.filter(is_active=True),
        label="من مخزن",
        widget=forms.Select(attrs={'class': TAILWIND_SELECT_CLASS})
    )
    to_warehouse = forms.ModelChoiceField(
        queryset=Warehouse.objects.filter(is_active=True),
        label="إلى مخزن",
        widget=forms.Select(attrs={'class': TAILWIND_SELECT_CLASS})
    )
    product = forms.ModelChoiceField(
        queryset=Product.objects.filter(is_active=True),
        label="المنتج",
        widget=forms.Select(attrs={'class': TAILWIND_SELECT_CLASS})
    )
    quantity = forms.DecimalField(
        label="الكمية",
        widget=forms.NumberInput(attrs={'class': TAILWIND_INPUT_CLASS})
    )
    note = forms.CharField(
        label="ملاحظات",
        required=False,
        widget=forms.Textarea(attrs={'class': TAILWIND_INPUT_CLASS, 'rows': 2})
    )

    def clean(self):
        cleaned_data = super().clean()
        from_wh = cleaned_data.get('from_warehouse')
        to_wh = cleaned_data.get('to_warehouse')
        product = cleaned_data.get('product')
        qty = cleaned_data.get('quantity')

        if from_wh == to_wh:
            raise forms.ValidationError("لا يمكن التحويل لنفس المخزن")

        if from_wh and product and qty:
            stock = WarehouseStock.objects.filter(warehouse=from_wh, product=product).first()
            if not stock or stock.quantity < qty:
                raise forms.ValidationError(f"الرصيد غير كافي في {from_wh.name}. المتاح: {stock.quantity if stock else 0}")