"""Display formatting and sensitive-value masking."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime

APP_NAME = "mtrade-cli"
MASKED = "***"
DATETIME_FMT = "%Y-%m-%d - %H:%M:%S"


def _visible_or_masked(visible: bool, render: Callable[[], str]) -> str:
    if not visible:
        return MASKED
    return render()


def fmt_sensitive(value: str | None, *, visible: bool) -> str:
    return _visible_or_masked(
        visible,
        lambda: "—" if value is None or value == "" else value,
    )


def fmt_qty(value: float | None, *, visible: bool) -> str:
    def render() -> str:
        if value is None:
            return "—"
        if value == int(value):
            return str(int(value))
        return f"{value:,.2f}"

    return _visible_or_masked(visible, render)


def fmt_money(
    value: float | None,
    *,
    visible: bool,
    decimals: int = 2,
    suffix: str = "",
) -> str:
    return _visible_or_masked(
        visible,
        lambda: "—" if value is None else f"{value:,.{decimals}f}{suffix}",
    )


def fmt_signed_money(value: float | None, *, visible: bool, decimals: int = 2) -> str:
    def render() -> str:
        if value is None:
            return "—"
        sign = "+" if value >= 0 else ""
        return f"{sign}{value:,.{decimals}f}"

    return _visible_or_masked(visible, render)


def fmt_signed_pct(value: float | None, *, visible: bool, decimals: int = 2) -> str:
    def render() -> str:
        if value is None:
            return "—"
        sign = "+" if value >= 0 else ""
        return f"{sign}{value:,.{decimals}f}%"

    return _visible_or_masked(visible, render)


def fmt_price(value: float | None, decimals: int = 2, suffix: str = "") -> str:
    if value is None:
        return "—"
    return f"{value:,.{decimals}f}{suffix}"


def fmt_market_qty(value: float | None) -> str:
    return fmt_qty(value, visible=True)


def mask_path(path: str, *secrets: str) -> str:
    masked = path
    for secret in secrets:
        if secret:
            masked = masked.replace(secret, MASKED)
    return masked


def fmt_clock(when: datetime | None = None) -> str:
    return (when or datetime.now()).strftime(DATETIME_FMT)


def fmt_trade_time(value: str | None) -> str:
    if not value:
        return "—"
    raw = value.strip()
    if not raw:
        return "—"

    attempts: list[tuple[str, str]] = [
        ("%Y-%m-%d %H:%M:%S", raw[:19]),
        ("%Y-%m-%dT%H:%M:%S", raw[:19]),
        ("%Y/%m/%d %H:%M:%S", raw[:19]),
        ("%Y%m%d%H%M%S", raw[:14]),
        ("%d/%m/%Y %H:%M:%S", raw[:19]),
        ("%H:%M:%S", raw[:8]),
        ("%H:%M", raw[:5]),
    ]
    for fmt, sample in attempts:
        try:
            parsed = datetime.strptime(sample, fmt)
        except ValueError:
            continue
        if fmt in ("%H:%M:%S", "%H:%M"):
            today = date.today()
            parsed = parsed.replace(year=today.year, month=today.month, day=today.day)
        return parsed.strftime(DATETIME_FMT)
    return raw


def viewport_slice(text: str, scroll: int, width: int) -> tuple[str, int, int]:
    if width <= 0:
        return "", 0, 0
    max_scroll = max(0, len(text) - width)
    offset = max(0, min(scroll, max_scroll))
    return text[offset : offset + width], offset, max_scroll
