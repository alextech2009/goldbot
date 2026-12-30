# Prompt for Claude Code: AI Gold & Forex Trading Assistant — Requirements Specification

Copy everything below this line into Claude Code.

---

# Software Requirements Specification: AI Gold & Forex Trading Assistant (MT5)

You are building this whole product for me from this spec. I'm a competent Python/Django developer, but I'm new to MetaTrader 5 automation. Read the entire spec first, then follow the **Build plan (Section 14)** phase by phase. Don't start the next phase until the current one runs and its tests pass. Each requirement has an ID (e.g. FR-RISK-03): refer to the IDs in code comments, commits and tests so I can trace everything.

Key words: **MUST** = required, **SHOULD** = strongly preferred, **MAY** = optional.

---

## 1. Product overview

### 1.1 Purpose
A Windows desktop trading assistant for MetaTrader 5 that:
- reads live market news and the economic calendar, and uses AI to score how each item may affect gold (XAUUSD) and EUR/USD,
- combines that with technical analysis to decide whether to buy, sell or stay out,
- places trades with a stop loss and take profit, and manages them,
- enforces strict, non-bypassable risk rules,
- shows everything in a live, friendly web dashboard, with real-time charts and numbers moving up and down,
- explains every decision in plain English, the way an experienced human trader would.

It is a decision-support and automation tool. It MUST NOT promise or imply profits anywhere.

### 1.2 Users
- **Owner (me):** builds, runs and sells it. MacBook with Windows 11 in Parallels Desktop. Exness broker on MT5. Starting with a DEMO account funded at about ₦50,000 (roughly $30–35).
- **Customers (later):** retail traders who are NOT programmers. They must never open a terminal, install Python or edit a file.

### 1.3 Environment and constraints
- The official `MetaTrader5` Python package only works on **Windows**, with the MT5 terminal installed on the same machine. You (Claude Code) run on my Mac: write code in a folder shared with Windows through Parallels, and never try to install or run `MetaTrader5` on the Mac.
- A **mock MT5 client** MUST let the whole app (bot + dashboard) run on the Mac in demo/dry-run mode with simulated prices, so I can develop and test the UI without Windows.
- The app runs locally (not on a public server). Default bind: `127.0.0.1`.
- External services use free tiers: **Finnhub** (news), **Forexuro** calendar CSV, **Google Gemini** (AI). All are optional at runtime: if any is down, the bot degrades safely (no new trades that depend on it).

