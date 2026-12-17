from django.urls import path

from . import views

app_name = 'play'

urlpatterns = [
    path('', views.home, name='home'),
    path('challenge/<str:code>/', views.challenge, name='challenge'),
    path('mistakes/', views.mistakes, name='mistakes'),
    path('cutoff/', views.cutoff, name='cutoff'),
    path('chances/', views.chances, name='chances'),
    path('shift/', views.shift, name='shift'),
    path('foodcourt/', views.foodcourt, name='foodcourt'),
    path('foodcourt/c/<str:code>/', views.foodcourt_challenge, name='foodcourt_challenge'),
    path('foodcourt/save/', views.foodcourt_save, name='foodcourt_save'),
    path('reminders/', views.reminders, name='reminders'),
]
