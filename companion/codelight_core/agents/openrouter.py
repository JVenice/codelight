"""OpenRouter usage meter.

Usage only: OpenRouter is a model host, not a coding agent, so this module has
no hooks, no listener, no transcripts, and deliberately declares no
``executables`` — probing for a binary would give a permanently-idle card with
nothing to report. The meter appears only once a credential is configured.

Two different numbers exist for an OpenRouter account, and they are NOT the
same thing:

* ``GET /api/v1/key`` — the per-KEY monthly spend cap: ``limit``,
  ``limit_remaining``, ``limit_reset`` ("monthly"), plus ``usage_monthly``.
  This is the budget that resets every month, so it is what this meter
  reports as ``monthly_pct`` (``(limit - limit_remaining) / limit``).
* ``GET /api/v1/credits`` — the ACCOUNT balance: ``total_credits -
  total_usage``. These are LIFETIME totals: ``total_credits`` is every credit
  ever purchased and ``total_usage`` every credit ever spent, so the ratio
  creeps toward 100% forever and never resets. Reported for context in the log
  only, never as the bar.

The earlier design reported the account-balance ratio as ``monthly_pct`` under
the theory that the balance is the binding constraint. It is — work stops when
the balance reaches zero — but presenting a non-resetting lifetime ratio under
a "Monthly" label is misleading: it read 92% (193.20 spent of 210 purchased
over the account's life) while the current month had used only $12.52 of the
$50 cap (25%). The monthly cap is the honest reading of "usage now".

If the key has no cap (``limit`` null), there is no monthly scope to measure,
so the meter hides rather than showing a lifetime ratio the label contradicts.

The cap resets on the 1st of each month (``limit_reset`` "monthly"); the reset
countdown is derived from that, since the response carries the cadence but not
the timestamp. Everything fails closed: any error hides the meter.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Callable

from codelight_core.agents import base
from codelight_core.timefmt import epoch, format_countdown


CREDITS_API = "https://openrouter.ai/api/v1/credits"
KEY_API = "https://openrouter.ai/api/v1/key"

# OpenRouter mark (simple-icons), fills with currentColor.
LOGO_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
    '<path fill="currentColor" d="M16.778 1.844v1.919q-.569-.026-1.138-.032-.708-.008-1.415.037'
    'c-1.93.126-4.023.728-6.149 2.237-2.911 2.066-2.731 1.95-4.14 2.75-.396.223-1.342.574-2.185.798'
    '-.841.225-1.753.333-1.751.333v4.229s.768.108 1.61.333c.842.224 1.789.575 2.185.799 1.41.798'
    ' 1.228.683 4.14 2.75 2.126 1.509 4.22 2.11 6.148 2.236.88.058 1.716.041 2.555.005v1.918l7.222'
    '-4.168-7.222-4.17v2.176c-.86.038-1.611.065-2.278.021-1.364-.09-2.417-.357-3.979-1.465-2.244'
    '-1.593-2.866-2.027-3.68-2.508.889-.518 1.449-.906 3.822-2.59 1.56-1.109 2.614-1.377 3.978'
    '-1.466.667-.044 1.418-.017 2.278.02v2.176L24 6.014Z"/></svg>'
)

# 48x48 1-bit render of LOGO_SVG for the ESP8266 screen.
LOGO_BITMAP = (
    "AAAAAAAAAAAAAAAAAAAAAcAAAAAAAfwAAAAAAf4AAAAAP/+AAAAAf//AAAAf///4AAAf///4AAH/"
    "////AAH/////AAf/////AAf/////AD//////AH//////A//////4A//////4////+f/A////8f/A"
    "///+Af4A///+AfwA///4AcAA///wAIAA//+AAAAA//+AAAAA///wAAAA///wAcAA///+AfwA///+"
    "Af4A////8f+A////8f/AA//////4A//////4AH//////AH//////AA//////AAf/////AAH/////"
    "AAH/////AAAf///4AAAf///4AAAAf/+AAAAAP/+AAAAAAf4AAAAAAfwAAAAAAIAAAAAAAAAAAAAA"
    "AAAA"
)

SPEC = base.AgentSpec(
    "openrouter",
    "OpenRouter",
    # No executables on purpose: see the module docstring. A model host is not
    # a coding-agent session, so there is no status to detect.
    # Color: openrouter.ai publishes <meta name="theme-color" content="rgb(255, 255, 255)">,
    # and the simple-icons OpenRouter mark is monochrome with no hex — so this
    # matches the codebase convention for monochrome brands (codex/cursor/grok/
    # ollama are all #FFFFFF) rather than asserting an unverified brand color.
    color="#FFFFFF",
    logo_svg=LOGO_SVG,
    logo_bitmap=LOGO_BITMAP,
)


def api_key(api_key_file: str = "") -> str:
    """OpenRouter API key: ``OPENROUTER_API_KEY`` first, then a configured key
    file. Env-or-file only — no inline secret in config. Never logged."""
    env = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if env:
        return env
    if api_key_file:
        try:
            with open(os.path.expanduser(api_key_file)) as stream:
                return stream.read().strip()
        except Exception:
            return ""
    return ""


def _get_json(url: str, key: str, timeout: int = 10) -> dict | None:
    """One authenticated GET. Returns the parsed body, or None on any failure."""
    req = urllib.request.Request(url, headers={
        "Authorization": f"Bearer {key}",
        "Accept": "application/json",
        "User-Agent": "codelight",
    })
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.loads(response.read())


def _number(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _next_month_start(now: datetime) -> datetime:
    """First instant of the next calendar month, UTC — when a monthly key cap
    resets. OpenRouter reports the cadence ("monthly"), not the timestamp."""
    if now.month == 12:
        return datetime(now.year + 1, 1, 1, tzinfo=timezone.utc)
    return datetime(now.year, now.month + 1, 1, tzinfo=timezone.utc)


def _account_balance(credits_api: str, key: str, log: Callable[[str], None]) -> None:
    """Log the account's LIFETIME balance for context. Never affects the bar,
    and a failure here must never hide the meter."""
    try:
        body = _get_json(credits_api, key)
        data = body.get("data") if isinstance(body, dict) else None
        if isinstance(data, dict):
            total = _number(data.get("total_credits"))
            used = _number(data.get("total_usage"))
            if total is not None and used is not None and total > 0:
                log(f"[openrouter-usage] account balance ${total - used:.2f} "
                    f"of ${total:.2f} lifetime credits ({used / total:.0%} used)")
    except Exception:
        pass


def get_usage(
    key: str,
    *,
    credits_api: str = CREDITS_API,
    key_api: str = KEY_API,
    log: Callable[[str], None] | None = None,
    now: datetime | None = None,
) -> dict | None:
    """OpenRouter's monthly spend-cap usage fraction.

    Returns ``{"monthly_pct": …}`` — the share of the key's monthly cap already
    spent (``(limit - limit_remaining) / limit``) — plus ``monthly_reset`` /
    ``monthly_reset_at`` for the 1st-of-next-month reset, or None to hide the
    meter. ``monthly_pct`` is a used-fraction (0.0-1.0), matching every other
    meter in this codebase.

    Returns None (meter hidden) on any issue: no key, rejected key, endpoint
    changed, malformed body, offline, or a key with no cap (no monthly scope to
    express)."""
    if not key:
        return None
    try:
        body = _get_json(key_api, key)
    except urllib.error.HTTPError as e:
        if log:
            log(f"[openrouter-usage] HTTP {e.code}: {e.reason}")
        return None
    except (json.JSONDecodeError, UnicodeDecodeError):
        if log:
            log("[openrouter-usage] malformed response")
        return None
    except Exception as e:
        if log:
            log(f"[openrouter-usage] request failed: {e}")
        return None

    data = body.get("data") if isinstance(body, dict) else None
    if not isinstance(data, dict):
        if log:
            log("[openrouter-usage] no data in key response")
        return None

    limit = _number(data.get("limit"))
    remaining = _number(data.get("limit_remaining"))
    reset_kind = str(data.get("limit_reset") or "").strip().lower()

    if log:
        _account_balance(credits_api, key, log)

    if limit is None:
        # No cap: there is no monthly window to measure. Showing the lifetime
        # account ratio instead would put an unbounded number under a "Monthly"
        # label, so hide the meter.
        if log:
            log("[openrouter-usage] key has no spend cap (no monthly scope)")
        return None
    if limit <= 0 or remaining is None:
        if log:
            log("[openrouter-usage] no readable key cap")
        return None

    used = max(0.0, limit - remaining)
    pct = max(0.0, min(1.0, used / limit))

    usage: dict = {"monthly_pct": pct}
    if reset_kind == "monthly":
        # Both halves of the reset pair must be derived from the SAME instant:
        # the vendor ships the cadence ("monthly"), not the timestamp, so the
        # reset is computed here. Using the wall clock for the countdown while
        # deriving the instant from an injected ``now`` lets the two disagree —
        # the countdown would read "--" for a reset the epoch puts in the future.
        reference = now or datetime.now(timezone.utc)
        reset_at = _next_month_start(reference)
        iso = reset_at.strftime("%Y-%m-%dT%H:%M:%SZ")
        usage["monthly_reset"] = format_countdown(
            int((reset_at - reference).total_seconds()))
        usage["monthly_reset_at"] = epoch(iso)
    if log:
        log(f"[openrouter-usage] key cap ${used:.2f} of ${limit:.2f} spent "
            f"({pct:.0%} used, {reset_kind or 'no reset'})")
    return usage


class OpenRouterAgent:
    """Usage-only agent. The credential is resolved on every poll so adding a
    key file (or exporting OPENROUTER_API_KEY before a restart) starts the
    meter without any further wiring."""

    def __init__(self, api_key_file: str = "",
                 log: Callable[[str], None] | None = None) -> None:
        self.api_key_file = api_key_file
        self.log = log

    def get_usage(self) -> dict | None:
        return get_usage(api_key(self.api_key_file), log=self.log)


def build_integration(config: dict, *,
                      log: Callable[[str], None] | None = None) -> base.AgentIntegration:
    """Config keys (~/.config/codelight/config.json, agents.openrouter):
    api_key_file (OpenRouter API key file; or set OPENROUTER_API_KEY),
    usage (default true)."""
    api_key_file = os.path.expanduser(str(config.get("api_key_file") or "").strip())
    usage_enabled = bool(config.get("usage", True))
    agent = OpenRouterAgent(api_key_file, log=log)

    return base.AgentIntegration(
        spec=SPEC,
        agent=agent,
        # Account-credit usage from OpenRouter's credits API. Hidden entirely
        # when no credential is configured.
        usage_fetcher=agent.get_usage if usage_enabled else None,
    )
