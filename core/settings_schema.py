"""FR-SET-07: metadata for the Settings page — every tunable value from
config.DEFAULTS, grouped, with a plain-English description and a valid
range where one applies. This is presentation metadata only; config.py
stays the single source of truth for the actual default values.
"""

from dataclasses import dataclass, field


@dataclass
class SettingField:
    key: str
    label: str
    help_text: str
    kind: str  # "bool", "int", "float", "str", "choice", "symbol_list"
    min: float | None = None
    max: float | None = None
    choices: list[tuple[str, str]] = field(default_factory=list)
    is_risk: bool = False  # routed through risk/settings_gate.py's FR-RISK-19 tighten/loosen rule


@dataclass
class SettingGroup:
    title: str
    description: str
    fields: list[SettingField]
    hide_in_customer_build: bool = False  # CC-14: e.g. Claude Code (personal)


SETTINGS_SCHEMA: list[SettingGroup] = [
    SettingGroup("Display", "How the dashboard looks and shows money.", [
        SettingField("theme", "Theme", "Dark or light mode.", "choice",
                     choices=[("dark", "Dark"), ("light", "Light")]),
        SettingField("display_currency", "Display currency", "Show amounts in dollars, naira, or both.", "choice",
                     choices=[("usd", "USD only"), ("ngn", "NGN only"), ("both", "Both")]),
        SettingField("fx_usd_ngn_rate", "USD → NGN rate", "Manual conversion rate used for ₦ amounts (no live FX feed).", "float", min=1.0),
    ]),
    SettingGroup("Session & security", "When the bot is allowed to trade, and how the dashboard protects you.", [
        SettingField("session_idle_timeout_minutes", "Idle session timeout (minutes)", "Log out automatically after this many minutes of inactivity.", "int", min=5, max=240),
        SettingField("strategy_session_start", "Trading session start", "Local time (Africa/Lagos) the bot starts looking for trades, e.g. 14:00.", "str"),
        SettingField("strategy_session_end", "Trading session end", "Local time (Africa/Lagos) the bot stops looking for new trades, e.g. 18:00.", "str"),
        SettingField("strategy_max_run_minutes", "Max run per session (minutes)", "Safety cap on how long a single session can keep running.", "int", min=15, max=600),
        SettingField("strategy_ignore_session_window", "Ignore the session window", "Let the bot look for trades any time, overriding the start/end times above — also toggleable from the Overview page. For testing/demoing outside normal hours; turn it back off for real use so the session window above applies again.", "bool"),
    ]),
    SettingGroup("Risk", "The non-bypassable limits every trade is checked against (FR-RISK).", [
        SettingField("risk_max_risk_pct", "Max risk per trade (%)", "Never risk more than this share of your balance on one trade.", "float", min=0.1, max=10.0, is_risk=True),
        SettingField("risk_max_risk_abs_usd", "Max risk per trade ($)", "Hard dollar cap per trade, whichever is smaller with the % above.", "float", min=1.0, is_risk=True),
        SettingField("risk_reward_min", "Minimum reward:risk", "Reject trades whose reward:risk ratio is below this.", "float", min=1.0, max=10.0, is_risk=True),
        SettingField("risk_daily_loss_pct", "Daily loss limit (%)", "Stop opening trades once today's drop from the day's starting balance passes this.", "float", min=1.0, max=20.0, is_risk=True),
        SettingField("risk_weekly_loss_pct", "Weekly loss limit (%)", "Same as the daily limit, measured against the week's starting balance.", "float", min=1.0, max=40.0, is_risk=True),
        SettingField("risk_drawdown_pct", "Drawdown kill-switch (%)", "Once equity falls this far below its peak, trading locks until manually reset.", "float", min=5.0, max=50.0, is_risk=True),
        SettingField("risk_losing_streak_count", "Losing streak count", "This many losses in a row triggers a cooldown.", "int", min=2, max=10, is_risk=True),
        SettingField("risk_losing_streak_cooldown_minutes", "Losing streak cooldown (minutes)", "How long to pause new trades after a losing streak.", "int", min=5, is_risk=True),
        SettingField("risk_revenge_cooldown_minutes", "Revenge-trade cooldown (minutes)", "Minimum wait after any loss on a symbol before trading it again.", "int", min=0, is_risk=True),
        SettingField("risk_max_positions_per_symbol", "Max positions per symbol", "Never more than this many open positions on one symbol at once.", "int", min=1, max=5, is_risk=True),
        SettingField("risk_max_positions_total", "Max total positions", "Never more than this many open positions across all symbols.", "int", min=1, max=10, is_risk=True),
        SettingField("risk_margin_level_min_pct", "Minimum margin level (%)", "Reject new trades if margin level would fall below this.", "float", min=100.0, is_risk=True),
        SettingField("risk_margin_usage_max_pct", "Max margin usage (%)", "Reject new trades if margin used would exceed this share of equity.", "float", min=1.0, max=100.0, is_risk=True),
        SettingField("risk_balance_floor_usd", "Balance floor ($)", "Never let a trade be opened once balance is at or below this.", "float", min=0.0, is_risk=True),
        SettingField("risk_ai_confidence_min_pct", "Minimum AI confidence (%)", "AI-influenced trades need at least this stated confidence.", "float", min=0.0, max=100.0, is_risk=True),
        SettingField("risk_min_demo_trades_for_live", "Demo trades required before live", "How many completed demo trades are required before live trading can be enabled.", "int", min=0, is_risk=True),
        SettingField("risk_max_trades_per_day", "Max trades per day", "Hard cap on new trades opened in a single day.", "int", min=1, max=50, is_risk=True),
        SettingField("risk_sl_atr_min_mult", "Min stop distance (× ATR)", "Reject a stop loss tighter than this many ATR multiples.", "float", min=0.1, max=5.0, is_risk=True),
        SettingField("risk_sl_atr_max_mult", "Max stop distance (× ATR)", "Reject a stop loss wider than this many ATR multiples.", "float", min=0.5, max=10.0, is_risk=True),
        SettingField("risk_global_open_risk_pct", "Global open risk cap (%)", "Total $ at risk across every open position at once, summed across every symbol. A new trade that would push past this is rejected.", "float", min=1.0, max=10.0, is_risk=True),
    ]),
    SettingGroup("Strategy", "How the bot decides whether to trade (FR-STRAT).", [
        SettingField("strategy_sltp_mode", "Stop loss / take profit mode", "How SL/TP are priced.", "choice",
                     choices=[("atr_structure", "ATR + structure"), ("ai_levels", "AI-suggested levels")]),
        SettingField("strategy_python_only", "Python-only mode (no AI)", "Trade on candles, trend and the calendar blackout only. The AI's news vote is ignored and not required.", "bool"),
        SettingField("strategy_pa_filter_strong_day", "Filter: after a strong trend day", "Counter-trend trades after a strong day need high AI confidence (skipped in Python-only mode).", "bool"),
        SettingField("strategy_pa_strong_day_min_conf", "Counter-trend confidence after a strong day (%)", "AI confidence needed to trade against yesterday's strong trend.", "float", min=50.0, max=100.0),
        SettingField("strategy_pa_filter_reversal_day", "Filter: after a reversal day", "After a reversal day, both H1 and M15 trend must have flipped the reversal way.", "bool"),
        SettingField("strategy_pa_filter_sluggish_day", "Filter: after a sluggish day", "Use the nearer target, or skip if it can't reach the minimum reward.", "bool"),
        SettingField("strategy_pa_filter_choppy_day", "Filter: after a choppy day", "Skip unless the trend-strength filter clearly passes.", "bool"),
        SettingField("strategy_adx_min", "Minimum ADX (trend strength)", "Only trade when ADX(14) is at least this.", "float", min=0.0, max=100.0),
        SettingField("strategy_atr_percentile_min", "Min ATR percentile", "Skip unusually quiet markets below this ATR percentile.", "float", min=0.0, max=100.0),
        SettingField("strategy_atr_percentile_max", "Max ATR percentile", "Skip unusually wild markets above this ATR percentile.", "float", min=0.0, max=100.0),
        SettingField("strategy_pullback_atr_mult", "Pullback depth (× ATR)", "How deep a pullback must be, in ATR, before it counts as an entry trigger.", "float", min=0.05, max=2.0),
        SettingField("strategy_rsi_overbought", "RSI overbought level", "RSI(14) above this blocks a new buy entry.", "float", min=50.0, max=100.0),
        SettingField("strategy_rsi_oversold", "RSI oversold level", "RSI(14) below this blocks a new sell entry.", "float", min=0.0, max=50.0),
        SettingField("strategy_news_confidence_min_pct", "Min AI confidence to follow news bias", "Required AI confidence before news bias can tilt the strategy.", "float", min=0.0, max=100.0),
        SettingField("strategy_news_blackout_minutes_before", "News blackout before (minutes)", "Pause new trades this many minutes before a high-impact event.", "int", min=0),
        SettingField("strategy_news_blackout_minutes_after", "News blackout after (minutes)", "Pause new trades this many minutes after a high-impact event.", "int", min=0),
        SettingField("strategy_allow_btc_weekend_trading", "Allow BTC/USD weekend trading", "BTC/USD trades 24/7 by default. Turn off to also treat it as closed over the weekend, the same as forex and gold.", "bool"),
        SettingField("strategy_jpy_intervention_atr_mult", "USD/JPY intervention-risk ATR multiple", "A USD/JPY move bigger than this many x ATR(H1), against the trend, inside one 15-minute bar is treated as BoJ-style intervention risk.", "float", min=0.5, max=10.0),
        SettingField("strategy_jpy_intervention_pause_hours", "USD/JPY intervention-risk pause (hours)", "How long new USD/JPY trades stay paused after an intervention-risk spike.", "float", min=0.25, max=24.0),
        SettingField("strategy_recent_momentum_check_enabled", "Recent momentum filter (last 10 minutes)", "Off by default. When on, blocks an entry whose last 10 minutes (last two M5 candles) moved sharply against the direction H1/M15 just agreed on.", "bool"),
        SettingField("strategy_recent_momentum_atr_mult", "Recent momentum threshold (x ATR)", "How sharp a 10-minute move against the trade direction must be, in M5 ATR terms, to block it. Default 1.0x ATR(M5) over the last 2 M5 candles, so it scales the same way on XAUUSD, EURUSD, USDJPY and BTCUSD. Only used when the filter above is on. The current ATR and price-unit equivalent per symbol are shown below.", "float", min=0.1, max=5.0),
    ]),
    SettingGroup("Execution", "How open trades are managed (FR-EXEC).", [
        SettingField("exec_breakeven_r", "Move to breakeven at (R)", "Move the stop to breakeven once a trade reaches this many R.", "float", min=0.1, max=5.0),
        SettingField("exec_partial_enabled", "Take partial profit", "Close part of the position once the partial-profit R is reached.", "bool"),
        SettingField("exec_partial_r", "Partial profit at (R)", "R multiple at which the partial close happens.", "float", min=0.1, max=10.0),
        SettingField("exec_partial_close_pct", "Partial close size (%)", "Share of the position closed at the partial-profit point.", "float", min=1.0, max=99.0),
        SettingField("exec_trail_start_r", "Start trailing at (R)", "R multiple at which ATR trailing starts.", "float", min=0.1, max=10.0),
        SettingField("exec_trail_atr_mult", "Trailing distance (× ATR)", "How far behind price the trailing stop sits, in ATR.", "float", min=0.1, max=5.0),
    ]),
    SettingGroup("Signals", "Trading mode and how a published signal is decided (SIG).", [
        SettingField("trading_mode", "Trading mode", "Auto trade places orders on its own; Signals only generates signals for you to review without placing any order; Both does one and logs the other.", "choice",
                     choices=[("signals_only", "Signals only"), ("auto", "Auto trade"), ("both", "Both")]),
        SettingField("sig_min_confidence_pct", "Minimum confidence to publish (%)", "A signal with an AI opinion below this confidence isn't published at all. Doesn't apply to a pure price-action setup with no AI opinion yet.", "float", min=0.0, max=100.0),
        SettingField("sig_expiry_minutes", "Signal expiry (minutes)", "How long a published signal stays active before it's marked expired.", "int", min=1, max=1440),
        SettingField("sig_max_targets", "Number of targets (1-3)", "How many take-profit targets a signal can have.", "int", min=1, max=3),
        SettingField("sig_target2_min_r", "Minimum R for TP2", "A second target must be at least this many multiples of risk away.", "float", min=1.0, max=5.0),
        SettingField("sig_target3_min_r", "Minimum R for TP3", "A third target must be at least this many multiples of risk away.", "float", min=1.0, max=8.0),
        SettingField("sig_min_net_r_after_spread", "Minimum net R after spread", "A target below this net gain (after spread) isn't worth adding.", "float", min=0.0, max=2.0),
        SettingField("sig_split_pct_1", "Split: target 1 (%)", "Share of the position closed at the first target, before re-normalizing for fewer targets.", "float", min=1.0, max=100.0),
        SettingField("sig_split_pct_2", "Split: target 2 (%)", "Share of the position closed at the second target.", "float", min=0.0, max=100.0),
        SettingField("sig_split_pct_3", "Split: target 3 (%)", "Share of the position closed at the third target.", "float", min=0.0, max=100.0),
        SettingField("sig_trail_last_part", "Trail the last part by 1x ATR", "Instead of a fixed last target, trail the remaining part by one ATR.", "bool"),
        SettingField("sig_max_active", "Max active signals", "Never more than this many active signals at once.", "int", min=1, max=5),
        SettingField("sig_max_per_day", "Max signals per day", "Hard cap on new signals published in a single day.", "int", min=1, max=50),
        SettingField("sig_combined_risk_mult", "Combined risk multiple", "All active signals' total risk together must stay within this multiple of the per-trade risk limit.", "float", min=1.0, max=5.0),
        SettingField("sig_watchlist_for_low_confidence", "Watchlist low-confidence signals", "Instead of dropping a below-minimum-confidence setup, keep it on a Watchlist.", "bool"),
        SettingField("sig_price_moved_atr_mult", "Re-check price move (x ATR)", "\"Take this trade\" re-checks the setup if price has moved more than this many ATR from the signal's entry. Also the always-show card's stale-price threshold.", "float", min=0.05, max=2.0),
        SettingField("sig_stale_tp_progress_pct", "Stale once this close to TP1 (%)", "The always-show card is marked stale once price has covered this much of the way from entry to TP1 — the easy part of the move is gone.", "float", min=10.0, max=95.0),
        SettingField("sig_post_lifecycle_tracking_hours", "Keep tracking after replace/expire (hours)", "Once a signal is replaced or expires, keep checking whether it would have hit TP or SL for this long afterward before giving up on it.", "float", min=1.0, max=168.0),
    ]),
    SettingGroup("Signal scoring", "Weights for the four 0-100% scores shown on every signal. Any score that isn't available yet (no AI opinion, not enough history) is left out and the rest re-weighted — these don't need to add to 100.", [
        SettingField("sig_score_ai_weight", "AI confidence weight", "How much the AI confidence score counts toward the overall score.", "float", min=0.0, max=100.0),
        SettingField("sig_score_maths_weight", "Maths (history) weight", "How much the historical win-rate score counts toward the overall score.", "float", min=0.0, max=100.0),
        SettingField("sig_score_checklist_weight", "Trader checklist weight", "How much the code-computed checklist score counts toward the overall score.", "float", min=0.0, max=100.0),
        SettingField("sig_score_news_weight", "News weight", "How much the news-agreement score counts toward the overall score.", "float", min=0.0, max=100.0),
        SettingField("sig_watch_hours", "Watch duration (hours)", "How long a \"Watch and tell me\" alert stays active before it's quietly cancelled if the setup never clears every check.", "float", min=0.5, max=48.0),
    ]),
    SettingGroup("News exit", "Protects open profit from adverse news on an open trade or taken signal (NX).", [
        SettingField("nx_enabled", "Enable news exit", "Act automatically (or just alert) when news turns against an open, profitable trade.", "bool"),
        SettingField("nx_action", "Action", "What to do when a news-exit trigger fires.", "choice",
                     choices=[("partial_protect", "Partial protect"), ("close_all", "Close all"), ("tighten", "Tighten SL"), ("alert_only", "Alert only")]),
        SettingField("nx_calendar_lead_minutes", "Calendar event lead time (minutes)", "Act this many minutes before a high-impact calendar event, not after.", "int", min=1, max=120),
        SettingField("nx_breaking_impact_min", "Breaking-news impact minimum", "A headline scored against the trade needs at least this impact to trigger.", "float", min=0.0, max=100.0),
        SettingField("nx_breaking_confidence_min", "Breaking-news confidence minimum (%)", "A headline scored against the trade needs at least this confidence to trigger.", "float", min=0.0, max=100.0),
        SettingField("nx_sentiment_flip_points", "Sentiment-flip threshold (points)", "A news-score swing against the trade of at least this many points triggers.", "float", min=1.0, max=200.0),
        SettingField("nx_sentiment_flip_window_minutes", "Sentiment-flip window (minutes)", "How recently the news score must have swung to count.", "int", min=1, max=180),
        SettingField("nx_min_profit_r", "Minimum profit to act (R)", "Only act while the trade is in profit by at least this many R after spread.", "float", min=0.0, max=3.0),
    ]),
    SettingGroup("Signal alerts", "Which signal/news-exit events notify you, and optional Telegram.", [
        SettingField("sig_alert_new_signal", "New signal", "Notify when a new signal is published.", "bool"),
        SettingField("sig_alert_entry_triggered", "Entry triggered", "Notify when a signal's entry is triggered.", "bool"),
        SettingField("sig_alert_tp_hit", "Target hit", "Notify when any target is hit.", "bool"),
        SettingField("sig_alert_sl_moved", "SL moved", "Notify when a signal's stop loss is moved.", "bool"),
        SettingField("sig_alert_sl_hit", "SL hit", "Notify when a signal's stop loss is hit.", "bool"),
        SettingField("sig_alert_expired", "Expired", "Notify when a signal expires untaken.", "bool"),
        SettingField("sig_alert_news_exit", "News exit", "Notify when a news-exit trigger fires.", "bool"),
        SettingField("telegram_enabled", "Enable Telegram alerts", "Send the same alerts to a Telegram chat. Off by default.", "bool"),
    ]),
    SettingGroup("News & AI", "External news/calendar polling and the AI's call budget (FR-NEWS, FR-AI).", [
        SettingField("news_poll_minutes", "News poll interval (minutes)", "How often Finnhub headlines are fetched. Minimum 15.", "int", min=15, max=180),
        SettingField("news_calendar_poll_hours", "Calendar poll interval (hours)", "How often the economic calendar is refreshed.", "int", min=1, max=72),
        SettingField("news_score_half_life_hours", "News score half-life (hours)", "How quickly an older headline's influence on the score decays.", "float", min=0.25, max=48.0),
        SettingField("ai_rate_limit_per_minute", "AI calls per minute", "Rate limit for Gemini calls.", "int", min=1, max=60),
        SettingField("ai_daily_call_cap", "AI calls per day", "Daily cap on Gemini calls.", "int", min=1, max=2000),
        SettingField("ai_briefing_interval_minutes", "Briefing refresh interval (minutes)", "How often a new trade plan/briefing is generated per symbol.", "int", min=5, max=240),
    ]),
    SettingGroup(
        "Claude Code (personal)",
        "Use your own signed-in Claude Code login as an AI provider (CC-01..08). Hidden in customer builds.",
        [
            SettingField("ai_claude_code_enabled", "Enable Claude Code (personal)", "Lets the app call your signed-in Claude Code CLI/SDK as an AI provider.", "bool"),
            SettingField("ai_claude_code_method", "Connection method", "How the app calls Claude Code.", "choice",
                         choices=[("cli", "CLI (claude -p)"), ("sdk", "Python Agent SDK")]),
            SettingField("ai_claude_code_model", "Model", "The Claude Code model alias to use, e.g. sonnet or opus.", "str"),
            SettingField("ai_claude_code_timeout_seconds", "Call timeout (seconds)", "How long to wait for one Claude Code call before treating it as failed.", "int", min=10, max=600),
        ],
        hide_in_customer_build=True,
    ),
    # Not hide_in_customer_build: Claude API and Gemini are both
    # customer-appropriate providers. The "Claude Code (personal)" choice
    # inside the three routing dropdowns below would still show in a
    # customer build, though — a known gap (SettingField has no per-build
    # choice filtering yet) worth closing before a real customer build
    # ships, not before, since none exists in this repo today (CC-14).
    SettingGroup(
        "AI routing, budget & web search",
        "Which provider answers each task, the Claude API (key-based) provider's rate/budget, and the optional web-search news cross-check (CC-09..13).",
        [
            SettingField("ai_route_news_tagging", "News tagging provider", "Primary provider for batched headline analysis; falls back automatically if it's unavailable.", "choice",
                         choices=[("gemini", "Gemini"), ("claude_api", "Claude API")]),
            SettingField("ai_route_trade_decision", "Trade decision provider", "Primary provider for the buy/sell/wait + SL/TP call; falls back through the others automatically.", "choice",
                         choices=[("claude_code", "Claude Code (personal)"), ("claude_api", "Claude API"), ("gemini", "Gemini")]),
            SettingField("ai_route_briefing", "Briefing provider", "Primary provider for the market briefing; falls back automatically.", "choice",
                         choices=[("claude_code", "Claude Code (personal)"), ("claude_api", "Claude API"), ("gemini", "Gemini")]),
            SettingField("ai_route_risk_view", "AI risk view provider", "Primary provider for the signal card's plain-English risk explanation; falls back automatically.", "choice",
                         choices=[("claude_code", "Claude Code (personal)"), ("claude_api", "Claude API"), ("gemini", "Gemini")]),
            SettingField("ai_claude_api_model_sonnet", "Claude API model (Sonnet tier)", "Anthropic model alias used for trade decisions/briefings.", "str"),
            SettingField("ai_claude_api_model_haiku", "Claude API model (Haiku tier)", "Anthropic model alias used for news tagging and as a cheaper fallback.", "str"),
            SettingField("ai_claude_api_rate_limit_per_minute", "Claude API calls per minute", "Rate limit for the key-based Claude API provider.", "int", min=1, max=60),
            SettingField("ai_claude_api_monthly_budget_usd", "Claude API monthly budget ($)", "Not a daily cap — this calendar month's total. Routes to the next provider once reached.", "float", min=0.0),
            SettingField("ai_claude_api_input_price_per_mtok", "Claude API input price ($/million tokens)", "An estimate for the cost figures shown here — check your Anthropic invoice for the real rate.", "float", min=0.0),
            SettingField("ai_claude_api_output_price_per_mtok", "Claude API output price ($/million tokens)", "Same estimate caveat as the input price above.", "float", min=0.0),
            SettingField("ai_news_web_search_enabled", "Web-search news cross-check", "For high-impact headlines and the briefing, let Claude API search the web for a second opinion (off by default; uses your Claude API budget).", "bool"),
            SettingField("ai_news_web_search_min_impact", "Minimum impact score to search (0-100)", "Only headlines at or above this score get the extra web-search call.", "int", min=0, max=100),
            SettingField("ai_news_web_search_daily_cap", "Web searches per day", "Shared cap across headline and briefing cross-checks.", "int", min=0, max=200),
        ],
    ),
    SettingGroup("Analysis & backtesting", "Trade impact analysis and the backtester (FR-ANL, FR-EXEC-07).", [
        SettingField("analysis_history_months", "Historical probability window (months)", "Months of M15 history simulated for the historical-probability view.", "int", min=1, max=12),
        SettingField("analysis_stats_refresh_hours", "Historical stats refresh (hours)", "How often the historical-probability table is recomputed.", "int", min=1, max=168),
        SettingField("backtest_commission_per_lot", "Backtest commission ($/lot)", "Flat round-turn commission assumed per 1.0 lot in backtests.", "float", min=0.0),
    ]),
    SettingGroup("Notifications", "Sound and desktop alerts for trade events (FR-DASH-19).", [
        SettingField("notifications_sound_enabled", "Play a sound", "Play a short sound when a notification arrives.", "bool"),
        SettingField("notifications_desktop_enabled", "Desktop notifications", "Show a browser/desktop notification when one arrives (asks permission once).", "bool"),
    ]),
    SettingGroup("Active symbols", "Which symbols the bot watches and trades.", [
        SettingField("active_symbols", "Active symbols", "Broker symbol names the bot streams, analyzes and can trade.", "symbol_list"),
    ]),
    SettingGroup("Broker connection", "How the bot talks to MetaTrader 5 (MAC-01).", [
        SettingField("mt5_adapter", "MT5 adapter", "How this machine connects to MetaTrader 5. \"Auto\" picks the real package on Windows; on Mac it uses the EA bridge once a MetaTrader 5 install is found on this machine (falling back to the simulator for that run if the EA isn't connected yet — finish the EA setup below, then restart GoldBot), and the simulator on any other platform. Pick \"Mac/EA bridge\" yourself to require it — no silent simulator fallback — once you know it's set up, starting on a demo account.", "choice",
                     choices=[("auto", "Auto-detect"), ("windows_native", "Windows (official package)"), ("eabridge", "Mac/EA bridge"), ("mock", "Simulator")]),
        SettingField("mt5_allow_mock_with_real_terminal", "Allow simulator despite a real terminal", "The simulator normally refuses to start at all once a real MT5 terminal is reachable on this machine, so it can never write fake rows into a database a real terminal is also feeding. Turn this on only for deliberate testing on a machine that also has a real terminal installed.", "bool"),
        SettingField("mt5_eabridge_port", "EA bridge port", "The TCP port the Python bridge server listens on; the GoldBotBridge EA connects out to it on this port.", "int", min=1024, max=65535),
        SettingField("mt5_eabridge_transport", "EA bridge transport", "How GoldBot talks to the EA. \"Auto\" (default) runs socket and file together and uses whichever the EA is actually sending on — force \"Socket\" or \"File\" only to test one in isolation.", "choice",
                     choices=[("auto", "Auto (socket + file, default)"), ("socket", "Socket only"), ("file", "File only")]),
        SettingField("mt5_eabridge_file_dir", "EA bridge file folder", "Needed for \"Auto\" and \"File\": the absolute path to the terminal's MQL5/Files/goldbot_bridge folder (the Common/Files one, not a per-profile one).", "str"),
    ]),
    SettingGroup("Updates & diagnostics", "The packaged app's update check and Windows auto-start (FR-PKG-05/08).", [
        SettingField("update_check_url", "Update check URL", "A JSON manifest URL to check for newer releases. Leave blank to disable — nothing is ever downloaded or installed automatically.", "str"),
        SettingField("launch_on_windows_startup", "Start with Windows", "Launch GoldBot's launcher automatically when Windows starts. Has no effect outside the packaged Windows build.", "bool"),
    ]),
]


def all_fields() -> list[SettingField]:
    return [f for group in SETTINGS_SCHEMA for f in group.fields]


def find_field(key: str) -> SettingField | None:
    return next((f for f in all_fields() if f.key == key), None)
