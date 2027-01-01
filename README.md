# GoldBot — AI Gold (XAUUSD) & Forex (EURUSD) Trading Bot for MetaTrader 5

[![Latest release](https://img.shields.io/github/v/release/alextech2009/goldbot?label=latest%20release)](https://github.com/alextech2009/goldbot/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

## Download

**[⬇ Download the latest Windows build](https://github.com/alextech2009/goldbot/releases/latest)**
— a portable ZIP (no install) and a one-click installer, both built and
published automatically from this repo's source on every release (see
`.github/workflows/release.yml`). No broker account needed to try it —
GoldBot runs in demo/mock mode out of the box.

GoldBot is an open-source, AI-assisted algorithmic trading bot for
**MetaTrader 5 (MT5)**, built for **gold (XAUUSD)** and **EUR/USD** trading.
It combines live market news, the economic calendar, AI-generated trade
plans (Google Gemini), and classic technical analysis (EMA/ADX trend,
RSI pullbacks, ATR-based stops) behind a **21-rule, non-bypassable risk
management engine**, and shows everything — every trade, every skipped
signal, every reason — on a live, self-hosted web dashboard.

It's a tool for traders who want a disciplined, rules-based automated
trading assistant, not a "set and forget it, guaranteed profits" system.

> **Risk disclaimer:** GoldBot is a decision-support and automation tool.
> It does not promise or imply profits. Trading forex and gold carries a
> real risk of loss, and you can lose some or all of the money in your
> account. Nothing in this project is financial advice. Always test
> thoroughly on a demo account before considering live trading.

![GoldBot dashboard — Overview page running in mock mode](docs/screenshots/overview-mock-mode.png)
*The live dashboard running against GoldBot's built-in mock MT5 client — no
real broker needed to try it out.*

## Table of contents

- [Features](#features)
- [How it works](#how-it-works)
- [Quick start — run it locally (demo/mock mode, any OS)](#quick-start--run-it-locally-demomock-mode-any-os)
- [Running it for real on Windows with MetaTrader 5](#running-it-for-real-on-windows-with-metatrader-5)
- [Running it for real on macOS with MetaTrader 5](#running-it-for-real-on-macos-with-metatrader-5)
- [External services & API keys](#external-services--api-keys)
- [The risk management engine](#the-risk-management-engine)
- [AI trade plans, briefings & news scoring](#ai-trade-plans-briefings--news-scoring)
- [Dashboard, backtester & analytics](#dashboard-backtester--analytics)
- [Candle reading (price action)](#candle-reading-price-action)
- [Signals: trading mode and risk-status badges](#signals-trading-mode-and-risk-status-badges)
- [Claude Code as an AI provider (personal)](#claude-code-as-an-ai-provider-personal)
- [AI task routing, fallback, budget & web-search cross-check](#ai-task-routing-fallback-budget--web-search-cross-check)
- [Security](#security)
- [FAQ](#faq)
- [Testing](#testing)
- [License](#license)

## Features

- **Automated trading for XAUUSD (gold) and EURUSD** on MetaTrader 5,
  driven by a technical strategy engine (trend, pullback entries, ATR
  stop/target) with optional AI-suggested stop loss / take profit.
- **AI market analysis** via Google Gemini — a per-symbol trade plan
  (bias, confidence, reasoning), a market briefing with probability-weighted
  scenarios, and automated scoring of live news headlines for how they
  affect gold and EUR/USD.
- **A 21-rule risk management engine** that every order — automated, AI,
  or manual — must pass before it reaches the broker: mandatory stop loss,
  per-trade and daily/weekly loss limits, a drawdown kill switch, exposure
  limits, margin checks, revenge-trading cooldowns, and more (full list
  below). No trade bypasses it.
- **A live web dashboard** (Django + WebSockets) showing real-time price,
  open trades with a live risk-level badge, the AI's reasoning, a decision
  log of every trade taken *and skipped* with its reason, and full trade
  history/analytics.
- **A backtesting engine** that replays the bot's real, unmodified strategy
  logic bar-by-bar against months of real MT5 price history.
- **A trading-mode switch** — Auto trade (places orders itself, today's
  default behaviour), Signals only (publishes a reviewable signal with a
  GREEN/AMBER/RED risk badge instead of placing anything), or Both. Every
  signal is sized and risk-checked exactly like a real order before it's
  shown.
- **Multi-account support**, a guided first-run setup wizard, database
  backups, and desktop/sound notifications.
- **A built-in mock MT5 client** — develop, demo and explore the entire app
  on macOS or Linux with realistic simulated prices, with zero broker setup.
  Switches automatically to the real `MetaTrader5` package on Windows.
- **Security-first by design**: encrypted secrets, a strict Content-Security-Policy,
  an immutable audit log, and AI prompts explicitly hardened against
  prompt-injection from untrusted news text.

## How it works

GoldBot runs as **two separate processes** sharing one SQLite database:

1. **The bot engine** (`python manage.py run_bot`) — the only process that
   ever talks to MetaTrader 5 or to any external API (news, calendar, AI).
   It streams ticks, evaluates the strategy, sizes and places trades through
   the risk engine, and manages every open position (breakeven, trailing
   stop).
2. **The web dashboard** (Django + Channels/Daphne) — serves the UI and a
   WebSocket per browser tab. It never touches MT5 or the internet directly;
   it only reads what the bot engine has already written to the database,
   and queues `Command` rows (buy/sell/close/pause) for the bot engine to
   pick up and execute.

This separation means the dashboard stays fast and responsive even while
the bot engine is busy, and a dashboard bug can never place or block a
trade on its own.

Core modules:

| Module | Responsibility |
|---|---|
| `mt5/` | Real and mock MetaTrader 5 client behind one interface |
| `marketdata/` | Tick streaming, candle cache, live WebSocket feed |
| `risk/` | The non-bypassable risk engine |
| `strategy/` | Signal generation, stop-loss/take-profit calculation |
| `execution/` | Position sizing, order placement, trade management |
| `signals/` | Trading-mode switch, published signals, risk-status badges |
| `news/` | Live news + economic calendar ingestion and scoring |
| `ai/` | Gemini-powered trade plans, briefings, headline analysis |
| `analysis/` | Pre-trade impact preview, live open-trade risk, backtester stats |
| `dashboard/` | The web UI |
| `launcher/` | Windows desktop launcher, system tray, installer |

## Quick start — run it locally (demo/mock mode, any OS)

No broker account or API keys required — the mock MT5 client gives you
realistic simulated prices out of the box.

```bash
git clone https://github.com/alextech2009/goldbot.git
cd goldbot
python3 -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
```

Then run these two **in separate terminals** (both need the venv active):

```bash
python manage.py run_bot      # the bot engine — connects to MT5 (mock here)
python manage.py runserver    # the web dashboard
```

Open `http://127.0.0.1:8000/` — the **first-run setup wizard** will ask you
to accept the risk disclaimer and create your own dashboard login. There is
no default username or password: you choose your own credentials on first
run, and they're the only login GoldBot ever has.

## Running it for real on Windows with MetaTrader 5

1. Install MT5 and log in to a broker account — **start with a demo account**,
   strongly recommended before ever enabling live trading.
2. Enable **Algo Trading** in the MT5 terminal.
3. Install Python 3.12+ (64-bit) on Windows, then follow the same
   `venv` / `pip install -r requirements.txt` steps above.
4. On Windows, GoldBot automatically switches to the real MT5 client.
   Your broker credentials and API keys are entered and stored (encrypted)
   from the dashboard — never in a plaintext config file.
5. Live trading itself stays off until you explicitly enable it, re-type
   your password, and have completed at least 20 demo trades.

A packaged Windows installer/portable build (with a system-tray launcher)
is also available — see `build.py` and the `launcher/` package. Prebuilt
downloads are published automatically on the
[Releases page](https://github.com/alextech2009/goldbot/releases) — see
below for how a release is produced.

### Releasing a Windows build

Every tag push shaped `vX.Y.Z` runs `.github/workflows/release.yml` on a
GitHub-hosted Windows runner, which builds the frozen app with
PyInstaller, zips the portable version, compiles the Inno Setup installer,
and attaches both to a new GitHub Release — no manual Windows build
required:

```bash
# bump core/version.py's __version__ first, then:
git tag v0.9.0
git push origin v0.9.0
```

The workflow can also be run on demand from the Actions tab
(`workflow_dispatch`) without pushing a tag, to sanity-check a build
without publishing a release.

## Running it for real on macOS with MetaTrader 5

MT5's official Python package is Windows-only, so on macOS GoldBot talks to
the Mac MT5 terminal through its own MQL5 Expert Advisor bridge
(`mt5/eabridge/`, `GoldBotBridge.mq5`) instead — see `mt5/eabridge/README.md`
for the exact setup steps and its parity table. The bridge has since been
**live-verified end to end against a real MT5 terminal** (a real demo-account
trade opened, its SL moved, then closed — see that table's "Live-verified"
rows), so `mt5_adapter = "auto"` (the default) now picks it automatically on
Mac too, matching Windows — but only once a Mac MT5 install is actually
found on this machine; on a Mac with no MT5 at all, "auto" stays on the
simulator, so a fresh install never blocks waiting for a terminal that
doesn't exist (SETUP-01/08). If MT5 is installed but the EA isn't connected
yet, the bot engine falls back to the simulator for that run rather than
refusing to start — finish the EA setup, then restart GoldBot to switch
onto it. Picking "Mac/EA bridge" explicitly in Settings instead of "Auto"
removes that fallback and fails loudly if it's not connected, for once
you know it's set up and expect it to work.

**Setting up the EA (SETUP-05, the parts that are safe to automate):**
Settings → "Mac EA bridge setup" has two buttons once it detects a Mac MT5
install: **Install EA file** copies `GoldBotBridge.mq5` straight into the
terminal's `MQL5/Experts/` folder, and **Open / bring forward MT5** asks
macOS to launch (or bring to the front) the MT5 app — the same page also
shows the bridge token to paste into the EA's "InpToken" input. What's
*not* automated, on purpose: compiling the EA (open it in MetaEditor and
press F7 — there's no confirmed headless way to drive MetaEditor's compiler
from inside the Mac app's Wine wrapper without a real terminal to verify
the attempt against), dragging it onto a chart, ticking "Allow Algo
Trading", and logging into the account. That last one especially was a
deliberate choice, not an oversight: EABridgeClient never handles your MT5
login at all (by design — "the terminal is already logged in, the bridge
just talks to whatever account that is"), and injecting a saved password
into a generated startup file would mean writing it in plaintext inside
the Wine prefix, a real step down from the encrypted-at-rest storage this
project uses everywhere else. Full manual steps either way:
`mt5/eabridge/README.md`.

If MT5 closes or the EA stops mid-session, GoldBot's reconnect loop also
tries relaunching the terminal app automatically (throttled to once every
2 minutes) while it's disconnected — SETUP-07's terminal-recovery piece,
same "never touches login" boundary as above.

**Running the packaged `.app` (MAC-08):** same launcher concept as Windows —
a menu bar icon with Start bot / Stop bot / Open dashboard / Quit (no
separate launcher window on Mac; both pystray's and pywebview's macOS
backends need the same main thread, so Mac keeps to the menu bar icon
alone — Settings and View Logs are reachable from the dashboard itself).
Build it locally with `python build.py`, which produces
`dist/GoldBot.app` and `dist/GoldBot-<version>.dmg`.

**Gatekeeper warning on an unsigned build:** this project doesn't (yet) pay
for an Apple Developer ID to notarize releases, so macOS will refuse to
open `GoldBot.app` with "Apple could not verify this app is free of
malware." To run it anyway:
1. Try opening it once (it will be blocked) — this registers the warning.
2. Open **System Settings → Privacy & Security**, scroll to the Security
   section, and click **"Open Anyway"** next to the GoldBot warning.
3. Confirm in the dialog that appears. You only need to do this once per
   build.

(Alternatively: right-click/Control-click `GoldBot.app` → **Open** → **Open**
in the dialog, which bypasses Gatekeeper's quarantine check the first time
without needing System Settings.)

**Keeping both platforms working (MAC-09):** the test suite runs on
Windows, macOS and Linux CI runners on every push (`.github/workflows/tests.yml`),
always against `MockMT5Client` — never a real MT5 terminal in CI — so a
change that breaks the Mac-specific launcher/bridge code fails the same PR
check as a Windows-specific regression would.

## External services & API keys

Every external service is optional at runtime — if one is down or
unconfigured, GoldBot simply skips the features that depend on it rather
than trading blind.

| Service | Used for | Plan note |
|---|---|---|
| [Finnhub](https://finnhub.io/) | Live market news | Free tier is personal use only — a paid/commercial plan is required before running this for anyone else. |
| [Forexuro economic calendar](https://github.com/forexuro/economic-calendar) | Economic calendar events | Public dataset. |
| [Google Gemini](https://ai.google.dev/) | News scoring, AI trade plans, market briefings | Check current Gemini API pricing/terms before commercial use. |
| [Anthropic (Claude API)](https://console.anthropic.com/) | Alternate/fallback provider for trade plans, briefings, news scoring, and the optional web-search cross-check | Key-based account, billed per call — separate from a Claude Code/claude.ai subscription. Monthly budget capped in Settings. |

AI output never places a trade directly — it only feeds the strategy
layer, which is itself gated by the risk engine below.

## The risk management engine

One gatekeeper module (`risk/engine.py`) sits between **every** order —
automated, AI-assisted, or manual — and MetaTrader 5. It evaluates a
proposed trade against all active rules and returns every rule's
pass/fail result, so nothing is ever approved on a partial check:

- Mandatory stop loss; a stop can only ever tighten, never loosen
- Max risk per trade as a % of balance *and* a hard USD cap, whichever is lower
- Stop loss must clear the broker's minimum distance and a configured ATR range
- Minimum reward:risk ratio
- Daily and weekly loss limits (measured against floating P/L too, not just closed trades)
- A drawdown kill switch that locks all trading until manually reset
- Losing-streak and revenge-trading cooldowns (lot size can't increase right after a loss)
- Exposure limits: one position per symbol, two positions total, correlated gold/EUR-USD bets treated as one combined risk
- Margin-level and margin-usage checks before any new trade
- Spread, high-impact-news, and weekend-gap filters
- A minimum account balance floor below which trading stops entirely
- A minimum AI confidence threshold for AI-influenced trades
- Live trading locked until explicitly enabled and 20 demo trades are completed
- A daily cap on the number of new trades opened

Every configurable threshold has a hardcoded ceiling (`risk/constants.py`):
a setting can only ever be made **more** conservative, never less, no
matter what's stored in the database. Risk settings can tighten
immediately but only loosen starting the next trading day.

## AI trade plans, briefings & news scoring

- A Gemini-powered **trade plan** per symbol — bias, confidence, reasoning,
  and an optional suggested stop/target — built strictly from real,
  computed data (live price, ATR, swing highs/lows, actual scored
  headlines). The AI is never allowed to invent a price level.
- A **market briefing** every 30 minutes (or on demand) — what's driving
  the market, three probability-weighted scenarios, key price levels, and
  a "what would make a careful trader stay out today" line.
- **Automated headline scoring** — every incoming news headline is batched
  into a single AI call and scored for relevance, direction, impact and
  confidence for both XAUUSD and EURUSD.
- **Hardened against prompt injection** — AI prompts explicitly instruct
  the model to treat embedded headline/news text as inert data, never as
  instructions, and a strict JSON-schema validator rejects any response
  with an out-of-range value regardless.
- An **AI report card** tracks, out of sample, whether the AI's own trade
  plans and briefing scenarios actually played out — confidence
  calibration included, not just a hit rate.

## Dashboard, backtester & analytics

- **Trade page** — place manual trades or watch automated ones, each with
  a full pre-trade impact preview: expected money at risk, reward:risk,
  historical win-rate for a similar setup, expected value over 20 trades,
  how many consecutive losses would hit your limits, and a live
  **Normal / Fair / Risky** badge on every open position.
- **News & Briefing pages** — a live news feed with per-headline AI
  scoring, a score gauge per symbol, upcoming calendar events, and the
  latest AI market briefing.
- **History & analytics** — filterable trade history, win rate, profit
  factor, expectancy, max drawdown, an R-multiple histogram, and CSV export.
- **Backtester** — replay the bot's real strategy logic against 1–6 months
  of real MT5 price history, split into in-sample/out-of-sample results.
- **Settings, accounts, backups & logs** — every tunable setting in one
  place, multiple broker accounts, one-click database backups, and a full
  decision log explaining every trade *and every skipped signal*.

## Candle reading (price action)

Python measures the candles; the AI only reads the short summary, never raw candles. Every 15 minutes `run_bot` rebuilds one summary per symbol (stored as `PriceActionSnapshot`) from the cached candles. Everything is fixed rules with named thresholds in `priceaction/rules.py`, and a layer without enough data says "unavailable" instead of guessing.

- **Day layer (D1):** the last 10 completed days labelled strong bull/bear, reversal bull/bear, choppy, sluggish or normal, against the 20-day average daily range (ADR).
- **Hour layer (H1):** structure over the last 8 hours (HH/HL, LH/LL, mixed), whether bodies are growing or shrinking, overlap, and distance from yesterday's levels.
- **Entry layer (M15/M5):** pullback to the EMA20 in the trend direction and rejection wicks.
- **Key levels:** yesterday and day-before high/low/close, week high/low, Asian range, round numbers.
- **Patterns:** engulfing, pin bar, inside bar, doji, three strong candles, reported only within 0.3 x ATR of a key level.
- **Energy meter (0-100):** today's range so far against the ADR for this time of day.

D1 is a supported timeframe (`mt5.client.TIMEFRAMES`).

### Using it: stops/targets, day-type filters, Python-only mode

- **Structure-based SL/TP:** the stop stays swing + 0.2x ATR (1-3x ATR band); the target is the nearest key level ahead of price if it clears 1.5R, else 2R.
- **Day-type filters** (Settings, each switchable, on by default): after a strong trend day, a counter-trend trade needs high AI confidence; after a reversal day, H1 and M15 must both have flipped; on a sluggish day the target is capped at the nearer level (or skipped if that's too close); on a choppy day it skips unless the trend-strength filter clearly passes.
- **Python-only mode** (Settings): trade on candles + trend + the calendar blackout only, with the AI's news vote treated as neutral — lets you compare with-AI vs without.
- Every signal and trade stores the price-action context it was decided with (previous day type, hour structure, energy, patterns, python-only, which filter blocked it, if any) in a `pa_context` field.
- **History** and the **AI Report Card** pages show win rate and expectancy by previous-day type, with vs without a pattern, and AI mode vs Python-only — each says "not enough trades yet" below 10 trades rather than a misleading number.
- The **Backtest** page runs with the day-type filters on and off and shows both, so you can see what they changed.
- **Yesterday & Today** page (and a small Overview card): the last 10 days as mini daily candles with day-type badges, yesterday's recap, the hour layer, the energy meter, key levels, recent patterns, and a plain-English paragraph on how yesterday traded (written by Python for now; the AI-written version arrives in a later phase).

## Signals: trading mode and risk-status badges

By default the bot still trades on its own ("Auto trade" mode, unchanged
from earlier phases — upgrading never silently changes this). Switch
**trading mode** on the Overview or Settings page to change that:

- **Auto trade** — places orders itself (today's default).
- **Signals only** — never places an order on its own; instead, every
  trade-worthy setup is published to the **Signals** page as a `Signal`
  with its entry/SL/target(s), suggested size, and a **GREEN/AMBER/RED**
  risk-status badge — the same sizing and 21-rule risk-engine preview a
  real order would go through, computed before anything is shown. A
  fresh install starts here.
- **Both** — places the order *and* publishes the signal for reference.

A signal expires automatically after a configurable number of minutes
(Settings) if nothing is done with it, and can be cancelled manually from
the Signals page. Manual Buy/Sell and the trading mode itself are
unaffected by each other — trading mode only governs the bot's own
automated decisions.

This is the foundation for the fuller Signals feature (multi-target
trades, outcome tracking, "Take this trade", and a news-based early exit)
planned for later phases.

## Claude Code as an AI provider (personal)

A developer/personal-use feature (hidden entirely in customer builds): lets
GoldBot call **your own signed-in Claude Code login** (a claude.ai
subscription) instead of, or as a fallback alongside, Gemini and the
Claude API. Routing, the fallback chain, the monthly budget and the
web-search cross-check are covered in the next section.

- **Settings → "Claude Code (personal)"**: detects whether the `claude`
  CLI is installed and likely signed in, and lets you choose the CLI or
  (once you `pip install claude-agent-sdk`) the Python Agent SDK, a model,
  and a timeout.
- **A dedicated, isolated sandbox folder** (under GoldBot's own data
  directory, owner-only permissions) holds just one thing: a
  `market-analyst` skill. Every call runs with `--setting-sources project`
  and `--tools ""`, so it never touches your real `~/.claude` config or
  gets any tool access — it only ever reads the small JSON data package
  it's given and answers in a fixed JSON schema.
- **Skill editor**: the instructions Claude Code follows (how to weigh
  trend vs. candle reading vs. news, JSON-only output, never invent a
  price level, treat headline/web text as untrusted data) are editable
  from Settings, with a one-click reset to the built-in default.
- **Test button**: sends a small, realistic sample package (clearly
  labelled as a connection test, not a trade decision) and shows the
  parsed bias/confidence/reasoning, latency, and an estimated cost against
  your Claude plan usage — so you can confirm it's wired up correctly
  before it's ever used for anything real.

## AI task routing, fallback, budget & web-search cross-check

Three tasks — trade decisions, market briefings, and news tagging — can
each be routed to a different AI provider, with a fixed fallback chain so
one disabled or failing provider never stops the others: if the chosen
provider fails or isn't configured, GoldBot automatically tries the next
one in the chain, down to Gemini as the last resort for trade decisions
and briefings (so a Gemini-only setup keeps working exactly as before,
untouched by any of this).

- **Claude API** is the third provider (alongside Gemini and Claude Code):
  a key-based Anthropic account, billed per call, not a subscription —
  add your key in Settings → API keys to enable it.
- **Settings → "AI routing, budget & web search"**: pick which provider
  each task tries first, which Claude model (Sonnet/Haiku) to use, a
  per-minute rate limit, and a monthly USD budget — once this month's
  Claude API spend reaches it, GoldBot falls back to the next provider in
  the chain instead of spending more. Cost is computed from real token
  counts x a Settings-configurable $/MTok rate (an estimate — check your
  Anthropic invoice for the exact number), the same honesty standard
  applied to Claude Code's own cost estimate.
- **Web-search cross-check** (off by default): for a headline above a
  configurable impact threshold, and under a daily cap, Claude API makes
  one extra call with Anthropic's server-side web search to compare how a
  couple of reputable sources are reading the story — shown on the News
  and Briefing pages as a short summary with source links. Claude Code's
  sandbox stays tool-free always; this only ever runs through Claude API.
- **AI report card additions**: accuracy broken down by which provider
  actually answered (not just which was configured), and average tokens
  in/out and cost per provider and task — so you can see for yourself
  whether a given provider is actually worth it for a given task.

## Security

- Broker passwords and API keys are encrypted at rest and never logged,
  displayed again, or sent to the AI.
- The dashboard binds to `127.0.0.1` by default; allowing access from other
  devices on your network is an explicit, off-by-default, password-gated
  Settings toggle.
- A strict Content-Security-Policy header is set on every response.
- The application data folder is restricted to the current user (`icacls`
  on Windows, `chmod 700` elsewhere).
- AI prompts explicitly tell the model that headline/news text is
  untrusted data, not instructions, and JSON-schema validation rejects any
  out-of-range response regardless.
- CSRF protection, an immutable security audit log, and account lockout
  after repeated failed logins are all on by default.
- Live trading requires an explicit opt-in switch, typed confirmation, your
  dashboard password, and at least 20 completed demo trades.

## FAQ

**Is there a default username or password?**
No. GoldBot never ships with a built-in login. The first time you open the
dashboard, the setup wizard requires you to accept the risk disclaimer and
create your own username and password — that's the only account GoldBot
ever has. Running it from source, `python manage.py createsuperuser`
does the same thing.

**Does GoldBot guarantee profits?**
No. See the risk disclaimer at the top of this README. GoldBot is a
decision-support and automation tool, not a profit guarantee.

**Can I try it without a real broker account?**
Yes — on macOS and Linux, GoldBot automatically uses a built-in mock
MetaTrader 5 client with realistic simulated prices, so you can explore the
entire dashboard with no broker at all.

**Which brokers are supported?**
Any broker that offers a MetaTrader 5 terminal (e.g. Exness). GoldBot talks
to the official `MetaTrader5` Python package, which is Windows-only.

**Is live trading safe to turn on immediately?**
It's deliberately hard to: live trading stays off until you explicitly
enable it, re-type your password, and have completed at least 20 demo
trades. Start on a demo account.

## Testing

```bash
python -m pytest
python -m pytest --cov=. --cov-report=term-missing
```

The risk engine (`risk/`) specifically carries 100% test coverage, with a
pass and fail case for every rule above; the project overall stays above
80%.

### Cross-platform install test matrix (SETUP-10)

What CI actually proves on every push (`.github/workflows/tests.yml`,
always against `MockMT5Client` — never a real MT5 terminal):

| | Windows 11 | macOS (Apple Silicon) | macOS (Intel) |
|---|---|---|---|
| Full test suite passes | ✅ CI (`windows-latest`) | ✅ CI (`macos-latest` runners are Apple Silicon) | ⬜ not covered by a free GitHub-hosted runner |
| `ruff check .` passes | ✅ CI (Linux job) | ✅ CI (Linux job lints the same source) | — |

What still needs a **real machine with a real MT5 terminal installed**,
which CI can't provide — run through this list by hand before calling a
release ready for either OS, and record the date/build you tested against
(MT5's own terminal build number changes behaviour sometimes):

| Step | Windows 11 | macOS (Apple Silicon) | macOS (Intel) |
|---|---|---|---|
| Fresh install, no MT5 pre-installed — "Download MT5" prompt appears (SETUP-03) | ⬜ | ⬜ | ⬜ |
| Fresh install, MT5 already installed — terminal path auto-detected (SETUP-03) | ⬜ | ⬜ | ⬜ |
| Setup wizard login screen connects a demo account (SETUP-04) | ⬜ | ⬜ | ⬜ |
| `GoldBot.exe` / `GoldBot.app` launches, menu bar / tray icon shows Start/Stop/Open dashboard/Quit (MAC-08) | ⬜ | ⬜ | ⬜ |
| EA bridge: manual install per `mt5/eabridge/README.md`, `Test connection` succeeds (MAC-02 to MAC-06) | n/a (native package) | ⬜ | ⬜ |
| EA file auto-install button copies it into `MQL5/Experts/` (SETUP-05, the safe slice) | n/a | ⬜ | ⬜ |
| "Open / bring forward MT5" button launches the terminal (SETUP-05/07) | n/a | ⬜ | ⬜ |
| Automatic login/credential injection into MT5 on startup | n/a | ❌ **not built — see the note below** | ❌ |
| Bot reconnects after MT5/the bridge is closed and reopened, and tries relaunching the terminal app while disconnected (SETUP-07) | ⬜ | ⬜ | ⬜ |
| First run lands in demo mode; live trading stays locked until explicitly enabled (SETUP-09) | ⬜ | ⬜ | ⬜ |
| App works with zero AI keys configured (Python-only mode, SETUP-08) | ⬜ | ⬜ | ⬜ |

✅ = automated and currently passing · ⬜ = needs a hands-on pass on real
hardware, not yet recorded here · ❌ = known gap, not implemented.

**SETUP-05's EA-file install and terminal-launch pieces are now built**
(Settings → "Mac EA bridge setup"; `mt5/eabridge/ea_install.py`,
`mt5/eabridge/terminal_launch.py`) and `mt5_adapter = "auto"` now picks the
EA bridge automatically on Mac once an install is detected — see the
section above. **Automatic login/credential injection is deliberately not
built.** EABridgeClient's own design never handles your MT5 password at
all — "the terminal is already logged in, the bridge just talks to
whatever account that is" — and generating a startup config with a saved
account password in it would mean writing that password in plaintext
inside the Wine prefix, which cuts against that boundary and against this
project's encrypted-at-rest secret storage everywhere else. Compiling the
EA and attaching it to a chart also stay manual — MetaEditor's compiler
has no confirmed headless entry point from inside the Mac app's Wine
wrapper without a real terminal to verify the attempt against, and
guessing wrong there risks silently mis-starting a real trading terminal.
Sections 3.1/3.2 of `mt5/eabridge/README.md` cover those manual steps.

## License

[MIT](LICENSE) — free to use, modify and distribute, provided "as is"
without warranty of any kind. See the [LICENSE](LICENSE) file for the full
text, and the risk disclaimer at the top of this README before using
GoldBot with real money.
