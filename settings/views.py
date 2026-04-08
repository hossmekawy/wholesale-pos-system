from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib import messages
from django.conf import settings
from django.http import FileResponse, HttpResponse
import os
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

@login_required
@user_passes_test(is_manager)
def download_database(request):
    db_path = settings.DATABASES['default']['NAME']
    if os.path.exists(db_path):
        return FileResponse(open(db_path, 'rb'), as_attachment=True, filename='backup.db')
    messages.error(request, "لم يتم العثور على ملف قاعدة البيانات.")
    return redirect('settings_view')

@login_required
@user_passes_test(is_manager)
def import_database(request):
    if request.method == 'POST' and request.FILES.get('db_file'):
        db_file = request.FILES['db_file']
        if not db_file.name.endswith('.db') and not db_file.name.endswith('.sqlite3'):
            messages.error(request, "صيغة الملف غير صحيحة. يجب أن يكون .db أو .sqlite3")
            return redirect('settings_view')
            
        db_path = settings.DATABASES['default']['NAME']
        
        try:
            with open(db_path, 'wb+') as destination:
                for chunk in db_file.chunks():
                    destination.write(chunk)
            messages.success(request, "تم استيراد قاعدة البيانات بنجاح!")
        except Exception as e:
            messages.error(request, f"حدث خطأ أثناء استيراد قاعدة البيانات: {e}")
            
    return redirect('settings_view')