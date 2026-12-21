from django.contrib.auth.decorators import login_required
from django.http import JsonResponse

from marketdata.models import CandleBar
from mt5.client import TIMEFRAMES


@login_required
def candles(request):
    symbol = request.GET.get("symbol", "XAUUSDm")
    timeframe = request.GET.get("timeframe", "M15")
    count = min(int(request.GET.get("count", 300)), 1000)

    if timeframe not in TIMEFRAMES:
        return JsonResponse({"error": f"Unknown timeframe {timeframe}"}, status=400)

    bars = list(CandleBar.objects.filter(symbol=symbol, timeframe=timeframe).order_by("-time")[:count])
    bars.reverse()

    return JsonResponse(
        {
            "symbol": symbol,
            "timeframe": timeframe,
            "candles": [
                {"time": b.time, "open": b.open, "high": b.high, "low": b.low, "close": b.close}
                for b in bars
            ],
        }
    )
