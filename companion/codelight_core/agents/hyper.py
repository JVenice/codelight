"""Charm Hyper usage meter.

Usage only: Hyper is Charm's coding-optimized inference provider (the official
provider for Crush) — a model host, not a coding agent — so this module has no
hooks, no listener, no transcripts, and deliberately declares no
``executables``: probing for a binary would only give every Crush user a
permanently-idle card with nothing to report. The card appears once a
credential is configured.

``GET https://hyper.charm.land/v1/credits`` is the only account endpoint Hyper
offers an API key. Probed 2026-10-16: ``/v1/usage``, ``/v1/me``, ``/v1/account``,
``/v1/plan``, ``/v1/subscription``, ``/v1/billing``, ``/v1/limits`` and their
``/api/v1/`` twins are all 404, while ``/v1/credits`` and ``/v1/teams`` answer
401 without a key — i.e. there is a credits route and nothing else behind auth
that reports quota::

    GET https://hyper.charm.land/v1/credits
    Authorization: Bearer sk-hyper-…      (docs/api/credits.html, 2026-10-16)
    -> {"balance": 100}                    # Hypercredits left for the team

Teams with hypercredit display switched off are handed ``{"balance_usd":
<float>}`` instead (the shape Crush's own Hyper client documents), and then
there is no HC figure to show.

**This meter reports a balance and nothing else.** The response carries no
allowance, no plan, no window and no reset timestamp, and Hyper publishes none
either — so nothing here is derived from it: no usage percentage, no quota, no
reset countdown, no plan label. A guessed denominator would be worse than no
bar: Hyper's free 100 HC/month is documented, but a balance pools that grant
with prepaid bundles that never expire and with whatever a previous cycle left
behind, so ``grant - balance`` is not "spent this cycle" and says nothing about
where in a cycle it was read. That is exactly the mislabelled-ratio failure
agents/openrouter.py (lifetime credits under a "Monthly" label) and
agents/ollama.py (an out-of-range percent converted rather than dropped) both
guard against.

**Consequence:** codelight's clients render ``limits`` bars (label / pct /
reset), and a balance is not a percentage, so this module emits no ``limits``
at all and the fetcher's own figure rides in the payload instead —
``balance_hc``, or ``balance_usd`` for a dollar-reporting account, plus
``balance_display``. The state layer normalizes that into a ``balance`` entry
and the clients (KDE, GNOME, VSCode, Android and its widget, and the CLI text
view) draw it as a text row, so the balance is visible without a bar being
invented.

Fail closed, as every other meter here does: no key, a rejected key, a malformed
or error body, an unreadable figure, or an offline host all hide the meter
rather than showing a number nothing supports.

STATUS: **VERIFIED LIVE (2026-10-16).** `GET /v1/credits` answers
`{"balance": 250}` and the fetcher returns `{"balance_hc": 250.0,
"balance_display": "250 HC"}`, with no `limits` and no reset. A rejected key
fails closed with `HTTP 401`. The one arm not yet seen live is the dollar shape
(`balance_usd`): Hyper only sends it to a team with hypercredit display
switched off.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Callable

from codelight_core.agents import base


CREDITS_API = "https://hyper.charm.land/v1/credits"

# Charm's own Hyper mark — the smiling "file" mascot, redrawn as a flat
# currentColor silhouette (rounded frame with a folded corner, two eyes and a
# smile) for the 24px client icons and the 48px screen. Source asset:
# https://hyper.charm.land/docs/img/logo.png
LOGO_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
    '<path fill="currentColor" fill-rule="evenodd" d="M4 2h10l6 6v14H4V2Zm2 2v16h12V9.5h-4.5V4H6Z"/>'
    '<path fill="currentColor" d="M8.8 10.6a.9.9 0 0 1 .9.9v1.6a.9.9 0 0 1-1.8 0v-1.6a.9.9 0 0 1'
    ' .9-.9Zm6.4 0a.9.9 0 0 1 .9.9v1.6a.9.9 0 0 1-1.8 0v-1.6a.9.9 0 0 1 .9-.9Z"/>'
    '<path fill="currentColor" d="M9.15 15.1h5.7a3.1 3.1 0 0 1-5.7 0Z"/></svg>'
)

# 48x48 1-bit render of LOGO_SVG for the ESP8266 screen.
LOGO_BITMAP = (
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAP//+AAAAP///AAAAP///gAAAP///wAAAPAAH4AAAPAAH8AAAPAAH+AAAPAAH/"
    "AAAPAAH/gAAPAAH/wAAPAAH/4AAPAAH/8AAPAAH/8AAPAAH/8AAPAAH/8AAPAAAA8AAPAAAA8AAPDgBw8AAPDwDw8AAPHw"
    "D48AAPHwD48AAPHwD48AAPHwD48AAPDgBw8AAPAAAA8AAPAAAA8AAPA//A8AAPAf+A8AAPAP8A8AAPAH4A8AAPAAAA8"
    "AAPAAAA8AAPAAAA8AAPAAAA8AAPAAAA8AAPAAAA8AAP////8AAP////8AAP////8AAP////8AAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAA"
)

# Charm's published brand palette defines --charm-charple as #6b50ff ("charm
# purple", the accent the Hyper docs use for --vp-c-brand-1); the dominant
# colour of Hyper's own logo asset measures #6D47E8, i.e. the same purple. So
# the brand colour is the vendor's, not an invented hex.
SPEC = base.AgentSpec(
    "hyper",
    "Charm Hyper",
    # No executables on purpose: see the module docstring. Hyper is a model
    # host, so there is no session to detect.
    color="#6B50FF",
    logo_svg=LOGO_SVG,
    logo_bitmap=LOGO_BITMAP,
)


def api_key(api_key_file: str = "") -> str:
    """Hyper API key: ``HYPER_API_KEY`` first, then a configured key file.

    Env-or-file only — no inline secret in config. Never logged. ``HYPER_API_KEY``
    is the variable Hyper's own docs and every Hyper-aware tool look for.
    """
    env = os.environ.get("HYPER_API_KEY", "").strip()
    if env:
        return env
    if api_key_file:
        try:
            with open(os.path.expanduser(api_key_file)) as stream:
                return stream.read().strip()
        except Exception:
            return ""
    return ""


def _amount(value) -> float | None:
    """A numeric balance, or None.

    Booleans are rejected: ``True`` is an int in Python and would otherwise read
    as a balance of 1. Strings are rejected too — Hyper sends a JSON number, so
    a quoted figure is a contract change and belongs in the fail-closed path,
    not in a bar.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _display(amount: float, unit: str) -> str:
    """``100 HC`` / ``$12.50``.

    HC is printed trimmed (``:g``) because Hyper reports a whole-credit count and
    a trailing ``.0`` would imply a precision it does not report; dollars keep
    two decimals, being money.
    """
    if unit == "HC":
        return f"{amount:g} HC"
    return f"${amount:.2f}"


