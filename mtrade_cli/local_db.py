"""Local watchlist database stored in the project data/ directory."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

from .config import DATA_DIR
from .quotes import parse_symbol
from .watchlist import Watchlist

DEFAULT_DB_PATH = DATA_DIR / "watchlist.db"
DEFAULT_WATCHLIST_NAME = "Default"


def get_db_path(custom: str | None = None) -> Path:
    if custom:
        return Path(custom).expanduser()
    env_path = os.environ.get("MTRADE_CLI_DB")
    if env_path:
        return Path(env_path).expanduser()
    return DEFAULT_DB_PATH


def init_db(db_path: str | Path | None = None) -> Path:
    path = get_db_path(str(db_path) if db_path else None)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS watchlists (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );
            CREATE TABLE IF NOT EXISTS symbols (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                watchlist_id INTEGER NOT NULL,
                exchange TEXT NOT NULL,
                symbol TEXT NOT NULL,
                added_at TEXT NOT NULL DEFAULT (datetime('now')),
                UNIQUE(watchlist_id, exchange, symbol),
                FOREIGN KEY (watchlist_id) REFERENCES watchlists(id) ON DELETE CASCADE
            );
            """
        )
        conn.execute(
            "INSERT OR IGNORE INTO watchlists (name) VALUES (?)",
            (DEFAULT_WATCHLIST_NAME,),
        )
        conn.commit()
    finally:
        conn.close()
    return path


def load_watchlists(db_path: str | Path | None = None) -> list[Watchlist]:
    path = get_db_path(str(db_path) if db_path else None)
    if not path.is_file():
        return []

    conn = sqlite3.connect(path)
    try:
        rows = conn.execute(
            """
            SELECT w.name, s.exchange, s.symbol
            FROM watchlists w
            LEFT JOIN symbols s ON s.watchlist_id = w.id
            ORDER BY w.id, s.id
            """
        ).fetchall()
        grouped: dict[str, list[tuple[str, str]]] = {}
        for name, exchange, symbol in rows:
            if exchange and symbol:
                grouped.setdefault(name, []).append((exchange.upper(), symbol.upper()))
        return [Watchlist(name=name, symbols=symbols) for name, symbols in grouped.items() if symbols]
    finally:
        conn.close()


def list_all_symbols(
    db_path: str | Path | None = None,
    watchlist: str | None = None,
) -> list[tuple[str, str, str]]:
    path = get_db_path(str(db_path) if db_path else None)
    if not path.is_file():
        return []

    conn = sqlite3.connect(path)
    try:
        if watchlist:
            rows = conn.execute(
                """
                SELECT w.name, s.exchange, s.symbol
                FROM watchlists w
                JOIN symbols s ON s.watchlist_id = w.id
                WHERE w.name = ?
                ORDER BY s.id
                """,
                (watchlist,),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT w.name, s.exchange, s.symbol
                FROM watchlists w
                JOIN symbols s ON s.watchlist_id = w.id
                ORDER BY w.id, s.id
                """
            ).fetchall()
        return [(name, exchange.upper(), symbol.upper()) for name, exchange, symbol in rows]
    finally:
        conn.close()


def _watchlist_id(conn: sqlite3.Connection, name: str) -> int:
    row = conn.execute("SELECT id FROM watchlists WHERE name = ?", (name,)).fetchone()
    if row:
        return int(row[0])
    conn.execute("INSERT INTO watchlists (name) VALUES (?)", (name,))
    return int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])


def add_symbol(
    exchange: str,
    symbol: str,
    *,
    watchlist: str = DEFAULT_WATCHLIST_NAME,
    db_path: str | Path | None = None,
) -> bool:
    path = init_db(db_path)
    conn = sqlite3.connect(path)
    try:
        wl_id = _watchlist_id(conn, watchlist)
        conn.execute(
            "INSERT INTO symbols (watchlist_id, exchange, symbol) VALUES (?, ?, ?)",
            (wl_id, exchange.upper(), symbol.upper()),
        )
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False
    finally:
        conn.close()


def remove_symbol(
    exchange: str,
    symbol: str,
    *,
    watchlist: str = DEFAULT_WATCHLIST_NAME,
    db_path: str | Path | None = None,
) -> bool:
    path = get_db_path(str(db_path) if db_path else None)
    if not path.is_file():
        return False

    conn = sqlite3.connect(path)
    try:
        cur = conn.execute(
            """
            DELETE FROM symbols
            WHERE watchlist_id = (SELECT id FROM watchlists WHERE name = ?)
              AND exchange = ? AND symbol = ?
            """,
            (watchlist, exchange.upper(), symbol.upper()),
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()
