"""The risk engine: the single gatekeeper every order and every SL/TP change
must pass through (risk-engine intro, FR-EXEC-04).

Everything here is a pure function: given a TradeRequest and a RiskContext,
evaluate_trade() returns a RiskCheckResult with one RuleResult per FR-RISK
rule, never short-circuiting on the first failure (FR-RISK-23 needs every
rule's verdict available for a future dashboard preview). No side effects,
no MT5 calls, no DB writes — callers build the RiskContext (see
risk/context_builder.py) and act on the result.

FR-RISK-19 (settings can tighten immediately but only loosen from the next
trading day) is handled separately in risk/settings_gate.py, since it's
about *writing* a setting, not about evaluating a trade.

FR-RISK-22 (goals must never affect risk decisions): deliberate by omission.
No goal-related field exists anywhere in TradeRequest or RiskContext, and
test_engine.py asserts this by inspecting the dataclass fields directly.
"""

from dataclasses import dataclass, field
from datetime import UTC, timedelta

from risk import constants


@dataclass
class TradeRequest:
    """A proposed new order, or a proposed edit to an existing position's
    stop loss / take profit.
    """

    symbol: str
    direction: str  # "buy" or "sell"
    volume: float
    entry_price: float
    sl_price: float | None = None
    tp_price: float | None = None
    is_manual: bool = False
    ai_confidence: float | None = None  # 0-100; None when not AI-driven
    is_live_account: bool = False
    is_sl_edit: bool = False
    existing_sl_price: float | None = None


@dataclass
class OpenPosition:
    """The minimal shape of an open position the risk engine needs. Built
    from mt5.client.Position by the context builder.
    """

    symbol: str
    direction: str  # "buy" or "sell"
    volume: float
    risk_usd: float = 0.0  # $ that would be lost if this position's own SL is hit (multi-instrument addon)


@dataclass
class RiskContext:
    """Every real-world fact a rule check might need, gathered up front by
    risk/context_builder.py so the check functions themselves stay pure.
    `now` must be timezone-aware (UTC is assumed by FR-RISK-16's maths).
    `settings` holds the risk_* Setting values with the "risk_" prefix
    stripped (e.g. "max_risk_pct", not "risk_max_risk_pct").
    """

    now: object  # datetime, kept loosely typed to avoid an import cycle
    balance: float
    equity: float
    peak_equity: float
    margin_used: float
    margin_free: float
    required_margin: float
    point: float
    tick_value: float
    trade_stops_level_points: int
    spread_points: float
    atr14: float
    open_positions: list = field(default_factory=list)
    today_start_balance: float = 0.0
    week_start_balance: float = 0.0
    consecutive_losses: int = 0
    last_loss_at: object = None  # datetime | None, most recent loss, any symbol
    last_loss_at_for_symbol: object = None  # datetime | None, this symbol only
    last_closed_trade_volume_for_symbol: float | None = None
    last_closed_trade_was_loss_for_symbol: bool = False
    demo_trades_completed: int = 0
    trades_opened_today: int = 0
    live_trading_enabled: bool = False
    news_blackout_active: bool = False
    kill_switch_locked: bool = False
    is_24_7: bool = False  # BTC/USD: never closes, so FR-RISK-16's weekend-edge guard doesn't apply
    settings: dict = field(default_factory=dict)


@dataclass
class RuleResult:
    rule_id: str
    passed: bool
    message: str


# message-2 amendment ("no demo vs live, warnings not blocks"): for a
# MANUAL trade, only these can actually still block the order. FR-RISK-01/
# 13 are money-safety facts the broker would reject anyway (no stop loss,
# not enough margin); FR-RISK-20 isn't a per-trade risk judgement at all —
# it's the one-time "Enable live trading" switch, which stays a hard gate
# for manual and automatic trades alike (turning it on is already the
# user's own deliberate confirmation, so there's no separate override for
# it). Every other rule becomes a `warning` for a manual trade — shown
# with its exact numbers, placed anyway only once the user types "I
# ACCEPT". Automatic trading is untouched: every rule still blocks it,
# exactly as before this amendment.
HARD_BLOCK_FOR_MANUAL_RULES = frozenset({"FR-RISK-01", "FR-RISK-13", "FR-RISK-20"})


