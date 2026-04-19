from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.csrf import csrf_exempt
from django.http import JsonResponse
import json
from django.contrib.auth.views import LoginView
from django.contrib.auth import logout
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.contrib import messages
from django.db.models import Count, Q
from django.utils import timezone
import subprocess
from .forms import (
    LoginForm, CreateUserForm, EditUserForm,
    ProfileUserForm, ProfileDetailsForm, ProfilePasswordChangeForm
)
from .models import Role, UserProfile, UserActivityLog, UserIPHistory, SystemError
from .permissions import require_permission, has_permission, get_best_landing_url

# ----------------- INICIO AUTH -----------------
class CustomLoginView(LoginView):
    template_name = 'registration/login.html'
    authentication_form = LoginForm
    redirect_authenticated_user = True

    def get_success_url(self):
        # We always check for the next parameter first
        next_url = self.request.GET.get('next')
        if next_url:
            return next_url
            
        return get_best_landing_url(self.request.user)

def logout_view(request):
    logout(request)
    return redirect('/accounts/login/')

def home_redirect(request):
    if request.user.is_authenticated:
        return redirect(get_best_landing_url(request.user))
    return redirect('login')


@login_required
def my_profile(request):
    user = request.user
    profile, _ = UserProfile.objects.get_or_create(user=user)

    if request.method == 'POST':
        action = request.POST.get('action')

        if action == 'update_profile':
            user_form = ProfileUserForm(request.POST, instance=user)
            profile_form = ProfileDetailsForm(request.POST, request.FILES, instance=profile)
            password_form = ProfilePasswordChangeForm(user=user)

            if user_form.is_valid() and profile_form.is_valid():
                user_form.save()
                profile_form.save()
                UserActivityLog.objects.create(
                    user=user,
                    action_type='UPDATE',
                    module='profile',
                    description='تعديل بياناته الشخصية'
                )
                messages.success(request, 'تم تحديث الملف الشخصي بنجاح.')
                return redirect('my_profile')
            messages.error(request, 'يرجى تصحيح أخطاء نموذج البيانات الشخصية.')

        elif action == 'change_password':
            user_form = ProfileUserForm(instance=user)
            profile_form = ProfileDetailsForm(instance=profile)
            password_form = ProfilePasswordChangeForm(user=user, data=request.POST)

            if password_form.is_valid():
                changed_user = password_form.save()
                update_session_auth_hash(request, changed_user)
                UserActivityLog.objects.create(
                    user=user,
                    action_type='UPDATE',
                    module='profile',
                    description='قام بتغيير كلمة المرور'
                )
                messages.success(request, 'تم تغيير كلمة المرور بنجاح.')
                return redirect('my_profile')
            messages.error(request, 'تعذر تغيير كلمة المرور. تأكد من البيانات المدخلة.')
        else:
            user_form = ProfileUserForm(instance=user)
            profile_form = ProfileDetailsForm(instance=profile)
            password_form = ProfilePasswordChangeForm(user=user)
    else:
        user_form = ProfileUserForm(instance=user)
        profile_form = ProfileDetailsForm(instance=profile)
        password_form = ProfilePasswordChangeForm(user=user)

    return render(request, 'accounts/my_profile.html', {
        'title': 'الملف الشخصي',
        'user_form': user_form,
        'profile_form': profile_form,
        'password_form': password_form,
        'recent_logs': UserActivityLog.objects.filter(user=user).order_by('-timestamp')[:20],
    })

# ----------------- USER MANAGEMENT -----------------
@login_required
@require_permission('users', 'view')
def user_list(request):
    users = User.objects.select_related('profile').prefetch_related('profile__roles').annotate(
        logs_count=Count('activity_logs')
    ).all().order_by('-date_joined')
    
    # Filter by Role
    role_filter = request.GET.get('role')
    if role_filter:
        users = users.filter(profile__roles__id=role_filter)
        
    roles = Role.objects.all()
    return render(request, 'accounts/user_list.html', {'users': users, 'roles': roles, 'title': 'إدارة المستخدمين'})

