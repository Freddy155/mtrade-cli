# mtrade-cli

Terminal screener for [MubasherTrade Pro Egypt](https://www.mubashertrade.com/) (EGX). Log in with your broker credentials, pull live quotes from the Phoenix feed, and scroll through them in a curses UI. If the trade server hands back your book, holdings show up too.

Wire formats came from poking at the decompiled `PRO.EGY.X.11.2221.0.15` Windows client: MIX login over TLS, Phoenix for quotes, `/backlog` for symbol names.

Python 3.9+. macOS or Linux terminal. WSL works on Windows. On Linux we also look for `UserData.db` under Wine.

## Install

```bash
git clone <your-repo-url> mtrade-cli && cd mtrade-cli
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp data/credentials.json.example data/credentials.json
# put your Mubasher login in data/credentials.json
```

## Run

```bash
python -m mtrade_cli              # login + TUI (same as `stream`)
python -m mtrade_cli stream
python -m mtrade_cli -v           # noisy logs
python -m mtrade_cli --ws         # quotes on ws://127.0.0.1:8765
```

Empty watchlist on first run? Add something:

```bash
python -m mtrade_cli watchlist add CASE~COMI
python -m mtrade_cli watchlist add COMI          # bare symbol defaults to CASE
python -m mtrade_cli watchlist list
python -m mtrade_cli watchlist remove COMI
```

Tickers are `EXCHANGE~SYMBOL`. EGX is usually `CASE`.

## Credentials

`data/credentials.json`:

```json
{
  "username": "YOUR_USERNAME",
  "password": "YOUR_PASSWORD"
}
```

Different file: `--credentials PATH` or `MTRADE_CLI_CREDENTIALS`.

## Watchlists

`stream` looks for symbols in this order:

1. `--userdata-db PATH` if you pass it
2. Mubasher `UserData.db` under `~/Library/Application Support/MubasherTrade/PRO Egypt/UserData/<user_id>/` (Wine path on Linux)
3. `data/watchlist.db` (created the first time you run a `watchlist` command)
4. `--fetch-server-watchlists` to read WLD/WLTD out of the exchange master file after login

`-w NAME` picks one list when you have several. `--list-watchlists` prints them and exits.

DB path: `--db PATH` or `MTRADE_CLI_DB`.

## CLI reference

Global flags:

| Flag | Description |
|------|-------------|
| `--credentials PATH` | Login JSON (default `data/credentials.json`) |
| `--db PATH` | Watchlist SQLite (default `data/watchlist.db`) |
| `-v`, `--verbose` | Debug logging |

`stream`:

| Flag | Description |
|------|-------------|
| `-w`, `--watchlist NAME` | Watchlist to stream |
| `--userdata-db PATH` | Import from Mubasher SQLite |
| `--list-watchlists` | List watchlists and exit |
| `--exchange CASE` | Default exchange (default `CASE`) |
| `--fetch-server-watchlists` | Load watchlists from server master |
| `--ws` | WebSocket feed |
| `--ws-host HOST` | Bind address (default `127.0.0.1`) |
| `--ws-port PORT` | Port (default `8765`) |

`watchlist add|remove`:

| Flag | Description |
|------|-------------|
| `symbol` | `EXCHANGE~SYMBOL` or bare symbol |
| `-w`, `--watchlist NAME` | List name (default `Default`) |
| `-e`, `--exchange CASE` | Exchange for bare symbols |

Env vars: `MTRADE_CLI_CREDENTIALS`, `MTRADE_CLI_DB`, `MTRADE_CLI_USERDATA_DB`.

## TUI

Terminal wants at least 72×12 cells.

| Key | Action |
|-----|--------|
| `j` / `k` | Move selection |
| `Tab` | Watchlist ↔ portfolio focus |
| `1` / `2` / `3` | Watchlist / split / portfolio view |
| `a` / `d` | Add / remove symbol (local DB) |
| `/` | Filter |
| `s` | Sort: custom, symbol, change, name |
| `b` / `x` | Order book / trades side panel |
| `←` / `→` | Scroll wide rows |
| `m` or `$` | Show or hide account numbers and balances |
| `p` / `t` | Portfolio panel / PnL columns |
| `?` | Help |
| `q` | Quit |

Account numbers, qty, and balances start masked. Hit `m` to show them. PnL columns need a live quote on that symbol.

## WebSocket

`python -m mtrade_cli --ws` binds locally. On connect you get a snapshot:

```json
{
  "type": "snapshot",
  "app": "mtrade-cli",
  "quotes": [
    {
      "key": "CASE~COMI",
      "exchange": "CASE",
      "symbol": "COMI",
      "description": "Commercial International Bank",
      "last": 85.5,
      "bid": 85.4,
      "ask": 85.6,
      "change": 0.5,
      "pct_change": 0.59,
      "volume": 1234567,
      "ts": "2026-07-27T19:00:00+00:00"
    }
  ]
}
```

Updates:

```json
{
  "type": "quote",
  "app": "mtrade-cli",
  "data": { "...": "same fields as one snapshot quote" }
}
```

Send `{"action": "snapshot"}` for a fresh snapshot, `{"action": "ping"}` for `{"type": "pong"}`.

## How it connects

| Step | Protocol | Endpoint |
|------|----------|----------|
| Login, portfolio | MIX JSON over TLS 1.2 | `egtrs{1,2,3}.mubashertrade.com:9996` |
| Live quotes | Phoenix TCP | Host/port from `PRICE_AUTH_DATA.SVR_INF` |
| Symbol names | HTTPS POST `/backlog` | Price server from login |

## Layout

```
mtrade_cli/           # Python package (underscore — run as python -m mtrade_cli)
  cli.py              commands
  trade_client.py     TLS login, portfolio
  price_client.py     Phoenix feed
  mix.py              MIX JSON
  phoenix_wire.py     field tags
  crypto.py           login hashing, Phoenix encrypt
  market_data.py      book + trades
  portfolio.py        holdings, PnL
  watchlist.py        UserData.db, server lists
  local_db.py         watchlist SQLite
  symbol_master.py    name cache
  quotes.py           keys, WS JSON
  tui.py / tui_render.py
  ws_server.py
  formatting.py
  credentials.py
  config.py
  util.py
data/
  credentials.json.example
  watchlist.db        local only, gitignored
```

## License

MIT — see [LICENSE](LICENSE).

## Disclaimer

Not official. Not affiliated with Mubasher or the EGX. MubasherTrade is a trademark of its owner. Personal use only. Don't commit `data/credentials.json`.