@dataclass
class RiskCheckResult:
    checks: list
    is_manual: bool = False

    @property
    def rejections(self) -> list:
        return [check for check in self.checks if not check.passed]

    @property
    def blocking_rejections(self) -> list:
        """What actually stops the order. For an automatic trade this is
        every failing rule, same as `rejections` — unchanged from before
        the message-2 amendment. For a manual trade, only
        HARD_BLOCK_FOR_MANUAL_RULES can appear here.
        """
        if not self.is_manual:
            return self.rejections
        return [c for c in self.rejections if c.rule_id in HARD_BLOCK_FOR_MANUAL_RULES]

    @property
    def warnings(self) -> list:
        """Failing rules that don't block a manual trade outright. Always
        empty for an automatic trade, which has no override path at all.
        """
        if not self.is_manual:
            return []
        return [c for c in self.rejections if c.rule_id not in HARD_BLOCK_FOR_MANUAL_RULES]

    @property
    def passed(self) -> bool:
        return not self.blocking_rejections


# ---------------------------------------------------------------------------
# Per-rule checks
# ---------------------------------------------------------------------------


def check_risk_01_sl_mandatory(request: TradeRequest, ctx: RiskContext) -> RuleResult:
    """FR-RISK-01: every trade must have a stop loss."""
    if request.sl_price is None:
        return RuleResult("FR-RISK-01", False, "A stop loss is required.")
    return RuleResult("FR-RISK-01", True, "Stop loss present.")


def check_risk_02_sl_tighten_only(request: TradeRequest, ctx: RiskContext) -> RuleResult:
    """FR-RISK-02: an existing stop loss may only be moved to reduce risk,
    never to widen it.
    """
    if not request.is_sl_edit:
        return RuleResult("FR-RISK-02", True, "New trade — no existing stop loss to compare.")
    if request.existing_sl_price is None:
        return RuleResult("FR-RISK-02", True, "No existing stop loss on record.")
    if request.sl_price is None:
        return RuleResult("FR-RISK-02", False, "Cannot remove the stop loss on an edit.")

    if request.direction == "buy":
        tightened = request.sl_price >= request.existing_sl_price
    else:
        tightened = request.sl_price <= request.existing_sl_price

    if tightened:
        return RuleResult("FR-RISK-02", True, "Stop loss tightened or unchanged.")
    return RuleResult("FR-RISK-02", False, "A stop loss can only be moved tighter, never wider.")


def _risk_dollars(request: TradeRequest, ctx: RiskContext) -> float | None:
    if request.sl_price is None or ctx.point <= 0:
        return None
    sl_points = abs(request.entry_price - request.sl_price) / ctx.point
    return sl_points * ctx.tick_value * request.volume


def risk_budget_usd(balance: float, settings: dict) -> float:
    """The max $ risk allowed on one trade: the lower of a % of balance and
    an absolute cap, the % never past the hard ceiling (FR-RISK-03). Shared
    with execution/sizing.py (FR-EXEC-01) so both layers agree on exactly
    the same number — sizing computes a lot from this budget, and this
    check confirms the resulting trade still fits inside it.
    """
    configured_pct = min(
        settings.get("max_risk_pct", constants.HARD_CEILING_MAX_RISK_PCT),
        constants.HARD_CEILING_MAX_RISK_PCT,
    )
    max_from_pct = balance * configured_pct / 100
    max_from_abs = settings.get("max_risk_abs_usd", max_from_pct)
    return min(max_from_pct, max_from_abs)


