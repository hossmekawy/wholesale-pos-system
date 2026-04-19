import sys
import os
import django

sys.path.append('/root/wholesale-pos-system')
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'textile_pos.settings')
django.setup()

from products.views import notify_price_changes
from django.test import RequestFactory
from django.contrib.auth.models import User

# get a superuser
user = User.objects.filter(is_superuser=True).first()
if not user:
    print("No superusers found")
    sys.exit(1)

# create a mock request
rf = RequestFactory()
request = rf.get('/')
request.user = user

changes = [
    {'name': 'Test Product', 'type': 'تكلفة', 'old': 100.0, 'new': 120.0}
]

print("Calling notify_price_changes...")
notify_price_changes(request, changes, 'سعر التكلفة')
print("Done!")

# check if notification was created
from notifications.models import Notification
notif = Notification.objects.filter(title="تعديل سعر التكلفة").first()
if notif:
    print("Notification was created successfully!")
else:
    print("Notification NOT created!")
