"""Watchlist loading from local UserData.db or price master files."""

from __future__ import annotations

import glob
import os
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from .mix import pipe_data_rows, pipe_header_fields, zip_pipe_row
from .quotes import parse_symbol


@dataclass
class Watchlist:
    name: str
    symbols: list[tuple[str, str]]  # (exchange, symbol)


def load_from_sqlite(db_path: str) -> list[Watchlist]:
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.execute(
            "SELECT WLNAME, SYMBOLS FROM USER_WATCH_LIST ORDER BY WID"
        )
        watchlists: list[Watchlist] = []
        for name, symbols_csv in cur.fetchall():
            symbols: list[tuple[str, str]] = []
            if symbols_csv:
                for key in symbols_csv.split(","):
                    parsed = parse_symbol(key.strip(), strict=False)
                    if parsed:
                        symbols.append(parsed)
            if symbols:
                watchlists.append(Watchlist(name=name, symbols=symbols))
        return watchlists
    finally:
        conn.close()


def find_userdata_db(user_id: str, explicit: str | None = None) -> str | None:
    if explicit and os.path.isfile(explicit):
        return explicit

    env_path = os.environ.get("MTRADE_CLI_USERDATA_DB")
    if env_path and os.path.isfile(env_path):
        return env_path

    candidates = [
        Path.home()
        / "Library/Application Support/MubasherTrade/PRO Egypt/UserData"
        / user_id
        / "UserData.db",
        Path.home()
        / "Library/Application Support/MubasherTrade/PRO Egypt/UserData"
        / user_id
        / "UserData.sqlite",
    ]
    wine_glob = str(
        Path.home() / ".wine/drive_c/users/*/AppData/Roaming/MubasherTrade/PRO Egypt/UserData" / user_id / "UserData.db"
    )
    candidates.extend(Path(p) for p in glob.glob(wine_glob))

    for path in candidates:
        if path.is_file():
            return str(path)
    return None


def parse_master_watchlists(master_json: dict, exchange: str) -> list[Watchlist]:
    """Extract WLD/WLTD watchlist definitions from symbol master JSON."""
    dat = master_json.get("DAT", master_json)
    if isinstance(dat, dict) and "DAT" in dat:
        dat = dat["DAT"]

    wld_header = pipe_header_fields(dat, "WLD")
    wld_rows = pipe_data_rows(dat, "WLD")
    names: dict[str, str] = {}
    for row in wld_rows:
        fields = zip_pipe_row(wld_header, row)
        wl_id = fields.get("ID", "")
        desc = fields.get("DESC", fields.get("DES", wl_id))
        if wl_id:
            names[wl_id] = desc or wl_id

    wltd_header = pipe_header_fields(dat, "WLTD")
    wltd_rows = pipe_data_rows(dat, "WLTD")
    grouped: dict[str, list[tuple[str, str]]] = {}
    for row in wltd_rows:
        fields = zip_pipe_row(wltd_header, row)
        wl_id = fields.get("ID", "")
        tickers = fields.get("TKR_LST", "")
        if not wl_id or wl_id not in names:
            continue
        symbols: list[tuple[str, str]] = []
        for key in tickers.split(","):
            parsed = parse_symbol(key.strip(), strict=False)
            if parsed:
                symbols.append(parsed)
            elif key.strip():
                symbols.append((exchange, key.strip()))
        if symbols:
            grouped.setdefault(names[wl_id], []).extend(symbols)

    return [Watchlist(name=name, symbols=syms) for name, syms in grouped.items()]
