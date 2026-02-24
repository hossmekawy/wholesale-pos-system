from django.shortcuts import render, redirect
from django.contrib.auth.views import LoginView
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth.models import User
from .forms import LoginForm, CreateUserForm

# دالة مساعدة لفحص هل المستخدم مدير أم لا
def is_manager(user):
    return user.is_superuser or user.groups.filter(name='Managers').exists()

# تسجيل الدخول
class CustomLoginView(LoginView):
    template_name = 'registration/login.html'
    authentication_form = LoginForm
    redirect_authenticated_user = True

# تسجيل الخروج (Custom View to handle GET requests)
def logout_view(request):
    logout(request)
    return redirect('login')

# إدارة المستخدمين (للمدراء فقط)
@login_required
@user_passes_test(is_manager)
def user_list(request):
    users = User.objects.all()
    return render(request, 'accounts/user_list.html', {'users': users, 'title': 'إدارة المستخدمين'})

@login_required
@user_passes_test(is_manager)
def user_create(request):
    if request.method == 'POST':
        form = CreateUserForm(request.POST)
        if form.is_valid():
            form.save()
            return redirect('user_list')
    else:
        form = CreateUserForm()
    return render(request, 'accounts/user_form.html', {'form': form, 'title': 'إضافة مستخدم جديد'})

@login_required
@user_passes_test(is_manager)
def user_delete(request, pk):
    try:
        user = User.objects.get(pk=pk)
        if not user.is_superuser: # منع حذف السوبر يوزر من هنا للأمان
            user.delete()
    except User.DoesNotExist:
        pass
    return redirect('user_list')