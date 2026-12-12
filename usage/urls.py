from django.urls import path

from . import views

urlpatterns = [
    path('', views.index, name='index'),
    path('api/usage/', views.usage_api, name='usage_api'),
]
