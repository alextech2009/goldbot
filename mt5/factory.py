"""Picks the MT5 client backend (NFR-MNT-02, section 1.3; MAC-01's adapter
selection): the real package on Windows, the EA bridge on Mac, or the
simulator — driven by the `mt5_adapter` setting (default "auto").
"""

import sys

from django.conf import settings

from core.settings_store import get_setting
from mt5.client import MT5Client
from mt5.mock_client import MockMT5Client


def get_client() -> MT5Client:
    if getattr(settings, "GOLDBOT_FORCE_MOCK_MT5", False):
        return MockMT5Client()

    adapter = get_setting("mt5_adapter")
    if adapter == "mock":
        return MockMT5Client()
    if adapter == "windows_native":
        from mt5.real_client import RealMT5Client

        return RealMT5Client()
    if adapter == "eabridge":
        from mt5.eabridge_client import EABridgeClient

        return EABridgeClient()

    # "auto" stays on the mock on macOS even though EABridgeClient now
    # exists: it still needs live verification against a real MT5
    # terminal + EA before it becomes the automatic choice. Until then,
    # a Mac user opts in explicitly via the "eabridge" setting.
    if sys.platform == "win32":
        from mt5.real_client import RealMT5Client

        return RealMT5Client()
    return MockMT5Client()
