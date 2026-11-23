"""Cline / ClinePass usage meter.

Usage only: Cline is a coding agent but codelight reports this account's
subscription windows rather than a session, so there are no hooks, no
listener, no transcripts, and deliberately no ``executables`` — a permanently
idle card with nothing to report helps nobody. The meter appears only once a
credential is configured.

Endpoint (verified against a working third-party client,
EDM115/cline-usage-tool, 2026-10-08)::

    GET https://api.cline.bot/api/v1/users/me/plan/usage-limits
    Authorization: Bearer $CLINE_API_KEY

Response shape, verified live 2026-10-09:

    {"data": {"limits": [{"type": "five_hour" | "weekly" | "monthly",
                          "percentUsed": <0-100>,
                          "resetsAt": "<ISO-8601>"}]},
     "success": true}

The 2026-10-08 third-party docs described a bare ``{"limits": [...]}`` body;
the live API wraps it in a ``data`` envelope with a ``success`` flag, so this
module accepts both. ``resetsAt`` is absent while a window has 0% used.

A successful **null** response is normal and meaningful: it means the account
has no active ClinePass, so the meter hides instead of reading 0%.

This endpoint is NOT in Cline's public API reference — it is used by the Cline
dashboard, and the third-party client that documents it notes the shapes are
"intentionally kept narrow". Accordingly this module keeps a narrow shape and
fails closed on anything unexpected.

STATUS: VERIFIED LIVE (2026-10-09) against the real API — HTTP 200, all three
windows parsed. The first run surfaced the `data` envelope above, which the
initial parse missed. The key is normally wired through
`agents.cline.api_key_file` (~/.config/codelight/cline-api-key, 0600) rather
than the environment: an exported `CLINE_API_KEY` is inherited by every child
process of that shell, so a file scoped to codelight is the safer home for it.

Credential handling is env-or-file like every other meter here, but note that a
non-exported shell variable never reaches the daemon, so on any machine that
keeps these provider keys unexported (for interactive use only, or to keep them
out of unrelated child processes) the meter must be wired through
`agents.cline.api_key_file` instead of the environment. When ClinePass
credentials do exist locally they live at
~/.cline/data/settings/providers.json (WorkOS OAuth, short-lived ~1h tokens) —
NOT secrets.json. This module reads an API key (CLINE_API_KEY, from
app.cline.bot -> Account -> API Keys), which is the durable credential; the
OAuth token would need refresh handling and is out of scope.

DISPLAY CAVEAT: this module emits session, weekly AND monthly, but
`state.py::_usage_limits` builds bars for weekly+session and only falls back to
monthly when neither is present — so the monthly window (often the meaningful
one) is not rendered by clients, and the Plasma widget caps at two bars
(FullRepresentation.qml). The numbers are all in the payload; the bar is what is
missing.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Callable

from codelight_core.agents import base
from codelight_core.timefmt import epoch, format_iso_countdown


USAGE_API = "https://api.cline.bot/api/v1/users/me/plan/usage-limits"

# Cline's icon, per its own repo assets, fills with currentColor.
LOGO_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
    '<path fill="currentColor" d="M12 2 3.5 7v10L12 22l8.5-5V7Zm0 2.3 6.5 3.8v7.8L12 19.7'
    ' 5.5 15.9V8.1Z"/>'
    '<path fill="currentColor" d="M12 7.2 8.2 9.4v5.2L12 16.8l3.8-2.2V9.4Zm0 2.2 1.8 1v2.4'
    'l-1.8 1-1.8-1v-2.4Z"/></svg>'
)

# 48x48 1-bit render of LOGO_SVG for the ESP8266 screen.
LOGO_BITMAP = (
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAP8AAAAAAf+AAAAAB//gAAAAB//wAAAAf//+AAAAf//+AAAD//"
    "//wAAH////4AA//+f//AB//8P//gB//n5//gB//n4//gB/4//n/gB/5//n/gB/n//5/gB/n//5/g"
    "B/n//5/gB/n//5/gB/n+f5/gB/n+f5/gB/n+f5/gB/n+f5/gB/n//5/gB/n//5/gB/n//5/gB/n/"
    "/5/gB/n//5/gB/n//5/gB/5//n/gB/4//n/gB//n4//gB//n5//gB//8P//gA//+f//AAH////4A"
    "AD////wAAAf//+AAAAf//+AAAAB//wAAAAB//gAAAAAf+AAAAAAP8AAAAAAAAAAAAAAAAAAAAAAA"
    "AAAA"
)

# Cline's published brand blue.
SPEC = base.AgentSpec(
    "cline",
    "Cline",
    # No executables on purpose: see the module docstring.
    color="#5856D6",
    logo_svg=LOGO_SVG,
    logo_bitmap=LOGO_BITMAP,
)

# The three windows ClinePass exposes, mapped onto codelight's meter prefixes.
_WINDOWS = {
    "five_hour": "session",
    "weekly": "weekly",
    "monthly": "monthly",
}


def api_key(api_key_file: str = "") -> str:
    """Cline API key: ``CLINE_API_KEY`` first, then a configured key file.
    Env-or-file only — no inline secret in config. Never logged."""
    env = os.environ.get("CLINE_API_KEY", "").strip()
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


def get_usage(
    key: str,
    *,
    usage_api: str = USAGE_API,
    log: Callable[[str], None] | None = None,
) -> dict | None:
    """ClinePass's five-hour, weekly and monthly usage fractions.

    Returns ``{"session_pct": …, "weekly_pct": …, "monthly_pct": …}`` plus
    ``<prefix>_reset`` (countdown string) and ``<prefix>_reset_at`` (epoch
    seconds) per window reported. A window the plan does not have is omitted so
    its bar hides rather than reading 0%; when no window is readable the whole
    meter is hidden. Returns None on any issue — no key, rejected key, no
    ClinePass on the account, endpoint changed, offline."""
    if not key:
        return None
    req = urllib.request.Request(usage_api, headers={
        "Authorization": f"Bearer {key}",
        "Accept": "application/json",
        "User-Agent": "codelight",
    })
    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            raw = response.read()
    except urllib.error.HTTPError as e:
        if log:
            log(f"[cline-usage] HTTP {e.code}: {e.reason}")
        return None
    except Exception as e:
        if log:
            log(f"[cline-usage] request failed: {e}")
        return None

    # A null body is a valid "no ClinePass on this account" answer.
    text = raw.decode("utf-8", errors="replace").strip()
    if not text or text == "null":
        if log:
            log("[cline-usage] no active ClinePass (empty plan response)")
        return None
    try:
        body = json.loads(text)
    except (json.JSONDecodeError, UnicodeDecodeError):
        if log:
            log("[cline-usage] malformed response")
        return None

    # The live API wraps the payload in a `data` envelope with a `success`
    # flag: {"data": {"limits": [...]}, "success": true}. Third-party clients
    # (and the 2026-10-08 docs) described the bare `{"limits": [...]}` shape,
    # so accept both: prefer a top-level `limits`, else unwrap `data`.
    container = body
    if isinstance(body, dict) and "limits" not in body and isinstance(body.get("data"), dict):
        container = body["data"]
    limits = container.get("limits") if isinstance(container, dict) else None
    if not isinstance(limits, list):
        if log:
            log("[cline-usage] no limits in response")
        return None

    usage: dict = {}
    for entry in limits:
        if not isinstance(entry, dict):
            continue
        prefix = _WINDOWS.get(str(entry.get("type") or "").strip().lower())
        if prefix is None:
            # A window type we do not know: log it, never guess a mapping.
            if log:
                log(f"[cline-usage] unknown window type: {entry.get('type')!r}")
            continue
        pct = _number(entry.get("percentUsed"))
        if pct is None:
            if log:
                log(f"[cline-usage] {prefix} unreadable: {json.dumps(entry)[:120]}")
            continue
        usage[f"{prefix}_pct"] = max(0.0, min(1.0, pct / 100.0))
        resets_at = entry.get("resetsAt")
        if isinstance(resets_at, str) and resets_at:
            usage[f"{prefix}_reset"] = format_iso_countdown(resets_at)
            usage[f"{prefix}_reset_at"] = epoch(resets_at)

    if not usage:
        if log:
            log("[cline-usage] no readable window")
        return None

    if log:
        log("[cline-usage] " + " ".join(
            f"{p}={usage[f'{p}_pct']:.0%}"
            for p in ("session", "weekly", "monthly")
            if f"{p}_pct" in usage))
    # No `limits` list: the state layer derives and overwrites it.
    return usage


class ClineAgent:
    """Usage-only agent. The credential is resolved on every poll so adding a
    key file (or exporting CLINE_API_KEY before a restart) starts the meter
    without any further wiring."""

    def __init__(self, api_key_file: str = "",
                 log: Callable[[str], None] | None = None) -> None:
        self.api_key_file = api_key_file
        self.log = log

    def get_usage(self) -> dict | None:
        return get_usage(api_key(self.api_key_file), log=self.log)


def build_integration(config: dict, *,
                      log: Callable[[str], None] | None = None) -> base.AgentIntegration:
    """Config keys (~/.config/codelight/config.json, agents.cline):
    api_key_file (Cline API key file; or set CLINE_API_KEY),
    usage (default true)."""
    api_key_file = os.path.expanduser(str(config.get("api_key_file") or "").strip())
    usage_enabled = bool(config.get("usage", True))
    agent = ClineAgent(api_key_file, log=log)

    return base.AgentIntegration(
        spec=SPEC,
        agent=agent,
        # ClinePass window usage. Hidden entirely when no credential is
        # configured, or when the account has no active ClinePass.
        usage_fetcher=agent.get_usage if usage_enabled else None,
    )