def check_risk_03_max_risk_per_trade(request: TradeRequest, ctx: RiskContext) -> RuleResult:
    """FR-RISK-03: cap risk per trade as a % of balance AND as an absolute
    USD figure, whichever is lower. The % can never exceed the hard ceiling.
    """
    risk_dollars = _risk_dollars(request, ctx)
    if risk_dollars is None:
        return RuleResult("FR-RISK-03", False, "No stop loss to compute risk from.")

    max_allowed = risk_budget_usd(ctx.balance, ctx.settings)

    if risk_dollars <= max_allowed + 1e-9:
        return RuleResult("FR-RISK-03", True, f"Risking ${risk_dollars:.2f}, within the ${max_allowed:.2f} limit.")
    return RuleResult(
        "FR-RISK-03", False,
        f"Risking ${risk_dollars:.2f} exceeds the ${max_allowed:.2f} per-trade limit.",
    )


def check_risk_04_sl_not_too_tight(request: TradeRequest, ctx: RiskContext) -> RuleResult:
    """FR-RISK-04: the stop loss must clear the broker's minimum stop
    distance, a multiple of the spread, and a minimum multiple of ATR(14).
    """
    if request.sl_price is None:
        return RuleResult("FR-RISK-04", False, "No stop loss to check.")

    sl_distance = abs(request.entry_price - request.sl_price)
    min_mult = ctx.settings.get("sl_atr_min_mult", 0.5)
    min_distance = max(
        ctx.trade_stops_level_points * ctx.point,
        3 * ctx.spread_points * ctx.point,
        min_mult * ctx.atr14,
    )
    if sl_distance >= min_distance - 1e-9:
        return RuleResult("FR-RISK-04", True, "Stop loss distance is adequate.")
    return RuleResult(
        "FR-RISK-04", False,
        f"Stop loss is too tight: {sl_distance:.5f} is below the minimum {min_distance:.5f}.",
    )


def check_risk_05_sl_not_too_wide(request: TradeRequest, ctx: RiskContext) -> RuleResult:
    """FR-RISK-05: the stop loss must not be wider than a configured
    multiple of ATR(14). If ATR can't be computed yet, fail closed rather
    than allow an unlimited stop.
    """
    if request.sl_price is None:
        return RuleResult("FR-RISK-05", False, "No stop loss to check.")
    if ctx.atr14 <= 0:
        return RuleResult("FR-RISK-05", False, "Not enough price history yet to compute ATR.")

    sl_distance = abs(request.entry_price - request.sl_price)
    max_mult = ctx.settings.get("sl_atr_max_mult", 3.0)
    max_distance = max_mult * ctx.atr14
    if sl_distance <= max_distance + 1e-9:
        return RuleResult("FR-RISK-05", True, "Stop loss distance is within the ATR-based ceiling.")
    return RuleResult(
        "FR-RISK-05", False,
        f"Stop loss is too wide: {sl_distance:.5f} exceeds the maximum {max_distance:.5f}.",
    )


def check_risk_06_reward_risk_ratio(request: TradeRequest, ctx: RiskContext) -> RuleResult:
    """FR-RISK-06: require a minimum reward:risk ratio."""
    if request.sl_price is None or request.tp_price is None:
        return RuleResult("FR-RISK-06", False, "Both a stop loss and a take profit are required.")

    risk = abs(request.entry_price - request.sl_price)
    reward = abs(request.tp_price - request.entry_price)
    if risk <= 0:
        return RuleResult("FR-RISK-06", False, "Stop loss is at the entry price.")

    ratio = reward / risk
    min_ratio = ctx.settings.get("reward_min", 1.5)
    if ratio >= min_ratio - 1e-9:
        return RuleResult("FR-RISK-06", True, f"Reward:risk is {ratio:.2f}, meets the {min_ratio:.2f} minimum.")
    return RuleResult("FR-RISK-06", False, f"Reward:risk is {ratio:.2f}, below the {min_ratio:.2f} minimum.")


