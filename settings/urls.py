from django.urls import path
from . import views

urlpatterns = [
    path('settings/', views.settings_view, name='settings_view'),
    path('database/download/', views.download_database, name='download_database'),
    path('database/import/', views.import_database, name='import_database'),
]