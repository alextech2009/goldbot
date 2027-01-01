from signals.scoring import overall_score


def test_overall_score_weighted_average_of_all_four():
    score = overall_score(
        ai_pct=80.0, maths_pct=60.0, checklist_pct=100.0, news_pct=50.0,
        weights={
            "sig_score_ai_weight": 30.0, "sig_score_maths_weight": 30.0,
            "sig_score_checklist_weight": 25.0, "sig_score_news_weight": 15.0,
        },
    )
    expected = (80.0 * 30 + 60.0 * 30 + 100.0 * 25 + 50.0 * 15) / 100.0
    assert score == expected


def test_overall_score_excludes_and_renormalizes_missing_scores():
    # No AI opinion and no history yet — only checklist and news available.
    score = overall_score(
        ai_pct=None, maths_pct=None, checklist_pct=100.0, news_pct=50.0,
        weights={
            "sig_score_ai_weight": 30.0, "sig_score_maths_weight": 30.0,
            "sig_score_checklist_weight": 25.0, "sig_score_news_weight": 15.0,
        },
    )
    expected = (100.0 * 25 + 50.0 * 15) / (25 + 15)
    assert score == expected


def test_overall_score_none_when_nothing_is_available():
    score = overall_score(
        ai_pct=None, maths_pct=None, checklist_pct=None, news_pct=None,
        weights={
            "sig_score_ai_weight": 30.0, "sig_score_maths_weight": 30.0,
            "sig_score_checklist_weight": 25.0, "sig_score_news_weight": 15.0,
        },
    )
    assert score is None


def test_overall_score_ignores_a_zero_or_negative_weight():
    score = overall_score(
        ai_pct=80.0, maths_pct=60.0, checklist_pct=100.0, news_pct=50.0,
        weights={
            "sig_score_ai_weight": 0.0, "sig_score_maths_weight": 30.0,
            "sig_score_checklist_weight": 25.0, "sig_score_news_weight": 15.0,
        },
    )
    expected = (60.0 * 30 + 100.0 * 25 + 50.0 * 15) / (30 + 25 + 15)
    assert score == expected
