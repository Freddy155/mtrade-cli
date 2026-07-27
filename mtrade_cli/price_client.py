"""Phoenix price feed protocol."""

from __future__ import annotations

import logging
import socket
import struct
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

import requests

from . import config
from .crypto import phoenix_encrypt
from .market_data import OrderBook, TradeBuffer, TradeTick, parse_depth_frame, parse_trade_frame
from .phoenix_wire import FS, HS, parse_symbol_fields
from .quotes import quote_key
from .util import parse_float, read_socket_line

MSG_QUOTE = 10
MSG_QUOTE_ADV = 101
MSG_TRADES = 20
MSG_TRADES_ADV = 102
MSG_DEPTH = 25
MSG_DEPTH_ADV = 103

STX = 0x02
logger = logging.getLogger(__name__)


@dataclass
class PriceEndpoint:
    host: str
    port: int
    sso_token: str
    hostname: str = ""


@dataclass
class Quote:
    exchange: str
    symbol: str
    last: float | None = None
    bid: float | None = None
    ask: float | None = None
    bid_qty: float | None = None
    ask_qty: float | None = None
    last_qty: float | None = None
    change: float | None = None
    pct_change: float | None = None
    volume: float | None = None
    high: float | None = None
    low: float | None = None
    open: float | None = None
    close: float | None = None


def parse_svr_inf(svr_inf: str, fallback_sso: str) -> PriceEndpoint:
    """Parse SVR_INF from PRICE_AUTH_DATA."""
    primary = svr_inf.split("|")[0]
    parts = primary.split(",")
    if len(parts) >= 6:
        rt_host, rt_port = _split_host_port(parts[1])
        sso = parts[4] or fallback_sso
        return PriceEndpoint(host=rt_host, port=rt_port, sso_token=sso, hostname=parts[1].split(":")[0])
    if len(parts) >= 5:
        hostname = parts[1]
        port = int(parts[2])
        sso = parts[4] if len(parts) > 4 else fallback_sso
        return PriceEndpoint(host=hostname, port=port, sso_token=sso or fallback_sso, hostname=hostname)
    raise ValueError(f"Invalid SVR_INF format: {svr_inf!r}")


def _split_host_port(value: str) -> tuple[str, int]:
    if ":" in value:
        host, port = value.rsplit(":", 1)
        return host, int(port)
    return value, 0


def parse_default_exchange(exg_field: str, fallback: str = config.DEFAULT_EXCHANGE) -> str:
    if not exg_field:
        return fallback
    for segment in exg_field.split("|"):
        parts = segment.split(",")
        if len(parts) < 2:
            continue
        code = parts[0].strip()
        if not code or code == "SYS":
            continue
        if parts[1].strip() == "1":
            return code
    for segment in exg_field.split("|"):
        parts = segment.split(",")
        if parts and parts[0].strip() and parts[0].strip() != "SYS":
            return parts[0].strip()
    return fallback


def build_realtime_auth(
    *,
    sso_token: str,
    user_id: str,
    exchange: str,
    session_id: str = "*",
) -> str:
    parts = [
        f"150{chr(STX)}{config.AUTH_VERSION}{chr(FS)}",
        f"4{chr(STX)}{exchange}{chr(FS)}",
        f"20{chr(STX)}{sso_token}{chr(FS)}",
        f"19{chr(STX)}{user_id}{chr(FS)}",
        f"21{chr(STX)}{phoenix_encrypt(config.PRICE_PASSWORD)}{chr(FS)}",
        f"22{chr(STX)}{session_id}{chr(FS)}",
        f"26{chr(STX)}{config.LANGUAGE_ID}{chr(FS)}",
        f"24{chr(STX)}{config.PRODUCT_TYPE}{chr(FS)}",
        f"1000{chr(STX)}{config.PRODUCT_SUBTYPE}{chr(FS)}",
        f"9{chr(STX)}{config.SSO_ENABLED}{chr(FS)}",
        f"103{chr(STX)}{config.COMPRESSION_SUPPORTED}{chr(FS)}",
        f"134{chr(STX)}{sso_token}{chr(FS)}",
        f"25{chr(STX)}Darwin|0|0|en-US|N/A|0|N/A|0{chr(FS)}",
        "\n",
    ]
    return "".join(parts)


