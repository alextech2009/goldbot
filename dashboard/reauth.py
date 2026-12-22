"""NFR-SEC-03: re-authentication for sensitive actions (enable live
trading, reset the kill switch, change API keys, delete a broker account,
restore a backup). A plain "re-enter your password" field on the same
form, checked against the logged-in user — simplest thing that satisfies
the requirement without a separate confirmation page/flow per action.
"""

from django.contrib.auth import authenticate


def password_confirmed(request) -> bool:
    password = request.POST.get("confirm_password", "")
    if not password:
        return False
    return authenticate(request, username=request.user.get_username(), password=password) is not None
