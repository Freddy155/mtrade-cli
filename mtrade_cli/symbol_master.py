"""Symbol name lookup from exchange master files."""

from __future__ import annotations

import json
from pathlib import Path

import requests

from .config import DATA_DIR
from .mix import pipe_data_rows, pipe_header_fields, zip_pipe_row
from .quotes import quote_key, resolve_name

CACHE_DIR = DATA_DIR


def parse_symbol_names(master_json: dict) -> dict[str, str]:
    """Map EXCHANGE~SYMBOL keys to display names from TD master data."""
    root = master_json.get("DAT", master_json)
    if not isinstance(root, dict):
        return {}

    header = pipe_header_fields(root, "TD")
    if not header:
        return {}

    names: dict[str, str] = {}
    for row in pipe_data_rows(root, "TD"):
        fields = zip_pipe_row(header, row)
        exchange = fields.get("EXCHANGE", "").strip()
        symbol = fields.get("SYMBOL", "").strip()
        if not exchange or not symbol:
            continue
        name = resolve_name(
            fields,
            "SHRT_DSC",
            "SYMBOL_DESCRIPTION",
            fallback=symbol,
        )
        names[quote_key(exchange, symbol)] = name
    return names


def cache_path(exchange: str) -> Path:
    return CACHE_DIR / f"symbol_master_{exchange.upper()}.json"


def load_symbol_names(exchange: str, feed, *, use_cache: bool = True) -> dict[str, str]:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = cache_path(exchange)

    try:
        master = feed.fetch_symbol_master(exchange)
        path.write_text(json.dumps(master), encoding="utf-8")
        return parse_symbol_names(master)
    except (OSError, RuntimeError, ValueError, json.JSONDecodeError, requests.RequestException):
        if use_cache and path.is_file():
            try:
                master = json.loads(path.read_text(encoding="utf-8"))
                return parse_symbol_names(master)
            except (OSError, json.JSONDecodeError):
                pass
    return {}


def lookup_name(names: dict[str, str], exchange: str, symbol: str) -> str:
    return names.get(quote_key(exchange, symbol), symbol)