def check_risk_07_daily_loss_limit(request: TradeRequest, ctx: RiskContext) -> RuleResult:
    """FR-RISK-07: stop opening trades once today's equity drop from the
    day's starting balance passes the configured %, never looser than the
    hard ceiling.
    """
    pct = min(ctx.settings.get("daily_loss_pct", constants.HARD_CEILING_DAILY_LOSS_PCT),
               constants.HARD_CEILING_DAILY_LOSS_PCT)
    floor = ctx.today_start_balance * (1 - pct / 100)
    if ctx.equity > floor:
        return RuleResult("FR-RISK-07", True, "Within the daily loss limit.")
    return RuleResult("FR-RISK-07", False, f"Daily loss limit reached: equity {ctx.equity:.2f} <= floor {floor:.2f}.")


def check_risk_08_weekly_loss_limit(request: TradeRequest, ctx: RiskContext) -> RuleResult:
    """FR-RISK-08: same as FR-RISK-07 but measured against the week's
    starting balance.
    """
    pct = min(ctx.settings.get("weekly_loss_pct", constants.HARD_CEILING_WEEKLY_LOSS_PCT),
               constants.HARD_CEILING_WEEKLY_LOSS_PCT)
    floor = ctx.week_start_balance * (1 - pct / 100)
    if ctx.equity > floor:
        return RuleResult("FR-RISK-08", True, "Within the weekly loss limit.")
    return RuleResult("FR-RISK-08", False, f"Weekly loss limit reached: equity {ctx.equity:.2f} <= floor {floor:.2f}.")


def is_daily_loss_limit_triggered(ctx: RiskContext) -> bool:
    """The pure condition behind FR-RISK-07, exposed (like
    is_drawdown_kill_switch_triggered below) so a periodic monitor can turn
    "today's floor was breached" into a one-time notification rather than
    only ever checking it live against a specific trade request.
    """
    pct = min(ctx.settings.get("daily_loss_pct", constants.HARD_CEILING_DAILY_LOSS_PCT),
              constants.HARD_CEILING_DAILY_LOSS_PCT)
    floor = ctx.today_start_balance * (1 - pct / 100)
    return ctx.equity <= floor


def is_weekly_loss_limit_triggered(ctx: RiskContext) -> bool:
    """The pure condition behind FR-RISK-08 — see is_daily_loss_limit_triggered."""
    pct = min(ctx.settings.get("weekly_loss_pct", constants.HARD_CEILING_WEEKLY_LOSS_PCT),
              constants.HARD_CEILING_WEEKLY_LOSS_PCT)
    floor = ctx.week_start_balance * (1 - pct / 100)
    return ctx.equity <= floor


def is_drawdown_kill_switch_triggered(ctx: RiskContext) -> bool:
    """The pure boolean condition behind FR-RISK-09, exposed so the Phase 4
    execution loop can decide when to actually engage the kill switch (close
    everything and persist the lock) — this module only ever reads
    ctx.kill_switch_locked, it never flips it.
    """
    if ctx.peak_equity <= 0:
        return False
    pct = min(ctx.settings.get("drawdown_pct", constants.HARD_CEILING_DRAWDOWN_PCT),
              constants.HARD_CEILING_DRAWDOWN_PCT)
    floor = ctx.peak_equity * (1 - pct / 100)
    return ctx.equity <= floor


def check_risk_09_drawdown_kill_switch(request: TradeRequest, ctx: RiskContext) -> RuleResult:
    """FR-RISK-09: once equity falls a configured % below its peak, trading
    locks until manually reset.
    """
    if ctx.kill_switch_locked:
        return RuleResult("FR-RISK-09", False, "Kill switch is engaged — reset it manually to resume trading.")
    if is_drawdown_kill_switch_triggered(ctx):
        return RuleResult("FR-RISK-09", False, "Drawdown from peak equity has reached the kill-switch threshold.")
    return RuleResult("FR-RISK-09", True, "Drawdown from peak equity is within limits.")


