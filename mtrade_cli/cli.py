"""mtrade-cli command-line interface."""

from __future__ import annotations

import argparse
import logging
import ssl
import sys

from .credentials import load_credentials
from .formatting import APP_NAME, fmt_sensitive, mask_path
from .local_db import (
    DEFAULT_WATCHLIST_NAME,
    add_symbol,
    init_db,
    list_all_symbols,
    load_watchlists,
    remove_symbol,
)
from .log import setup_logging
from .price_client import PriceFeed, parse_default_exchange, parse_svr_inf
from .quotes import parse_symbol, quote_key
from .symbol_master import load_symbol_names
from .trade_client import TradeClient
from .tui import WatchlistTUI
from .util import chain_callback
from .watchlist import find_userdata_db, load_from_sqlite, parse_master_watchlists
from .ws_server import WsQuoteServer

logger = logging.getLogger(__name__)

_LOGIN_ERRORS = (OSError, ssl.SSLError, RuntimeError, PermissionError, ValueError, ConnectionError)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mtrade-cli", description=APP_NAME)
    parser.add_argument("--db", help="Watchlist database (default: data/watchlist.db)")
    parser.add_argument("--credentials", help="Credentials file (default: data/credentials.json)")
    parser.add_argument("-v", "--verbose", action="store_true", help="Show debug logs")
    sub = parser.add_subparsers(dest="command")

    stream = sub.add_parser("stream", help="Login and stream quotes")
    _add_stream_args(stream)

    wl = sub.add_parser("watchlist", help="Manage local watchlist")
    wl_sub = wl.add_subparsers(dest="wl_command", required=True)
    wl_add = wl_sub.add_parser("add")
    wl_add.add_argument("symbol")
    wl_add.add_argument("-w", "--watchlist", default=DEFAULT_WATCHLIST_NAME)
    wl_add.add_argument("-e", "--exchange", default="CASE")
    wl_remove = wl_sub.add_parser("remove")
    wl_remove.add_argument("symbol")
    wl_remove.add_argument("-w", "--watchlist", default=DEFAULT_WATCHLIST_NAME)
    wl_remove.add_argument("-e", "--exchange", default="CASE")
    wl_list = wl_sub.add_parser("list")
    wl_list.add_argument("-w", "--watchlist")
    return parser


def _add_stream_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("-w", "--watchlist")
    parser.add_argument("--userdata-db")
    parser.add_argument("--list-watchlists", action="store_true")
    parser.add_argument("--exchange", default="CASE")
    parser.add_argument("--fetch-server-watchlists", action="store_true")
    parser.add_argument("--ws", action="store_true", help="WebSocket on 127.0.0.1:8765")
    parser.add_argument("--ws-host", default="127.0.0.1")
    parser.add_argument("--ws-port", type=int, default=8765)


def main(argv: list[str] | None = None) -> int:
    argv = list(argv if argv is not None else sys.argv[1:])
    if not argv or argv[0] not in ("stream", "watchlist"):
        argv = ["stream", *argv]

    args = build_parser().parse_args(argv)
    setup_logging(args.verbose)
    if args.command == "watchlist":
        return watchlist_main(args)
    return stream_main(args)


def watchlist_main(args: argparse.Namespace) -> int:
    db_path = init_db(args.db)
    if args.wl_command == "add":
        try:
            exchange, symbol = parse_symbol(args.symbol, args.exchange)
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
        key = quote_key(exchange, symbol)
        if add_symbol(exchange, symbol, watchlist=args.watchlist, db_path=db_path):
            print(f"added {key}")
            return 0
        print(f"{key} already in list", file=sys.stderr)
        return 1

    if args.wl_command == "remove":
        try:
            exchange, symbol = parse_symbol(args.symbol, args.exchange)
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
        key = quote_key(exchange, symbol)
        if remove_symbol(exchange, symbol, watchlist=args.watchlist, db_path=db_path):
            print(f"removed {key}")
            return 0
        print(f"{key} not found", file=sys.stderr)
        return 1

    rows = list_all_symbols(db_path, args.watchlist)
    if not rows:
        print("no symbols — try: python -m mtrade_cli watchlist add CASE~COMI")
        return 0

    current: str | None = None
    for wl_name, exchange, symbol in rows:
        if wl_name != current:
            current = wl_name
            print(f"[{wl_name}]")
        print(f"  {quote_key(exchange, symbol)}")
    return 0


