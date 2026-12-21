"""Picks the real or mock MT5 client (NFR-MNT-02, section 1.3)."""

import sys

from django.conf import settings

from mt5.client import MT5Client
from mt5.mock_client import MockMT5Client


def get_client() -> MT5Client:
    if sys.platform == "win32" and not getattr(settings, "GOLDBOT_FORCE_MOCK_MT5", False):
        from mt5.real_client import RealMT5Client

        return RealMT5Client()
    return MockMT5Client()
