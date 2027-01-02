from django.urls import re_path

from dashboard.consumers import TradeSignalsConsumer
from marketdata.consumers import MarketConsumer
from news.consumers import NewsConsumer

websocket_urlpatterns = [
    re_path(r"^ws/market/$", MarketConsumer.as_asgi()),
    re_path(r"^ws/news/$", NewsConsumer.as_asgi()),
    re_path(r"^ws/trade-signals/$", TradeSignalsConsumer.as_asgi()),
]
