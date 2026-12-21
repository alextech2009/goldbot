# GoldBot

A Windows desktop trading assistant for MetaTrader 5 that reads live market
news and the economic calendar, scores how each item may affect gold
(XAUUSD) and EUR/USD, combines that with technical analysis to decide
whether to buy, sell or stay out, places and manages trades with strict
non-bypassable risk rules, and shows everything on a live web dashboard —
with every decision explained in plain English.

**GoldBot is a decision-support and automation tool. It does not promise or
imply profits. Trading carries a real risk of loss, and you can lose some or
all of the money in your account. Nothing in this project is financial
advice.**

## Status

Built in phases; each phase only starts once the previous one's tests pass.

| Phase | What it covers | Status |
|---|---|---|
| 0 | Setup checklist (Windows/Parallels, MT5, API keys) | — |
| 1 | Foundation: Django project, settings-in-DB, encryption, auth, audit log, mock MT5 client, base UI | ✅ Done |
| 2 | Market data + live dashboard | ✅ Done |
| 3 | Risk engine | ⏳ |
| 4 | Strategy + execution + journal | ⏳ |
| 5 | News, calendar, AI scoring, briefing | ⏳ |
| 6 | Trade impact analysis, AI report card, analytics, backtester | ⏳ |
| 7 | Setup wizard, accounts page, backups, help | ⏳ |
| 8 | Packaging (installer, launcher, tray, portable mode) | ⏳ |
| 9 | Hardening pass | ⏳ |

## Architecture

- **Django** project, SQLite database, two processes:
  1. **Web app** (Django + Channels, served by Daphne) — UI, login, settings,
     and a WebSocket connection per browser tab that pushes live prices.
  2. **Bot engine** (`python manage.py run_bot`) — the only component that
     talks to MT5. It writes ticks, account info and candle history to
     SQLite; the web process reads that (no Redis needed) and relays it
     over WebSockets. Order placement lands with the execution phase, gated
     by the risk engine.
- The official `MetaTrader5` Python package only works on Windows with the
  MT5 terminal installed on the same machine. A **mock MT5 client** lets the
  whole app run on macOS/Linux in demo mode with simulated prices and candle
  history, so UI and logic work can happen without a Windows box.
- Modules: `core/` (settings, encryption, audit, the bot engine command,
  WAL-mode SQLite setup), `mt5/` (real + mock client), `marketdata/` (tick
  streaming, candle cache, the WebSocket consumer), `dashboard/` (views,
  templates), with `news/`, `calendar/`, `ai/`, `strategy/`, `risk/`,
  `execution/`, `journal/`, `analysis/`, `launcher/` and `packaging/` added
  as their phases land.

## Running it locally (mock mode, any OS)

```bash
git clone https://github.com/alextech2009/goldbot.git
cd goldbot
python3 -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser
```

Then run these two **in separate terminals** (both need the venv active):

```bash
python manage.py run_bot      # the bot engine — connects to MT5 (mock here)
python manage.py runserver    # the web dashboard
```

Open `http://127.0.0.1:8000/` and sign in. On any non-Windows machine the
app automatically uses the simulated MT5 client with live simulated prices,
so there's nothing else to configure to see the dashboard working.

### Running tests

```bash
python -m pytest
python -m pytest --cov=core --cov=mt5 --cov=marketdata --cov=dashboard --cov-report=term-missing
```

## Running it for real (Windows + MetaTrader 5)

1. Install MT5 and log in to a broker account (a demo account first —
   strongly recommended before ever enabling live trading).
2. Enable **Algo Trading** in the MT5 terminal.
3. Install Python 3.12+ (64-bit) on Windows, then follow the same
   `venv` / `pip install -r requirements.txt` steps above.
4. On Windows the app automatically switches to the real MT5 client.
   Broker credentials and API keys are entered and stored (encrypted) from
   the dashboard — never in a config file.

## External services

All optional at runtime — if one is down, the bot just skips the features
that depend on it rather than placing trades blind:

| Service | Used for | Plan note |
|---|---|---|
| [Finnhub](https://finnhub.io/) | Market news | Free tier is for personal use only — a paid/commercial plan is required before this app is sold or run for anyone else. |
| [Forexuro](https://github.com/forexuro/economic-calendar) | Economic calendar (CSV) | Public dataset. |
| [Google Gemini](https://ai.google.dev/) | News scoring, trade plans, briefings | Check current Gemini API pricing/terms before commercial use. |

AI output never places trades directly — it only feeds the strategy layer,
which is itself gated by the risk engine (see below).

## Risk engine

One gatekeeper module sits between every order (bot, AI, dashboard or
manual) and MetaTrader 5. A stop loss is mandatory and can only tighten,
per-trade and daily/weekly loss limits are enforced, a drawdown kill switch
exists, and every rejection is logged with the rule ID and a plain-English
reason. Hard ceilings (e.g. 5% max risk per trade) are hardcoded and cannot
be raised from settings.

## Security notes

- Broker passwords and API keys are encrypted at rest and never logged,
  displayed again, or sent to the AI.
- The dashboard binds to `127.0.0.1` by default; exposing it to other
  devices on your network is an explicit, warned-about setting.
- Live trading requires an explicit opt-in switch, typed confirmation, your
  dashboard password, and at least 20 completed demo trades.

## License

No license has been chosen yet — all rights reserved by default. Contact
the repository owner before reusing this code.
