"""Screenshot-fixes round items 3 and 8: price rounded to a symbol's own
tick size, and ordinal suffixes ("2nd", not "2th").
"""

from core.formatting import format_money, ordinal, round_to_tick


def test_ordinal_covers_the_teens_exception():
    assert ordinal(1) == "1st"
    assert ordinal(2) == "2nd"
    assert ordinal(3) == "3rd"
    assert ordinal(4) == "4th"
    assert ordinal(11) == "11th"
    assert ordinal(12) == "12th"
    assert ordinal(13) == "13th"
    assert ordinal(21) == "21st"
    assert ordinal(22) == "22nd"
    assert ordinal(23) == "23rd"
    assert ordinal(100) == "100th"
    assert ordinal(111) == "111th"


def test_round_to_tick_matches_btc_point():
    assert round_to_tick(47215.10294, 0.01) == 47215.10


def test_round_to_tick_matches_five_digit_fx_point():
    assert round_to_tick(1.049951, 0.00001) == 1.04995


def test_round_to_tick_rounds_half_up():
    assert round_to_tick(47215.105, 0.01) == 47215.11


def test_round_to_tick_with_no_point_returns_the_price_unchanged():
    assert round_to_tick(47215.10294, 0.0) == 47215.10294


def test_format_money_puts_the_minus_before_the_dollar_sign():
    assert format_money(-0.70) == "-$0.70"


def test_format_money_is_explicitly_signed_for_a_gain():
    assert format_money(0.70) == "+$0.70"


def test_format_money_treats_zero_as_a_gain():
    assert format_money(0.0) == "+$0.00"
