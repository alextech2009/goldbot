from django.urls import path

from marketdata import views

app_name = "marketdata"

urlpatterns = [
    path("candles/", views.candles, name="candles"),
]
