"""The bot engine process (architecture section 2): the ONLY thing that
talks to MT5. Everything it learns is written to the database for the web
process to read — see marketdata/engine.py for the actual work.
"""

import logging
import signal
import sys
import time
from datetime import UTC, datetime

from django.core.management.base import BaseCommand

from ai.jobs import evaluate_ai_accuracy, refresh_risk_views, refresh_trade_plans_and_briefings
from analysis.jobs import refresh_historical_stats
from backtest.jobs import process_pending_backtests
from core.backups import run_daily_backup_if_due
from core.bot_autoreload import (
    RELOAD_EXIT_CODE,
    is_autoreload_child,
    is_packaged_build,
    run_supervised,
    watch_for_changes,
)
from core.clock_sanity import check_clock_drift
from core.git_info import current_git_commit
from core.models import BotHeartbeat
from core.notifications import notify
from core.paths import BASE_DIR
from core.settings_store import get_setting
from execution.accounts import get_account_password, get_active_account
from execution.commands import process_pending_commands
from execution.news_exit import check_news_exits
from execution.pipeline import consider_new_trade, process_pending_orders, process_test_order_runs
from execution.recovery import recover_open_positions
from execution.trade_management import manage_open_trades, reconcile_closed_trades
from marketdata.engine import (
    prune_old_ticks,
    refresh_candles,
    refresh_symbol_specs,
    stream_ticks,
    update_account_snapshot,
)
from mt5.eabridge.terminal_launch import launch_mt5_terminal
from mt5.eabridge_client import EABridgeClient
from mt5.factory import get_client
from mt5.mock_client import MockMT5Client
from news.jobs import refresh_calendar, refresh_headlines_and_scores
from priceaction.jobs import refresh_price_action
from risk.limit_monitor import check_and_engage_limits
from signals.jobs import expire_stale_signals
from signals.outcome import resolve_signal_outcomes
from signals.trade_management import manage_taken_signals, reconcile_taken_signals
from signals.watches import check_watches

ACCOUNT_REFRESH_SECONDS = 2
CANDLE_REFRESH_SECONDS = 20
PRUNE_EVERY_SECONDS = 60
SIGNAL_REFRESH_SECONDS = 15  # FR-STRAT: no need to re-run the strategy at tick speed
MANAGE_TRADES_SECONDS = 5  # FR-EXEC-03
SYMBOL_SPEC_REFRESH_SECONDS = 300  # broker metadata barely changes
AI_ACCURACY_REFRESH_SECONDS = 900  # FR-AI-07
LIMIT_CHECK_SECONDS = 30  # FR-RISK-09's kill switch + FR-RISK-07/08's one-time notification
CLOCK_CHECK_SECONDS = 300  # NFR-REL-05
PRICE_ACTION_REFRESH_SECONDS = 900  # PA-06: the energy meter updates every 15 minutes
RECONNECT_BACKOFF_MAX_SECONDS = 120  # FR-SET-04
EABRIDGE_RELAUNCH_MIN_INTERVAL_SECONDS = 120  # SETUP-07: don't call `open -a` every backoff tick
SIGNAL_EXPIRY_CHECK_SECONDS = 60  # SIG-05
SIGNAL_OUTCOME_CHECK_SECONDS = 60  # SIG-16 to SIG-19
# Screenshot-fixes round item 2: checked far more often than the AI risk
# view's own staleness interval, so refresh_risk_views' own "the signal is
# newer than its last view" check can fire within seconds of a fresh
# signal instead of waiting up to a full ai_briefing_interval_minutes.
AI_RISK_VIEW_CHECK_SECONDS = 15
NEWS_EXIT_CHECK_SECONDS = 60  # NX-01
WATCH_CHECK_SECONDS = 60  # "Watch and tell me"

logger = logging.getLogger(__name__)


def _connect_client(client):
    """Connects using the active BrokerAccount (FR-SET-03/04) if one has
    been set up; falls back to the pre-FR-SET-03 dev/mock credentials so a
    fresh checkout (and the whole existing test suite) still works before
    the Accounts page has ever been used.
    """
    account = get_active_account()
    if account is not None:
        client.connect(
            login=account.login, password=get_account_password(account),
            server=account.server, terminal_path=account.terminal_path or None,
        )
    else:
        client.connect(login=0, password="mock", server="GoldBot-Mock")