@login_required
@require_permission('users', 'view')
def user_detail(request, pk):
    user_obj = get_object_or_404(User.objects.select_related('profile'), pk=pk)
    
    recent_logs = UserActivityLog.objects.filter(user=user_obj).order_by('-timestamp')[:50]
    ip_history = UserIPHistory.objects.filter(user=user_obj).order_by('-last_seen')[:20]
    
    return render(request, 'accounts/user_detail.html', {
        'user_obj': user_obj,
        'recent_logs': recent_logs,
        'ip_history': ip_history,
        'title': f'تفاصيل المستخدم: {user_obj.username}'
    })

@login_required
@require_permission('users', 'create')
def user_create(request):
    if request.method == 'POST':
        form = CreateUserForm(request.POST)
        if form.is_valid():
            new_user = form.save()
            # The signal will create the profile. We just need to assign roles.
            role_ids = request.POST.getlist('roles')
            if role_ids and hasattr(new_user, 'profile'):
                new_user.profile.roles.set(role_ids)
            UserActivityLog.objects.create(
                user=request.user, action_type='CREATE', module='users',
                description=f'إنشاء مستخدم جديد: {new_user.username}'
            )
            messages.success(request, 'تم إضافة المستخدم بنجاح.')
            return redirect('user_list')
    else:
        form = CreateUserForm()
        
    roles = Role.objects.all()
    return render(request, 'accounts/user_form.html', {'form': form, 'roles': roles, 'title': 'إضافة مستخدم جديد'})

@login_required
@require_permission('users', 'edit')
def user_edit(request, pk):
    user_obj = get_object_or_404(User, pk=pk)
    
    if request.method == 'POST':
        form = EditUserForm(request.POST, request.FILES, instance=user_obj)
        if form.is_valid():
            form.save()
            role_ids = request.POST.getlist('roles')
            if hasattr(user_obj, 'profile'):
                user_obj.profile.roles.set(role_ids)
                
            UserActivityLog.objects.create(
                user=request.user, action_type='UPDATE', module='users',
                description=f'تعديل بيانات المستخدم: {user_obj.username}'
            )
            messages.success(request, 'تم حفظ التعديلات.')
            return redirect('user_detail', pk=user_obj.pk)
    else:
        form = EditUserForm(instance=user_obj)
        
    roles = Role.objects.all()
    current_roles = user_obj.profile.roles.all() if hasattr(user_obj, 'profile') else []
    
    return render(request, 'accounts/user_form.html', {
        'form': form, 'roles': roles, 'current_roles': current_roles, 
        'user_obj': user_obj, 'title': f'تعديل المستخدم: {user_obj.username}'
    })

@login_required
@require_permission('users', 'delete')
def user_delete(request, pk):
    user_obj = get_object_or_404(User, pk=pk)
    if not user_obj.is_superuser:
        UserActivityLog.objects.create(
            user=request.user, action_type='DELETE', module='users',
            description=f'حذف مستخدم: {user_obj.username}'
        )
        user_obj.delete()
        messages.success(request, 'تم الحذف بنجاح.')
    return redirect('user_list')


# ----------------- ROLE MANAGEMENT -----------------
@login_required
@require_permission('users', 'edit')
def role_list(request):
    roles = Role.objects.annotate(users_count=Count('users')).all()
    return render(request, 'accounts/role_list.html', {'roles': roles, 'title': 'إدارة الأدوار والصلاحيات'})

@login_required
@require_permission('users', 'edit')
def role_create(request):
    import json
    if request.method == 'POST':
        name = request.POST.get('name')
        description = request.POST.get('description', '')
        
        # Parse custom permissions
        raw_perms = request.POST.get('permissions_json', '{}')
        try:
            permissions = json.loads(raw_perms)
        except:
            permissions = {}
            
        role = Role.objects.create(name=name, description=description, permissions=permissions)
        
        UserActivityLog.objects.create(
            user=request.user, action_type='CREATE', module='roles',
            description=f'إنشاء دور جديد: {role.name}'
        )
        messages.success(request, 'تم إنشاء الدور بنجاح.')
        return redirect('role_list')
        
    return render(request, 'accounts/role_form.html', {'title': 'إضافة دور جديد'})

