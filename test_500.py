import traceback
from django.test import Client
from django.contrib.auth.models import User
from financial.models import Transaction

print("--- Checking Transaction 70 ---")
t = Transaction.objects.filter(id=70).first()
if t:
    print('Found Transaction:', t)
    t.delete()
    print('Deleted Transaction 70.')
else:
    print('Transaction 70 Not found.')

print("--- Testing Dashboard ---")
c = Client()
user = User.objects.filter(is_superuser=True).first()
if getattr(user, 'is_staff', False):
    c.force_login(user)
    try:
        res = c.get('/financial/', HTTP_HOST='mekawyerp.shop')
        print('Status Code:', res.status_code)
        if res.status_code == 500:
            print("500 Error Response Content:\n")
            print(res.content.decode('utf-8'))
    except Exception as e:
        print("Exception occurred while viewing dashboard:")
        traceback.print_exc()
else:
    print("Could not find a superuser.")
