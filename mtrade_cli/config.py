"""MubasherTrade Pro Egypt connection constants (from installer configs)."""

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"

TRADE_SERVERS = [
    ("egtrs1.mubashertrade.com", 9996),
    ("egtrs2.mubashertrade.com", 9996),
    ("egtrs3.mubashertrade.com", 9996),
]

CHANNEL_ID = 33
JSON_VERSION = "DFN_JSON_3.0"
CLIENT_VERSION = "11.2221.0.15"
LANGUAGE_ID = "EN"

AUTH_VERSION = 100
PRODUCT_TYPE = 18
PRODUCT_SUBTYPE = 1
SSO_ENABLED = 1
COMPRESSION_SUPPORTED = 1

PRICE_PASSWORD = "******"  # hardcoded in PriceServerEndPoint.cs

DEFAULT_EXCHANGE = "CASE"
