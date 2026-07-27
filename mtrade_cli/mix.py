"""MIX JSON trade protocol (from MixRequest.cs / MixResponse)."""

from __future__ import annotations

import base64
import io
import json
import uuid
import zipfile
from typing import Any

from . import config
from .crypto import md5_hash, pbkdf2_hash


def _mix_block(fields: dict[str, Any]) -> str:
    parts: list[str] = []
    for key, value in fields.items():
        if isinstance(value, int):
            parts.append(f'"{key}": {value}')
        elif isinstance(value, float):
            parts.append(f'"{key}": {value}')
        elif isinstance(value, list):
            parts.append(f'"{key}": {json.dumps(value)}')
        else:
            parts.append(f'"{key}": "{value}"')
    return ", ".join(parts)


def build_mix_request(
    msg_grp: int,
    msg_typ: int,
    body: dict[str, Any],
    *,
    session_id: str = "",
    user_id: str = "",
    client_request_id: str | None = None,
    client_ip: str = "0.0.0.0",
) -> str:
    """Build an authenticated MIX request after login."""
    header: dict[str, Any] = {
        "VER": config.JSON_VERSION,
        "CL_VER": config.CLIENT_VERSION,
        "CHNL_ID": config.CHANNEL_ID,
        "MSG_GRP": msg_grp,
        "MSG_TYP": msg_typ,
        "LANG_ID": config.LANGUAGE_ID,
        "COMPRSSN": 1,
        "CL_IP": client_ip,
    }
    if session_id:
        header["SESN_ID"] = session_id
    if user_id:
        header["USR_ID"] = user_id
    if client_request_id:
        header["CL_REQ_ID"] = client_request_id
    return (
        '{"HED": {'
        + _mix_block(header)
        + '}, "DAT": {'
        + _mix_block(body)
        + "}}\n"
    )


def build_login_request(username: str, password: str, client_ip: str = "0.0.0.0") -> str:
    """Build MIX login frame matching MixRequest.GetJSONString() wire format."""
    return build_mix_request(
        5,
        1,
        {
            "LGN_NME": username,
            "PWD": md5_hash(password),
            "PWD_NEW": pbkdf2_hash(password),
        },
        client_ip=client_ip,
    )


def build_portfolio_request(sec_acc_num: str, session_id: str, user_id: str) -> str:
    return build_mix_request(
        3,
        2,
        {"SEC_ACC_NUM": sec_acc_num},
        session_id=session_id,
        user_id=user_id,
        client_request_id=uuid.uuid4().hex[:16],
    )


def _unwrap_mix_value(value: Any) -> Any:
    if isinstance(value, str):
        if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
            try:
                return json.loads(value)
            except json.JSONDecodeError:
                return value.strip('"')
        return value
    return value


def _decompress_mix_payload(compressed_b64: str) -> str:
    """Decompress COMPRESSED_MSG (Ionic.Zip format used by Mubasher)."""
    raw = base64.b64decode(compressed_b64)
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        for name in zf.namelist():
            return zf.read(name).decode("utf-8", errors="replace")
    return ""


def parse_mix_response(raw: str) -> dict[str, Any]:
    data = json.loads(raw)
    header = {k.strip('"'): _unwrap_mix_value(v) for k, v in data.get("HED", {}).items()}
    body = data.get("DAT", {})

    if header.get("COMPRSSN") == 1:
        compressed = body.get("COMPRESSED_MSG")
        if compressed:
            inflated = _decompress_mix_payload(compressed)
            data = json.loads(inflated)
            header = {k.strip('"'): _unwrap_mix_value(v) for k, v in data.get("HED", {}).items()}
            body = data.get("DAT", {})

    flat_body: dict[str, Any] = {}
    for key, value in body.items():
        clean_key = key.strip('"')
        if isinstance(value, dict):
            flat_body[clean_key] = {
                k.strip('"'): _unwrap_mix_value(v) for k, v in value.items()
            }
        else:
            flat_body[clean_key] = _unwrap_mix_value(value)

    return {"header": header, "body": flat_body}


def parse_security_accounts(body: dict[str, Any]) -> list[dict[str, str]]:
    accounts: list[dict[str, str]] = []
    raw = body.get("PORTFLS", [])
    if isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list):
        return accounts
    for item in raw:
        if not isinstance(item, dict):
            continue
        flat = {str(k).strip('"'): str(v) for k, v in item.items()}
        sec_acc = flat.get("SEC_ACC_NUM", "")
        if sec_acc:
            accounts.append(flat)
    return accounts


def pipe_header_fields(dat: dict, key: str) -> list[str]:
    headers = dat.get("HED", {}).get(key, "")
    if isinstance(headers, list):
        headers = headers[0] if headers else ""
    if not headers:
        return []
    return [part.strip() for part in str(headers).split("|")]


def pipe_data_rows(dat: dict, key: str) -> list[str]:
    rows = dat.get("DAT", {}).get(key, [])
    if isinstance(rows, str):
        return [rows]
    return list(rows)


def zip_pipe_row(header: list[str], row: str) -> dict[str, str]:
    parts = str(row).split("|")
    return {header[i]: parts[i] for i in range(min(len(header), len(parts)))}


def parse_pipe_table(header_str: str, rows: list[str]) -> list[dict[str, str]]:
    if not header_str:
        return []
    headers = [part.strip() for part in header_str.split("|")]
    parsed: list[dict[str, str]] = []
    for row in rows:
        parts = str(row).split("|")
        if len(parts) != len(headers):
            continue
        parsed.append({headers[i]: parts[i] for i in range(len(headers))})
    return parsed


def parse_portfolio_content(body: dict[str, Any]) -> list[dict[str, str]]:
    header_str = str(body.get("PORTFL_HDR", "")).strip()
    content = body.get("PORTFL_CNTNT", [])
    if isinstance(content, str):
        rows = [content]
    elif isinstance(content, list):
        rows = [str(item) for item in content]
    else:
        rows = []
    return parse_pipe_table(header_str, rows)
