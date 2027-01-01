"""Seeds an InstrumentSettings row for each of the four tradable symbols
(XAUUSD/EURUSD auto, USDJPY/BTCUSD signals_only — the same safe defaults
InstrumentSettings.for_symbol() would create lazily, written eagerly here
so the Instruments page has something to show immediately) and extends
any existing install's `active_symbols` Setting to include the two new
broker symbols. This is safe to do unconditionally, fresh install or not:
a new symbol only ever runs in signals_only mode until a person switches
it, so extending active_symbols never places a real order on its own.
"""

import json

from django.db import migrations


def seed(apps, schema_editor):
    InstrumentSettings = apps.get_model("core", "InstrumentSettings")
    Setting = apps.get_model("core", "Setting")

    defaults = {
        "XAUUSD": ("auto", None),
        "EURUSD": ("auto", None),
        "USDJPY": ("signals_only", None),
        "BTCUSD": ("signals_only", 1.0),
    }
    for symbol, (mode, max_risk_pct) in defaults.items():
        InstrumentSettings.objects.get_or_create(
            symbol=symbol, defaults={"mode": mode, "max_risk_pct": max_risk_pct},
        )

    row = Setting.objects.filter(key="active_symbols").order_by("-effective_from").first()
    current = json.loads(row.value) if row is not None else ["XAUUSDm", "EURUSDm"]
    for extra in ("USDJPYm", "BTCUSDm"):
        if extra not in current:
            current.append(extra)
    if row is None or json.loads(row.value) != current:
        Setting.objects.create(key="active_symbols", value=json.dumps(current))


def reverse_noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0014_instrumentsettings"),
    ]

    operations = [
        migrations.RunPython(seed, reverse_noop),
    ]
