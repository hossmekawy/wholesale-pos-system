from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from accounts.models import UserProfile
from django.contrib import messages

@login_required
def onboarding_wizard(request):
    """
    عجلة التهيئة للمستخدمين الجدد أو الذين لديهم ملفات غير مكتملة
    """
    profile = request.user.profile
    if profile.onboarding_completed:
        return redirect('dashboard')

    if request.method == 'POST':
        # Simple step handling
        step = request.POST.get('step', '1')
        
        if step == '1':
            request.user.first_name = request.POST.get('first_name', '')
            request.user.last_name = request.POST.get('last_name', '')
            request.user.save()
            profile.phone = request.POST.get('phone', '')
            profile.save()
            return render(request, 'accounts/onboarding.html', {'step': 2, 'user': request.user, 'profile': profile})
            
        elif step == '2':
            profile.department = request.POST.get('department', '')
            profile.job_title = request.POST.get('job_title', '')
            profile.branch = request.POST.get('branch', '')
            profile.save()
            return render(request, 'accounts/onboarding.html', {'step': 3, 'user': request.user, 'profile': profile})
            
        elif step == '3':
            # Note: For security in production we could ask for old pwd and new pwd, 
            # here we simply allow moving forward for MVP since we ask for preference next.
            # In a full flow we validate changing passwords.
            return render(request, 'accounts/onboarding.html', {'step': 4, 'user': request.user, 'profile': profile})
            
        elif step == '4':
            profile.onboarding_completed = True
            profile.save()
            messages.success(request, "تم اكتمال تهيئة الحساب بنجاح! مرحباً بك.")
            return redirect('dashboard')
            

    # Render step 1 by default
    return render(request, 'accounts/onboarding.html', {'step': 1, 'user': request.user, 'profile': profile})
