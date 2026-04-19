from django import forms
from django.contrib.auth.models import User
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm
from .models import UserProfile

TAILWIND_INPUT = 'w-full px-4 py-2 mt-2 text-gray-700 bg-white border border-gray-300 rounded-md focus:border-indigo-500 focus:outline-none focus:ring focus:ring-indigo-300 focus:ring-opacity-40'

class LoginForm(AuthenticationForm):
    def __init__(self, *args, **kwargs):
        super(LoginForm, self).__init__(*args, **kwargs)
        self.fields['username'].widget.attrs.update({'class': TAILWIND_INPUT, 'placeholder': 'اسم المستخدم', 'dir': 'ltr'})
        self.fields['password'].widget.attrs.update({'class': TAILWIND_INPUT, 'placeholder': 'كلمة المرور', 'dir': 'ltr'})

class CreateUserForm(forms.ModelForm):
    """
    نموذج إضافة مستخدم جديد (معدل ليتوافق مع نظام الأدوار الجديد RBAC بدلاً من Groups)
    """
    password = forms.CharField(label="كلمة المرور", widget=forms.PasswordInput(attrs={'class': TAILWIND_INPUT, 'dir': 'ltr'}))
    
    class Meta:
        model = User
        fields = ['username', 'first_name', 'last_name', 'email', 'is_superuser', 'is_active']
        widgets = {
            'username': forms.TextInput(attrs={'class': TAILWIND_INPUT, 'dir': 'ltr'}),
            'first_name': forms.TextInput(attrs={'class': TAILWIND_INPUT}),
            'last_name': forms.TextInput(attrs={'class': TAILWIND_INPUT}),
            'email': forms.EmailInput(attrs={'class': TAILWIND_INPUT, 'dir': 'ltr'}),
            'is_superuser': forms.CheckboxInput(attrs={'class': 'w-5 h-5 text-indigo-600 rounded'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'w-5 h-5 text-emerald-600 rounded'})
        }

    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_password(self.cleaned_data["password"])
        if commit:
            user.save()
        return user

class EditUserForm(forms.ModelForm):
    """
    نموذج تعديل المستخدم (بدون تعديل كلمة المرور)
    """
    class Meta:
        model = User
        fields = ['username', 'first_name', 'last_name', 'email', 'is_superuser', 'is_active']
        widgets = {
            'username': forms.TextInput(attrs={'class': TAILWIND_INPUT, 'dir': 'ltr'}),
            'first_name': forms.TextInput(attrs={'class': TAILWIND_INPUT}),
            'last_name': forms.TextInput(attrs={'class': TAILWIND_INPUT}),
            'email': forms.EmailInput(attrs={'class': TAILWIND_INPUT, 'dir': 'ltr'}),
            'is_superuser': forms.CheckboxInput(attrs={'class': 'w-5 h-5 text-indigo-600 rounded'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'w-5 h-5 text-emerald-600 rounded'})
        }


class ProfileUserForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ['first_name', 'last_name', 'email']
        widgets = {
            'first_name': forms.TextInput(attrs={'class': TAILWIND_INPUT, 'placeholder': 'الاسم الأول'}),
            'last_name': forms.TextInput(attrs={'class': TAILWIND_INPUT, 'placeholder': 'الاسم الأخير'}),
            'email': forms.EmailInput(attrs={'class': TAILWIND_INPUT, 'dir': 'ltr', 'placeholder': 'email@example.com'}),
        }


class ProfileDetailsForm(forms.ModelForm):
    class Meta:
        model = UserProfile
        fields = ['phone', 'department', 'job_title', 'branch', 'profile_photo']
        widgets = {
            'phone': forms.TextInput(attrs={'class': TAILWIND_INPUT, 'dir': 'ltr', 'placeholder': '01xxxxxxxxx'}),
            'department': forms.TextInput(attrs={'class': TAILWIND_INPUT, 'placeholder': 'القسم'}),
            'job_title': forms.TextInput(attrs={'class': TAILWIND_INPUT, 'placeholder': 'المسمى الوظيفي'}),
            'branch': forms.TextInput(attrs={'class': TAILWIND_INPUT, 'placeholder': 'الفرع'}),
            'profile_photo': forms.ClearableFileInput(attrs={'class': 'block w-full text-sm text-gray-700 file:mr-3 file:py-2 file:px-4 file:rounded-lg file:border-0 file:text-sm file:font-bold file:bg-teal-50 file:text-teal-700 hover:file:bg-teal-100'}),
        }


class ProfilePasswordChangeForm(PasswordChangeForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['old_password'].widget.attrs.update({'class': TAILWIND_INPUT, 'dir': 'ltr', 'placeholder': 'كلمة المرور الحالية'})
        self.fields['new_password1'].widget.attrs.update({'class': TAILWIND_INPUT, 'dir': 'ltr', 'placeholder': 'كلمة المرور الجديدة'})
        self.fields['new_password2'].widget.attrs.update({'class': TAILWIND_INPUT, 'dir': 'ltr', 'placeholder': 'تأكيد كلمة المرور الجديدة'})