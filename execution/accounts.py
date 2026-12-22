"""FR-SET-03/04: multiple saved MT5 accounts, only one of them active.

The real MetaTrader5 package is a single process-wide connection (there is
no way to hold two independent sessions open at once — see
mt5/real_client.py), so testing a candidate account's credentials or
switching to a new active one both have to go through the one mt5_client
instance run_bot already owns: disconnect, try the new credentials,
reconnect to whatever was active before if anything goes wrong. This is
exactly the "safely pauses the bot, reconnects, then resumes" behaviour
FR-SET-03 asks for, applied to Test connection too since the constraint is
the same.
"""

from django.utils import timezone

from core.crypto import decrypt, encrypt
from core.models import AuditLog, BrokerAccount
from core.notifications import notify
from core.settings_store import set_setting
from execution.controls import set_bot_paused
from mt5.client import MT5ClientError


def get_active_account() -> BrokerAccount | None:
    return BrokerAccount.objects.filter(is_active=True).first()


def set_account_password(account: BrokerAccount, plain_password: str) -> None:
    account.password_encrypted = encrypt(plain_password) if plain_password else ""


def get_account_password(account: BrokerAccount) -> str:
    if not account.password_encrypted:
        return ""
    return decrypt(account.password_encrypted)


def _connect(mt5_client, account: BrokerAccount) -> None:
    mt5_client.connect(
        login=account.login, password=get_account_password(account),
        server=account.server, terminal_path=account.terminal_path or None,
    )


def check_account_connection(mt5_client, account: BrokerAccount, *, now=None, user=None) -> bool:
    """FR-SET-02 step 3 / FR-SET-03's Test connection button. Pauses the
    bot, swaps the live connection for the candidate account just long
    enough to read account_info(), then restores whatever was connected
    before — successful or not.
    """
    now = now or timezone.now()
    was_paused = mt5_client.is_connected()
    previously_active = get_active_account()
    set_bot_paused(True, user=user)

    try:
        if mt5_client.is_connected():
            mt5_client.disconnect()
        _connect(mt5_client, account)
        info = mt5_client.account_info()
        account.last_test_ok = True
        account.last_test_detail = "Connected OK."
        account.last_balance = info.balance
        account.last_currency = info.currency
        account.last_leverage = info.leverage
        account.is_demo = info.is_demo
        ok = True
    except MT5ClientError as exc:
        account.last_test_ok = False
        account.last_test_detail = str(exc)
        ok = False
    finally:
        account.last_test_at = now
        account.save(update_fields=[
            "last_test_ok", "last_test_detail", "last_test_at",
            "last_balance", "last_currency", "last_leverage", "is_demo",
        ])
        mt5_client.disconnect()
        if previously_active is not None:
            try:
                _connect(mt5_client, previously_active)
            except MT5ClientError:
                pass
        if not was_paused:
            set_bot_paused(False, user=user)

    AuditLog.objects.create(
        user=user, action="account_tested",
        detail=f"{account.nickname}: {account.last_test_detail}",
    )
    return ok


def switch_active_account(mt5_client, account: BrokerAccount, *, user=None) -> bool:
    """FR-SET-03's Set as active: pause, disconnect, connect the new
    account, and only mark it active once that connection actually
    succeeds — a broken account is never left as the one run_bot will try
    on its next restart. On failure, reconnects to whatever was active
    before rather than leaving the bot with no connection at all.
    """
    previously_active = get_active_account()
    set_bot_paused(True, user=user)
    try:
        if mt5_client.is_connected():
            mt5_client.disconnect()
        _connect(mt5_client, account)
        info = mt5_client.account_info()
    except MT5ClientError as exc:
        account.last_test_ok = False
        account.last_test_detail = str(exc)
        account.last_test_at = timezone.now()
        account.save(update_fields=["last_test_ok", "last_test_detail", "last_test_at"])
        AuditLog.objects.create(user=user, action="account_switch_failed", detail=f"{account.nickname}: {exc}")
        notify("disconnected", f"Could not switch to {account.nickname}: {exc}")
        restored = False
        if previously_active is not None and previously_active.pk != account.pk:
            try:
                _connect(mt5_client, previously_active)
                restored = True
            except MT5ClientError:
                pass
        set_bot_paused(not restored, user=user)
        return False

    BrokerAccount.objects.exclude(pk=account.pk).update(is_active=False)
    account.is_active = True
    account.last_test_ok = True
    account.last_test_detail = "Connected OK."
    account.last_test_at = timezone.now()
    account.last_balance = info.balance
    account.last_currency = info.currency
    account.last_leverage = info.leverage
    account.is_demo = info.is_demo
    account.save()

    AuditLog.objects.create(user=user, action="account_switched", detail=f"Now active: {account.nickname}")
    set_bot_paused(False, user=user)
    return True