def check_risk_10_losing_streak_cooldown(request: TradeRequest, ctx: RiskContext) -> RuleResult:
    """FR-RISK-10: after N consecutive losses (any symbol), pause new
    trades for a cooldown period.
    """
    threshold = ctx.settings.get("losing_streak_count", 3)
    if ctx.consecutive_losses < threshold:
        return RuleResult("FR-RISK-10", True, "No losing-streak cooldown in effect.")
    if ctx.last_loss_at is None:
        return RuleResult("FR-RISK-10", True, "No losses on record.")

    cooldown_minutes = ctx.settings.get("losing_streak_cooldown_minutes", 60)
    cooldown_until = ctx.last_loss_at + timedelta(minutes=cooldown_minutes)
    if ctx.now >= cooldown_until:
        return RuleResult("FR-RISK-10", True, "Losing-streak cooldown has elapsed.")
    return RuleResult("FR-RISK-10", False, f"Losing-streak cooldown active until {cooldown_until.isoformat()}.")


def check_risk_11_revenge_trading(request: TradeRequest, ctx: RiskContext) -> RuleResult:
    """FR-RISK-11: after a loss on a symbol, pause trading that symbol for
    a cooldown, and never let the next trade's lot size increase.
    """
    if ctx.last_loss_at_for_symbol is not None:
        cooldown_minutes = ctx.settings.get("revenge_cooldown_minutes", 15)
        cooldown_until = ctx.last_loss_at_for_symbol + timedelta(minutes=cooldown_minutes)
        if ctx.now < cooldown_until:
            return RuleResult(
                "FR-RISK-11", False,
                f"Revenge-trading cooldown on {request.symbol} active until {cooldown_until.isoformat()}.",
            )

    if (
        ctx.last_closed_trade_was_loss_for_symbol
        and ctx.last_closed_trade_volume_for_symbol is not None
        and request.volume > ctx.last_closed_trade_volume_for_symbol + 1e-9
    ):
        return RuleResult("FR-RISK-11", False, "Lot size cannot increase on the trade right after a loss.")

    return RuleResult("FR-RISK-11", True, "No revenge-trading restriction in effect.")


_USD_VIEW = {
    ("XAUUSDm", "buy"): "usd_weak",
    ("XAUUSDm", "sell"): "usd_strong",
    ("EURUSDm", "buy"): "usd_weak",
    ("EURUSDm", "sell"): "usd_strong",
    # USD is the base currency in USDJPY (unlike gold/EUR-USD, where it's
    # the quote currency) — buying USDJPY is a long-USD bet, the opposite
    # way round from buying gold or EUR/USD.
    ("USDJPYm", "buy"): "usd_strong",
    ("USDJPYm", "sell"): "usd_weak",
}


def check_risk_12_exposure(request: TradeRequest, ctx: RiskContext) -> RuleResult:
    """FR-RISK-12: at most one position per symbol, at most N positions in
    total, no hedging, and a same-direction USD view across gold, EUR/USD
    and USD/JPY counted as one combined exposure (FR-STRAT-08, extended to
    the USD group for the multi-instrument addon).

    "No hedging" needs no separate code: with max-positions-per-symbol at 1,
    a second position on the same symbol — in either direction — is already
    blocked below.

    The combined-exposure clause is implemented conservatively: a
    correlated same-direction position already open on the *other* symbol
    blocks a new trade outright, rather than trying to sum per-symbol
    dollar risk across symbols (the position data available here doesn't
    carry the other symbol's stop distance). This is stricter than the
    letter of "counted together" but matches its evident intent — don't
    let the two most correlated instruments double up on one bet — and can
    be refined once Phase 4 wires in full position detail.
    """
    max_per_symbol = min(
        ctx.settings.get("max_positions_per_symbol", constants.HARD_CEILING_MAX_POSITIONS_PER_SYMBOL),
        constants.HARD_CEILING_MAX_POSITIONS_PER_SYMBOL,
    )
    same_symbol_count = sum(1 for p in ctx.open_positions if p.symbol == request.symbol)
    if same_symbol_count >= max_per_symbol:
        return RuleResult("FR-RISK-12", False, f"Already at the {max_per_symbol}-position limit for {request.symbol}.")

    max_total = min(
        ctx.settings.get("max_positions_total", constants.HARD_CEILING_MAX_POSITIONS_TOTAL),
        constants.HARD_CEILING_MAX_POSITIONS_TOTAL,
    )
    if len(ctx.open_positions) >= max_total:
        return RuleResult("FR-RISK-12", False, f"Already at the {max_total}-position total limit.")

    new_view = _USD_VIEW.get((request.symbol, request.direction))
    if new_view:
        correlated_open = any(
            p.symbol != request.symbol and _USD_VIEW.get((p.symbol, p.direction)) == new_view
            for p in ctx.open_positions
        )
        if correlated_open:
            return RuleResult(
                "FR-RISK-12", False,
                "Gold, EUR/USD and USD/JPY share a USD view (FR-STRAT-08) — a "
                "same-direction position is already open on another symbol in that group.",
            )

    return RuleResult("FR-RISK-12", True, "Within exposure limits.")


