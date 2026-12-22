import pytest

from core.models import AuditLog, BrokerAccount
from core.settings_store import get_setting
from execution.accounts import (
    check_account_connection,
    get_account_password,
    get_active_account,
    set_account_password,
    switch_active_account,
)
from mt5.mock_client import MockMT5Client

pytestmark = pytest.mark.django_db


def make_account(nickname="Demo", login=12345, password="correct-pass", **overrides):
    account = BrokerAccount(nickname=nickname, login=login, server="GoldBot-Demo", **overrides)
    set_account_password(account, password)
    account.save()
    return account


def test_password_round_trips_through_encryption():
    account = make_account(password="s3cret!")
    assert account.password_encrypted != "s3cret!"
    assert get_account_password(account) == "s3cret!"


def test_check_account_connection_succeeds_and_records_details():
    client = MockMT5Client()
    account = make_account()

    ok = check_account_connection(client, account)

    assert ok is True
    account.refresh_from_db()
    assert account.last_test_ok is True
    assert account.last_balance == 33.0
    assert account.last_currency == "USD"
    assert account.last_leverage == 500
    assert not client.is_connected()  # left disconnected — nothing was active before
    assert AuditLog.objects.filter(action="account_tested").exists()


def test_check_account_connection_records_failure():
    client = MockMT5Client()
    account = make_account(password="")  # mock rejects an empty password

    ok = check_account_connection(client, account)

    assert ok is False
    account.refresh_from_db()
    assert account.last_test_ok is False
    assert "password" in account.last_test_detail.lower()


def test_testing_one_account_restores_the_previously_active_one():
    client = MockMT5Client()
    active = make_account(nickname="Active", login=1, password="active-pass")
    switch_active_account(client, active)
    assert client.is_connected()

    candidate = make_account(nickname="Candidate", login=2, password="candidate-pass")
    check_account_connection(client, candidate)

    # Back on the account that was active before the test started.
    assert client.is_connected()
    info = client.account_info()
    assert info.login == 1


def test_switch_active_account_marks_exactly_one_account_active():
    client = MockMT5Client()
    first = make_account(nickname="First", login=1)
    second = make_account(nickname="Second", login=2)

    assert switch_active_account(client, first) is True
    assert get_active_account().pk == first.pk

    assert switch_active_account(client, second) is True
    first.refresh_from_db()
    second.refresh_from_db()
    assert not first.is_active
    assert second.is_active
    assert get_active_account().pk == second.pk


def test_switch_active_account_leaves_active_flag_alone_on_failure():
    client = MockMT5Client()
    good = make_account(nickname="Good", login=1)
    switch_active_account(client, good)

    bad = make_account(nickname="Bad", login=2, password="")
    ok = switch_active_account(client, bad)

    assert ok is False
    bad.refresh_from_db()
    assert not bad.is_active
    good.refresh_from_db()
    assert good.is_active


def test_switch_active_account_reconnects_previous_on_failure():
    client = MockMT5Client()
    good = make_account(nickname="Good", login=1)
    switch_active_account(client, good)

    bad = make_account(nickname="Bad", login=2, password="")
    switch_active_account(client, bad)

    assert client.is_connected()
    assert client.account_info().login == 1
    assert get_setting("bot_paused") is False


def test_switch_active_account_resumes_the_bot():
    client = MockMT5Client()
    account = make_account()
    switch_active_account(client, account)
    assert get_setting("bot_paused") is False
