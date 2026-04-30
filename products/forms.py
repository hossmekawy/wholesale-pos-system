from django import forms
from .models import (
    Product, Category, Kind, Size, UnitOfMeasure,
    Supplier, StockTransaction, Warehouse, WarehouseStock,
    PurchaseOrder, PurchaseOrderItem,
)

TW_INPUT = 'w-full px-4 py-2 mt-1 text-gray-700 bg-white border border-gray-300 rounded-lg focus:border-teal-500 focus:outline-none focus:ring-2 focus:ring-teal-200'
TW_SELECT = 'w-full px-4 py-2 mt-1 text-gray-700 bg-white border border-gray-300 rounded-lg focus:border-teal-500 focus:outline-none focus:ring-2 focus:ring-teal-200'
TW_CHECK = 'w-5 h-5 text-teal-600 border-gray-300 rounded focus:ring-teal-500'
TW_TEXTAREA = 'w-full px-4 py-2 mt-1 text-gray-700 bg-white border border-gray-300 rounded-lg focus:border-teal-500 focus:outline-none focus:ring-2 focus:ring-teal-200'

# Keep old aliases for backward compat
TAILWIND_INPUT_CLASS = TW_INPUT
TAILWIND_SELECT_CLASS = TW_SELECT
TAILWIND_CHECKBOX_CLASS = TW_CHECK


class ProductForm(forms.ModelForm):
    sku = forms.CharField(
        required=False,
        widget=forms.TextInput(attrs={
            'class': TW_INPUT,
            'placeholder': 'كود المنتج (اتركه فارغاً للتوليد التلقائي)',
            'id': 'id_sku'
        })
    )
    barcode = forms.CharField(
        required=False,
        widget=forms.TextInput(attrs={
            'class': TW_INPUT,
            'placeholder': 'يُولَّد تلقائياً من SKU',
            'id': 'id_barcode',
            'readonly': 'readonly'
        })
    )

    class Meta:
        model = Product
        fields = [
            'name', 'sku', 'barcode', 'category', 'kind',
            'material', 'pattern', 'color',
            'cost_price', 'price_retail', 'price_semi_wholesale', 'price_wholesale',
            'unit_measure', 'low_stock_threshold', 'pieces_per_package', 'is_active',
            'supplier',
        ]
        widgets = {
            'name': forms.TextInput(attrs={'class': TW_INPUT, 'placeholder': 'أدخل اسم المنتج'}),
            'category': forms.Select(attrs={'class': TW_SELECT, 'id': 'id_category'}),
            'kind': forms.Select(attrs={'class': TW_SELECT, 'id': 'id_kind'}),
            'supplier': forms.Select(attrs={'class': TW_SELECT}),
            'material': forms.TextInput(attrs={'class': TW_INPUT, 'placeholder': 'مثال: قطن'}),
            'pattern': forms.TextInput(attrs={'class': TW_INPUT, 'placeholder': 'مثال: كاروهات'}),
            'color': forms.TextInput(attrs={'class': TW_INPUT}),
            'cost_price': forms.NumberInput(attrs={'class': TW_INPUT, 'id': 'id_cost_price', 'step': '0.01'}),
            'price_retail': forms.NumberInput(attrs={'class': TW_INPUT, 'id': 'id_price_retail', 'step': '0.01'}),
            'price_semi_wholesale': forms.NumberInput(attrs={'class': TW_INPUT, 'step': '0.01'}),
            'price_wholesale': forms.NumberInput(attrs={'class': TW_INPUT, 'step': '0.01'}),
            'unit_measure': forms.Select(attrs={'class': TW_SELECT}),
            'low_stock_threshold': forms.NumberInput(attrs={'class': TW_INPUT, 'step': '0.01'}),
            'pieces_per_package': forms.NumberInput(attrs={'class': TW_INPUT, 'min': '1'}),
            'is_active': forms.CheckboxInput(attrs={'class': TW_CHECK}),
        }


class CategoryForm(forms.ModelForm):
    class Meta:
        model = Category
        fields = ['name', 'description', 'is_active']
        widgets = {
            'name': forms.TextInput(attrs={'class': TW_INPUT, 'placeholder': 'اسم القسم'}),
            'description': forms.Textarea(attrs={'class': TW_TEXTAREA, 'rows': 3, 'placeholder': 'وصف مختصر للقسم'}),
            'is_active': forms.CheckboxInput(attrs={'class': TW_CHECK}),
        }


class KindForm(forms.ModelForm):
    class Meta:
        model = Kind
        fields = ['category', 'name', 'is_active']
        widgets = {
            'category': forms.Select(attrs={'class': TW_SELECT}),
            'name': forms.TextInput(attrs={'class': TW_INPUT, 'placeholder': 'اسم النوع'}),
            'is_active': forms.CheckboxInput(attrs={'class': TW_CHECK}),
        }


class SizeForm(forms.ModelForm):
    class Meta:
        model = Size
        fields = ['name', 'size_type', 'sort_order', 'is_active']
        widgets = {
            'name': forms.TextInput(attrs={'class': TW_INPUT, 'placeholder': 'مثال: XL أو 42'}),
            'size_type': forms.Select(attrs={'class': TW_SELECT}),
            'sort_order': forms.NumberInput(attrs={'class': TW_INPUT, 'min': '0'}),
            'is_active': forms.CheckboxInput(attrs={'class': TW_CHECK}),
        }


