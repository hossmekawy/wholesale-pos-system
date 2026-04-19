from functools import wraps
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect
from django.urls import reverse
import json

def has_permission(user, module, action):
    """
    Checks if a user has a specific permission.
    Superusers bypass this check.
    """
    if not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    
    # Staff users (is_staff) who are not superusers might still need role checks,
    # but often they are managers. In this system, we rely on the Role model.
        
    try:
        profile = user.profile
    except AttributeError:
        # Failsafe if profile is missing
        return False

    perms = profile.get_all_permissions()
    
    # Check if the action exists in the module's allowed actions
    if module in perms and action in perms[module]:
        return True
        
    # Also allow simple 'all' permission for full access to a module
    if module in perms and 'all' in perms[module]:
        return True
        
    return False

def get_best_landing_url(user):
    """
    Determines the best landing page URL for a user based on their permissions.
    """
    if not user.is_authenticated:
        return reverse('login')
        
    if has_permission(user, 'dashboard', 'view'):
        return reverse('dashboard')
    elif has_permission(user, 'pos', 'view'):
        return reverse('pos_view')
    
    # Fallback to a safe page if neither is available
    return reverse('dashboard') # This will trigger a 403 via @require_permission

def require_permission(module, action):
    """
    Decorator for views to enforce RBAC permissions.
    Usage: @require_permission('products', 'edit')
    """
    def decorator(view_func):
        @wraps(view_func)
        def _wrapped_view(request, *args, **kwargs):
            if has_permission(request.user, module, action):
                return view_func(request, *args, **kwargs)
            else:
                # Can raise PermissionDenied to render a custom 403 page
                raise PermissionDenied("You do not have permission to perform this action.")
        return _wrapped_view
    return decorator
