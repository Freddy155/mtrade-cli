from __future__ import annotations

from collections.abc import Callable
from typing import Any


def parse_float(value: str | None) -> float | None:
    if value is None or value == "" or str(value).upper() == "NULL":
        return None
    try:
        return float(value)
    except ValueError:
        return None


def parse_int(value: str | None, default: int = 0) -> int:
    if value is None or value == "":
        return default
    try:
        return int(float(value))
    except ValueError:
        return default


def read_socket_line(sock, *terminators: str) -> str:
    if not terminators:
        terminators = ("\n",)
    chunks: list[str] = []
    while True:
        byte = sock.recv(1)
        if not byte:
            break
        ch = byte.decode("latin-1", errors="replace")
        if ch in terminators:
            break
        chunks.append(ch)
    return "".join(chunks)


def chain_callback(
    prev: Callable[..., Any] | None,
    fn: Callable[..., Any],
) -> Callable[..., Any]:
    def wrapped(*args: Any, **kwargs: Any) -> None:
        fn(*args, **kwargs)
        if prev:
            prev(*args, **kwargs)

    return wrapped