def check_risk_13_margin(request: TradeRequest, ctx: RiskContext) -> RuleResult:
    """FR-RISK-13: reject trades that would push margin level below a
    minimum, or that use too much of free margin.
    """
    min_margin_level = max(
        ctx.settings.get("margin_level_min_pct", constants.HARD_CEILING_MARGIN_LEVEL_MIN_PCT),
        constants.HARD_CEILING_MARGIN_LEVEL_MIN_PCT,
    )
    max_margin_usage = min(
        ctx.settings.get("margin_usage_max_pct", constants.HARD_CEILING_MARGIN_USAGE_MAX_PCT),
        constants.HARD_CEILING_MARGIN_USAGE_MAX_PCT,
    )

    projected_margin_used = ctx.margin_used + ctx.required_margin
    margin_level_after = float("inf") if projected_margin_used <= 0 else ctx.equity / projected_margin_used * 100
    margin_level_ok = margin_level_after >= min_margin_level

    usage_pct = (ctx.required_margin / ctx.margin_free * 100) if ctx.margin_free > 0 else 100.0
    usage_ok = usage_pct <= max_margin_usage

    if margin_level_ok and usage_ok:
        return RuleResult("FR-RISK-13", True, "Margin is healthy after this trade.")

    reasons = []
    if not margin_level_ok:
        reasons.append(f"margin level would drop to {margin_level_after:.0f}%")
    if not usage_ok:
        reasons.append(f"uses {usage_pct:.0f}% of free margin")
    return RuleResult("FR-RISK-13", False, "Margin check failed: " + "; ".join(reasons) + ".")


def check_risk_14_spread(request: TradeRequest, ctx: RiskContext) -> RuleResult:
    """FR-RISK-14: refuse to trade when the spread is abnormally wide."""
    spread_limits = ctx.settings.get("spread_max_points", {})
    max_points = spread_limits.get(request.symbol)
    if max_points is None:
        return RuleResult("FR-RISK-14", True, "No configured spread limit for this symbol.")
    if ctx.spread_points <= max_points:
        return RuleResult("FR-RISK-14", True, f"Spread {ctx.spread_points:.0f} points is within the limit.")
    return RuleResult(
        "FR-RISK-14", False,
        f"Spread {ctx.spread_points:.0f} points exceeds the {max_points}-point limit for {request.symbol}.",
    )


def check_risk_15_news_blackout(request: TradeRequest, ctx: RiskContext) -> RuleResult:
    """FR-RISK-15: no new trades during a high-impact news blackout window.
    Applies equally to manual trades, not just bot-initiated ones.
    """
    if ctx.news_blackout_active:
        return RuleResult("FR-RISK-15", False, "A high-impact news blackout window is active.")
    return RuleResult("FR-RISK-15", True, "No news blackout in effect.")


