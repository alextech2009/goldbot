"""Default values for settings stored in the Setting model (FR-SET-01).

get_setting() falls back to these when no Setting row exists for a key yet,
so a fresh install works before the setup wizard has written anything.
"""

DEFAULTS = {
    "theme": "dark",
    "display_currency": "both",  # NGN, USD or both (FR-SET-02 step 5)
    "session_idle_timeout_minutes": 30,  # NFR-SEC-03
    "active_symbols": ["XAUUSDm", "EURUSDm", "USDJPYm", "BTCUSDm"],
    "tick_stream_interval_ms": 500,  # FR-DATA-01
    # "auto" picks windows_native on win32, eabridge on darwin (once that
    # backend exists), mock elsewhere — see mt5/factory.py (MAC-01).
    "mt5_adapter": "auto",
    # Data-purge item 1: the simulator refuses to start at all once a real
    # terminal is reachable on this machine (mt5/factory.py), so a mock
    # run can never silently mix fake rows into a DB a real terminal is
    # also feeding. Turning this on is a deliberate opt-in to bypass that
    # guard — for dev/testing on a machine that also happens to have a
    # real terminal installed — never flipped automatically.
    "mt5_allow_mock_with_real_terminal": False,
    "mt5_eabridge_port": 53535,  # MAC-01a: the Python bridge server's TCP port; the EA dials out to it
    # MAC-03: "auto" (the default) runs the socket and file transports at
    # once — the EA retries the socket every 10s while it's on the file
    # fallback and switches up automatically once it connects, and this
    # side mirrors that by using whichever one is actually live
    # (CompositeTransport). "socket"/"file" force one exclusively, mainly
    # for testing or a build where raw sockets are known to be blocked
    # outright (seen in practice on some Mac MT5 builds, error
    # 4014/ERR_FUNCTION_NOT_ALLOWED even with WebRequest/DLL permissions
    # granted).
    "mt5_eabridge_transport": "auto",
    # Needed whenever the file-fallback half of the transport might be
    # used — i.e. for "auto" and "file", not just "file": the terminal's
    # MQL5/Files/goldbot_bridge folder (FILE_COMMON — .../Common/Files/...),
    # an absolute path on this machine. Blank until the setup wizard (or a
    # user) fills it in; EABridgeClient raises a plain error if it's needed
    # but still blank.
    "mt5_eabridge_file_dir": "",
    # --- Risk engine (FR-RISK): configurable, but never past the hard
    # ceilings hardcoded in risk/constants.py.
    "risk_max_risk_pct": 2.0,  # FR-RISK-03
    "risk_max_risk_abs_usd": 50.0,  # FR-RISK-03
    "risk_reward_min": 1.5,  # FR-RISK-06
    "risk_daily_loss_pct": 5.0,  # FR-RISK-07
    "risk_weekly_loss_pct": 10.0,  # FR-RISK-08
    "risk_drawdown_pct": 15.0,  # FR-RISK-09
    "risk_losing_streak_count": 3,  # FR-RISK-10
    "risk_losing_streak_cooldown_minutes": 60,  # FR-RISK-10
    "risk_revenge_cooldown_minutes": 15,  # FR-RISK-11
    "risk_max_positions_per_symbol": 1,  # FR-RISK-12
    "risk_max_positions_total": 2,  # FR-RISK-12
    "risk_margin_level_min_pct": 300.0,  # FR-RISK-13
    "risk_margin_usage_max_pct": 20.0,  # FR-RISK-13
    "risk_spread_max_points": {"XAUUSDm": 50, "EURUSDm": 20},  # FR-RISK-14
    "risk_balance_floor_usd": 10.0,  # FR-RISK-17
    "risk_ai_confidence_min_pct": 60.0,  # FR-RISK-18
    "risk_min_demo_trades_for_live": 20,  # FR-RISK-20
    "risk_max_trades_per_day": 5,  # FR-RISK-21
    # Total $ at risk across every open position at once, summed across
    # symbols (multi-instrument addon) — never above the 10% hard ceiling.
    "risk_global_open_risk_pct": 5.0,
    "risk_sl_atr_min_mult": 0.5,  # FR-RISK-04
    "risk_sl_atr_max_mult": 3.0,  # FR-RISK-05
    "live_trading_enabled": False,  # FR-RISK-20 — off until explicitly turned on
    "risk_kill_switch_locked": False,  # FR-RISK-09 — set True on trip, cleared by manual reset
    # --- Strategy (FR-STRAT): FR-STRAT-05's news agreement and FR-STRAT-10's
    # AI clamping are live as of Phase 5, fed by the news/ai apps below.
    "strategy_session_start": "14:00",  # Africa/Lagos, FR-STRAT-01
    "strategy_session_end": "18:00",  # Africa/Lagos, FR-STRAT-01
    "strategy_max_run_minutes": 60,  # FR-STRAT-01
    # Overview page toggle: bypasses FR-STRAT-01 entirely so the bot looks
    # for trades any time, for testing/demoing outside the session above
    # without changing the configured start/end times. Off by default.
    "strategy_ignore_session_window": False,
    "strategy_news_blackout_minutes_before": 30,  # FR-STRAT-02
    "strategy_news_blackout_minutes_after": 30,  # FR-STRAT-02
    "strategy_news_confidence_min_pct": 60.0,  # FR-STRAT-05
    "strategy_sltp_mode": "atr_structure",  # FR-STRAT-09: "atr_structure" or "ai_levels"
    "strategy_adx_min": 20.0,  # FR-STRAT-03
    "strategy_atr_percentile_min": 20.0,  # FR-STRAT-03
    "strategy_atr_percentile_max": 90.0,  # FR-STRAT-03
    "strategy_pullback_atr_mult": 0.3,  # FR-STRAT-06
    "strategy_rsi_overbought": 75.0,  # FR-STRAT-06
    "strategy_rsi_oversold": 25.0,  # FR-STRAT-06
    "strategy_sl_swing_buffer_atr_mult": 0.2,  # FR-STRAT-09
    "strategy_sl_min_atr_mult": 1.0,  # FR-STRAT-09
    "strategy_sl_max_atr_mult": 3.0,  # FR-STRAT-09
    "strategy_sl_fallback_atr_mult": 1.5,  # FR-STRAT-09
    "strategy_tp_reward_mult": 2.0,  # FR-STRAT-09
    "strategy_tp_min_r": 1.5,  # FR-STRAT-09
    "strategy_python_only": False,  # PA-11: trade on candles + trend + calendar, no AI
    "strategy_pa_filter_strong_day": True,  # PA-10
    "strategy_pa_filter_reversal_day": True,
    "strategy_pa_filter_sluggish_day": True,
    "strategy_pa_filter_choppy_day": True,
    "strategy_pa_strong_day_min_conf": 75.0,
    # BTC/USD is one of the few symbols that genuinely never closes; every
    # other symbol is treated as closed for the weekend regardless of the
    # session window's time-of-day (see check_strat_00_market_hours).
    "strategy_allow_btc_weekend_trading": True,
    # STRAT-JPY-01: BoJ-style intervention-risk pause for USD/JPY only
    # (see check_strat_jpy_intervention_pause / detect_jpy_intervention_move).
    "strategy_jpy_intervention_atr_mult": 2.0,
    "strategy_jpy_intervention_pause_hours": 2.0,
    # Optional, off by default: blocks an entry whose last 10 minutes (the
    # last two M5 candles) moved sharply against the direction the H1/M15
    # trend check just agreed on.
    "strategy_recent_momentum_check_enabled": False,
    "strategy_recent_momentum_atr_mult": 1.0,
    # --- Execution (FR-EXEC)
    "exec_magic_number": 20260001,  # FR-EXEC-02
    "exec_breakeven_r": 1.0,  # FR-EXEC-03
    "exec_partial_enabled": True,  # FR-EXEC-03
    "exec_partial_r": 1.0,  # FR-EXEC-03
    "exec_partial_close_pct": 50.0,  # FR-EXEC-03
    "exec_trail_start_r": 1.5,  # FR-EXEC-03
    "exec_trail_atr_mult": 1.0,  # FR-EXEC-03
    "bot_paused": False,  # FR-EXEC-05
    # --- Signals (SIG). "signals_only" is the fresh-install default
    # (SIG-02); an upgrade migration (signals/migrations) explicitly
    # overrides this to "auto" for any install that already had a
    # dashboard user, so existing auto-trading behaviour never silently
    # changes.
    "trading_mode": "signals_only",  # SIG-01/02
    "sig_min_confidence_pct": 60.0,  # SIG section 11
    "sig_expiry_minutes": 60,  # SIG-05/section 11
    "sig_max_targets": 3,  # SIG-06/07, 1-3
    "sig_target2_min_r": 1.5,  # SIG-06
    "sig_target3_min_r": 2.5,  # SIG-06
    "sig_min_net_r_after_spread": 0.5,  # SIG-06
    "sig_split_pct_1": 50.0,  # SIG-07 (re-normalized when fewer targets qualify)
    "sig_split_pct_2": 30.0,  # SIG-07
    "sig_split_pct_3": 20.0,  # SIG-07
    "sig_trail_last_part": False,  # SIG-08
    "sig_max_active": 2,  # SIG-13, max 5
    "sig_max_per_day": 6,  # SIG-13
    "sig_combined_risk_mult": 2.0,  # SIG-15: combined limit = this x the per-trade limit
    "sig_min_reward_risk_tp1": 1.0,  # SIG-06 restated for section 11's settings list
    "sig_min_reward_risk_blended": 1.5,  # section 11
    "sig_watchlist_for_low_confidence": False,  # section 11
    "sig_price_moved_atr_mult": 0.3,  # SIG-25: re-check "Take this trade" if price moved this many ATR
    "sig_stale_tp_progress_pct": 50.0,  # always-show card: stale once price covers this % of entry-to-TP1
    "sig_post_lifecycle_tracking_hours": 24.0,  # never-overwrite-signals: keep tracking this long after replace/expire
    "sig_score_ai_weight": 30.0,
    "sig_score_maths_weight": 30.0,
    "sig_score_checklist_weight": 25.0,
    "sig_score_news_weight": 15.0,
    "sig_watch_hours": 4.0,  # "Watch and tell me": how long a watch stays active before it's quietly cancelled
    # --- News exit (NX). Protects open profit from adverse news; every
    # close/SL change still goes through the normal order path (NX-06).
    "nx_enabled": True,  # NX section 9
    "nx_action": "partial_protect",  # NX-02: partial_protect / close_all / tighten / alert_only
    "nx_calendar_lead_minutes": 10,  # NX-01/04
    "nx_breaking_impact_min": 70.0,  # NX-01
    "nx_breaking_confidence_min": 65.0,  # NX-01
    "nx_sentiment_flip_points": 40.0,  # NX-01
    "nx_sentiment_flip_window_minutes": 30,  # NX-01
    "nx_min_profit_r": 0.5,  # NX-03
    # --- Alerts (SIG-28/29). Each toggle is on by default; Telegram is off
    # (needs a bot token + chat id, SIG-29).
    "sig_alert_new_signal": True,
    "sig_alert_entry_triggered": True,
    "sig_alert_tp_hit": True,
    "sig_alert_sl_moved": True,
    "sig_alert_sl_hit": True,
    "sig_alert_expired": True,
    "sig_alert_news_exit": True,
    "telegram_enabled": False,  # SIG-29
    # telegram_bot_token/telegram_chat_id are handled via
    # core/secrets_store.py (encrypted at rest), same convention as the
    # Finnhub/Gemini/Claude API keys — "" means not configured, feature
    # skips quietly.
    "telegram_bot_token": "",  # SIG-29
    "telegram_chat_id": "",  # SIG-29
    # --- News & calendar (FR-NEWS). API keys are stored encrypted — see
    # core/secrets_store.py — and default to "" (feature skips quietly,
    # per "External services" in the README, until a key is set).
    "news_finnhub_api_key": "",  # FR-NEWS-01
    "news_poll_minutes": 30,  # FR-NEWS-01 (minimum 15)
    "news_calendar_poll_hours": 24,  # FR-NEWS-02
    "news_score_half_life_hours": 2.0,  # FR-NEWS-04
    # --- AI (FR-AI)
    "ai_gemini_api_key": "",  # FR-AI-01
    "ai_gemini_model": "gemini-2.5-flash",  # FR-AI-01
    "ai_rate_limit_per_minute": 10,  # FR-AI-01
    "ai_daily_call_cap": 200,  # FR-AI-06
    "ai_briefing_interval_minutes": 30,  # FR-AI-04
    # --- Claude Code personal mode (CC-01..08) — a signed-in claude.ai
    # login, not an API key; hidden entirely in customer builds (CC-14,
    # core/build_flavor.py). The skill text itself lives under its own
    # key, ai_claude_skill_text (ai/skill_manager.py), empty by default.
    "ai_claude_code_enabled": False,  # CC-01
    "ai_claude_code_method": "cli",  # CC-02: "cli" or "sdk"
    "ai_claude_code_model": "sonnet",  # CC-02
    "ai_claude_code_timeout_seconds": 120,  # CC-02
    "ai_claude_skill_text": "",  # CC-06/08: "" = use the default template
    # --- CC-09..13: task routing, the Claude API (key-based) provider,
    # its monthly budget, and the optional web-search news cross-check.
    # ai_claude_api_key is handled via core/secrets_store.py (encrypted at
    # rest), like the Finnhub/Gemini keys — the default here is just "",
    # the same convention those two already use.
    "ai_claude_api_key": "",
    "ai_route_news_tagging": "gemini",  # CC-09: gemini / claude_api
    "ai_route_trade_decision": "claude_code",  # CC-09: claude_code / claude_api / gemini
    "ai_route_briefing": "claude_code",  # CC-09: claude_code / claude_api
    "ai_route_risk_view": "claude_code",  # CC-09: claude_code / claude_api / gemini
    "ai_claude_api_model_sonnet": "claude-sonnet-4-5",
    "ai_claude_api_model_haiku": "claude-haiku-4-5",
    "ai_claude_api_rate_limit_per_minute": 10,
    "ai_claude_api_monthly_budget_usd": 4.0,  # CC-11, not a daily cap
    # $/million-token estimate rates, so the cost figure stays honest as
    # Anthropic's published pricing changes — check your invoice, not this.
    "ai_claude_api_input_price_per_mtok": 3.0,
    "ai_claude_api_output_price_per_mtok": 15.0,
    "ai_news_web_search_enabled": False,  # CC-12, off by default
    "ai_news_web_search_min_impact": 70,  # CC-12
    "ai_news_web_search_daily_cap": 8,  # CC-12, shared across headlines + briefings
    # --- Trade impact analysis (FR-ANL)
    "fx_usd_ngn_rate": 1500.0,  # manual rate — no live FX feed in this app
    "analysis_history_months": 3,  # FR-ANL-03: months of M15 history to simulate
    "analysis_stats_refresh_hours": 24,  # FR-ANL-03
    "analysis_reward_risk_default": 2.0,  # matches strategy_tp_reward_mult
    # --- Backtester (FR-EXEC-07)
    "backtest_spread_points": {"XAUUSDm": 30, "EURUSDm": 15},
    "backtest_commission_per_lot": 7.0,  # round-turn $ per 1.0 lot
    # --- Setup wizard & notifications (FR-SET-02, FR-DASH-19)
    "setup_wizard_completed": False,
    "notifications_sound_enabled": True,
    "notifications_desktop_enabled": True,
    # --- Packaging (FR-PKG-08). Empty by default — "Check for updates"
    # quietly does nothing until you point this at a JSON manifest you
    # control, e.g. {"version": "0.9.0", "notes": "...", "url": "..."}.
    "update_check_url": "",
    "launch_on_windows_startup": False,  # FR-PKG-05, off by default
}
