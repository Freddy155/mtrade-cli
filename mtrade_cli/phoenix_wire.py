"""Phoenix binary field parsing (shared by quote and depth frames)."""

from __future__ import annotations

FS = 0x1C
HS = 0x1E


def read_short(data: bytes, offset: int = 0) -> int:
    num = 0
    for i in range(2):
        val = data[offset + i]
        if i > 0 and val < 0:
            val += 256
        num = num * 256 + val
    return num


def field_length(buffer: bytes, start: int) -> int:
    i = start
    while i < len(buffer) and buffer[i] not in (FS, HS):
        i += 1
    return i - start


def next_field(payload: bytes, pos: int) -> tuple[int, str, int]:
    tag = read_short(payload, pos)
    pos += 2
    length = field_length(payload, pos)
    value = payload[pos : pos + length].decode("ascii", errors="replace")
    pos += length + 1
    return tag, value, pos


def parse_symbol_fields(payload: bytes) -> tuple[str, str, dict[int, str]]:
    exchange = ""
    symbol = ""
    fields: dict[int, str] = {}
    pos = 0
    while pos < len(payload):
        tag, value, pos = next_field(payload, pos)
        if tag == 4:
            exchange = value
        elif tag == 3:
            symbol = value
        fields[tag] = value
    return exchange, symbol, fields
