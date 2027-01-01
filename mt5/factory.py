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

    if sys.platform == "win32":
        from mt5.real_client import RealMT5Client

        return RealMT5Client()
    if sys.platform == "darwin":
        # SETUP-01: EABridgeClient has since been live-verified end to
        # end against a real terminal (order_send/order_modify/
        # position_close all live-verified — see mt5/eabridge/README.md's
        # parity table), so "auto" now picks it on Mac too, matching
        # Windows — but only once a real Mac MT5 install is actually
        # found on this machine (core.mt5_detect.find_macos_wine_data_folder).
        # Without that check, "auto" on a brand-new Mac with no MT5 at
        # all would try the bridge, block ~20s waiting for an EA that
        # will never connect, and fail to start the bot engine at all —
        # exactly the zero-setup promise (SETUP-08) this is not allowed
        # to break. run_bot._connect_client adds one more layer on top:
        # if even a detected install's bridge doesn't actually connect
        # yet (EA not attached/compiled), "auto" falls back to the
        # simulator for that run rather than refusing to start.
        from core.mt5_detect import find_macos_wine_data_folder
        from mt5.eabridge_client import EABridgeClient

        if find_macos_wine_data_folder() is not None:
            return EABridgeClient()
        return MockMT5Client()
    return MockMT5Client()
