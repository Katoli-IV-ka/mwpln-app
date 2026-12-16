from __future__ import annotations

import re

from app.domain.exceptions import InvalidNotionUrlError

_HEX32_RE = re.compile(r"[0-9a-f]{32}")
_UUID_RE = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
)


def extract_database_id(url_or_id: str) -> str:
    text = url_or_id.strip()

    match = _UUID_RE.search(text)
    if match:
        return match.group()

    match = _HEX32_RE.search(text)
    if match:
        hex_id = match.group()
        return (
            f"{hex_id[:8]}-{hex_id[8:12]}-{hex_id[12:16]}"
            f"-{hex_id[16:20]}-{hex_id[20:]}"
        )

    raise InvalidNotionUrlError()
