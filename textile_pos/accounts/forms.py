from django import forms
from django.contrib.auth.models import User, Group
from django.contrib.auth.forms import AuthenticationForm

TAILWIND_INPUT = 'w-full px-4 py-2 mt-2 text-gray-700 bg-white border border-gray-300 rounded-md focus:border-teal-500 focus:outline-none focus:ring focus:ring-teal-300 focus:ring-opacity-40'

class LoginForm(AuthenticationForm):
    def __init__(self, *args, **kwargs):
        super(LoginForm, self).__init__(*args, **kwargs)
        self.fields['username'].widget.attrs.update({'class': TAILWIND_INPUT, 'placeholder': 'اسم المستخدم'})
        self.fields['password'].widget.attrs.update({'class': TAILWIND_INPUT, 'placeholder': 'كلمة المرور'})

class CreateUserForm(forms.ModelForm):
    ROLE_CHOICES = [
        ('employee', 'موظف (CRM فقط)'),
        ('manager', 'مدير (كامل الصلاحيات)'),
    ]
    
    role = forms.ChoiceField(choices=ROLE_CHOICES, label="نوع الصلاحية", widget=forms.Select(attrs={'class': TAILWIND_INPUT}))
    password = forms.CharField(label="كلمة المرور", widget=forms.PasswordInput(attrs={'class': TAILWIND_INPUT}))
    
    class Meta:
        model = User
        fields = ['username', 'first_name', 'last_name', 'email']
        widgets = {
            'username': forms.TextInput(attrs={'class': TAILWIND_INPUT}),
            'first_name': forms.TextInput(attrs={'class': TAILWIND_INPUT}),
            'last_name': forms.TextInput(attrs={'class': TAILWIND_INPUT}),
            'email': forms.EmailInput(attrs={'class': TAILWIND_INPUT}),
        }

    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_password(self.cleaned_data["password"])
        if commit:
            user.save()
            # تعيين المجموعة (Group) بناءً على اختيار المدير
            role = self.cleaned_data.get('role')
            if role == 'manager':
                group, _ = Group.objects.get_or_create(name='Managers')
                user.is_staff = True # للسماح بدخول لوحة الأدمن الخاصة بجانغو
                user.groups.add(group)
            else:
                group, _ = Group.objects.get_or_create(name='Employees')
                user.groups.add(group)
            user.save()
        return user