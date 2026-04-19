import os
import sys
import django
from django.test import Client
from django.contrib.auth.models import User

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'textile_pos.settings')
django.setup()

client = Client()
# Log in as a superuser to access /accounts/users/
su = User.objects.filter(is_superuser=True).first()
if su:
    client.force_login(su)
    response = client.get('/accounts/users/')
    print("Status Code:", response.status_code)
    if response.status_code == 500:
        print("Failed to render page. Here is the traceback if available.")
else:
    print("No superuser found to login.")
