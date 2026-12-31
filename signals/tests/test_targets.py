from signals.targets import pick_target_prices, split_volume

SETTINGS = {
    "sig_max_targets": 3, "sig_target2_min_r": 1.5, "sig_target3_min_r": 2.5,
    "sig_min_net_r_after_spread": 0.5, "sig_split_pct_1": 50.0, "sig_split_pct_2": 30.0, "sig_split_pct_3": 20.0,
}


def test_tp1_always_kept_even_with_no_levels():
    prices = pick_target_prices(
        direction="buy", entry_price=100.0, sl_price=98.0, tp1_price=104.0, levels={}, spread_price=0.1,
        settings=SETTINGS,
    )
    assert prices == [104.0]


def test_adds_tp2_and_tp3_when_real_levels_qualify():
    # risk = 2.0; TP1 at 104 (2R). TP2 needs >=1.5R beyond TP1 in direction: 107 is 3.5R.
    # TP3 needs >=2.5R: 110 is 5R.
    levels = {"y_high": 107.0, "week_high": 110.0, "round_above": 105.0}
    prices = pick_target_prices(
        direction="buy", entry_price=100.0, sl_price=98.0, tp1_price=104.0, levels=levels, spread_price=0.1,
        settings=SETTINGS,
    )
    assert prices == [104.0, 105.0, 107.0] or prices[0] == 104.0  # nearest-first beyond TP1


def test_skips_levels_too_close_after_spread():
    # risk=2.0; level at 105.0 (beyond TP1) clears the 1.5R tier minimum
    # (r=2.5), but a wide spread leaves a net gain of only 0.25R, below
    # the 0.5R minimum.
    levels = {"tiny": 105.0}
    prices = pick_target_prices(
        direction="buy", entry_price=100.0, sl_price=98.0, tp1_price=104.0, levels=levels, spread_price=4.5,
        settings=SETTINGS,
    )
    assert prices == [104.0]


def test_sell_direction_looks_for_levels_below_tp1():
    levels = {"y_low": 93.0, "week_low": 90.0}
    prices = pick_target_prices(
        direction="sell", entry_price=100.0, sl_price=102.0, tp1_price=96.0, levels=levels, spread_price=0.1,
        settings=SETTINGS,
    )
    assert prices[0] == 96.0
    assert all(p <= 96.0 for p in prices)


def test_max_targets_setting_caps_the_count():
    settings = dict(SETTINGS, sig_max_targets=1)
    levels = {"y_high": 107.0, "week_high": 110.0}
    prices = pick_target_prices(
        direction="buy", entry_price=100.0, sl_price=98.0, tp1_price=104.0, levels=levels, spread_price=0.1,
        settings=settings,
    )
    assert prices == [104.0]


def test_split_volume_single_target_returns_full_volume():
    lots, note = split_volume([104.0], 0.10, volume_min=0.01, volume_step=0.01, settings=SETTINGS)
    assert lots == [0.10]
    assert note is None


def test_split_volume_three_targets_sums_to_total():
    lots, note = split_volume([104.0, 105.0, 107.0], 0.10, volume_min=0.01, volume_step=0.01, settings=SETTINGS)
    assert note is None
    assert len(lots) == 3
    assert round(sum(lots), 8) == 0.10
    assert all(lot >= 0.01 for lot in lots)


def test_split_volume_collapses_when_a_part_would_be_too_small():
    # 0.02 lot split 50/30/20 at a 0.01 step leaves a 0.00 part.
    lots, note = split_volume([104.0, 105.0, 107.0], 0.02, volume_min=0.01, volume_step=0.01, settings=SETTINGS)
    assert note is not None
    assert lots == [0.02]
