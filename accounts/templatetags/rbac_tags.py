from django import template
from accounts.permissions import has_permission

register = template.Library()

@register.filter
def can_access(user, permission_string):
    """
    Usage in templates:
    {% if request.user|can_access:"users:view" %}
        ...
    {% endif %}
    """
    try:
        module, action = permission_string.split(':')
        return has_permission(user, module, action)
    except ValueError:
        return False