def get_usage(
    key: str,
    *,
    credits_api: str = CREDITS_API,
    log: Callable[[str], None] | None = None,
) -> dict | None:
    """Charm Hyper's Hypercredit (HC) balance, and nothing derived from it.

    Returns ``{"balance_hc": <float>, "balance_display": "<n> HC"}`` for an
    account that reports Hypercredits, or ``{"balance_usd": …}`` for one that
    reports dollars because hypercredit display is switched off. No
    ``*_pct`` and no ``*_reset`` keys are emitted — see the module docstring —
    so clients draw no bar, which is the honest rendering of a balance.

    Returns None (meter hidden) on any issue: no key, rejected key, error body,
    endpoint changed, malformed or non-numeric balance, offline.
    """
    if not key:
        return None
    req = urllib.request.Request(credits_api, headers={
        "Authorization": f"Bearer {key}",
        "Accept": "application/json",
        "User-Agent": "codelight",
    })
    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            raw = response.read()
    except urllib.error.HTTPError as e:
        # Reason only: a Hyper error body is not ours to put in the log, and it
        # can name an account. The key is never logged either.
        if log:
            log(f"[hyper-usage] HTTP {e.code}: {e.reason}")
        return None
    except Exception as e:
        if log:
            log(f"[hyper-usage] request failed: {e}")
        return None

    try:
        body = json.loads(raw.decode("utf-8", errors="replace"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        if log:
            log("[hyper-usage] malformed response")
        return None
    if not isinstance(body, dict):
        if log:
            log("[hyper-usage] unexpected body")
        return None

    # Hyper's documented error envelope: {"error": {"message", "type", "code"}}.
    # A 200 carrying it means the contract moved; log the type, never the
    # message (it can name an account).
    error = body.get("error")
    if isinstance(error, dict):
        if log:
            log(f"[hyper-usage] API error: {str(error.get('type') or 'unknown')}")
        return None

    balance_hc = _amount(body.get("balance"))
    balance_usd = _amount(body.get("balance_usd"))
    if balance_hc is None and balance_usd is None:
        if log:
            log("[hyper-usage] no balance in response")
        return None

    usage: dict = {}
    if balance_hc is not None:
        # Passed through unclamped: a negative balance (an overdrawn team) is a
        # real state, and nothing here reads it as a percentage.
        usage["balance_hc"] = balance_hc
        usage["balance_display"] = _display(balance_hc, "HC")
    if balance_usd is not None:
        usage["balance_usd"] = balance_usd
        usage["balance_display"] = _display(balance_usd, "USD")

    if log:
        # No percentage to report: say what the vendor said, in its own unit.
        log(f"[hyper-usage] balance {usage['balance_display']}"
            + (" (hypercredit display off)" if balance_hc is None else ""))
    # No `limits` list: the state layer derives it, and there is no window here
    # to give it one.
    return usage


class HyperAgent:
    """Usage-only agent. The credential is resolved on every poll, so creating
    the key file later (or exporting HYPER_API_KEY before a restart) starts the
    meter without any further wiring."""

    def __init__(self, api_key_file: str = "",
                 log: Callable[[str], None] | None = None) -> None:
        self.api_key_file = api_key_file
        self.log = log

    def get_usage(self) -> dict | None:
        return get_usage(api_key(self.api_key_file), log=self.log)


def build_integration(config: dict, *,
                      log: Callable[[str], None] | None = None) -> base.AgentIntegration:
    """Config keys (~/.config/codelight/config.json, agents.hyper):
    api_key_file (Hyper API key file; or set HYPER_API_KEY),
    usage (default true)."""
    api_key_file = os.path.expanduser(str(config.get("api_key_file") or "").strip())
    usage_enabled = bool(config.get("usage", True))
    agent = HyperAgent(api_key_file, log=log)

    return base.AgentIntegration(
        spec=SPEC,
        agent=agent,
        # The team's Hypercredit balance. Hidden entirely when no credential is
        # configured, and it contributes no bar (see the module docstring).
        usage_fetcher=agent.get_usage if usage_enabled else None,
    )
