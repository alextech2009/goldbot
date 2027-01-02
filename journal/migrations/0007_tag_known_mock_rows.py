"""Data-purge item 1: one-time retroactive tagging of rows that were
written before this phase's `source`/`is_mock` fields existed, so the
purge tool's preview can show them honestly instead of silently starting
from zero. This is NOT a general mock-detection rule — it's two narrow,
evidenced signatures found in this project's own live devdata/db.sqlite3
while building the purge tool, grounded in `mt5/mock_client.py`'s own
hardcoded constants, never applied again after this migration:

  - `MockMT5Client.account_info()` always reports a balance of exactly
    33.0 (mt5/mock_client.py) — `journal.DailyStats` rows with that exact
    `starting_balance` were written while the simulator supplied the
    account balance.
  - The 12 pre-existing `journal.Trade` rows found with no `source` set
    all carry tickets in the narrow 100000-100099 band — far below any
    real broker's ticket numbering, and not what `MockMT5Client`'s own
    ticket counter produces either (it starts at 1), confirming these
    were inserted directly rather than through any real order path.

Going forward, both fields are stamped at write time
(marketdata/engine.py, execution/pipeline.py, journal/stats.py) — this
migration only catches what predates that.
"""

from django.db import migrations

_MOCK_BALANCE_SIGNATURE = 33.0
_SYNTHETIC_TICKET_RANGE = (100000, 100099)


def tag_known_mock_rows(apps, schema_editor):
    Trade = apps.get_model("journal", "Trade")
    DailyStats = apps.get_model("journal", "DailyStats")
    Trade.objects.filter(
        source="", ticket__gte=_SYNTHETIC_TICKET_RANGE[0], ticket__lte=_SYNTHETIC_TICKET_RANGE[1],
    ).update(source="mock")
    DailyStats.objects.filter(source="", starting_balance=_MOCK_BALANCE_SIGNATURE).update(source="mock")


def noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    dependencies = [("journal", "0006_dailystats_source")]
    operations = [migrations.RunPython(tag_known_mock_rows, noop)]
