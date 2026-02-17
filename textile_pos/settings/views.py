from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib import messages
import base64
from .models import SystemSetting
from .forms import SystemSettingForm
from sales.printer_utils import get_available_printers 

def is_manager(user):
    return user.is_superuser or user.groups.filter(name='Managers').exists()

@login_required
@user_passes_test(is_manager)
def settings_view(request):
    # Get settings object
    setting_obj, created = SystemSetting.objects.get_or_create(pk=1)
    
    # 1. Fetch Printers
    raw_printers = get_available_printers()
    
    # Ensure standard format list of tuples: [('Name', 'Name'), ...]
    # This prevents any weird structure issues
    available_printers = []
    if raw_printers:
        for p in raw_printers:
            # If get_available_printers returns strings, convert to tuple
            if isinstance(p, str):
                available_printers.append((p, p))
            # If it returns tuples like ('Name', 'Name'), use as is
            elif isinstance(p, (list, tuple)) and len(p) >= 2:
                available_printers.append((p[0], p[1]))
            elif isinstance(p, (list, tuple)) and len(p) == 1:
                available_printers.append((p[0], p[0]))

    if request.method == 'POST':
        # 2. PASS 'printer_choices' HERE
        form = SystemSettingForm(
            request.POST, 
            request.FILES, 
            instance=setting_obj, 
            printer_choices=available_printers
        )
        
        if form.is_valid():
            instance = form.save(commit=False)
            
            # Handle Logo
            uploaded_file = request.FILES.get('logo_upload')
            if uploaded_file:
                image_data = uploaded_file.read()
                base64_encoded = base64.b64encode(image_data).decode('utf-8')
                mime_type = "image/png"
                if uploaded_file.name.endswith('.jpg') or uploaded_file.name.endswith('.jpeg'):
                    mime_type = "image/jpeg"
                instance.logo_base64 = f"data:{mime_type};base64,{base64_encoded}"
            
            instance.save()
            messages.success(request, "تم حفظ الإعدادات بنجاح!")
            return redirect('settings_view')
        else:
            # Debug: Print errors to console
            print("Form Errors:", form.errors)
    else:
        # 3. PASS 'printer_choices' HERE
        form = SystemSettingForm(instance=setting_obj, printer_choices=available_printers)

    return render(request, 'settings/edit.html', {
        'form': form, 
        'setting': setting_obj, 
        'title': 'إعدادات النظام',
        'available_printers': [p[0] for p in available_printers] # Pass just names for template loop if needed, or use form field
    })