@login_required
@require_permission('users', 'edit')
def role_edit(request, pk):
    import json
    role = get_object_or_404(Role, pk=pk)
    
    if request.method == 'POST':
        role.name = request.POST.get('name')
        role.description = request.POST.get('description', '')
        
        raw_perms = request.POST.get('permissions_json', '{}')
        try:
            role.permissions = json.loads(raw_perms)
        except:
            pass
            
        role.save()
        UserActivityLog.objects.create(
            user=request.user, action_type='UPDATE', module='roles',
            description=f'تعديل الدور: {role.name}'
        )
        messages.success(request, 'تم حفظ الدور.')
        return redirect('role_list')
        
    perms_json_str = json.dumps(role.permissions)
    return render(request, 'accounts/role_form.html', {'role': role, 'perms_json_str': perms_json_str, 'title': 'تعديل الدور'})


# ----------------- ACTIVITY LOGS -----------------
@login_required
@require_permission('users', 'view')
def activity_logs(request):
    logs = UserActivityLog.objects.select_related('user').order_by('-timestamp')[:500]
    return render(request, 'accounts/logs_list.html', {'logs': logs, 'title': 'سجل نشاط النظام'})

@csrf_exempt
def log_js_error(request):
    if request.method == 'POST':
        try:
            data = json.loads(request.body)
            SystemError.objects.create(
                user=request.user if request.user and request.user.is_authenticated else None,
                path=data.get('url', request.META.get('HTTP_REFERER', 'Unknown')),
                exception_type=f"JS {data.get('type', 'Error')}",
                message=data.get('message', ''),
                traceback=data.get('stack', ''),
                ip_address=request.META.get('REMOTE_ADDR'),
                user_agent=request.META.get('HTTP_USER_AGENT'),
                source='FRONTEND'
            )
            return JsonResponse({'status': 'ok'})
        except Exception as e:
            return JsonResponse({'status': 'error', 'message': str(e)}, status=400)
    return JsonResponse({'status': 'ignored'}, status=405)

@login_required
@require_permission('users', 'view')
def system_error_history(request):
    errors = SystemError.objects.all().order_by('-timestamp')
    
    # Search
    search = request.GET.get('q')
    if search:
        errors = errors.filter(Q(message__icontains=search) | Q(exception_type__icontains=search) | Q(path__icontains=search))
        
    return render(request, 'accounts/error_history.html', {
        'errors': errors,
        'title': 'سجل أخطاء النظام (History)'
    })

@login_required
@require_permission('users', 'view')
def resolve_error(request, pk):
    error = get_object_or_404(SystemError, pk=pk)
    error.is_resolved = True
    error.save()
    messages.success(request, 'تم تحديد الخطأ كمحلول.')
    return redirect('error_history')

@login_required
@require_permission('users', 'view')
def restart_gunicorn(request):
    if request.method != 'POST':
        return redirect('error_history')

    if not request.user.is_superuser:
        messages.error(request, 'غير مصرح لك بإعادة تشغيل الخدمة. يلزم حساب مدير النظام.')
        return redirect('error_history')

    try:
        pkill_result = subprocess.run(
            ['sudo', 'pkill', 'gunicorn'],
            capture_output=True,
            text=True,
            timeout=20
        )
        start_result = subprocess.run(
            ['sudo', 'systemctl', 'start', 'gunicorn'],
            capture_output=True,
            text=True,
            timeout=30
        )

        if start_result.returncode == 0 and pkill_result.returncode in (0, 1):
            messages.success(request, 'تم تنفيذ إعادة تشغيل Gunicorn بنجاح.')
        else:
            error_text = (start_result.stderr or pkill_result.stderr or 'تعذر تنفيذ الأمر على السيرفر').strip()
            messages.error(request, f'فشل إعادة تشغيل Gunicorn: {error_text}')
    except Exception as exc:
        messages.error(request, f'حدث خطأ أثناء تشغيل الأوامر: {str(exc)}')

    return redirect('error_history')