def parse_auth_response(raw: str) -> dict[int, str]:
    fields: dict[int, str] = {}
    for chunk in raw.split(chr(FS)):
        if not chunk:
            continue
        if chr(STX) not in chunk:
            continue
        key, value = chunk.split(chr(STX), 1)
        try:
            fields[int(key)] = value
        except ValueError:
            continue
    return fields


def subscribe_message(msg_type: int, exchange: str, symbol: str, *, enable: bool = True) -> str:
    action = "1" if enable else "0"
    return f"{action}{chr(FS)}{msg_type}{chr(FS)}{exchange}~{symbol}\n"


def subscribe_quote(symbol: str, exchange: str) -> str:
    return subscribe_message(MSG_QUOTE, exchange, symbol)


def fields_to_quote(exchange: str, symbol: str, fields: dict[int, str]) -> Quote:
    def field(tag: int) -> float | None:
        return parse_float(fields.get(tag))

    return Quote(
        exchange=exchange,
        symbol=symbol,
        last=field(55),
        ask=field(10),
        ask_qty=field(11),
        bid=field(12),
        bid_qty=field(13),
        last_qty=field(56) or field(28321),
        change=field(34),
        pct_change=field(35),
        volume=field(38),
        high=field(30),
        low=field(31),
        open=field(33),
        close=field(32),
    )


