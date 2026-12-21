from django.contrib.auth.forms import AuthenticationForm
from django.core.exceptions import ValidationError

from core.auth import is_locked_out


class LockoutAwareAuthenticationForm(AuthenticationForm):
    def clean(self):
        username = self.cleaned_data.get("username")
        if username:
            locked, retry_seconds = is_locked_out(username)
            if locked:
                minutes = max(1, retry_seconds // 60)
                raise ValidationError(
                    "Too many failed sign-ins. Try again in about %(minutes)d minute(s).",
                    code="locked_out",
                    params={"minutes": minutes},
                )
        return super().clean()