### 1.4 Out of scope (for now)
Payment/licensing system (design for it, don't build it), cloud hosting, mobile apps, copy-trading, crypto, more than 2 symbols.

---

## 2. Architecture

- **Django** project, SQLite database, two processes:
  1. **Web app** (Django + Channels, served by Daphne): UI, login, settings, reads state, writes commands.
  2. **Bot engine** (`python manage.py run_bot`): the ONLY component that talks to MT5 and sends orders. It reads commands from a command table, validates them through the risk engine, executes and records results.
- Live updates: the bot publishes ticks, account and position updates over Django Channels (in-memory or SQLite-backed channel layer, no Redis required) and the browser receives them over WebSockets.
- If the web app crashes, trading stays safe (SL/TP are always on the broker side). If the bot stops, the dashboard shows "Bot offline".
- Suggested modules: `core/` (settings, crypto, audit), `mt5/` (real + mock client), `marketdata/`, `news/`, `calendar/`, `ai/`, `strategy/`, `risk/`, `execution/`, `journal/`, `analysis/`, `dashboard/` (views, templates, consumers), `launcher/`, `packaging/`.
- Front end: Django templates + HTMX + Alpine.js, Tailwind CSS (built with the standalone CLI, no Node at runtime), **TradingView Lightweight Charts** for price charts and **Chart.js** for analytics. All JS/CSS assets bundled locally (works offline, no CDN).
- Dependencies: `MetaTrader5` (Windows only), `Django`, `channels`, `daphne`, `django-htmx`, `pandas`, `numpy`, `requests`, `google-genai`, `cryptography`, `keyring`, `pywebview`, `pystray`, `pyinstaller`, `pytest`, `pytest-django`, `pytest-cov`, `anthropic`, `claude-agent-sdk` (optional, personal mode). Pin all versions.

---

## 3. Functional requirements: setup, login and accounts (FR-SET)

- **FR-SET-01** All configuration is done in the dashboard and stored in the SQLite database. No `.env`, YAML or files to edit, ever. Defaults live in `config.py`.
- **FR-SET-02 First-run wizard** (shown until completed):
  1. Accept the risk disclaimer.
  2. Create the dashboard login (username + strong password). Show a one-time recovery code.
  3. MT5: terminal path (auto-detect common install folders), account number, password, server (autocomplete common Exness servers, any value allowed). **Test connection** shows demo/live, balance, currency and leverage.
  4. API keys: Finnhub and Gemini, each with a link, short how-to steps and a **Test** button.
  5. Preferences: display currency (₦, $ or both), USD/NGN rate (manual, with optional daily refresh from a free FX source), risk profile (Conservative / Standard), active symbols.
  6. Finish → the bot starts in demo mode.
- **FR-SET-03 Broker accounts page:** add/edit/delete multiple MT5 accounts (nickname, number, password, server, terminal path, demo/live badge). **Test connection**, **Set as active**. Only one account trades at a time. Switching safely pauses the bot, reconnects, then resumes.
- **FR-SET-04 Auto-connect:** on start the bot connects to the active account. If MT5 isn't running, launch it from the saved path. On disconnect, retry with backoff and show a banner ("Reconnecting to MT5… attempt 3").
- **FR-SET-05 Plain-English connection errors** with a fix for each: wrong password, wrong server, MT5 not installed, Algo Trading disabled, no internet, symbol not available.
- **FR-SET-06 Symbol detection:** auto-detect the broker's names (e.g. `XAUUSDm`, `EURUSDm`) with `symbols_get()`, and select them in Market Watch.
- **FR-SET-07 Settings page:** every tunable value (session hours, symbols, risk profile, SL/TP mode, thresholds, notifications, theme) with descriptions, valid ranges and a **Reset to defaults** button. Changes are subject to FR-RISK-19.
- **FR-SET-08 Backup/restore:** **Backup now**, **Restore**, automatic daily backup keeping the last 7.

## 4. Functional requirements: market data and news (FR-DATA, FR-NEWS)

- **FR-DATA-01** Stream ticks for active symbols (bid, ask, spread) at least every 500 ms to the dashboard.
- **FR-DATA-02** Pull M5, M15, H1 and H4 candles from MT5 and compute indicators: EMA(20/50/200), ATR(14), RSI(14), ADX(14), and recent swing highs/lows (fractals). Cache in memory and refresh on each new bar.
- **FR-NEWS-01** Every 30 minutes (configurable, minimum 15), fetch general market news from Finnhub. De-duplicate by URL and headline hash.
- **FR-NEWS-02** Load the Forexuro high-impact calendar CSV (`https://raw.githubusercontent.com/forexuro/economic-calendar/main/economic-calendar.csv`) once a day. Read the real column names; don't assume them. If it fails, warn and continue.
- **FR-NEWS-03** For each new headline, store an AI analysis (via FR-AI): affected symbols (gold / EUR/USD / both / neither) with a one-line why, direction per symbol, **impact score 0–100**, **confidence %**, time horizon (minutes / hours / days), and the effect on the current open trade ("Supports your trade", "Works against your trade", "Not relevant") with an explanation.
- **FR-NEWS-04 News score per symbol:** −100 (bearish) to +100 (bullish), an impact- and confidence-weighted average of recent headlines with time decay (configurable half-life, default 2 hours). Store the history for charting.
- **FR-NEWS-05 Calendar cards:** event, time with countdown, previous/forecast/actual, and what a better- or worse-than-expected result usually means for gold and EUR/USD.

## 4A. Functional requirements: candle history and price action (FR-PA)

Many traders read yesterday's and today's candles to judge the market's "mood": was it a strong trend day, a sluggish range, or a reversal? The app MUST do this automatically, every day and through the session, and feed it to the AI and the strategy. It gives context, not a prediction: label it that way and track how useful it is (FR-PA-10).

- **FR-PA-01 Daily recap (yesterday):** at the start of each day, for each symbol, compute from D1/H1/M15 data: open, high, low, close, range in price and as a % of the 20-day average daily range (ADR), body-to-range ratio, close position within the range (near the high, middle or low), and the sessions where the biggest moves happened (Asia / London / New York). Also note whether yesterday broke the day before's high or low and then held or reversed.
- **FR-PA-02 Day-type classification** for yesterday and the last 5 days, using clear rules, not AI guesses:
  - **Strong trend day:** range ≥ 1.2× ADR, body ≥ 60% of range, close in the top/bottom 20%.
  - **Sluggish / range day:** range ≤ 0.7× ADR, or body ≤ 30% of range with price crossing the open several times.
  - **Reversal day:** made a new high (or low) vs the previous day, then closed in the opposite third of the range.
  - **Volatile / choppy:** range ≥ 1.2× ADR but body ≤ 35% (big wicks both ways).
  - **Normal:** anything else.
  Show the label with the numbers behind it.
- **FR-PA-03 Momentum and "mood" score** per symbol (−100 to +100, plus a "sluggish ↔ energetic" activity meter 0–100), built from: the last 5 day types, H1/H4 market structure (higher highs/higher lows vs lower highs/lower lows, or mixed), the ATR percentile, and the slope of the H1 EMA50.
- **FR-PA-04 Key levels from history:** yesterday's high, low and close, the day-before's high/low, this week's high/low, the Asian session range today, and round numbers (e.g. 3,600 / 3,650 on gold, 1.0800 / 1.0850 on EUR/USD). Draw them on the live chart (toggle) and use them in SL/TP placement (FR-STRAT-09) and the briefing (FR-AI-04).
- **FR-PA-05 Candle patterns** on H1 and M15 near key levels only (patterns in the middle of nowhere are ignored): bullish/bearish engulfing, pin bar (hammer / shooting star), inside bar, doji, three-in-a-row momentum candles. Each detected pattern stores type, timeframe, level it formed at, and strength (size vs ATR, wick ratio). Detect them in code with explicit rules, not by asking the AI to look at pictures.
- **FR-PA-06 Today vs yesterday:** live during the session, compare today's range so far vs ADR, which of yesterday's levels have been broken or rejected, and whether today is shaping like a trend day or a range day, updated every 15 minutes.
- **FR-PA-07 Feeding the AI:** add a compact, structured "price action summary" (FR-PA-01 to 06, numbers and labels, no raw candle dumps) to the trade-plan (FR-AI-03) and briefing (FR-AI-04) prompts. The briefing gets a new section: **"How yesterday traded and what it suggests for today"**, written in plain English (e.g. "Yesterday was a sluggish range day, only 60% of a normal day's move, and the price closed in the middle. Markets often break out after quiet days, but direction is unclear. Wait for London to pick a side.").
- **FR-PA-08 Using it in the strategy** (each switchable in Settings, all on by default):
  - After a **strong trend day**, prefer trades in the same direction. Counter-trend trades need AI confidence ≥ 75%.
  - After a **reversal day**, require both the H1 and M15 trend to have flipped before trading the new direction.
  - On a day shaping as **sluggish / range**, reduce the take profit to the nearer key level (still ≥ 1.5R per FR-RISK-06) or skip trades that need a big move.
  - On a **volatile / choppy** day, skip new trades unless the regime filter (FR-STRAT-03) clearly passes.
  - A pattern from FR-PA-05 at a key level in the trend direction MAY replace the pullback trigger (FR-STRAT-06) as an alternative entry.
  These are filters and context. They never override the risk engine.
- **FR-PA-09 Dashboard: "Yesterday & today" page** (and a compact card on Overview): a mini D1 chart of the last 10 days with each day's type as a coloured badge, yesterday's recap card, the mood score and activity meter, today-vs-yesterday progress bar (today's range vs ADR), key levels list, recent patterns with their level, and the AI's plain-English paragraph.
- **FR-PA-10 Proof it helps:** record day type, mood score and patterns with every trade and AI prediction. On the AI report card and history pages, show win rate and expectancy by previous-day type, and by "trades with vs without a pattern confirmation". The backtester (FR-EXEC-07) MUST be able to run with FR-PA-08 on and off, so I can see if the candle-history filters actually improve results before trusting them.

## 5. Functional requirements: AI (FR-AI)

- **FR-AI-01** All AI calls go through one client module (providers per FR-AI-08) with rate limiting, retries, timeouts, caching and call counting.
- **FR-AI-02** Every AI response MUST be strict JSON validated against a schema. Invalid output → retry once → otherwise treat as **neutral / no trade**.
- **FR-AI-03 Trade plan:** per symbol, send recent scored news, upcoming events, current price, ATR, key swing levels and a compact candle summary. Get back `bias`, `confidence`, `reason`, `scenario` (plain English), `suggested_sl_price`, `suggested_tp_price`.
- **FR-AI-04 Market briefing** every 30 minutes and on demand, per symbol, written like an experienced trader explaining to a junior: what's driving the market (3–5 sentences), what big players are probably doing, **three scenarios** (bullish/base/bearish) with probabilities adding to 100%, triggers and target zones (in ATR multiples and prices), key levels taken from real swing data (never invented), and "what would make me stay out today".
- **FR-AI-05** The AI never places trades directly. Its outputs are inputs to the strategy and risk engine only.
- **FR-AI-06 Cost control:** batch headlines into one call, never analyse the same headline twice, and show today's call count and rate-limit status.
- **FR-AI-07 Accuracy tracking (AI report card):** for every call, record whether price moved in the predicted direction after 1h and 4h, calibration (stated confidence vs actual hit rate), scenario outcomes, and accuracy by symbol and by news type. Every AI score in the UI is labelled as an **estimate**.

- **FR-AI-08 Pluggable AI providers.** All AI calls go through one interface, with these providers, each switchable in Settings (with a **Test** button):
  1. **Google Gemini API** (free tier, e.g. Flash).
  2. **Claude API** (Anthropic API key): Haiku for routine work, Sonnet for judgement.
  3. **Claude Code CLI (personal mode):** call my locally installed, signed-in Claude Code in non-interactive mode, so it uses my Claude subscription instead of a paid API key. Requirements:
     - Run `claude -p` as a subprocess, reading the prompt from stdin, with `--output-format json` and `--json-schema` set to the same response schema as the other providers. Read `structured_output` from the JSON, and treat `is_error: true`, a missing `structured_output`, a non-zero exit or a timeout (default 120 s) as a failed call.
     - Pass `--model` from settings (e.g. `sonnet` or `haiku`) and an `--append-system-prompt` with the analyst instructions.
     - Give it NO tools: it must only read the prompt and answer. Check `claude --help` / the CLI reference for the right flags on the installed version (e.g. an empty tool list or disallowing all tools, plus `--permission-mode dontAsk`), and run it from an empty, dedicated working folder with no CLAUDE.md, hooks or MCP config, so nothing else loads.
     - Do NOT use `--bare` in this mode, because bare mode ignores the subscription login and needs an API key.
     - Auto-detect the `claude` executable (PATH, common install folders on Windows), show "Signed in / not signed in" in Settings, and give plain-English steps if it's missing (install Claude Code on the Windows side and run it once to sign in).
     - It counts against my Claude plan's usage limits. Detect "usage limit reached" errors and fall back (FR-AI-09) until the reset time.
     - Label it in Settings: **"Personal use only. Customers must use their own API key."** Hide it in customer builds by default (a build flag).
     - **Two ways to connect, selectable in Settings:** (a) the `claude -p` subprocess described above, or (b) the **Claude Agent SDK for Python** (`claude-agent-sdk`, "Claude Code as a library"), calling `query()` with options for the model, system prompt, no tools/permission mode, max turns = 1, and structured JSON output. Both use the same response schema. Check the installed SDK's docs for the exact option names.
     - **Analyst skill:** put the long, stable analyst instructions (role, how to weigh news vs trend vs candle history, output rules, safety rules) in a Claude Code skill at `<dedicated folder>/.claude/skills/market-analyst/SKILL.md`, generated by the app from a template and editable from the dashboard. Each call then only sends the small data package and starts the prompt with `/market-analyst`, so prompts stay short and the instructions are versioned in one place. In this mode, load project settings ONLY from the dedicated folder so this one skill loads and nothing else.
- **FR-AI-08a "AI connections" settings page:** one card per provider (Gemini, Claude API, Claude Code) with: on/off, model picker, API key field (encrypted, FR-SET-01) or, for Claude Code, the detected `claude` path, sign-in status, connection method (CLI / Agent SDK), the skill editor with a **Reset to default** button, timeout, and a **Test** button that sends a sample news + candle summary and shows the parsed answer, latency and tokens. Below it, the task-routing table (FR-AI-09) as dropdowns, and this month's spend/usage per provider (FR-AI-11).
- **FR-AI-08b Selling later:** in customer builds, Claude can only be used via the customer's own Anthropic API key (Claude API, or the Agent SDK with an API key), never a claude.ai login. Don't brand anything "Claude Code". Use "Powered by Claude" or "Claude" in the provider menu.
- **FR-AI-09 Task routing and fallback.** Settings choose a provider + model per task:
  - *News tagging* (every 30 min): default Gemini Flash, fallback Claude Haiku.
  - *Trade decision* (FR-AI-03, called once just before a possible entry, never while managing an open trade): default Claude Sonnet (API or Claude Code), fallback Haiku, then Gemini.
  - *Morning briefing / on-demand briefing* (FR-AI-04) and *human view* (FR-ANL-07): default Sonnet, fallback Haiku.
  If a provider errors, is rate-limited or over budget, try the next one. If all fail, the result is neutral/no trade. Log which provider and model answered every call.
- **FR-AI-10 Token-lean prompts.** The decision and briefing models never see raw articles or raw candle dumps. Python and the cheap model first shrink each headline to one line (symbol, direction, impact, confidence, why), and the candles to the FR-PA summary. A trade-decision prompt SHOULD stay under ~1,500 input tokens. Show average tokens per call type on the AI page.
- **FR-AI-11 Monthly AI budget**, not a hard daily cap: a monthly $ budget per paid provider (default $4 for Sonnet). Busy days can use more, quiet days less. Track spend from the token counts returned by each API (and `total_cost_usd` from Claude Code JSON, shown as "plan usage estimate", not real money). At 80% warn on the dashboard. At 100% the router drops to the next cheaper provider, and the bot keeps working.
- **FR-AI-12 Model comparison.** The AI report card (FR-AI-07) splits accuracy by provider and model, and a "shadow mode" setting MAY ask a second model the same question without acting on it, so I can compare Haiku vs Sonnet vs Gemini Flash on the same decisions.

## 6. Functional requirements: trading algorithm (FR-STRAT, FR-EXEC)

The strategy is layered. A trade happens only when every layer agrees. Every decision, including "no trade", is logged with the reason.

- **FR-STRAT-01 Session filter:** only open trades in the configured window (default 14:00–18:00 Africa/Lagos, the London–New York overlap), with an optional max run time (default 60 minutes). After the window, manage open trades only.
- **FR-STRAT-02 News blackout:** no new trades from 30 minutes before to 30 minutes after a high-impact event relevant to the symbol (USD events affect both symbols).
- **FR-STRAT-03 Market regime filter:** skip choppy markets. Require ADX(14) on M15 ≥ 20, and ATR within the 20th–90th percentile of its last 100 bars (not dead, not chaotic).
- **FR-STRAT-04 Multi-timeframe trend:** H1 trend from EMA50 vs EMA200 and price vs EMA50. M15 trend from EMA20 vs EMA50. Both must agree.
- **FR-STRAT-05 News agreement:** the news score / AI bias must agree with the trend, with confidence ≥ threshold (default 60%). Neutral or conflicting news means no trade.
- **FR-STRAT-06 Entry trigger (no chasing):** enter on a pullback, when price touches or comes within 0.3×ATR of the M15 EMA20 and the next M5 candle closes back in the trend direction, with RSI(14) not beyond 75/25.
- **FR-STRAT-07 Spread filter:** no entry if the spread is above the per-symbol maximum.
- **FR-STRAT-08 Correlation guard:** gold and EUR/USD both tend to move against the US dollar. Treat a same-direction USD view on both as ONE combined exposure for the risk limits.
- **FR-STRAT-09 SL/TP modes** (selectable): "AI levels (clamped)", "My dollar targets" (e.g. make $1, risk $1, converted using contract size, tick value and lot) or "ATR / structure defaults". Default SL: beyond the most recent swing point plus a 0.2×ATR buffer, limited to 1.0–3.0×ATR. If that's not possible, use 1.5×ATR. Default TP: 2× the SL distance, or the next key level if it's closer but still ≥ 1.5R.
- **FR-STRAT-10 AI level clamping:** AI SL/TP suggestions must pass FR-RISK-04/05/06, be on the correct side of price, and fit the risk budget. Otherwise fall back to defaults, and log the original vs the final levels and why.
- **FR-EXEC-01 Position sizing:** lot = risk budget ÷ (SL distance × value per point), rounded DOWN to `volume_step` and within `volume_min`/`volume_max`. If even `volume_min` exceeds the risk budget, skip with "account too small for this stop" (on a ~$33 account this will happen often on gold; prefer EUR/USD).
- **FR-EXEC-02** Send SL and TP with the order itself, using the symbol's correct filling mode, a magic number and a comment. Handle and log every `order_send` return code with a plain-English message.
- **FR-EXEC-03 Trade management:** at +1R move the SL to breakeven + spread. Optionally take 50% partial profit at +1R if the volume allows. After +1.5R trail the SL by 1×ATR. The SL only ever tightens.
- **FR-EXEC-04 Manual trades:** Buy/Sell buttons in the dashboard go through the exact same strategy checks (with an option to override ONLY the strategy layers, never the risk engine) and the full risk engine.
- **FR-EXEC-05 Close all** and **Pause bot** controls, always available, with confirmation.
- **FR-EXEC-06 Robustness:** reconnect on drop, never crash the loop on network errors, recover open positions (by magic number) after a restart, and leave SL/TP in place on shutdown.
- **FR-EXEC-07 Backtester:** run FR-STRAT-01, 03, 04, 06, 09 (ATR/structure mode) and FR-EXEC-01/03 on historical MT5 data with realistic spread and commission. News can't be backtested, so it's switchable. Report win rate, profit factor, expectancy, max drawdown, longest losing streak and equity curve, with a walk-forward split (in-sample vs out-of-sample) to avoid overfitting. Show results in the dashboard.

## 7. Functional requirements: strict risk engine (FR-RISK)

One gatekeeper module. EVERY order and every SL/TP change, from the bot, the AI, the dashboard or a manual trade, MUST pass through it. Nothing else may call `order_send`. A failure means **REJECTED**, shown with the rule ID and a plain-English reason, and logged. Defaults are configurable but **hard ceilings are hardcoded** and can't be exceeded by settings.

- **FR-RISK-01** A stop loss is mandatory and can never be removed.
- **FR-RISK-02** The SL can only tighten (toward profit or breakeven), never widen. This includes manual edits.
- **FR-RISK-03** Max risk per trade: the lower of 2% of balance and an absolute $ cap. Hard ceiling 5%. A manual lot above the calculated maximum is rejected.
- **FR-RISK-04** SL not too tight: distance ≥ the largest of the broker's `trade_stops_level`, 3× the current spread, and 0.5×ATR(14).
- **FR-RISK-05** SL not too wide: ≤ 3×ATR(14).
- **FR-RISK-06** Reward:risk ≥ 1.5.
- **FR-RISK-07** Daily loss limit (default 5% of the day's starting balance) locks new trades until the next trading day.
- **FR-RISK-08** Weekly loss limit (default 10%) locks trading until Monday.
- **FR-RISK-09** Max drawdown kill switch: equity 15% below its peak → close all and lock. Unlock only by manual reset with typed confirmation + password, audited.
- **FR-RISK-10** Losing streak cooldown: 3 losses in a row → no trades for 60 minutes.
- **FR-RISK-11** No revenge trading: 15 minutes per symbol after a loss. No lot increase after a loss. No martingale or grid, ever.
- **FR-RISK-12** Exposure: max 1 position per symbol, 2 in total, no hedging, and correlated USD exposure counted together (FR-STRAT-08).
- **FR-RISK-13** Margin: margin level after the trade ≥ 300%, and the trade uses ≤ 20% of free margin (via `order_calc_margin`).
- **FR-RISK-14** Spread above the per-symbol maximum → reject.
- **FR-RISK-15** News blackout applies to manual trades too.
- **FR-RISK-16** No new trades in the last 60 minutes before the Friday close or the first 15 minutes after the open. Optional close before the weekend.
- **FR-RISK-17** Balance below a configured floor → stop trading.
- **FR-RISK-18** AI-dependent trade with confidence below threshold → reject.
- **FR-RISK-19** Tightening a limit applies immediately. Loosening applies only from the next trading day.
- **FR-RISK-20** Demo lock: live trading needs "Enable live trading" switched on in Settings, typing `I UNDERSTAND THE RISK` and the dashboard password, plus at least 20 completed demo trades in the journal (warn if not).
- **FR-RISK-21** Max trades per day (default 5).
- **FR-RISK-22** Goals never drive risk. The monthly target (FR-DASH-12) MUST NOT affect lot size, frequency or limits.
- **FR-RISK-23 Risk check preview:** before submitting any manual trade or SL/TP change, the dashboard shows every rule as pass/fail.

## 8. Functional requirements: dashboard (FR-DASH)

The dashboard is the product. It MUST feel alive, like a professional trading terminal, while staying simple enough for a non-programmer.

### 8.1 Live, real-time feel
- **FR-DASH-01 Live price chart** (TradingView Lightweight Charts): candles update on every tick (the current candle grows and changes colour in real time), timeframe switcher (M1, M5, M15, H1, H4), zoom/scroll, crosshair with OHLC readout, EMA overlays, swing levels, calendar event markers, and horizontal lines for entry, SL and TP with labels showing $ and ₦ at each level. Show a live "last price" line that moves with the market.
- **FR-DASH-02 Ticking numbers:** bid/ask, spread, balance, equity, floating P/L and today's P/L update live over WebSockets. Each change **flashes green when up, red when down**, with up/down arrows. Use smoothly animated count-up/down transitions, not jumps.
- **FR-DASH-03 Ticker bar** across the top: each active symbol with live price, change today (value and %), a mini sparkline and the news score badge.
- **FR-DASH-04 Live position cards:** symbol, direction, lots, entry, current price, floating P/L in $ and ₦ (flashing), and a progress bar showing where the price sits between SL and TP. Pulse the card when the SL moves to breakeven.
- **FR-DASH-05 Equity line** that grows live through the day, plus today's P/L sparkline.
- **FR-DASH-06** Connection health indicator on every page: MT5, bot, news API, AI API, plus last tick time. Show a "stale data" warning if there are no ticks for 10 seconds during market hours.

### 8.2 Pages (left sidebar)
- **FR-DASH-07 Overview:** big cards (balance, equity, today's P/L in ₦ and $, monthly goal progress, bot status), live chart, open positions, the latest AI view per symbol, the next high-impact event with a countdown.
- **FR-DASH-08 Trade:** manual Buy/Sell, SL/TP mode, dollar target and max loss inputs, a live risk check preview (FR-RISK-23) and the trade impact analysis (FR-ANL).
- **FR-DASH-09 News:** headline cards colour-coded (green supports / red against / grey not relevant), impact score bars, confidence %, affected symbols and horizon, sorted by impact. Filters: symbol, "affects my trade", impact ≥ X. The news score gauge per symbol, with a chart of today's score history. New headlines slide in live with a subtle highlight.
- **FR-DASH-10a Yesterday & today** (FR-PA-09).
- **FR-DASH-10 Briefing:** the latest AI briefing per symbol, with a three-scenario probability bar and key levels.
- **FR-DASH-11 History & analytics:** trades table (search, filter, export CSV), win rate, average win/loss, profit factor, expectancy, max drawdown, equity curve, P/L by symbol, by hour and by weekday, and the R-multiple distribution.
- **FR-DASH-12 Goal card:** month-to-date P/L vs the target (default ₦5,000 a month on ₦50,000), plus max drawdown this month. It's a scoreboard only (FR-RISK-22).
- **FR-DASH-13 AI report card** (FR-AI-07), with charts.
- **FR-DASH-14 Backtest** (FR-EXEC-07): run and view results.
- **FR-DASH-15 Accounts, Settings, Logs** (filterable decision log with the reason for every skip and rejection), **Help**.

### 8.3 Usability
- **FR-DASH-16** Clean modern design, dark mode (default) and light mode, responsive on laptop and phone (over the local network when enabled).
- **FR-DASH-17** Plain English everywhere, with a "?" tooltip on every trading term (ATR, spread, lot, drawdown, R, pip).
- **FR-DASH-18** Empty states that explain what's happening ("No trades yet today: waiting for news and trend to agree"), loading skeletons, toast notifications, and confirmation dialogs for risky actions.
- **FR-DASH-19** Optional sound and Windows desktop notifications for trade opened/closed, SL moved, limit hit and disconnects.
- **FR-DASH-20** Every error tells the user what to do next. Never show a stack trace.
- **FR-DASH-21** All money shown in $, ₦ or both, per settings.
- **FR-DASH-22 Help** page: step-by-step guides (MT5 install, demo account, enabling Algo Trading, free API keys, reading each page), with a glossary.

## 9. Functional requirements: trade impact analysis (FR-ANL)

Shown before placing a trade, when changing SL/TP, and live on an open trade.

- **FR-ANL-01 Money view:** loss at SL and gain at TP in $ and ₦, as % of balance, and reward:risk.
- **FR-ANL-02 Distance view:** in price, points/pips and ATR multiples, plus the share eaten by the spread.
- **FR-ANL-03 Historical probability:** simulate the same direction, ATR multiples and session hours over the last 3–6 months of M15 data: TP-before-SL rate, average time to resolve, and sample size. Label it "Historical estimate, not a prediction".
- **FR-ANL-04 Expected value:** per trade and per 20 trades, after costs. Also the breakeven win rate vs the historical win rate.
- **FR-ANL-05 Survival view:** how many losses in a row at this size hit the daily limit, weekly limit and kill switch, and the historical chance of that streak.
- **FR-ANL-06 News risk:** events before the likely resolution time, and the news score vs trade direction.
- **FR-ANL-07 Human view:** a short AI paragraph on what a careful trader would think of THIS trade (e.g. "Your stop is inside normal noise for this hour").
- **FR-ANL-08 Verdict:** GREEN (all rules pass, positive EV), AMBER (passes but negative/uncertain EV or news against it, which needs an extra confirmation), RED (fails a risk rule, can't be submitted).
- **FR-ANL-09** On an open trade, an SL slider preview ("what if I move my SL here"), only in the tightening direction.

## 10. Functional requirements: packaging (FR-PKG)

- **FR-PKG-01** PyInstaller (one-folder) bundles Python and all dependencies. An Inno Setup `Setup.exe` installs it with a desktop shortcut, Start-menu entry and clean uninstaller.
- **FR-PKG-02** The installer checks for MT5 and links to the broker download if missing.
- **FR-PKG-03 Launcher window** (pywebview or Tkinter) with big **Start bot**, **Stop bot**, **Open dashboard**, **Settings**, **View logs** buttons and a status light. Start runs the web server and bot hidden (no console windows), waits for them to be ready, then opens the dashboard at `http://127.0.0.1:8000`.
- **FR-PKG-04** System tray icon (pystray) with Start/Stop/Open/Quit. Quit shuts down cleanly, leaving SL/TP in place.
- **FR-PKG-05** Optional "Start with Windows" (off by default). Migrations run automatically.
- **FR-PKG-06 Installed mode** (data in `%LOCALAPPDATA%\GoldBot\`) and **Portable mode** (ZIP, data next to the app, detected via `portable.flag`).
- **FR-PKG-07** On non-Windows, show a clear message explaining Parallels or a Windows VPS (except when running in mock mode).
- **FR-PKG-08** **Export diagnostics** (logs + settings, secrets removed) and **Check for updates** (reads a JSON at a URL I configure; notify only, no silent update).
- **FR-PKG-09** One build command (`build.py`) produces the installer and the portable ZIP, with the version number from one place.

---

## 11. Non-functional requirements

### 11.1 Security (NFR-SEC)
- **NFR-SEC-01 Secrets at rest:** MT5 passwords and API keys encrypted in SQLite with Fernet. The key is kept in the Windows Credential Manager (`keyring`). In Portable mode, an optional master password derives the key (PBKDF2/scrypt, high iteration count, random salt).
- **NFR-SEC-02** Secrets are never shown after saving (`••••••` + **Change**), never logged, never sent to the AI, and stripped from diagnostics.
- **NFR-SEC-03 Authentication:** Django auth with Argon2 password hashing, minimum password strength, login lock-out after 5 failures for 15 minutes, session timeout after 30 minutes idle (configurable), re-authentication for sensitive actions (enable live, reset kill switch, change keys, delete account, restore backup).
- **NFR-SEC-04 Network exposure:** bind to `127.0.0.1` by default. "Allow access from other devices on my network" is an explicit setting with a warning, restricted `ALLOWED_HOSTS`, and still requires login. Never expose MT5 or the DB.
- **NFR-SEC-05 Django hardening:** `DEBUG=False` in packaged builds, a random `SECRET_KEY` generated on first run and stored encrypted, CSRF on all forms, secure/HttpOnly/SameSite cookies, Content-Security-Policy, X-Frame-Options DENY, authenticated WebSockets only.
- **NFR-SEC-06 AI and news are untrusted input:** headlines may contain prompt-injection text. Wrap them as data in the prompt, tell the model to ignore instructions inside them, validate the JSON schema, clamp all numbers, and never let AI output reach `order_send` without the strategy and risk engine. Escape all external text in the UI (no `|safe` on news or AI content).
- **NFR-SEC-07 Command integrity:** dashboard commands are tied to the logged-in user, timestamped, expire after 30 seconds, and are processed once (idempotency key).
- **NFR-SEC-08 Audit log:** every login, settings change, trade, manual override, live-mode change and kill-switch reset is recorded with who/when/what, read-only in the UI.
- **NFR-SEC-09 Supply chain:** pinned dependencies with hashes, and a `pip-audit` step in the build.
- **NFR-SEC-10 Least privilege:** the app never needs admin rights to run. File permissions on the data folder are restricted to the current Windows user.

### 11.2 Reliability (NFR-REL)
- **NFR-REL-01** The bot loop never crashes on network, API or MT5 errors. It logs, backs off and continues, or pauses safely.
- **NFR-REL-02** On restart, recover open positions and state (daily P/L, streaks, locks) from MT5 history + DB.
- **NFR-REL-03** SQLite in WAL mode with a busy timeout. Writes in short transactions. Daily backups.
- **NFR-REL-04** Watchdog: if the bot process dies, the launcher shows red and offers restart. Optional auto-restart (max 3 tries per hour).
- **NFR-REL-05** Clock sanity: use broker server time for market-hours rules, and warn if the PC clock is off by more than 60 seconds.

### 11.3 Performance (NFR-PERF)
- **NFR-PERF-01** Tick to screen ≤ 1 second. Dashboard first load ≤ 2 seconds on a normal laptop.
- **NFR-PERF-02** Bot decision cycle ≤ 500 ms excluding network calls. AI and news calls are async/background and never block tick handling or trade management.
- **NFR-PERF-03** Charts stay smooth (no full redraws on each tick; update only the last candle and changed numbers). Limit WebSocket messages to about 4 per second per symbol.

### 11.4 Usability (NFR-USE)
- **NFR-USE-01** A non-programmer can install, set up a demo account and start the bot in under 15 minutes using only the wizard and Help page.
- **NFR-USE-02** Readable typography, WCAG AA contrast, keyboard accessible, and colour is never the only signal (use arrows/labels too).

### 11.5 Maintainability and portability (NFR-MNT)
- **NFR-MNT-01** Clear module boundaries, type hints, docstrings referencing requirement IDs, and `ruff` + `black` formatting.
- **NFR-MNT-02** MT5 access only through an interface with real and mock implementations.
- **NFR-MNT-03** Licensing hook point designed (a `license` module stub) but not implemented.
- **NFR-MNT-04** The database schema can migrate to PostgreSQL later without code changes beyond settings.

### 11.6 Compliance and honesty (NFR-CMP)
- **NFR-CMP-01** A risk disclaimer must be accepted on first run and shown in the README and footer. No profit claims anywhere.
- **NFR-CMP-02** The README lists which APIs need paid/commercial plans before selling (e.g. Finnhub free tier is personal use only).

---

## 12. Data model (minimum)
`User`, `AuditLog`, `Setting` (key, value, effective_from), `BrokerAccount` (encrypted password), `ApiCredential` (encrypted), `Symbol`, `Tick` (rolling, short retention), `NewsItem`, `NewsAnalysis`, `NewsScoreHistory`, `CalendarEvent`, `AIBriefing`, `DailyRecap` (day type, ADR ratio, levels), `PatternEvent`, `MoodScore`, `AIPrediction` (+ outcome fields for the report card), `Signal` (every decision incl. skips and reasons), `RiskCheck` (per rule result), `Command`, `Order`, `Trade` (entry/exit, SL/TP history, R-multiple, P/L in $ and ₦), `DailyStats`, `BacktestRun`, `BotHeartbeat`.

## 13. Testing and acceptance

- **TEST-01** pytest for every module. **100% coverage on the risk engine**, with pass and fail cases for every FR-RISK rule, and ≥ 80% overall.
- **TEST-02** The mock MT5 client simulates ticks, spreads, slippage, rejections and disconnects. Run end-to-end scenarios: normal win, loss, breakeven move, daily limit hit, kill switch, news blackout, AI invalid JSON, disconnect mid-trade, restart recovery. Unit-test every FR-PA rule (day types, patterns, structure) on hand-made candle sets with known answers.
- **TEST-03** Security tests: secrets never appear in logs/DB plaintext/diagnostics, CSRF enforced, unauthenticated WebSocket refused, prompt-injection headline doesn't change behaviour.
- **TEST-04 Acceptance:** on the Exness demo account, the bot runs a full session hands-free, all trades have SL/TP, every skip has a logged reason, the dashboard updates live, and Close all works.

---

## 14. Build plan (follow in order)

**Phase 0: Setup checklist for me** (numbered, beginner-friendly): Windows 11 in Parallels + shared folder; Exness MT5 install, demo login, enabling Algo Trading; Python 64-bit on Windows + venv; getting free Finnhub and Gemini keys; how to open the dashboard from the Mac browser (VM IP, port 8000, `ALLOWED_HOSTS`).

1. **Foundation:** Django project, settings in DB, encryption, auth, audit log, mock MT5 client, base UI layout with sidebar and dark/light themes.
2. **Market data + live dashboard:** MT5 client, tick streaming over Channels, live chart, ticking numbers, connection health. (Test on the Mac with the mock.)
3. **Risk engine** with full tests.
4. **Strategy + execution + journal** (no AI yet, ATR/structure mode), demo trading end-to-end.
5. **Candle history & price action (FR-PA), then news, calendar, AI scoring, briefing, news page.**
6. **Trade impact analysis, AI report card, history/analytics, backtester.**
7. **Setup wizard, accounts page, backups, help pages, notifications.**
8. **Packaging:** launcher, tray, installer, portable ZIP, diagnostics, update check.
9. **Hardening pass:** security checklist, performance, final README.

At the end of each phase: list what was built (by requirement ID), how to run it, and how to test it.