@dataclass
class PriceFeed:
    endpoint: PriceEndpoint
    sso_token: str
    user_id: str
    exchange: str
    login_name: str = ""
    session_id: str = ""
    web_content_url: str = ""
    _sock: socket.socket | None = None
    _quotes: dict[str, Quote] = field(default_factory=dict)
    _books: dict[str, OrderBook] = field(default_factory=dict)
    _trades: TradeBuffer = field(default_factory=TradeBuffer)
    _detail_symbol: tuple[str, str] | None = None
    _running: bool = False
    _thread: threading.Thread | None = None
    on_update: Callable[[Quote], None] | None = None
    on_book: Callable[[OrderBook], None] | None = None
    on_trade: Callable[[TradeTick], None] | None = None

    @property
    def quotes(self) -> dict[str, Quote]:
        return self._quotes

    def connect(self) -> None:
        self._sock = socket.create_connection((self.endpoint.host, self.endpoint.port), timeout=20)
        auth = build_realtime_auth(
            sso_token=self.sso_token,
            user_id=self.user_id,
            exchange=self.exchange,
        )
        self._sock.sendall(auth.encode("latin-1", errors="replace"))
        response = self._read_line()
        fields = parse_auth_response(response)
        if fields.get(30) != "1":
            raise PermissionError(f"Price auth failed: {fields}")
        self.session_id = fields.get(22, "")
        self.web_content_url = fields.get(116, "")

    def start(self) -> None:
        if not self._sock:
            raise RuntimeError("Call connect() first")
        self._running = True
        self._thread = threading.Thread(target=self._reader_loop, daemon=True)
        self._thread.start()

    def subscribe(self, symbols: list[tuple[str, str]]) -> None:
        assert self._sock is not None
        for exchange, symbol in symbols:
            self._sock.sendall(subscribe_quote(symbol, exchange).encode("latin-1"))

    def subscribe_symbol_detail(self, exchange: str, symbol: str) -> None:
        """Subscribe to order book and time & sales for one symbol."""
        assert self._sock is not None
        if self._detail_symbol == (exchange, symbol):
            return
        if self._detail_symbol:
            old_ex, old_sym = self._detail_symbol
            self._sock.sendall(
                subscribe_message(MSG_DEPTH, old_ex, old_sym, enable=False).encode("latin-1")
            )
            self._sock.sendall(
                subscribe_message(MSG_TRADES, old_ex, old_sym, enable=False).encode("latin-1")
            )
        self._detail_symbol = (exchange, symbol)
        self._sock.sendall(subscribe_message(MSG_DEPTH, exchange, symbol).encode("latin-1"))
        self._sock.sendall(subscribe_message(MSG_TRADES, exchange, symbol).encode("latin-1"))

    def get_book(self, key: str) -> OrderBook | None:
        return self._books.get(key)

    def get_trades(self, key: str) -> list[TradeTick]:
        return self._trades.get(key)

    def fetch_symbol_master(self, exchange: str) -> dict:
        host = self.endpoint.hostname or self.endpoint.host
        if self.web_content_url:
            url = f"{self.web_content_url.rstrip('/')}/backlog"
        else:
            url = f"https://{host}/backlog"
        req = f"84|EM|{config.LANGUAGE_ID}||{exchange}|TD"
        post = f"22={self.session_id}&24=18&1000=1&req={req}"
        resp = requests.post(url, data=post, timeout=60)
        resp.raise_for_status()
        return resp.json()

    def stop(self) -> None:
        self._running = False
        if self._sock:
            try:
                self._sock.close()
            except OSError:
                pass

    def _read_line(self) -> str:
        assert self._sock is not None
        return read_socket_line(self._sock, "\n", "\0")

    def _reader_loop(self) -> None:
        assert self._sock is not None
        sock = self._sock
        while self._running:
            try:
                if sock.fileno() == -1:
                    break
                header = self._recv_exact(2)
                if not header:
                    time.sleep(0.05)
                    continue
                length = struct.unpack(">h", header)[0]
                if length < 0:
                    continue
                payload = self._recv_exact(length)
                if not payload:
                    continue
                msg_type = payload[0]
                body = payload[1:]
                if msg_type in (MSG_QUOTE, MSG_QUOTE_ADV):
                    self._handle_quote(body)
                elif msg_type in (MSG_DEPTH, MSG_DEPTH_ADV):
                    self._handle_depth(body)
                elif msg_type in (MSG_TRADES, MSG_TRADES_ADV):
                    self._handle_trade(body)
            except OSError:
                logger.warning("price feed socket closed")
                break
            except Exception:
                logger.exception("price feed frame error (msg handling)")
                time.sleep(0.05)

    def _handle_quote(self, body: bytes) -> None:
        exchange, symbol, fields = parse_symbol_fields(body)
        if not exchange or not symbol:
            return
        key = quote_key(exchange, symbol)
        quote = fields_to_quote(exchange, symbol, fields)
        existing = self._quotes.get(key)
        if existing:
            for attr in (
                "last", "bid", "ask", "bid_qty", "ask_qty", "last_qty",
                "change", "pct_change", "volume", "high", "low", "open", "close",
            ):
                val = getattr(quote, attr)
                if val is not None:
                    setattr(existing, attr, val)
            quote = existing
        self._quotes[key] = quote
        if self.on_update:
            self.on_update(quote)

    def _handle_depth(self, body: bytes) -> None:
        exchange, symbol, levels = parse_depth_frame(body)
        if not exchange or not symbol:
            return
        book = OrderBook(exchange=exchange, symbol=symbol, levels=levels)
        key = quote_key(exchange, symbol)
        self._books[key] = book
        if self.on_book:
            self.on_book(book)

    def _handle_trade(self, body: bytes) -> None:
        exchange, symbol, tick = parse_trade_frame(body)
        if not tick:
            return
        self._trades.add(tick)
        if self.on_trade:
            self.on_trade(tick)

    def _recv_exact(self, size: int) -> bytes:
        assert self._sock is not None
        buf = bytearray()
        while len(buf) < size:
            chunk = self._sock.recv(size - len(buf))
            if not chunk:
                return bytes(buf)
            buf.extend(chunk)
        return bytes(buf)