def check_risk_16_weekend_edges(request: TradeRequest, ctx: RiskContext) -> RuleResult:
    """FR-RISK-16: avoid opening new trades right at the Friday close or
    right after the Sunday open, when spreads and gaps are unpredictable.
    Times are evaluated in UTC, the standard reference for forex sessions.
    """
    if ctx.is_24_7:
        return RuleResult("FR-RISK-16", True, "BTC/USD trades 24/7 — no weekend edge to avoid.")

    now = ctx.now
    if now.tzinfo is not None:
        now = now.astimezone(UTC)

    if now.weekday() == 4 and now.hour >= 21:  # Friday 21:00-23:59 UTC
        return RuleResult("FR-RISK-16", False, "Too close to the Friday market close.")
    if now.weekday() == 6 and now.hour == 22 and now.minute < 15:  # Sunday 22:00-22:14 UTC
        return RuleResult("FR-RISK-16", False, "Too soon after the week's market open.")
    return RuleResult("FR-RISK-16", True, "Not near the weekend open/close.")


def check_risk_17_balance_floor(request: TradeRequest, ctx: RiskContext) -> RuleResult:
    """FR-RISK-17: stop trading entirely once balance falls below a floor."""
    floor = ctx.settings.get("balance_floor_usd", 0.0)
    if ctx.balance >= floor:
        return RuleResult("FR-RISK-17", True, "Balance is above the floor.")
    return RuleResult("FR-RISK-17", False, f"Balance {ctx.balance:.2f} is below the {floor:.2f} floor.")


def check_risk_18_ai_confidence(request: TradeRequest, ctx: RiskContext) -> RuleResult:
    """FR-RISK-18: AI-driven trades need a minimum confidence score."""
    if request.ai_confidence is None:
        return RuleResult("FR-RISK-18", True, "Not an AI-dependent trade.")
    min_confidence = ctx.settings.get("ai_confidence_min_pct", 60.0)
    if request.ai_confidence >= min_confidence:
        return RuleResult("FR-RISK-18", True, f"AI confidence {request.ai_confidence:.0f}% meets the minimum.")
    return RuleResult(
        "FR-RISK-18", False,
        f"AI confidence {request.ai_confidence:.0f}% is below the {min_confidence:.0f}% minimum.",
    )


def check_risk_20_demo_lock(request: TradeRequest, ctx: RiskContext) -> RuleResult:
    """FR-RISK-20: live trading stays locked until explicitly enabled in
    Settings. (message-2 amendment: the "N demo trades completed" half of
    this used to block live trades too; it no longer blocks anything —
    it's shown as a warning in the Settings page's one-time "Enable live
    trading" dialog instead, since flipping that switch on at all is
    already the user's own deliberate, password + typed confirmation.)
    """
    if not request.is_live_account:
        return RuleResult("FR-RISK-20", True, "Demo account — the live-trading gate doesn't apply.")
    if not ctx.live_trading_enabled:
        return RuleResult("FR-RISK-20", False, "Live trading is not enabled in Settings.")
    return RuleResult("FR-RISK-20", True, "Live trading is enabled.")


def check_risk_21_max_trades_per_day(request: TradeRequest, ctx: RiskContext) -> RuleResult:
    """FR-RISK-21: cap how many new trades can be opened in a day, never
    looser than the hard ceiling.
    """
    max_trades = min(
        ctx.settings.get("max_trades_per_day", constants.HARD_CEILING_MAX_TRADES_PER_DAY),
        constants.HARD_CEILING_MAX_TRADES_PER_DAY,
    )
    if ctx.trades_opened_today < max_trades:
        return RuleResult("FR-RISK-21", True, f"{ctx.trades_opened_today} of {max_trades} daily trades used.")
    return RuleResult("FR-RISK-21", False, f"Daily trade limit of {max_trades} reached.")


