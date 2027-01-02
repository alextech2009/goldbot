"""FR-ANL: the trade impact analysis shown on the Trade page before
placing a trade, when changing SL/TP, and live on an open trade — one
function tying together every FR-ANL-0x sub-view into a single result.
"""

from dataclasses import dataclass, field

from django.utils import timezone

from analysis.distance_view import distance_view
from analysis.expected_value import expected_value
from analysis.historical_probability_view import historical_probability_view
from analysis.human_view import human_view
from analysis.money_view import money_view
from analysis.news_risk import news_risk_view
from analysis.risk_preview import preview_risk_check
from analysis.survival_view import survival_view
from analysis.verdict import verdict as compute_verdict
from core.models import AccountSnapshot, Tick
from core.settings_store import get_setting
from marketdata.indicators import atr
from marketdata.models import CandleBar, SymbolSpec
from news.symbols import canonical_symbol


@dataclass
class TradeImpactResult:
    available: bool
    reason: str = ""
    money: dict = field(default_factory=dict)
    distance: dict = field(default_factory=dict)
    historical: dict = field(default_factory=dict)
    ev: dict = field(default_factory=dict)
    survival: dict = field(default_factory=dict)
    news: dict = field(default_factory=dict)
    human: dict = field(default_factory=dict)
    risk_checks: list = field(default_factory=list)
    risk_warnings: list = field(default_factory=list)
    verdict: str = ""
    verdict_reason: str = ""


def _recent_m15_candles(symbol: str, period: int = 14):
    rows = list(CandleBar.objects.filter(symbol=symbol, timeframe="M15").order_by("-time")[: period * 2])
    rows.reverse()
    return rows


def analyze_trade(*, symbol: str, direction: str, entry_price: float, sl_price: float,
                   tp_price: float, volume: float, news_blackout_active: bool = False,
                   now=None) -> TradeImpactResult:
    now = now or timezone.now()
    canonical = canonical_symbol(symbol)
    spec = SymbolSpec.objects.filter(symbol=symbol).first()
    snapshot = AccountSnapshot.objects.order_by("-updated_at").first()
    tick = Tick.objects.filter(symbol=symbol).order_by("-created_at").first()

    if canonical is None or spec is None or snapshot is None or tick is None:
        return TradeImpactResult(available=False, reason="Not enough cached market data yet for this symbol.")

    spread_price = tick.ask - tick.bid
    atr14 = atr(_recent_m15_candles(symbol), period=14)

    money = money_view(
        direction=direction, entry_price=entry_price, sl_price=sl_price, tp_price=tp_price,
        volume=volume, contract_size=spec.contract_size, balance=snapshot.balance,
        usd_to_ngn=get_setting("fx_usd_ngn_rate"),
    )
    distance = distance_view(
        direction=direction, entry_price=entry_price, sl_price=sl_price, tp_price=tp_price,
        point=spec.point, atr14=atr14, spread_price=spread_price,
    )
    historical = historical_probability_view(
        symbol=canonical, direction=direction, sl_distance_atr=distance["sl_distance_atr"], hour=now.hour,
    )
    commission = get_setting("backtest_commission_per_lot") * volume
    ev = expected_value(
        win_rate=historical["tp_first_rate"], loss_usd=money["loss_at_sl_usd"], gain_usd=money["gain_at_tp_usd"],
        commission_usd=commission, reward_risk=money["reward_risk"],
    )
    survival = survival_view(
        risk_pct_per_trade=money["loss_pct_of_balance"],
        daily_loss_pct=get_setting("risk_daily_loss_pct"),
        weekly_loss_pct=get_setting("risk_weekly_loss_pct"),
        drawdown_pct=get_setting("risk_drawdown_pct"),
        win_rate=historical["tp_first_rate"],
    )
    news = news_risk_view(
        symbol=canonical, direction=direction, now=now, avg_bars_to_resolve=historical["avg_bars_to_resolve"],
    )
    human = human_view(symbol=canonical, now=now)

    risk_result = preview_risk_check(
        symbol, direction, volume, entry_price, sl_price, tp_price,
        news_blackout_active=news_blackout_active, now=now,
    )
    if risk_result is None:
        risk_passed = True
        risk_checks = []
        risk_warnings = []
        verdict_note = " (not enough cached account data to verify every risk rule yet)"
    else:
        risk_passed = risk_result.passed
        risk_checks = risk_result.checks
        risk_warnings = risk_result.warnings
        verdict_note = ""

    verdict_result = compute_verdict(
        risk_passed=risk_passed, risk_warnings=risk_warnings,
        ev_usd=ev["ev_per_trade_usd"], news_agreement=news["agreement"],
    )

    return TradeImpactResult(
        available=True, money=money, distance=distance, historical=historical, ev=ev,
        survival=survival, news=news, human=human, risk_checks=risk_checks, risk_warnings=risk_warnings,
        verdict=verdict_result["verdict"], verdict_reason=verdict_result["reason"] + verdict_note,
    )
