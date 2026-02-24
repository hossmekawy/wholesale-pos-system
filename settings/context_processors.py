from .models import SystemSetting

def system_settings(request):
    try:
        # إرجاع الكائن الأول دائماً
        settings_obj = SystemSetting.objects.first()
    except:
        settings_obj = None
    
    return {'sys_settings': settings_obj}