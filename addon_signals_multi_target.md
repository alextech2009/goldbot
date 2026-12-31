# Add-on: Signals page, multi-target signals, signal risk status and news exit

The app already exists, and there's no Signals feature yet. Read the codebase first (strategy pipeline, risk engine, journal, AI analysis, news and candle analysis, dashboard, notifications, tests). Then give me a short plan mapping each requirement below to the files you'll add or change.

Reuse the existing modules. Don't create a second strategy, and don't rewrite working code. **Nothing here may bypass the risk engine.**

---

## 1. Trading mode
- **SIG-01** Add a mode switch in Settings and on Overview: **Auto trade** (current behaviour), **Signals only** (generate signals, never place orders) and **Both** (place the trade and log it as a signal).
- **SIG-02** Default to **Signals only** on a fresh install.

## 2. What a signal is
- **SIG-03** A signal is created at the point where the bot would otherwise send an order, from the same pipeline (trend + news + candle analysis + AI decision + SL/TP logic).
- **SIG-04** Each signal has **one entry, one stop loss and 1 to 3 take-profit targets**, e.g.
  `BUY XAUUSD @ 3600.0 | SL 3590.0 | TP1 3605.0 | TP2 3610.0 | TP3 3620.0`
- **SIG-05** Store for each signal: id, created time, symbol, direction, entry price (or entry zone), SL, the list of targets (price, % of position to close there, R multiple), suggested total lot and split per target, risk in $ and ₦, AI confidence %, which provider/model answered, a plain-English reason (2–4 sentences), news score, candle-history labels (day type, hour structure), key levels used, risk status (Section 4), and an expiry time (default 60 min, configurable).

