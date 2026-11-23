# codelight - coding-agent status & remote control

Live status, usage, conversation following, and **remote-control prompts** for
supported coding agents. Watch grouped working/waiting/idle state on a desk
screen, phone, GNOME and KDE Plasma panels, or in VSCode — and, when you're
away from the keyboard, **approve permission prompts and answer agent
questions** from supported clients. Pick and choose whatever suits your needs:

## Currently supported agents

| Agent | Status | Usage | Permissions | Questions | Conversation |
|---|---|---|---|---|---|
| Claude Code | ✅ | ✅ | ✅ | ✅ | ✅ |
| Codex CLI / IDE extension | ✅ | ✅ | ✅ | ✅ | ✅ |
| GitHub Copilot / Copilot Chat | ✅ | ✅ <sup>1</sup> | ✅ | ✅ <sup>2</sup> | ✅ |
| Cursor (IDE / `cursor-agent` CLI) | ✅ | ✅ <sup>3</sup> | ✅ <sup>4</sup> | — <sup>5</sup> | ✅ |
| Grok (xAI) | ✅ | — <sup>6</sup> | — <sup>7</sup> | — <sup>7</sup> | ✅ |
| OpenCode | ✅ <sup>8</sup> | ✅ <sup>9</sup> | ✅ <sup>11</sup> | ✅ | ✅ <sup>10</sup> |
| Ollama Cloud | — <sup>12</sup> | ✅ <sup>13</sup> | — <sup>12</sup> | — <sup>12</sup> | — <sup>12</sup> |
| OpenRouter | — <sup>14</sup> | ✅ <sup>15</sup> | — <sup>14</sup> | — <sup>14</sup> | — <sup>14</sup> |
| z.ai (GLM coding plan) | — <sup>14</sup> | ✅ <sup>16</sup> | — <sup>14</sup> | — <sup>14</sup> | — <sup>14</sup> |
| Cline / ClinePass | — <sup>14</sup> | ✅ <sup>17</sup> | — <sup>14</sup> | — <sup>14</sup> | — <sup>14</sup> |
| Charm Hyper | — <sup>14</sup> | — <sup>18</sup> | — <sup>14</sup> | — <sup>14</sup> | — <sup>14</sup> |

