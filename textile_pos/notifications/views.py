from django.shortcuts import render, get_object_or_404
from django.http import JsonResponse
from django.contrib.auth.decorators import login_required
from django.views.decorators.csrf import csrf_exempt
from .models import Notification

@login_required
def get_notifications(request):
    """
    API to fetch unread notifications for the current user via AJAX.
    """
    # Fetch unread notifications
    unread_notifications = Notification.objects.filter(recipient=request.user, is_read=False)[:10]
    unread_count = Notification.objects.filter(recipient=request.user, is_read=False).count()
    
    data = []
    for notif in unread_notifications:
        data.append({
            'id': notif.id,
            'title': notif.title,
            'message': notif.message,
            'link': notif.link,
            'time': notif.created_at.strftime('%H:%M'),
            'sender': notif.created_by.first_name if notif.created_by else 'النظام'
        })
    
    return JsonResponse({
        'unread_count': unread_count,
        'notifications': data
    })

@csrf_exempt
@login_required
def mark_as_read(request, pk):
    """
    API to mark a notification as read when clicked.
    """
    if request.method == 'POST':
        notification = get_object_or_404(Notification, pk=pk, recipient=request.user)
        notification.is_read = True
        notification.save()
        return JsonResponse({'status': 'success'})
    return JsonResponse({'status': 'error'}, status=400)

@csrf_exempt
@login_required
def mark_all_read(request):
    """
    API to mark all notifications as read.
    """
    if request.method == 'POST':
        Notification.objects.filter(recipient=request.user, is_read=False).update(is_read=True)
        return JsonResponse({'status': 'success'})
    return JsonResponse({'status': 'error'}, status=400)