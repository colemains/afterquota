"""Translate explicit retry signals from non-streaming API calls."""
from email.utils import parsedate_to_datetime
import json
import re
import time
from urllib.error import HTTPError
from urllib.request import urlopen

from afterquota import Blocked


class Review(Exception):
    """A request cannot safely be retried automatically."""


def check_response(provider, status, headers, body, *, now=None):
    """Call before consuming a decoded JSON response. Raise on failure."""
    if 200 <= status < 300:
        return
    if status != 429:
        raise Review(f"HTTP {status}")
    now = time.time() if now is None else now
    error = body.get("error", {})
    if not isinstance(error, dict):
        raise Review("Unknown error format")
    code = error.get("code")
    kind = error.get("type")
    temporary = {
        "openai": code == "rate_limit_exceeded" and kind != "insufficient_quota",
        "claude": kind == "rate_limit_error" and code is None,
        "gemini": error.get("status") == "RESOURCE_EXHAUSTED" and code in (429, None),
        # The caller explicitly opts into the HTTP Retry-After contract.
        "http": code in (None, 429, "rate_limit_exceeded")
                and kind in (None, "rate_limit_error"),
    }
    if not temporary.get(provider):
        raise Review("Unrecognized or permanent quota error")
    hints = []
    for name, value in headers.items():
        if name.lower() == "retry-after":
            value = str(value).strip()
            if re.fullmatch(r"[0-9]+", value):
                hints.append(now + int(value))
            else:
                try:
                    stamp = parsedate_to_datetime(value)
                    if stamp.tzinfo is None:
                        raise ValueError
                    hints.append(stamp.timestamp())
                except (ValueError, TypeError, OverflowError) as exc:
                    raise Review("Invalid Retry-After") from exc
    if provider == "gemini":
        for detail in error.get("details", []):
            if detail.get("@type") == "type.googleapis.com/google.rpc.RetryInfo":
                delay = detail.get("retryDelay", "")
                if not re.fullmatch(r"[0-9]+(?:\.[0-9]{1,9})?s", delay):
                    raise Review("Invalid RetryInfo")
                hints.append(now + float(delay[:-1]))
    if not hints or max(hints) <= now:
        raise Review("No future retry time")
    raise Blocked(*hints)


def send_json(provider, request, *, timeout=60):
    """Use a trusted urllib Request. Rebuild it on every scheduled attempt."""
    try:
        with urlopen(request, timeout=timeout) as response:
            return json.load(response)
    except HTTPError as exc:
        with exc:
            try:
                body = json.load(exc)
            except (ValueError, UnicodeError) as err:
                raise Review("Non-JSON error") from err
            check_response(provider, exc.code, exc.headers, body)
            raise
