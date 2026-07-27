"""TLS trade server login and portfolio requests."""

from __future__ import annotations

import logging
import socket
import ssl
from dataclasses import dataclass, field

from . import config
from .mix import (
    build_login_request,
    build_portfolio_request,
    parse_mix_response,
    parse_portfolio_content,
    parse_security_accounts,
)
from .portfolio import PortfolioPosition, parse_portfolio_rows
from .util import read_socket_line

logger = logging.getLogger(__name__)


@dataclass
class TradeSession:
    user_id: str
    session_id: str
    sso_token: str
    login_name: str
    price_auth_data: dict[str, str]
    auth_status: int
    security_accounts: list[dict[str, str]] = field(default_factory=list)


class TradeClient:
    def __init__(self) -> None:
        self._ssl_sock: ssl.SSLSocket | None = None
        self.session: TradeSession | None = None

    def _open_tls(self, host: str, port: int, attempts: int = 3) -> ssl.SSLSocket:
        last_error: Exception | None = None
        for _attempt in range(attempts):
            try:
                raw_sock = socket.create_connection((host, port), timeout=20)
                context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                context.minimum_version = ssl.TLSVersion.TLSv1_2
                context.maximum_version = ssl.TLSVersion.TLSv1_2
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE
                return context.wrap_socket(raw_sock, server_hostname=host)
            except OSError as exc:
                last_error = exc
                logger.debug("TLS failed %s:%s", host, port, exc_info=True)
        raise ConnectionError(f"TLS handshake failed for {host}:{port}: {last_error}")

    def connect(self, username: str, password: str) -> TradeSession:
        last_error: Exception | None = None
        for host, port in config.TRADE_SERVERS:
            try:
                return self._connect_host(host, port, username, password)
            except (OSError, ConnectionError, PermissionError, RuntimeError) as exc:
                last_error = exc
                logger.debug("connect failed %s:%s", host, port, exc_info=True)
                self.close()
        raise ConnectionError(f"Could not connect to any trade server: {last_error}")

    def _connect_host(self, host: str, port: int, username: str, password: str) -> TradeSession:
        self._ssl_sock = self._open_tls(host, port)

        request = build_login_request(username, password)
        self._ssl_sock.sendall(request.encode("latin-1"))

        response = self._read_line()
        parsed = parse_mix_response(response)
        header = parsed["header"]
        body = parsed["body"]

        if header.get("RES_STS") == 0:
            raise PermissionError(f"Trade login rejected: error {header.get('ERR_CODE')}")

        if header.get("MSG_GRP") != 5 or header.get("MSG_TYP") != 101:
            reason = header.get("RES_REASN") or header.get("REJ_RESN") or str(header)
            raise ConnectionError(f"Unexpected trade response: {reason}")

        auth_status = int(body.get("AUTH_STS", 0))
        if auth_status not in (1, 2, 3, 7):
            reason = body.get("REJ_RESN") or header.get("RES_REASN") or "unknown"
            raise PermissionError(f"Authentication failed (AUTH_STS={auth_status}): {reason}")

        price_auth = body.get("PRICE_AUTH_DATA", {})
        if not isinstance(price_auth, dict):
            price_auth = {}

        price_auth_flat = {str(k): str(v) for k, v in price_auth.items()}
        for key in ("ADV_PRICE_SERVER_LIST", "RUBIX_HTTP_PRICE_URLS"):
            if key in body:
                price_auth_flat[key] = str(body[key])

        self.session = TradeSession(
            user_id=str(body.get("USR_ID", "")),
            session_id=str(header.get("SESN_ID", "")),
            sso_token=str(body.get("ENC_SEC_TKN", "")),
            login_name=str(body.get("LGN_NME", username)),
            price_auth_data=price_auth_flat,
            auth_status=auth_status,
            security_accounts=parse_security_accounts(body),
        )
        return self.session

    def fetch_portfolio(self, sec_acc_num: str | None = None) -> list[PortfolioPosition]:
        if not self.session or not self._ssl_sock:
            raise RuntimeError("Not connected")
        account = sec_acc_num or self.default_security_account()
        if not account:
            raise ValueError("No security account available for portfolio request")

        request = build_portfolio_request(account, self.session.session_id, self.session.user_id)
        self._ssl_sock.sendall(request.encode("latin-1"))
        response = self._read_line()
        parsed = parse_mix_response(response)
        header = parsed["header"]
        body = parsed["body"]

        if header.get("RES_STS") == 0:
            reason = header.get("RES_REASN") or header.get("REJ_RESN") or header.get("ERR_CODE")
            raise RuntimeError(f"Portfolio request rejected: {reason}")

        return parse_portfolio_rows(parse_portfolio_content(body))

    def default_security_account(self) -> str | None:
        if not self.session:
            return None
        for account in self.session.security_accounts:
            if account.get("SEC_ACC_STS") == "1":
                return account.get("SEC_ACC_NUM")
        if self.session.security_accounts:
            return self.session.security_accounts[0].get("SEC_ACC_NUM")
        return None

    def _read_line(self) -> str:
        assert self._ssl_sock is not None
        return read_socket_line(self._ssl_sock, "\n")

    def close(self) -> None:
        if self._ssl_sock:
            try:
                self._ssl_sock.close()
            except OSError:
                pass
            self._ssl_sock = None