class UnitOfMeasureForm(forms.ModelForm):
    class Meta:
        model = UnitOfMeasure
        fields = ['name', 'abbreviation', 'is_active']
        widgets = {
            'name': forms.TextInput(attrs={'class': TW_INPUT, 'placeholder': 'اسم الوحدة (مثال: متر)'}),
            'abbreviation': forms.TextInput(attrs={'class': TW_INPUT, 'placeholder': 'اختصار (مثال: MTR)'}),
            'is_active': forms.CheckboxInput(attrs={'class': TW_CHECK}),
        }


class SupplierForm(forms.ModelForm):
    class Meta:
        model = Supplier
        fields = [
            'name', 'contact_name', 'phone', 'email', 'address',
            'supplier_type', 'opening_balance', 'credit_limit', 'notes', 'is_active',
        ]
        widgets = {
            'name': forms.TextInput(attrs={'class': TW_INPUT, 'placeholder': 'اسم الشركة أو المورد'}),
            'contact_name': forms.TextInput(attrs={'class': TW_INPUT, 'placeholder': 'اسم الشخص المسؤول'}),
            'phone': forms.TextInput(attrs={'class': TW_INPUT, 'placeholder': 'رقم الهاتف'}),
            'email': forms.EmailInput(attrs={'class': TW_INPUT, 'placeholder': 'example@email.com'}),
            'address': forms.Textarea(attrs={'class': TW_TEXTAREA, 'rows': 2, 'placeholder': 'العنوان بالتفصيل'}),
            'supplier_type': forms.Select(attrs={'class': TW_SELECT}),
            'opening_balance': forms.NumberInput(attrs={'class': TW_INPUT, 'step': '0.01', 'min': '0', 'placeholder': '0.00'}),
            'credit_limit': forms.NumberInput(attrs={'class': TW_INPUT, 'step': '0.01', 'min': '0', 'placeholder': '0.00'}),
            'notes': forms.Textarea(attrs={'class': TW_TEXTAREA, 'rows': 2, 'placeholder': 'ملاحظات إضافية...'}),
            'is_active': forms.CheckboxInput(attrs={'class': TW_CHECK}),
        }


class StockTransactionForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['warehouse'].empty_label = "-- اختر المخزن --"
        self.fields['warehouse'].required = True

    class Meta:
        model = StockTransaction
        fields = ['reference_number', 'warehouse', 'product', 'transaction_type', 'quantity', 'note']
        widgets = {
            'reference_number': forms.TextInput(attrs={'class': TW_INPUT, 'placeholder': 'رقم الفاتورة (اختياري)'}),
            'warehouse': forms.Select(attrs={'class': TW_SELECT}),
            'product': forms.Select(attrs={'class': TW_SELECT}),
            'transaction_type': forms.Select(attrs={'class': TW_SELECT}),
            'quantity': forms.NumberInput(attrs={'class': TW_INPUT, 'placeholder': 'الكمية'}),
            'note': forms.Textarea(attrs={'class': TW_TEXTAREA, 'rows': 2, 'placeholder': 'ملاحظات...'}),
        }


class WarehouseForm(forms.ModelForm):
    class Meta:
        model = Warehouse
        fields = ['name', 'address', 'is_active', 'is_sales_point', 'warehouse_type']
        widgets = {
            'name': forms.TextInput(attrs={'class': TW_INPUT, 'placeholder': 'اسم المخزن'}),
            'address': forms.Textarea(attrs={'class': TW_TEXTAREA, 'rows': 2, 'placeholder': 'عنوان المخزن'}),
            'is_active': forms.CheckboxInput(attrs={'class': TW_CHECK}),
            'is_sales_point': forms.CheckboxInput(attrs={'class': TW_CHECK}),
            'warehouse_type': forms.Select(attrs={'class': TW_SELECT}),
        }


class StockTransferForm(forms.Form):
    from_warehouse = forms.ModelChoiceField(
        queryset=Warehouse.objects.filter(is_active=True),
        label="من مخزن",
        widget=forms.Select(attrs={'class': TW_SELECT})
    )
    to_warehouse = forms.ModelChoiceField(
        queryset=Warehouse.objects.filter(is_active=True),
        label="إلى مخزن",
        widget=forms.Select(attrs={'class': TW_SELECT})
    )
    product = forms.ModelChoiceField(
        queryset=Product.objects.filter(is_active=True),
        label="المنتج",
        widget=forms.Select(attrs={'class': TW_SELECT})
    )
    quantity = forms.DecimalField(
        label="الكمية",
        widget=forms.NumberInput(attrs={'class': TW_INPUT})
    )
    note = forms.CharField(
        label="ملاحظات",
        required=False,
        widget=forms.Textarea(attrs={'class': TW_TEXTAREA, 'rows': 2})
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
                raise forms.ValidationError(
                    f"الرصيد غير كافي في {from_wh.name}. المتاح: {stock.quantity if stock else 0}"
                )


class PurchaseOrderForm(forms.ModelForm):
    class Meta:
        model = PurchaseOrder
        fields = ['supplier', 'destination_warehouse', 'expected_date', 'notes']
        widgets = {
            'supplier': forms.Select(attrs={'class': TW_SELECT}),
            'destination_warehouse': forms.Select(attrs={'class': TW_SELECT}),
            'expected_date': forms.DateInput(attrs={'class': TW_INPUT, 'type': 'date'}),
            'notes': forms.Textarea(attrs={'class': TW_TEXTAREA, 'rows': 2, 'placeholder': 'ملاحظات...'}),
        }