def _should_attempt_mac_relaunch(client, now: float, last_relaunch_at: float) -> bool:
    """SETUP-07: while disconnected, try nudging the Mac MT5 terminal back
    open every `EABRIDGE_RELAUNCH_MIN_INTERVAL_SECONDS` — only makes sense
    for the real EA bridge on Mac (a reconnect on Windows/mock has nothing
    to relaunch), and throttled so it doesn't call `open -a` on every
    5-120s backoff tick.
    """
    if sys.platform != "darwin" or not isinstance(client, EABridgeClient):
        return False
    return now - last_relaunch_at >= EABRIDGE_RELAUNCH_MIN_INTERVAL_SECONDS


def _connect_client_with_fallback(command, client):
    """Connects `client` at startup; if it's the Mac EA bridge chosen by
    "auto" (not an explicit user choice of "eabridge") and it's not ready
    yet (EA not compiled/attached), falls back to the simulator for this
    run instead of refusing to start the bot engine at all (SETUP-01/08's
    zero-setup promise) — restarting after finishing the EA setup picks
    it up. Explicitly picking "Mac/EA bridge" in Advanced settings still
    raises, which is right once someone has deliberately opted in and
    expects it to work. Returns the client actually connected.
    """
    try:
        _connect_client(client)
        return client
    except Exception as exc:
        if get_setting("mt5_adapter") != "auto" or not isinstance(client, EABridgeClient):
            raise
        command.stdout.write(command.style.WARNING(
            f"Mac EA bridge isn't connected yet ({exc}) — starting on the simulator "
            "instead. Finish the EA setup (Settings → Mac EA bridge setup), then "
            "restart GoldBot to use it."
        ))
        logger.warning("EA bridge not ready (%s) — falling back to the simulator for this run.", exc)
        fallback = MockMT5Client()
        _connect_client(fallback)
        return fallback


