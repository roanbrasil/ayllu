"""Normalize explicit provider quota hints without retaining diagnostics."""

import re
from datetime import datetime

MAX_DELAY = 31 * 86400
HINT = re.compile(
    r"""(?<![\w-])(?P<key>reset_at|resets_at|resettime|reset_time|resetat|x-ratelimit-reset|retry-after|retry_after|retry_after_seconds|resets_in_seconds|retrydelay)["']?\s*[:=]\s*["']?(?P<value>[0-9a-z.+:-]{1,40})(?=["',}\]\s]|$)""",
    re.IGNORECASE,
)


def reset_time(diagnostic, now):
    latest = None
    for match in HINT.finditer(diagnostic[:65536]):
        key, value = match.group("key").lower(), match.group("value").upper()
        try:
            if key.startswith("retry") or key == "resets_in_seconds":
                if not re.fullmatch(r"[0-9]{1,7}(?:\.[0-9]{1,9})?S?", value):
                    continue
                stamp = now + float(value.rstrip("S"))
            elif value.isdigit():
                stamp = int(value)
                if len(value) == 13:
                    stamp /= 1000
            else:
                instant = datetime.fromisoformat(value.replace("Z", "+00:00"))  # noqa: FURB162 - Python 3.10
                if instant.tzinfo is None:
                    continue
                stamp = instant.timestamp()
        except (ValueError, OverflowError, OSError):
            continue
        if now < stamp <= now + MAX_DELAY:
            latest = max(latest or stamp, stamp)
    return latest