def stream_main(args: argparse.Namespace) -> int:
    db_path = init_db(args.db)

    try:
        username, password = load_credentials(args.credentials)
    except (FileNotFoundError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 1

    trade = TradeClient()
    portfolio = []
    account_number = ""
    try:
        session = trade.connect(username, password)
    except _LOGIN_ERRORS as exc:
        print(f"login failed: {exc}", file=sys.stderr)
        trade.close()
        return 1

    if session.auth_status != 1:
        print(f"login incomplete (AUTH_STS={session.auth_status})", file=sys.stderr)
        trade.close()
        return 1

    account_number = trade.default_security_account() or ""
    print(f"logged in ({fmt_sensitive(session.user_id, visible=False)})")

    try:
        portfolio = trade.fetch_portfolio()
        print(f"{len(portfolio)} holdings")
    except (RuntimeError, ValueError, OSError) as exc:
        logger.warning("portfolio fetch failed: %s", exc)
    finally:
        trade.close()

    price_data = session.price_auth_data
    svr_inf = price_data.get("SVR_INF", "")
    if not svr_inf:
        print("no price server in login response", file=sys.stderr)
        return 1

    endpoint = parse_svr_inf(svr_inf, session.sso_token)
    exchange = parse_default_exchange(price_data.get("EXG", ""), args.exchange)

    feed = PriceFeed(
        endpoint=endpoint,
        sso_token=session.sso_token,
        user_id=session.user_id,
        exchange=exchange,
        login_name=session.login_name,
    )
    try:
        feed.connect()
    except (OSError, PermissionError, RuntimeError, ValueError) as exc:
        print(f"price connection failed: {exc}", file=sys.stderr)
        return 1

    watchlists = _resolve_watchlists(args, session.user_id, feed, db_path)
    if not watchlists:
        print("no watchlist — add symbols with: python -m mtrade_cli watchlist add CASE~COMI", file=sys.stderr)
        feed.stop()
        return 1

    if args.list_watchlists:
        for wl in watchlists:
            print(f"{wl.name} ({len(wl.symbols)} symbols)")
        feed.stop()
        return 0

    selected = _pick_watchlist(watchlists, args.watchlist)
    names = load_symbol_names(exchange, feed)
    for pos in portfolio:
        if pos.description:
            names[pos.key] = pos.description

    symbols = list(selected.symbols)
    for pos in portfolio:
        item = (pos.exchange, pos.symbol)
        if item not in symbols:
            symbols.append(item)

    feed.start()
    feed.subscribe(symbols)

    ws_server = None
    ws_address = None
    if args.ws:
        ws_server = WsQuoteServer(feed.quotes, names, host=args.ws_host, port=args.ws_port)
        ws_server.start()
        ws_address = ws_server.address
        feed.on_update = chain_callback(
            feed.on_update,
            lambda quote: ws_server.publish(quote),
        )
        print(f"ws {ws_address}")

    try:
        WatchlistTUI(
            title=selected.name,
            symbols=list(selected.symbols),
            quotes=feed.quotes,
            names=names,
            feed=feed,
            db_path=db_path,
            watchlist=selected.name,
            default_exchange=exchange,
            portfolio=portfolio,
            ws_address=ws_address,
            login_name=session.login_name,
            user_id=session.user_id,
            account_number=account_number,
        ).run()
    except KeyboardInterrupt:
        pass
    finally:
        if ws_server:
            ws_server.stop()
        feed.stop()
    return 0


def _resolve_watchlists(args, user_id: str, feed: PriceFeed, db_path):
    if args.userdata_db:
        return load_from_sqlite(args.userdata_db)

    mubasher_db = find_userdata_db(user_id)
    if mubasher_db and not args.db:
        watchlists = load_from_sqlite(mubasher_db)
        if watchlists:
            logger.info("watchlist from %s", mask_path(mubasher_db, user_id))
            return watchlists

    watchlists = load_watchlists(db_path)
    if watchlists:
        return watchlists

    if args.fetch_server_watchlists:
        try:
            master = feed.fetch_symbol_master(args.exchange)
            return parse_master_watchlists(master, args.exchange)
        except (OSError, RuntimeError, ValueError) as exc:
            logger.warning("master watchlist fetch failed: %s", exc)
    return []


def _pick_watchlist(watchlists, name: str | None):
    if name:
        for wl in watchlists:
            if wl.name.lower() == name.lower():
                return wl
        logger.warning("watchlist %r not found, using %r", name, watchlists[0].name)
    return watchlists[0]


if __name__ == "__main__":
    sys.exit(main())