class Command(BaseCommand):
    help = "Runs the bot engine: connects to MT5 (or the mock) and streams market data to the DB."

    def add_arguments(self, parser):
        parser.add_argument(
            "--autoreload", action="store_true",
            help="Dev only: restart the bot automatically when its own Python files change. "
                 "Off by default; ignored in a packaged build.",
        )

    def handle(self, *args, **options):
        autoreload_requested = options["autoreload"]
        if autoreload_requested and is_packaged_build():
            self.stdout.write(self.style.WARNING(
                "--autoreload is a dev-only option — ignoring it in a packaged build.",
            ))
            autoreload_requested = False

        if autoreload_requested and not is_autoreload_child():
            # The outer supervisor: never touches MT5 itself, just keeps
            # respawning the real (inner) run below for as long as it
            # keeps asking to be reloaded.
            sys.exit(run_supervised([str(BASE_DIR / "manage.py"), "run_bot", "--autoreload"], cwd=BASE_DIR))

        try:
            client = get_client()
            client = _connect_client_with_fallback(self, client)
        except Exception as exc:
            self.stderr.write(self.style.ERROR(f"Could not connect to MT5: {exc}"))
            logger.error("Could not connect to MT5: %s", exc)
            return

        BotHeartbeat.record_startup(current_git_commit())  # so the dashboard can warn on stale code

        symbols = get_setting("active_symbols")
        interval = get_setting("tick_stream_interval_ms") / 1000
        self.stdout.write(self.style.SUCCESS(f"Bot engine connected. Streaming {symbols} every {interval}s."))
        logger.info("Bot engine connected. Streaming %s every %ss.", symbols, interval)

        # A symbol has to be in Market Watch before anything else here can
        # see it (symbols_get/symbol_info_tick/order_send) — needed once
        # for every genuinely new symbol (e.g. USDJPY/BTCUSD) the broker
        # hasn't already got selected. Harmless to repeat on one already
        # selected.
        for symbol in symbols:
            try:
                if not client.symbol_select(symbol):
                    logger.warning("Broker does not offer symbol %s — skipping it.", symbol)
            except Exception as exc:
                logger.warning("Could not select symbol %s in Market Watch: %s", symbol, exc)

        recovered = recover_open_positions(client)  # FR-EXEC-06
        if recovered:
            self.stdout.write(self.style.WARNING(f"Recovered {recovered} open position(s) from a previous run."))
            logger.warning("Recovered %s open position(s) from a previous run.", recovered)

        last_account_update = 0.0
        last_candle_refresh = 0.0
        last_prune = 0.0
        last_signal_check = 0.0
        last_trade_management = 0.0
        last_news_refresh = 0.0
        last_calendar_refresh = 0.0
        last_ai_refresh = 0.0
        last_ai_risk_view_refresh = 0.0
        last_symbol_spec_refresh = 0.0
        last_ai_accuracy_refresh = 0.0
        last_analysis_stats_refresh = 0.0
        last_limit_check = 0.0
        last_clock_check = 0.0
        last_price_action_refresh = 0.0
        last_signal_expiry_check = 0.0
        last_signal_outcome_check = 0.0
        last_news_exit_check = 0.0
        last_watch_check = 0.0
        clock_drift_notified = False
        reconnect_attempts = 0
        last_reconnect_attempt = 0.0
        last_terminal_relaunch = 0.0

        # FR-PKG-04: the launcher's Stop/Quit sends SIGTERM for a clean exit.
        # Open positions keep their SL/TP on the broker side regardless, so
        # there's nothing to "save" here beyond disconnecting tidily.
        stop_requested = {"flag": False}
        reload_requested = {"flag": False}

        def _request_stop(signum, frame):
            stop_requested["flag"] = True

        signal.signal(signal.SIGTERM, _request_stop)
        signal.signal(signal.SIGINT, _request_stop)

        if autoreload_requested:
            def _request_reload(file_path):
                self.stdout.write(self.style.WARNING(f"{file_path} changed — restarting the bot…"))
                logger.info("%s changed — restarting the bot.", file_path)
                reload_requested["flag"] = True
                stop_requested["flag"] = True  # same graceful path as a real Stop/Ctrl-C

            watch_for_changes(_request_reload)

        while not stop_requested["flag"]:
            loop_start = time.monotonic()

            # NFR-REL-01: nothing in a single iteration is allowed to kill
            # this process — log the error and try again next tick.
            try:
                if not client.is_connected():
                    if reconnect_attempts == 0:
                        notify("disconnected", "Lost connection to MT5. Reconnecting…")
                    if _should_attempt_mac_relaunch(client, loop_start, last_terminal_relaunch):
                        last_terminal_relaunch = loop_start
                        _launched, launch_detail = launch_mt5_terminal()
                        logger.info("SETUP-07: tried to relaunch/bring forward the Mac MT5 terminal: %s", launch_detail)
                    backoff = min(5 * (2 ** reconnect_attempts), RECONNECT_BACKOFF_MAX_SECONDS)
                    if loop_start - last_reconnect_attempt >= backoff:
                        reconnect_attempts += 1
                        last_reconnect_attempt = loop_start
                        detail = f"Reconnecting to MT5… attempt {reconnect_attempts}"
                        try:
                            _connect_client(client)
                            notify("reconnected", "Reconnected to MT5.")
                            reconnect_attempts = 0
                        except Exception as exc:
                            detail = f"{detail} ({exc})"
                    BotHeartbeat.beat(mt5_connected=client.is_connected(), detail=detail)
                    elapsed = time.monotonic() - loop_start
                    time.sleep(max(0, interval - elapsed))
                    continue

                last_tick = stream_ticks(client, symbols)
                process_pending_commands(client)  # FR-EXEC-04/05 — manual trades, close all, pause/resume
                process_test_order_runs(client)  # message-1 item 10 — "Test order (demo only)"
                process_pending_orders(client)  # message-1 item 6 — limit orders

                if last_tick is not None and loop_start - last_clock_check >= CLOCK_CHECK_SECONDS:
                    drift = check_clock_drift(last_tick.time)
                    if drift["is_off"] and not clock_drift_notified:
                        message = (
                            f"This PC's clock is off by {drift['drift_seconds']:.0f}s from the "
                            "broker's server time — market-hours rules may be affected."
                        )
                        logger.warning(message)
                        notify("clock_drift", message)
                        clock_drift_notified = True
                    elif not drift["is_off"]:
                        clock_drift_notified = False
                    last_clock_check = loop_start

                if loop_start - last_account_update >= ACCOUNT_REFRESH_SECONDS:
                    update_account_snapshot(client)
                    last_account_update = loop_start

                if loop_start - last_candle_refresh >= CANDLE_REFRESH_SECONDS:
                    refresh_candles(client, symbols)
                    last_candle_refresh = loop_start

                if loop_start - last_price_action_refresh >= PRICE_ACTION_REFRESH_SECONDS:  # PA-06/PA-07
                    refresh_price_action(symbols)
                    last_price_action_refresh = loop_start

                if loop_start - last_prune >= PRUNE_EVERY_SECONDS:
                    prune_old_ticks()
                    last_prune = loop_start

                if loop_start - last_trade_management >= MANAGE_TRADES_SECONDS:
                    manage_open_trades(client)
                    reconcile_closed_trades(client)
                    manage_taken_signals(client)  # SIG-08: a taken signal's own real position
                    reconcile_taken_signals(client)
                    last_trade_management = loop_start

                if loop_start - last_signal_check >= SIGNAL_REFRESH_SECONDS:
                    for symbol in symbols:
                        consider_new_trade(client, symbol)
                    last_signal_check = loop_start

                if loop_start - last_signal_expiry_check >= SIGNAL_EXPIRY_CHECK_SECONDS:  # SIG-05
                    expire_stale_signals()
                    last_signal_expiry_check = loop_start

                if loop_start - last_signal_outcome_check >= SIGNAL_OUTCOME_CHECK_SECONDS:  # SIG-16 to SIG-19
                    resolve_signal_outcomes()
                    last_signal_outcome_check = loop_start

                if loop_start - last_news_exit_check >= NEWS_EXIT_CHECK_SECONDS:  # NX-01 to NX-08
                    check_news_exits(client)
                    last_news_exit_check = loop_start

                if loop_start - last_watch_check >= WATCH_CHECK_SECONDS:  # "Watch and tell me"
                    check_watches()
                    last_watch_check = loop_start

                news_poll_seconds = max(get_setting("news_poll_minutes"), 15) * 60  # FR-NEWS-01
                if loop_start - last_news_refresh >= news_poll_seconds:
                    refresh_headlines_and_scores()
                    last_news_refresh = loop_start

                calendar_poll_seconds = get_setting("news_calendar_poll_hours") * 3600  # FR-NEWS-02
                if loop_start - last_calendar_refresh >= calendar_poll_seconds:
                    refresh_calendar()
                    last_calendar_refresh = loop_start

                ai_refresh_seconds = get_setting("ai_briefing_interval_minutes") * 60  # FR-AI-03/04
                if loop_start - last_ai_refresh >= ai_refresh_seconds:
                    refresh_trade_plans_and_briefings(client)
                    last_ai_refresh = loop_start

                if loop_start - last_ai_risk_view_refresh >= AI_RISK_VIEW_CHECK_SECONDS:  # message-2 item 4
                    refresh_risk_views()
                    last_ai_risk_view_refresh = loop_start

                if loop_start - last_symbol_spec_refresh >= SYMBOL_SPEC_REFRESH_SECONDS:  # FR-ANL money/distance math
                    refresh_symbol_specs(client, symbols)
                    last_symbol_spec_refresh = loop_start

                if loop_start - last_ai_accuracy_refresh >= AI_ACCURACY_REFRESH_SECONDS:  # FR-AI-07
                    evaluate_ai_accuracy()
                    last_ai_accuracy_refresh = loop_start

                analysis_stats_seconds = get_setting("analysis_stats_refresh_hours") * 3600  # FR-ANL-03
                if loop_start - last_analysis_stats_refresh >= analysis_stats_seconds:
                    refresh_historical_stats(client)
                    last_analysis_stats_refresh = loop_start

                if loop_start - last_limit_check >= LIMIT_CHECK_SECONDS:  # FR-RISK-09, FR-DASH-19
                    check_and_engage_limits(client)
                    last_limit_check = loop_start

                process_pending_backtests(client)  # FR-EXEC-07
                run_daily_backup_if_due()  # FR-SET-08

                server_time = datetime.fromtimestamp(last_tick.time, tz=UTC) if last_tick else None
                BotHeartbeat.beat(mt5_connected=client.is_connected(), server_time=server_time)
            except Exception as exc:
                self.stderr.write(self.style.WARNING(f"Bot loop error: {exc}"))
                logger.exception("Bot loop error")
                try:
                    BotHeartbeat.beat(mt5_connected=client.is_connected(), detail=str(exc))
                except Exception:
                    logger.debug("Could not record the heartbeat for the error above", exc_info=True)

            elapsed = time.monotonic() - loop_start
            time.sleep(max(0, interval - elapsed))

        self.stdout.write(self.style.WARNING("Stop requested — disconnecting from MT5 (SL/TP stay in place on the broker)."))
        logger.info("Stop requested — disconnecting from MT5.")
        try:
            client.disconnect()
        except Exception:
            logger.debug("MT5 disconnect on shutdown raised (already disconnected?)", exc_info=True)

        if reload_requested["flag"]:
            sys.exit(RELOAD_EXIT_CODE)  # tells run_supervised() to respawn, not just exit