<sub>
1. Copilot usage is the organization's pooled monthly AI-credit meter — needs `agents.copilot.github_org` and a token.<br>
2. Copilot answers questions only where the IDE hook path exposes them.<br>
3. Cursor shows a monthly included-usage meter read from the local Cursor auth token (no setup); it hides if you are not signed in to the IDE.<br>
4. Cursor remote-allow bypasses the prompt in the IDE; the `cursor-agent` CLI is deny-only (its own command allowlist still prompts).<br>
5. Cursor exposes no agent-asks-the-user hook to intercept.<br>
6. No Grok usage meter: the CLI runs on the SuperGrok subscription, whose weekly rate limit is not machine-readable (cookie-gated web page, and the CLI's OAuth token is rejected by the rate-limit API). xAI's separate developer-API credit pool *is* readable (opt-in via a billing management key) but the subscription-based CLI never draws on it, so it would always read ~0%. See [companion/AGENTS.md](companion/AGENTS.md) for the two-wallets detail.<br>
7. Grok's single blocking hook cannot approve remotely, and it has no agent-asks-the-user hook.<br>
8. OpenCode has no hooks; codelight follows its local HTTP server's event stream (run `opencode serve --port 4096`, or set `agents.opencode.server_url`).<br>
9. OpenCode is BYOK (no provider quota), so the meter is an opt-in monthly $-budget you set (`agents.opencode.monthly_budget_usd`) against spend read from its local store — a tracking budget, not an enforced limit.<br>
10. OpenCode conversation following reads the active session's messages from the server API (needs the server running, per note 8).<br>
11. OpenCode remote approval works for prompts initiated via the server API — including instructions you send from codelight (remote steering). Prompts typed at OpenCode's interactive TUI raise a legacy permission the TUI handles locally and won't dismiss on an external reply (an OpenCode-side limitation, like the Cursor CLI). It can also *send* new instructions to a running agent — the first agent codelight can drive, not just observe.<br>
12. Ollama Cloud is a model host rather than a coding agent, so codelight reports its usage and nothing else: there is no session to follow, and no local `ollama` binary is probed for — a model server is not a coding-agent session.<br>
13. **Ollama Cloud reads `GET /api/balance`** — its replacement for the quota fields removed from `/api/usage` (ollama/ollama#18829). Two shapes are handled: current credit plans (`included.allowance_usd` / `balance_usd` / `period.until`, percent derived as `(allowance - balance) / allowance`, shown as a monthly bar) and legacy plans (`included.session` / `included.weekly` with `remaining_percent`, inverted to a used fraction, shown as session/weekly bars). Both carry the provider's own reset timestamps. Percentages are deliberately **not clamped**: overspending gives >100% used and a top-up gives <0%, both real states. An out-of-range `remaining_percent` yields no percentage rather than a converted one. Needs `OLLAMA_API_KEY` or `agents.ollama.api_key_file`.<br>
14. A model host rather than a coding agent: codelight reports its usage and nothing else. There is no session to follow and no local binary is probed for.<br>
15. **OpenRouter reports the key's monthly spend cap** from `GET /api/v1/key` — `(limit - limit_remaining) / limit`, with the reset countdown derived from the response's `monthly` cadence because it carries no timestamp. The account balance from `/api/v1/credits` is deliberately *not* the bar: those are lifetime totals that never reset, so the ratio would creep toward 100% under a "Monthly" label; it is logged for context only. A key with no cap has no monthly scope to measure, so the meter hides. Needs `OPENROUTER_API_KEY` or `agents.openrouter.api_key_file`, and hides itself if missing or rejected.<br>
16. **z.ai reports the plan's 5-hour and weekly windows** from `GET /api/monitor/usage/quota/limit`, including a real weekly reset countdown. Needs `ZAI_API_KEY` or `agents.zai.api_key_file`. The endpoint's undocumented `unit`/`number` encoding is deliberately not decoded — windows are ordered by total allowance, and every raw limit is logged each poll so a mis-mapping is visible. See `agents/zai.py`.<br>
17. **ClinePass reports five-hour, weekly and monthly windows** from `GET /api/v1/users/me/plan/usage-limits`, including per-window reset countdowns. Needs `CLINE_API_KEY` (app.cline.bot → Account → API Keys) or `agents.cline.api_key_file`. That endpoint is not in Cline's public API reference — it is used by the Cline dashboard — so the parse is deliberately narrow and fails closed; a `null` response means the account has no active ClinePass and the meter hides. Epoch note: Cline returns `resetsAt` as ISO-8601. See `agents/cline.py`.<br>
18. **Charm Hyper reports a balance and no window at all.** `GET /v1/credits` is the only account route a Hyper API key can reach — checked 2026‑10‑16: `/v1/usage`, `/v1/me`, `/v1/account`, `/v1/plan`, `/v1/subscription` and `/v1/billing` are 404, while `/v1/credits` and `/v1/teams` answer 401 without a key. It returns a bare Hypercredit figure (`{"balance": 100}`), or `balance_usd` for teams with hypercredit display switched off: no allowance, no plan, no reset, nothing to divide by. So the meter emits the **balance only** — no usage percentage and no countdown is derived from it. A balance is not a percentage, so no bar is drawn; instead the state layer normalizes the vendor's own figure into a `balance` entry (`{"text": "249 HC", "hc": 249.0}`) which the KDE, GNOME, VSCode and Android clients render as a text row, alongside the raw `balance_hc` / `balance_usd` / `balance_display` keys that are also logged every poll. Needs `HYPER_API_KEY` or `agents.hyper.api_key_file`. Verified live 2026-10-16 (`{"balance": 250}` → `250 HC`, no `limits`, no reset; a rejected key gives `HTTP 401`). See `agents/hyper.py`.
</sub>

<br>Agent-specific setup, caveats, and config keys live in
[companion/AGENTS.md](companion/AGENTS.md).

| Component | Description | Example
|---|---|---|
| [**companion/**](companion/README.md) | Python daemon that detects supported agents, installs their hooks, polls usage where available, pushes status over WebSocket + D-Bus, and brokers remote control. |
| [**screen/**](screen/README.md) | ESP8266 firmware for the GeekMagic Ultra — renders usage bars and status | <img src="assets/demo.jpg" width="600" alt="GeekMagic Ultra showing the codelight IDLE screen"> |
| [**android/**](android/README.md) | Responsive Android widget + Status and Conversation views, permission review, and question answering | <img src="assets/android-widget-compact.jpg" width="280" alt="Compact codelight Android widget"> |
| [**gnome-extension/**](gnome-extension/README.md) | GNOME Shell panel extension: status + approve/answer prompts from a popup | <img src="assets/gnome-extension-grouped.png" width="600" alt="Grouped codelight GNOME Shell popup">|
| [**kde-plasma/**](kde-plasma/README.md) | KDE Plasma 6 panel/tray icon + resizable desktop widget: status & usage | <img src="assets/kde-plasma-tray-popup.png" width="458" alt="codelight KDE Plasma tray popup with grouped agent status and usage">|
| [**vscode-extension/**](vscode-extension/README.md) | VSCode status bar + answers supported agent questions in the editor | |

## Remote control

Run the companion with `--remote-control` (requires `--secret`) and codelight
takes over supported interactive prompts, pushing them to any connected
client so you can respond from wherever you are:

- **Permission prompts** (Allow / Deny) — from the **Android app** or the
  **GNOME panel**.
- **Questions** (multiple-choice + free text) - from the **Android app**,
  the **GNOME panel**, or **VSCode** (a themed WebView in the editor).
- **Send instructions** (remote steering) — for agents that expose a control
  API (currently OpenCode): type a new instruction to a running agent from the
  **Android app** — the first agent codelight can *drive*, not just observe.

Whoever answers first wins. If no capable client is connected, codelight falls
through to the agent's built-in prompt. See
[companion/README.md](companion/README.md#remote-control); agent-specific
prompt details live in [companion/AGENTS.md](companion/AGENTS.md).

Persistent folder and exact-command approvals are stored once in codelight's
agent-neutral policy and enforced in the shared hook path. See
[Persistent folder and command approvals](companion/README.md#persistent-folder-and-command-approvals).

The status UIs all show the same core information:
<table border="1" padding="3"><tr>
<td align="center"><img src="assets/screen-working.svg" width="160"></td>
<td align="center"><img src="assets/screen-waiting.svg" width="160"></td>
<td align="center"><img src="assets/screen-idle.svg" width="160"></td>
<tr><td>Agent working</td><td>Waiting for user input</td><td>Ready for a new task</td>
</tr></table>


## Architecture

```mermaid
flowchart LR
    A1["Supported agent"] -->|hooks| D
    A2["Supported agent"] -->|hooks| D
    A3["Hookless agent<br/>(e.g. OpenCode)"] -->|HTTP server + SSE| D

    subgraph D["codelight.py daemon"]
        SOCK["Unix socket thread<br/>receives hook events"]
        LISTEN["Background listener<br/>follows server event streams"]
        REG["Agent registry<br/>metadata + hook modes + branding"]
        USAGE["Multi-agent usage poller"]
        WS["WebSocket server :8765"]
        DBUS["D-Bus service<br/>se.sensnology.codelight"]
    end

    WS -->|status| SCREEN["GeekMagic Ultra<br/>(mDNS)"]
    WS -->|status + questions + remote control<br/>+ conversation| ANDROID["Android app<br/>(mDNS)"]
    WS -->|status + questions + remote control| VSCODE["VSCode extension"]
    DBUS -->|status + questions + remote control| GNOME["GNOME extension"]
    DBUS -->|status + usage| KDE["KDE Plasma widget"]

    REG -.-> USAGE
    USAGE -.-> WS
    SOCK -.-> WS
    SOCK -.-> DBUS
    LISTEN -.-> WS
    LISTEN -.-> DBUS
```

The ESP8266 screen and Android app use WebSocket (discovered via mDNS). The
GNOME extension and the KDE Plasma widget use D-Bus on the session bus — no
network socket or configuration needed. With `--remote-control`, permission
and question prompts are pushed to the clients that subscribe to them (the
screen, the KDE Plasma widget, and older apps never see them). See
[companion/README.md](companion/README.md#remote-control).

## Quick start

1. Flash the screen firmware (or grab a pre-built `.bin` from the
   [Releases page](https://github.com/henrikekblad/codelight/releases)):
   see [screen/README.md](screen/README.md).

2. Run the companion daemon on your computer:
   ```bash
   python3 companion/codelight.py --name my-laptop
   ```
   Add `--secret mypassword --remote-control` to enable remote approval and
   question answering. Installed supported agents are detected automatically and
   their hooks are managed together. Full setup:
   [companion/README.md](companion/README.md).

3. *(Optional)* Install the Android app: [android/README.md](android/README.md).

4. *(Optional)* Install the GNOME extension: [gnome-extension/README.md](gnome-extension/README.md).

5. *(Optional)* Install the KDE Plasma applet: [kde-plasma/README.md](kde-plasma/README.md).

6. *(Optional)* Install the VSCode extension: [vscode-extension/README.md](vscode-extension/README.md).

## More screenshots

<table>
<tr>
<td><img src="assets/android-widget-expanded.jpg" width="240"
         alt="Expanded multi-agent Android widget"></td>
<td><img src="assets/android-conversation.jpg" width="240"
         alt="Android conversation following"></td>
<td><img src="assets/android-permission.jpg" width="240"
         alt="Android permission review"></td>
</tr>
<tr>
<td align="center">Adaptive multi-agent widget</td>
<td align="center">Conversation following</td>
<td align="center">Permission review</td>
</tr>
</table>

<table>
<tr>
<td><img src="assets/vscode-status.png" width="269"
         alt="VS Code status and grouped usage"></td>
<td><img src="assets/vscode-permission.png" width="520"
         alt="VS Code permission review"></td>
<td><img src="assets/companion-dashboard.png" width="430"
         alt="Companion terminal dashboard"></td>
</tr>
<tr>
<td align="center">VS Code status</td>
<td align="center">VS Code permission review</td>
<td align="center">Companion dashboard</td>
</tr>
</table>

<table>
<tr>
<td><img src="assets/kde-plasma-desktop.png" width="431"
         alt="codelight KDE Plasma desktop widget"></td>
<td><img src="assets/kde-plasma-desktop-light.png" width="430"
         alt="codelight KDE Plasma desktop widget on a light color scheme"></td>
<td><img src="assets/kde-plasma-settings.png" width="413"
         alt="codelight KDE Plasma configuration page"></td>
</tr>
<tr>
<td align="center">KDE Plasma desktop widget</td>
<td align="center">Same widget, light scheme</td>
<td align="center">KDE Plasma settings</td>
</tr>
</table>
