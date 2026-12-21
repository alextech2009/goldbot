import pytest

from core.auth import is_locked_out, record_login_attempt


@pytest.mark.django_db
def test_no_attempts_not_locked_out():
    locked, _ = is_locked_out("trader")
    assert locked is False


@pytest.mark.django_db
def test_five_failures_lock_out():
    for _ in range(5):
        record_login_attempt("trader", successful=False)
    locked, remaining = is_locked_out("trader")
    assert locked is True
    assert remaining > 0


@pytest.mark.django_db
def test_four_failures_do_not_lock_out():
    for _ in range(4):
        record_login_attempt("trader", successful=False)
    locked, _ = is_locked_out("trader")
    assert locked is False


@pytest.mark.django_db
def test_success_resets_the_streak():
    for _ in range(4):
        record_login_attempt("trader", successful=False)
    record_login_attempt("trader", successful=True)
    record_login_attempt("trader", successful=False)
    locked, _ = is_locked_out("trader")
    assert locked is False
