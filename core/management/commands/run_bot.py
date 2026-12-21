"""The bot engine process (architecture section 2): the ONLY thing that
talks to MT5. Everything it learns is written to the database for the web
process to read — see marketdata/engine.py for the actual work.
"""

import time

from django.core.management.base import BaseCommand

from core.models import BotHeartbeat
from core.settings_store import get_setting
from marketdata.engine import prune_old_ticks, refresh_candles, stream_ticks, update_account_snapshot
from mt5.factory import get_client

ACCOUNT_REFRESH_SECONDS = 2
CANDLE_REFRESH_SECONDS = 20
PRUNE_EVERY_SECONDS = 60


class Command(BaseCommand):
    help = "Runs the bot engine: connects to MT5 (or the mock) and streams market data to the DB."

    def handle(self, *args, **options):
        client = get_client()
        try:
            # No BrokerAccount UI yet (that lands with FR-SET-03); a single
            # dev/mock connection is used until the accounts page exists.
            client.connect(login=0, password="mock", server="GoldBot-Mock")
        except Exception as exc:
            self.stderr.write(self.style.ERROR(f"Could not connect to MT5: {exc}"))
            return

        symbols = get_setting("active_symbols")
        interval = get_setting("tick_stream_interval_ms") / 1000
        self.stdout.write(self.style.SUCCESS(f"Bot engine connected. Streaming {symbols} every {interval}s."))

        last_account_update = 0.0
        last_candle_refresh = 0.0
        last_prune = 0.0

        while True:
            loop_start = time.monotonic()

            # NFR-REL-01: nothing in a single iteration is allowed to kill
            # this process — log the error and try again next tick.
            try:
                stream_ticks(client, symbols)

                if loop_start - last_account_update >= ACCOUNT_REFRESH_SECONDS:
                    update_account_snapshot(client)
                    last_account_update = loop_start

                if loop_start - last_candle_refresh >= CANDLE_REFRESH_SECONDS:
                    refresh_candles(client, symbols)
                    last_candle_refresh = loop_start

                if loop_start - last_prune >= PRUNE_EVERY_SECONDS:
                    prune_old_ticks()
                    last_prune = loop_start

                BotHeartbeat.beat(mt5_connected=client.is_connected())
            except Exception as exc:
                self.stderr.write(self.style.WARNING(f"Bot loop error: {exc}"))
                try:
                    BotHeartbeat.beat(mt5_connected=client.is_connected(), detail=str(exc))
                except Exception:
                    pass

            elapsed = time.monotonic() - loop_start
            time.sleep(max(0, interval - elapsed))