def check_risk_multi_01_global_open_risk_cap(request: TradeRequest, ctx: RiskContext) -> RuleResult:
    """Multi-instrument addon: total $ at risk across every open position
    at once, summed across every symbol, plus this new trade's own risk,
    must not exceed a global cap (default 5% of balance, never looser
    than the 10% hard ceiling) — a separate, stricter check than
    FR-RISK-03's per-trade cap, since several small-looking trades across
    different symbols can still add up to an over-extended account.

    For a real order this is a hard rejection; `signals/pipeline.py`
    deliberately softens a RED caused only by this one rule to AMBER for
    a published Signal (never for a real trade), per the addon's spec.
    """
    cap_pct = min(
        ctx.settings.get("global_open_risk_pct", constants.HARD_CEILING_GLOBAL_OPEN_RISK_PCT),
        constants.HARD_CEILING_GLOBAL_OPEN_RISK_PCT,
    )
    cap_usd = ctx.balance * cap_pct / 100
    new_trade_risk = _risk_dollars(request, ctx) or 0.0
    projected = sum(p.risk_usd for p in ctx.open_positions) + new_trade_risk
    if projected <= cap_usd + 1e-9:
        return RuleResult(
            "RISK-MULTI-01", True, f"Total open risk ${projected:.2f} is within the ${cap_usd:.2f} global cap.",
        )
    return RuleResult(
        "RISK-MULTI-01", False,
        f"Total open risk ${projected:.2f} would exceed the ${cap_usd:.2f} global cap across all symbols.",
    )


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------

# Every rule the engine evaluates, in spec order. FR-RISK-19 (the settings
# tighten/loosen gate) and FR-RISK-22 (goals excluded by omission) have no
# per-trade check function; FR-RISK-23 (preview all results) is satisfied by
# evaluate_trade() never short-circuiting.
_ENTRY_CHECKS = [
    ("FR-RISK-01", check_risk_01_sl_mandatory),
    ("FR-RISK-02", check_risk_02_sl_tighten_only),
    ("FR-RISK-03", check_risk_03_max_risk_per_trade),
    ("FR-RISK-04", check_risk_04_sl_not_too_tight),
    ("FR-RISK-05", check_risk_05_sl_not_too_wide),
    ("FR-RISK-06", check_risk_06_reward_risk_ratio),
    ("FR-RISK-07", check_risk_07_daily_loss_limit),
    ("FR-RISK-08", check_risk_08_weekly_loss_limit),
    ("FR-RISK-09", check_risk_09_drawdown_kill_switch),
    ("FR-RISK-10", check_risk_10_losing_streak_cooldown),
    ("FR-RISK-11", check_risk_11_revenge_trading),
    ("FR-RISK-12", check_risk_12_exposure),
    ("FR-RISK-13", check_risk_13_margin),
    ("FR-RISK-14", check_risk_14_spread),
    ("FR-RISK-15", check_risk_15_news_blackout),
    ("FR-RISK-16", check_risk_16_weekend_edges),
    ("FR-RISK-17", check_risk_17_balance_floor),
    ("FR-RISK-18", check_risk_18_ai_confidence),
    ("FR-RISK-20", check_risk_20_demo_lock),
    ("FR-RISK-21", check_risk_21_max_trades_per_day),
    ("RISK-MULTI-01", check_risk_multi_01_global_open_risk_cap),
]

# Rules about taking on *new* exposure. A pure SL/TP tightening edit on an
# existing position never increases risk, so these are skipped (auto-pass)
# for edits — only FR-RISK-01/02/04 (and, harmlessly, 03/05/06, which any
# valid tightening already satisfies) still apply.
_NEW_TRADE_ONLY_RULES = {
    "FR-RISK-07", "FR-RISK-08", "FR-RISK-09", "FR-RISK-10", "FR-RISK-11",
    "FR-RISK-12", "FR-RISK-13", "FR-RISK-14", "FR-RISK-15", "FR-RISK-16",
    "FR-RISK-17", "FR-RISK-18", "FR-RISK-20", "FR-RISK-21", "RISK-MULTI-01",
}


def evaluate_trade(request: TradeRequest, ctx: RiskContext) -> RiskCheckResult:
    results = []
    for rule_id, check in _ENTRY_CHECKS:
        if request.is_sl_edit and rule_id in _NEW_TRADE_ONLY_RULES:
            results.append(RuleResult(rule_id, True, "SL/TP edit — this limit only applies to new trades."))
        else:
            results.append(check(request, ctx))
    return RiskCheckResult(checks=results, is_manual=request.is_manual)
