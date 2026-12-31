"""PA-07: the compact price-action summary the AI reads — JSON plus one
plain-English line per layer. Pure function of candles; no database, no MT5.
"""

from priceaction import rules
from priceaction.days import analyse_days
from priceaction.energy import analyse_energy
from priceaction.entry import analyse_entry
from priceaction.hours import analyse_hours
from priceaction.levels import build_levels
from priceaction.patterns import detect_patterns
from priceaction.util import completed

TIMEFRAME_SECONDS = {"M5": 300, "M15": 900, "H1": 3600}


def _fmt(value) -> str:
    return f"{value:.5g}" if abs(value) < 10 else f"{value:.1f}"


def _day_line(days: dict) -> str:
    if not days.get("available"):
        return f"day: unavailable ({days.get('reason')})"
    y = days["yesterday"]
    ratio = f"{y['range_adr']}x ADR" if y["range_adr"] is not None else "ADR unknown"
    return (
        f"day: yesterday {y['label'].upper()} (range {ratio}, closed {y['close_zone']}); "
        f"last {len(days['last_days'])}: [{', '.join(days['last_days'])}]"
    )


def _hour_line(hours: dict) -> str:
    if not hours.get("available"):
        return f"hour: unavailable ({hours.get('reason')})"
    line = (
        f"hour: structure {hours['structure']}; bodies {hours['body_trend']} "
        f"(last3 avg {hours['last3_body_atr']} ATR vs prev3 {hours['prev3_body_atr']} ATR); "
        f"candles {hours['pace']}"
    )
    gap = hours.get("vs_yesterday_atr")
    if gap:
        line += f"; price {gap['high']:+} ATR vs yesterday's high, {gap['low']:+} vs low"
    return line


def _entry_line(entry_layers: list[dict], patterns: list[dict]) -> str:
    parts = []
    for e in entry_layers:
        if not e.get("available"):
            parts.append(f"{e['timeframe']} unavailable")
            continue
        state = "pullback to EMA20 in progress" if e["pullback_in_progress"] else f"{e['distance_atr']:+} ATR from EMA20"
        if e["rejection_wick"]:
            state += f", {e['rejection_wick']} rejection wick"
        parts.append(f"{e['timeframe']} {state}")
    shown = ", ".join(f"{p['direction']} {p['type']} on {p['timeframe']} at {p['level']}" for p in patterns)
    return f"entry: {'; '.join(parts)}; patterns at levels: {shown or 'none'}"


def _levels_line(levels: dict) -> str:
    if not levels:
        return "levels: unavailable"
    return "levels: " + ", ".join(f"{name} {_fmt(value)}" for name, value in levels.items())


def _energy_line(energy: dict) -> str:
    if not energy.get("available"):
        return f"energy: unavailable ({energy.get('reason')})"
    if energy.get("energy") is None:
        return f"energy: {energy['label']} (today's range {energy['today_range_adr']}x ADR)"
    return f"energy: {energy['energy']}/100 ({energy['label']}; today's range {energy['today_range_adr']}x ADR)"


def _narrative(days: dict, hours: dict, energy: dict, patterns: list) -> str:
    """PA-12: one Python-written paragraph, "how yesterday traded and what
    it suggests for today" — a plain-English stand-in for the AI's version
    (Phase 14/15 plugs into this same slot; this phase needs no AI key).
    """
    if not days.get("available"):
        return "Not enough daily history yet to say how yesterday traded."

    y = days["yesterday"]
    label = y["label"].replace("_", " ")
    parts = [f"Yesterday was a {label} day, closing in the {y['close_zone']} of its range."]

    if label in ("strong bull", "strong bear"):
        direction = "up" if "bull" in label else "down"
        parts.append(f"That kind of day often keeps pulling {direction} the next day too, so a trade against it wants a strong reason.")
    elif label.startswith("reversal"):
        parts.append("A late reversal like that can mark a turning point, but it needs today's hours to confirm the new direction before trusting it.")
    elif label == "choppy":
        parts.append("A choppy day like that tends to repeat — today may be one to trade smaller or skip.")
    elif label == "sluggish":
        parts.append("A quiet day like that usually means nearer targets, not a big move.")

    if hours.get("available"):
        parts.append(f"So far today the hourly candles show {hours['structure']} structure with bodies {hours['body_trend']}.")

    if energy.get("available") and energy.get("energy") is not None:
        parts.append(f"Today's range is already {energy['today_range_adr']}x the average day, which reads as {energy['label']}.")

    if patterns:
        kinds = sorted({p['type'].replace('_', ' ') for p in patterns})
        parts.append(f"Recent patterns at a key level: {', '.join(kinds)}.")

    return " ".join(parts)


def build_summary(symbol: str, canonical: str, *, d1, h1, m15, m5, now_ts: float, price: float) -> dict:
    h1_done = completed(h1, TIMEFRAME_SECONDS["H1"], now_ts)
    m15_done = completed(m15, TIMEFRAME_SECONDS["M15"], now_ts)
    m5_done = completed(m5, TIMEFRAME_SECONDS["M5"], now_ts)

    days = analyse_days(d1, h1_done, now_ts)
    yesterday = days["yesterday"] if days.get("available") else None
    hours = analyse_hours(h1_done, price, yesterday)
    h1_atr = hours.get("h1_atr", 0.0)

    levels = build_levels(d1, m15_done, now_ts, price, canonical, h1_atr)

    entry_layers = [analyse_entry(m15_done, "M15"), analyse_entry(m5_done, "M5")]
    patterns = detect_patterns(m15_done, "M15", levels) + detect_patterns(m5_done, "M5", levels)

    forming = [c for c in d1 if c.time <= now_ts < c.time + rules.DAY_SECONDS]
    energy = analyse_energy(forming[-1] if forming else None, days.get("adr20") if days.get("available") else None, now_ts)

    return {
        "symbol": symbol,
        "computed_at": int(now_ts),
        "price": price,
        "day": days,
        "hour": hours,
        "entry": entry_layers,
        "levels": levels,
        "patterns": patterns,
        "energy": energy,
        "lines": {
            "day": _day_line(days),
            "hour": _hour_line(hours),
            "entry": _entry_line(entry_layers, patterns),
            "levels": _levels_line(levels),
            "energy": _energy_line(energy),
        },
        "narrative": _narrative(days, hours, energy, patterns),
    }
