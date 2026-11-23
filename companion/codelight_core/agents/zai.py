"""z.ai (GLM coding plan) usage meter.

Usage only: z.ai is a model host, not a coding agent, so this module has no
hooks, no listener, no transcripts, and deliberately declares no
``executables`` — probing for a binary would give a permanently-idle card with
nothing to report. The meter appears only once a credential is configured.

``GET /api/monitor/usage/quota/limit`` (verified live 2026-10-08) returns::

    {"code": 200, "success": true,
     "data": {"level": "lite",
              "limits": [
                {"type": "CREDIT_LIMIT", "unit": 3, "number": 5,
                 "usage": 2000, "currentValue": 0, "remaining": 2000,
                 "percentage": 0},
                {"type": "CREDIT_LIMIT", "unit": 6, "number": 1,
                 "usage": 10000, "currentValue": 7210, "remaining": 2789,
                 "percentage": 72, "nextResetTime": 1791836038984}]}}

Two windows, matching the plan's 5-hour and weekly allowances. ``percentage``
is already a percent USED (0-100); ``nextResetTime`` is epoch milliseconds.

UNVERIFIED ASSUMPTION, deliberately isolated: the ``unit``/``number`` pair
(3/5 and 6/1) is undocumented, so this module does NOT decode it. It orders
the windows by total ``usage`` ascending — the smaller allowance is the
shorter window — which maps the observed data correctly (2000 -> session,
10000 -> weekly). If z.ai ever adds a third window, or reorders them, the
mapping is what breaks: every raw limit is logged each poll so a mismatch is
visible rather than silent. Decode ``unit``/``number`` before trusting this
if it ever looks wrong.

Like the other undocumented-endpoint fetchers here, everything fails closed:
any error hides the meter rather than guessing.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Callable

from codelight_core.agents import base
from codelight_core.timefmt import format_epoch_countdown


QUOTA_API = "https://api.z.ai/api/monitor/usage/quota/limit"

# Neutral placeholder mark, NOT a claimed brand logo: z.ai has no simple-icons
# entry (checked 2026-10-08). A rounded square with a Z, fill=currentColor so
# clients can tint it. Replace with the official mark when one is available.
LOGO_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
    '<rect x="2" y="2" width="20" height="20" rx="4.5" fill="none" '
    'stroke="currentColor" stroke-width="1.6"/>'
    '<path fill="currentColor" d="M8.2 8h7.6v1.7l-4.7 4.6h4.7V16H8.2v-1.7'
    'l4.7-4.6H8.2Z"/></svg>'
)

# 48x48 1-bit render of LOGO_SVG for the ESP8266 screen.
LOGO_BITMAP = (
    "AAAAAAAAAf////+AAf////+AD//////wH//////4H//////4H//////4f+AAAAf+f+AAAAf+f4AA"
    "AAH+f4AAAAH+fgAAAAB+fgAAAAB+fgAAAAB+fgAAAAB+fgH//4B+fgH//4B+fgH//4B+fgH//4B+"
    "fgH//4B+fgH//4B+fgAH/4B+fgAP/wB+fgA//gB+fgA//AB+fgD/8AB+fgH/4AB+fgH//4B+fgH/"
    "/4B+fgH//4B+fgH//4B+fgH//4B+fgH//4B+fgAAAAB+fgAAAAB+fgAAAAB+fgAAAAB+f4AAAAH+"
    "f4AAAAH+f+AAAAf+f+AAAAf+H//////4H//////4H//////4D//////wAf////+AAf////+AAAAA"
    "AAAA"
)

SPEC = base.AgentSpec(
    "zai",
    "z.ai",
    # No executables on purpose: see the module docstring.
    # Color: z.ai publishes <meta name="theme-color" content="#F4F6F8">.
    color="#F4F6F8",
    logo_svg=LOGO_SVG,
    logo_bitmap=LOGO_BITMAP,
)


def api_key(api_key_file: str = "") -> str:
    """z.ai API key: ``ZAI_API_KEY`` first, then a configured key file.
    Env-or-file only — no inline secret in config. Never logged."""
    env = os.environ.get("ZAI_API_KEY", "").strip()
    if env:
        return env
    if api_key_file:
        try:
            with open(os.path.expanduser(api_key_file)) as stream:
                return stream.read().strip()
        except Exception:
            return ""
    return ""


def _number(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _window(entry: dict, log: Callable[[str], None] | None, idx: int) -> float | None:
    """One limit entry's used fraction (0.0-1.0), or None if unreadable.

    Prefers ``percentage`` (already percent-used); falls back to
    ``currentValue / usage``. Both are used-fractions, matching every other
    meter in this codebase."""
    raw = entry.get("percentage")
    pct = _number(raw)
    if pct is None:
        used = _number(entry.get("currentValue"))
        total = _number(entry.get("usage"))
        if used is not None and total:
            pct = used / total * 100.0
    if pct is None:
        if log:
            log(f"[zai-usage] limit[{idx}] unreadable: {json.dumps(entry)[:120]}")
        return None
    return max(0.0, min(1.0, pct / 100.0))


def get_usage(
    key: str,
    *,
    quota_api: str = QUOTA_API,
    log: Callable[[str], None] | None = None,
) -> dict | None:
    """z.ai's session (5-hour) and weekly usage fractions.

    Returns ``{"session_pct": …, "weekly_pct": …}`` plus ``weekly_reset`` when
    the endpoint supplies one. A window that is missing or unreadable is left
    out so its bar disappears instead of reading 0%; when neither window
    survives, the whole meter is hidden. Returns None on any issue — no key,
    rejected key, endpoint changed, offline."""
    if not key:
        return None
    req = urllib.request.Request(quota_api, headers={
        "Authorization": f"Bearer {key}",
        "Accept": "application/json",
        "User-Agent": "codelight",
    })
    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            body = json.loads(response.read())
    except urllib.error.HTTPError as e:
        if log:
            log(f"[zai-usage] HTTP {e.code}: {e.reason}")
        return None
    except (json.JSONDecodeError, UnicodeDecodeError):
        if log:
            log("[zai-usage] malformed response")
        return None
    except Exception as e:
        if log:
            log(f"[zai-usage] request failed: {e}")
        return None

    data = body.get("data") if isinstance(body, dict) else None
    if not isinstance(data, dict):
        if log:
            log("[zai-usage] no data in response")
        return None
    limits = data.get("limits")
    if not isinstance(limits, list):
        if log:
            log("[zai-usage] no limits in response")
        return None

    entries = [e for e in limits if isinstance(e, dict)]
    if not entries:
        if log:
            log("[zai-usage] empty limits list")
        return None

    if log:
        log(f"[zai-usage] level={data.get('level')} limits="
            + json.dumps(entries)[:220])

    # Smaller total allowance == shorter window. See the module docstring:
    # unit/number is undocumented and deliberately not decoded here.
    def _total(e: dict) -> float:
        return _number(e.get("usage")) or float("inf")

    ordered = sorted(entries, key=_total)
    usage: dict = {}

    session = _window(ordered[0], log, 0)
    if session is not None:
        usage["session_pct"] = session
    if len(ordered) > 1:
        weekly = _window(ordered[1], log, 1)
        if weekly is not None:
            usage["weekly_pct"] = weekly
        # The state layer reads "<prefix>_reset" as a formatted countdown string
        # and "<prefix>_reset_at" as epoch seconds (see codex._meter_fields) —
        # a raw epoch in "_reset" would render as a bare number. z.ai reports
        # nextResetTime in epoch milliseconds.
        reset_ms = _number(ordered[1].get("nextResetTime"))
        if reset_ms and reset_ms > 0:
            reset_at = int(reset_ms / 1000)
            usage["weekly_reset"] = format_epoch_countdown(reset_at)
            usage["weekly_reset_at"] = reset_at

    if not usage:
        if log:
            log("[zai-usage] no readable window")
        return None

    # No `limits` list: the state layer derives and overwrites it.
    return usage


class ZaiAgent:
    """Usage-only agent. The credential is resolved on every poll so adding a
    key file (or exporting ZAI_API_KEY before a restart) starts the meter
    without any further wiring."""

    def __init__(self, api_key_file: str = "",
                 log: Callable[[str], None] | None = None) -> None:
        self.api_key_file = api_key_file
        self.log = log

    def get_usage(self) -> dict | None:
        return get_usage(api_key(self.api_key_file), log=self.log)


def build_integration(config: dict, *,
                      log: Callable[[str], None] | None = None) -> base.AgentIntegration:
    """Config keys (~/.config/codelight/config.json, agents.zai):
    api_key_file (z.ai API key file; or set ZAI_API_KEY),
    usage (default true)."""
    api_key_file = os.path.expanduser(str(config.get("api_key_file") or "").strip())
    usage_enabled = bool(config.get("usage", True))
    agent = ZaiAgent(api_key_file, log=log)

    return base.AgentIntegration(
        spec=SPEC,
        agent=agent,
        # Session + weekly usage fractions from z.ai's quota API. Hidden
        # entirely when no credential is configured.
        usage_fetcher=agent.get_usage if usage_enabled else None,
    )
