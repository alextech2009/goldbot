"""Self-contained Mac/EA-bridge transport: no imports from the rest of GoldBot.

See README.md in this package for the wire protocol and the parity table
against the official MetaTrader5 Python package. mt5/eabridge_client.py (one
level up, outside this package) is the only thing that wires this transport
into the app's own MT5Client interface.
"""
