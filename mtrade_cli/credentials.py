"""Load MubasherTrade credentials from a local file."""

from __future__ import annotations

import json
import os
from pathlib import Path

from .config import DATA_DIR

DEFAULT_CREDENTIALS_PATH = DATA_DIR / "credentials.json"


def get_credentials_path(custom: str | None = None) -> Path:
    if custom:
        return Path(custom).expanduser()
    env_path = os.environ.get("MTRADE_CLI_CREDENTIALS")
    if env_path:
        return Path(env_path).expanduser()
    return DEFAULT_CREDENTIALS_PATH


def load_credentials(path: str | Path | None = None) -> tuple[str, str]:
    cred_path = get_credentials_path(str(path) if path else None)
    if not cred_path.is_file():
        raise FileNotFoundError(
            f"Credentials file not found: {cred_path}\n"
            f"Copy data/credentials.json.example to data/credentials.json and fill in your login."
        )

    data = json.loads(cred_path.read_text(encoding="utf-8"))
    username = str(data.get("username", "")).strip()
    password = str(data.get("password", ""))

    if not username or not password:
        raise ValueError(f"Credentials file {cred_path} must include username and password")
    return username, password