## 3. Multi-target logic
- **SIG-06 How targets are chosen:** from the existing structure logic. TP1 = nearest meaningful level (e.g. yesterday's high/low, swing point, round number) at ≥ 1.0R. TP2 = next level at ≥ 1.5R. TP3 = next level at ≥ 2.5R, or omitted. Never invent levels. Skip any target that's too close to be worth it after the spread (net gain at that target below a configurable minimum, default 0.5R after spread).
- **SIG-07 Position split:** default split 50% / 30% / 20% (2 targets: 60% / 40%), configurable. Lot sizes are rounded **down** to the broker's `volume_step` and must each be ≥ `volume_min`. If the account can't split (e.g. only 0.01 lot allowed), collapse to a single target automatically and say so on the signal ("Account too small to split: single target TP2").
- **SIG-08 Management after entry (in Auto trade, or after "Take this trade"):**
  - When TP1 is hit: close its part and move the SL on the rest to **breakeven + spread**.
  - When TP2 is hit: close its part and move the SL to **TP1** (lock in profit).
  - TP3 closes the remainder. Optionally trail the last part by 1×ATR instead of a fixed TP3 (setting).
  - The SL only ever tightens.
- **SIG-09 Broker implementation:** open one position per target (each with its own TP and the shared SL), tagged with the signal id. Moving the SL updates all remaining positions of that signal together. If one modify fails, retry and alert me. Check this works with the MT5 account's position mode (hedging vs netting). For netting accounts, fall back to one position with partial closes.

## 4. Risk status for each signal
- **SIG-10** Every signal is checked by the risk engine in **preview mode** using the **total** size of all its parts, before it's published:
  - total $ loss if SL hits, as % of balance (rule R3, max risk per trade),
  - SL distance rules (too tight / too wide vs ATR and spread),
  - reward:risk for each target and blended,
  - margin needed for the full size,
  - exposure with other open trades and active signals (correlated USD exposure counts together),
  - daily/weekly loss limits, losing-streak cooldown, news blackout, spread.
- **SIG-11 Status badge:**
  - **GREEN:** passes every rule, blended expected value positive (from historical TP-first rates for similar setups).
  - **AMBER:** passes every rule, but low confidence, negative or uncertain expected value, news against it, or high-impact news within the expected holding time. Needs an extra confirmation click to take.
  - **RED:** fails a risk rule. Shown with rule ID and reason, e.g. *"R3: risks $1.20 (3.6% of balance), limit 2%"*. "Take this trade" is disabled. RED signals go to the **Rejected** tab, not the Active list.
- **SIG-12 Per-target breakdown** on each signal card: for TP1/TP2/TP3, the lot, the price, $ and ₦ gain after spread, R, and the historical % of similar setups that reached it. Plus: "If SL hits before TP1: −$X". "If TP1 then SL at breakeven: +$Y". "If all targets: +$Z".

## 5. Several signals at once
- **SIG-13** Setting: **max active signals** (default 2, max 5) and **max signals per day** (default 6).
- **SIG-14** Signals must be **genuinely different setups**: different symbol, or the same symbol on a different timeframe with a different entry reason. Never publish two signals for the same symbol and direction at the same time, and never an opposite-direction signal on a symbol with an active one (no hedging).
- **SIG-15** The risk engine checks **all active signals together**: their combined total risk must stay within the combined limit (default 2× the per-trade limit, and never above the daily loss limit). If a new signal would break it, it's published as AMBER with "Would exceed combined risk: take only if you skip another".

## 6. Lifecycle and outcome tracking
- **SIG-16** Statuses: **Active → Entry triggered → TP1 hit → TP2 hit → TP3 hit**, or **SL hit** (before TP1), **Stopped at breakeven / at TP1** (after partial targets), **Expired** (entry never reached), **Cancelled** (manually, or invalidated by a new high-impact event or opposite signal).
- **SIG-17** Work outcomes out automatically from price data. When SL and a TP fall inside the same candle, use M1 candles (or ticks) to decide which came first. If it's still unclear, mark it **Ambiguous** and leave it out of the win rate.
- **SIG-18** Record per signal: which targets were reached, result in R and in $/₦ for the suggested size, time to each result, and the max favourable/adverse move.
- **SIG-19** Outcome tracking survives a restart (re-check active signals on startup).

## 7. Signals page (sidebar item "Signals")
- **SIG-20 Active tab:** live cards with symbol, BUY/SELL badge, risk status badge, entry/SL/TP1–3, live price and distance to each level, a progress bar from SL through TP1/TP2/TP3 with markers for reached targets, confidence, reason, per-target breakdown (SIG-12), and an expiry countdown. New signals slide in with a highlight.
- **SIG-21 History tab:** filter by symbol, direction, status, risk status, confidence band and date range. Export CSV.
- **SIG-22 Rejected tab:** RED signals with rule ID and reason.
- **SIG-23 Stats** for the selected period: total signals, % reaching TP1 / TP2 / TP3, % stopped before TP1, average R, expectancy, profit factor, streaks, a cumulative R chart, and win rate split by symbol, confidence band (50–60, 60–70, 70–80, 80+), risk status (GREEN vs AMBER), session hour, previous-day type and AI model. Label it "Past results, not a guarantee".
- **SIG-24** Compare **single-target vs multi-target** results on the same signals (simulate both) so I can see which works better.

## 8. Acting on a signal
- **SIG-25 "Take this trade"** sends the orders through the normal order path and the full risk engine (same as a manual trade, including the demo/live lock), using the signal's levels and split. If price has moved more than 0.3×ATR (configurable) from the entry, warn me and re-check, and reject if the levels no longer pass the rules. AMBER needs an extra confirmation, and RED is disabled.
- **SIG-26 "Copy"** copies the signal as text:
  `BUY XAUUSD @ 3600.0 | SL 3590.0 | TP1 3605.0 | TP2 3610.0 | TP3 3620.0 | Risk GREEN 1.5% | Conf 72%`
- **SIG-27** Link each signal to any trades taken from it.

## 9. News exit (protecting open profit)
Goal: if bad news hits while a trade is in profit, bank some of it instead of letting it turn into a loss. On by default, with the action configurable.

- **NX-01 Triggers** (checked every minute for each open trade, and for active signals I've taken):
  - **Scheduled:** a high-impact calendar event relevant to the symbol is due within N minutes (default 10).
  - **Breaking news:** a new headline scored **against** the trade with impact ≥ 70 and confidence ≥ 65%.
  - **Sentiment flip:** the symbol's news score moves against the trade by ≥ 40 points within 30 minutes.
- **NX-02 Action** (setting, default **Partial protect**):
  - **Partial protect:** close 50% (or the TP1 part on a multi-target trade) and move the SL on the rest to breakeven + spread.
  - **Close all:** close the whole trade at market.
  - **Tighten:** move the SL to lock in at least 50% of the current open profit (only if that's past breakeven), without closing anything.
  - **Alert only:** do nothing automatically. Notify me with one-tap buttons for the three actions above.
- **NX-03 Only when it helps:** act only if the trade is in profit by at least 0.5R after spread. If it's in loss or near entry, don't close early: just alert me, and the normal SL stays.
- **NX-04 Scheduled events first:** for calendar events, act **before** the release (lead time configurable), because price can jump past the stop when the number comes out.
- **NX-05 No double action:** each trigger acts at most once per trade. Log the trigger, the headline or event, the action and the price, and show it on the trade card and in the signal history as "News exit".
- **NX-06 Through the risk engine:** all closes and SL changes go through the normal order path. SL only tightens.
- **NX-07 Proof:** simulate what would have happened without the news exit (holding to the original SL/TP, from price data) and show on the stats page: news exits taken, $ saved vs $ given up.
- **NX-08 Alerts:** toast, sound, desktop notification (and Telegram if enabled) whenever a news exit triggers, with a one-line reason, e.g. "Closed half of XAUUSD BUY at 3605 (+$2.50) and moved SL to breakeven: US CPI in 10 min."

## 10. Alerts
- **SIG-28** Toast + optional sound and desktop notification on: new signal, entry triggered, each TP hit, SL moved, SL hit, expired, news exit. Each type can be switched on or off.
- **SIG-29** Optional Telegram alerts (bot token + chat id in Settings, encrypted, Test button). Off by default.

## 11. Settings
Minimum confidence to publish (default 60%), minimum reward:risk for TP1 (default 1.0) and blended (default 1.5), number of targets (1–3), position split, trail-last-part toggle, expiry minutes, max active signals, max per day, combined risk limit, symbols, sessions, and whether low-confidence signals go to a **Watchlist** instead of being dropped. News exit: on/off, action, event lead time, breaking-news impact and confidence thresholds, sentiment-flip threshold, minimum profit before acting.

## 12. Database and tests
- Models: `Signal`, `SignalTarget`, `SignalEvent` (status changes with timestamps), and a link to trades/positions. Add migrations.
- Tests: creation from a mocked pipeline, target selection and skipping too-close targets, lot split and rounding, collapse to one target on small accounts, every risk status case (GREEN/AMBER/RED with reasons), the combined-risk check across several signals, duplicate and hedging prevention, SL moves after TP1/TP2, hedging vs netting handling, outcome resolution including the same-candle case with M1 data, expiry, restart recovery, stats, every news-exit trigger and action, the "only in profit" rule, no double action, the scheduled-event lead time, the with/without news-exit simulation, and "Take this trade" and all news-exit actions going through the risk engine and respecting the demo lock.

## 13. Honesty and future use
- No profit claims on the page. Keep the risk disclaimer in the footer.
- Keep signal generation and tracking free of UI code, so it could later feed a paid signals channel or an API.

---

**Build order:** models + single-target signals in Signals-only mode → risk status (SIG-10 to SIG-12) → multi-target logic and split → outcome tracking → Signals page and stats → several signals at once + combined risk → "Take this trade" with multi-target management → news exit (NX-01 to NX-08) → alerts → Telegram. Run the tests after each step and tell me how to try it on my demo account.
