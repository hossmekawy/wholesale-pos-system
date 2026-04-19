import traceback
import sys
from django.shortcuts import redirect
from .models import SystemError

class RequireOnboardingMiddleware:
    """
    Middleware that forces users to complete their profile (onboarding)
    before they can access the rest of the application.
    """
    def __init__(self, get_response):
        self.get_response = get_response
        
        # Paths that are allowed to be accessed without completing onboarding
        self.allowed_paths = [
            '/accounts/onboarding/',
            '/accounts/logout/',
            '/admin/',
            '/static/',
            '/media/',
        ]

    def __call__(self, request):
        if request.user.is_authenticated:
            try:
                profile = request.user.profile
            except (AttributeError, Exception):
                # Should not happen because of the post_save signal
                return self.get_response(request)

            # Bypass for superuser ONLY IF they don't want to see onboarding 
            # or if we are not in a strict mode. However, if they are already completed, just let them through.
            if request.user.is_superuser and profile.onboarding_completed:
                return self.get_response(request)
                
            # Check if user needs onboarding
            if not profile.onboarding_completed:
                # Ensure the current request path is not in the allowed exemptions
                if not any(request.path.startswith(p) for p in self.allowed_paths):
                    return redirect('onboarding')
                    
        return self.get_response(request)

class SystemErrorCaptureMiddleware:
    """
    Middleware that captures all 500 errors (unhandled exceptions) and
    logs them into the SystemError model for admin review.
    """
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_exception(self, request, exception):
        # Capture critical details of the exception
        exc_type, exc_value, exc_traceback = sys.exc_info()
        tb_str = "".join(traceback.format_exception(exc_type, exc_value, exc_traceback))
        
        try:
            SystemError.objects.create(
                user=request.user if request.user.is_authenticated else None,
                path=request.path,
                exception_type=str(exc_type.__name__),
                message=str(exception),
                traceback=tb_str,
                ip_address=request.META.get('REMOTE_ADDR'),
                user_agent=request.META.get('HTTP_USER_AGENT')
            )
        except Exception as e:
            # Failsafe if logging itself fails
            print(f"FAILED TO LOG SYSTEM ERROR: {e}")
            
        return None # Let standard Django exception handling continue (show 500 page)
