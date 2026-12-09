"""Telegram Mini App identity and explicit loopback development mode."""
import hashlib
import hmac
import json
import os
import time
from typing import Annotated
from urllib.parse import parse_qsl

from fastapi import Header, HTTPException, Request

def telegram_user(raw: str, token: str) -> int:
    try:
        pairs = parse_qsl(raw, strict_parsing=True, keep_blank_values=True, max_num_fields=40)
        fields = dict(pairs)
        if len(pairs) != len(fields):
            raise ValueError()
        received = fields.pop("hash")
        message = "\n".join(f"{key}={fields[key]}" for key in sorted(fields))
        key = hmac.digest(b"WebAppData", token.encode(), "sha256")
        expected = hmac.new(key, message.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, received) or not -60 <= time.time() - int(fields["auth_date"]) <= 86400:
            raise ValueError()
        uid = json.loads(fields["user"])["id"]
        if type(uid) is not int or not 0 < uid < 2**63:
            raise ValueError()
        return uid
    except (ValueError, KeyError, TypeError, OverflowError):
        raise HTTPException(401, "Откройте приложение заново из Telegram") from None


def owner(request: Request, authorization: Annotated[str, Header()] = "") -> int:
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if token and authorization.startswith("tma "):
        return telegram_user(authorization[4:], token)
    if (not token and not request.app.state.production and os.environ.get("PLAN_LOCAL_DEMO") == "1"
            and request.url.hostname in {"localhost", "127.0.0.1", "::1"}
            and request.client and request.client.host in {"127.0.0.1", "::1"}
            and request.headers.get("origin", str(request.base_url).rstrip("/")) == str(request.base_url).rstrip("/")):
        return 0
    raise HTTPException(401, "Откройте приложение из Telegram")


