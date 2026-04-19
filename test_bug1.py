import os
import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "textile_pos.settings")
django.setup()

from django.test import RequestFactory
from products.views import get_warehouse_stocks_ajax
from django.contrib.auth.models import User

user = User.objects.first()
factory = RequestFactory()
request = factory.get('/audit/get-stocks/1/')
request.user = user

response = get_warehouse_stocks_ajax(request, pk=1)
print(response.status_code)
print(response.content)
