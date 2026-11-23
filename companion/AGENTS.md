# Agent integrations and configuration

codelight keeps agent-specific options in `~/.config/codelight/config.json`.
The main daemon is intentionally agent-agnostic: each built-in agent module
declares an `AgentIntegration` with detection metadata, hook modes, usage
fetching, transcript extraction, removable files, and client branding.

Top-level structure:

```json
{
  "agents": {
    "claude": {},
    "copilot": {},
    "codex": {}
  }
}
```

All keys are optional. If a key is missing, the companion uses the agent's default.

## Integration model

Each file under `companion/codelight_core/agents/` owns the behavior for one
agent and exports `build_integration(config, ...)`. The returned integration
contains:

- `AgentSpec`: id, display name, CLI/VSCode detection metadata, brand color,
  SVG logo, and a 48×48 1-bit bitmap for the ESP8266 screen.
- `hook_modes`: stable `--hook` tokens used by installed hooks for permission
  and question forwarding.
- `usage_fetcher`: optional usage/limit source.
- `install_hooks`: optional hook installer.
- transcript path/extractor callbacks for conversation following.
- removable hook paths/files for `--uninstall`.

The daemon sends agent branding to clients in the WebSocket/D-Bus config
handshake. Clients should render the metadata they receive and avoid hard-coded
agent assets.

To add another agent, add a new agent module and create an `AgentIntegration`.
The registry discovers built-in modules automatically. The public client payload
should not need to change unless the shared schema needs a new capability.

### New integration checklist

1. Add `companion/codelight_core/agents/<agent_id>.py`.
2. Define an `AgentSpec` with:
   - stable `agent_id`
   - display name
   - CLI and/or VSCode detection metadata
   - brand color
   - `currentColor` SVG logo
   - 48×48 1-bit `logo_bitmap` for the screen client
3. Export `build_integration(config, ...)` and return an `AgentIntegration`.
4. Keep all agent-specific behavior in that module:
   - hook installation and uninstall paths
   - hook modes and native prompt envelopes
   - usage fetching
   - transcript path lookup and JSON/event extraction
   - safe read-only tools for trusted-folder auto-allow
5. Run `python3 companion/tools/logo_bitmap.py path/to/logo.svg` if you need to
   generate the screen bitmap from an SVG logo.
6. Add tests with `extra_agents` or a tiny in-memory module where possible so the shared registry/client
   path remains independent of the built-in agents.
7. Document config keys and quirks in this file, not in the general README.
8. Update `companion/config.schema.json` if the integration adds public config
   keys.

The only intentional agent-specific code outside the module should be tests and
documentation.

## Claude (`agents.claude`)

Keys:

- `settings_path` (string): path to Claude settings JSON.
  - Default: `~/.claude/settings.json`
- `credentials_path` (string): path to Claude OAuth credentials file used for usage polling.
  - Default: `~/.claude/.credentials.json`
  - macOS: the CLI keeps credentials in the login keychain rather than on
    disk, so when the file is missing codelight reads the `Claude Code-credentials`
    generic-password item instead. No config needed.

Behavior and quirks:

- Hooks are merged into the configured Claude settings file.
- Usage is fetched from the Claude OAuth usage API: `api.anthropic.com/api/oauth/usage`
  first, falling back to `claude.ai/api/oauth/usage` when that host answers with
  a Cloudflare challenge page instead of JSON.
- Permission prompts use Claude's `PermissionRequest` decision envelope.
- Question forwarding uses a `PreToolUse` hook matching `AskUserQuestion`.

Example:

```json
{
  "agents": {
    "claude": {
      "settings_path": "~/.claude/settings.json",
      "credentials_path": "~/.claude/.credentials.json"
    }
  }
}
```

## Copilot (`agents.copilot`)

Keys:

- `home` (string): Copilot home directory.
  - Default: `~/.copilot` (or `COPILOT_HOME`)
- `github_org` (string): GitHub organization slug for pooled monthly AI-credit usage.
  - Default: empty (usage disabled)
- `github_token_file` (string): file containing a GitHub token.
  - Default: empty

Token resolution order:

1. `CODELIGHT_GITHUB_TOKEN`
2. `GITHUB_TOKEN`
3. `GH_TOKEN`
4. `agents.copilot.github_token_file`
5. `gh auth token`

Behavior and quirks:

- Copilot hooks are written to a codelight-owned file under `~/.copilot/hooks/codelight.json`.
- Usage is organization-level monthly billing usage, not per-session limits.
- If billing endpoints are unavailable to the token/org, status still works and usage is omitted.
- Permission prompts use Copilot/VSCode-specific hook envelopes.
- Copilot's question support comes through the VSCode-style question hook path.

Example:

```json
{
  "agents": {
    "copilot": {
      "github_org": "Sensnology-AB",
      "github_token_file": "~/.config/codelight/github-token.txt"
    }
  }
}
```

## Codex (`agents.codex`)

Keys:

- `home` (string): Codex home directory.
  - Default: `~/.codex` (or `CODEX_HOME`)
- `app_server_usage` (boolean): use `codex app-server` for
  `account/rateLimits/read` usage and earned reset-credit metadata when
  available.
  - Default: `true`

Behavior and quirks:

- Hooks are merged into `~/.codex/hooks.json`; the local Codex CLI and the
  Codex IDE extension share this user-level file.
- **You must trust the hooks in Codex.** After the first install — or whenever
  Codex says a new/changed hook needs review — open the Codex CLI, run
  `/hooks`, inspect the codelight commands, and trust them. Codex verifies
  hooks by hash so the installer can't do this for you, and codelight
  deliberately avoids the permanent `--dangerously-bypass-hook-trust`.
- Usage shows Codex's own rolling limits (5-hour and weekly windows), plus
  earned reset credits when `codex app-server` is available.
- The question tool is `request_user_input`, available in Plan Mode by default
  or in Default Mode when enabled:

  ```toml
  [features]
  default_mode_request_user_input = true
  ```

- Remote question answering for Codex is **experimental** (Codex's hooks can't
  submit a native question response — see `PLAN.md` for the workaround).

Example:

```json
{
  "agents": {
    "codex": {
      "home": "~/.codex",
      "app_server_usage": true
    }
  }
}
```

## Grok (`agents.grok`)

Keys:

- `home` (string): Grok home directory.
  - Default: `~/.grok` (or `GROK_HOME`)
- `management_key` / `management_key_file` (string): xAI billing management key
  for an optional usage meter. **Usually leave this off** — see "No usage
  meter" below. (Or set `XAI_MANAGEMENT_KEY`.)

Requirements:

- The Grok CLI needs a **SuperGrok / X Premium+ subscription**; pay-as-you-go
  API credits (`XAI_API_KEY`) do not run it. Status and conversation therefore
  only apply to subscribers who actually run `grok`.
- On install, codelight writes its hooks to `~/.grok/hooks/codelight.json` and
  turns off Grok's Claude/Cursor "harness compatibility" hooks in
  `~/.grok/config.toml` so Grok reports through its own hooks. Restart any
  running `grok` session after the first install to pick this up.

What works: status (working / waiting / idle) and conversation following.

Limitations:

- **No remote permission approval.** Grok's only blocking hook can deny but
  not approve past its own prompt, so codelight is status + conversation only.
- **No usage meter.** The subscription's weekly limit is not machine-readable,
  and the optional management-key meter reads a *different* xAI wallet (the
  developer-API credits) that the subscription CLI never spends — so it would
  always read ~0%. Leave the management key unset unless you actually use the
  developer API directly. (Rationale and internals are in the maintenance
  notes: `PLAN.md`.)

Example:

```json
{
  "agents": {
    "grok": {
      "home": "~/.grok",
      "management_key_file": "~/.config/codelight/xai-management-key"
    }
  }
}
```

## Cursor (`agents.cursor`)

Keys:

- `home` (string): Cursor home directory.
  - Default: `~/.cursor` (or `CURSOR_HOME`)
- `state_db` (string): Cursor IDE's SQLite state store, used to read the
  auth token for the usage meter.
  - Default: `~/.config/Cursor/User/globalStorage/state.vscdb` (Linux; set
    this on macOS/Windows).
- `usage` (boolean): show the monthly usage meter. Default: `true`.

Behavior and quirks:

- **Usage meter:** shows Cursor's monthly included-usage as a bar, read from
  your local Cursor sign-in (no setup). Hides if you're not signed in to the
  IDE, or if Cursor's (undocumented) usage endpoint changes. Set
  `usage: false` to disable it.
- Hooks are **merged into your own `~/.cursor/hooks.json`** — codelight's
  entries are added and removed on install/uninstall; your own hooks are
  never touched.
- Conversation follows automatically (every hook payload carries the
  transcript path).
- **Full remote permission approval in the Cursor IDE** (verified
  2026-07-11): a remote Allow bypasses the IDE's command prompt, Deny blocks,
  and with no remote answer Cursor falls back to its own prompt.
- **The Cursor CLI (`cursor-agent`) is weaker — effectively status +
  remote-deny.** A hook `allow` does not bypass the CLI's own command
  allowlist, so you get a double prompt (phone + TUI) and the command still
  waits for local approval; headless `-p` needs `--force`. Remote *deny* works
  everywhere. Use the IDE for the full remote-approval experience.
- No remote question answering: Cursor has no agent-asks-the-user hook.
- Detection: `cursor` (IDE) or `cursor-agent` (CLI) on PATH.

Example:

```json
{
  "agents": {
    "cursor": {
      "home": "~/.cursor"
    }
  }
}
```

## OpenCode (`agents.opencode`)

Keys:

- `server_url` (string): OpenCode server base URL. Default `http://127.0.0.1:4096`.
- `username` / `password` (string): basic auth, if the server requires it
  (or set `OPENCODE_SERVER_PASSWORD`). Default user `opencode`.
- `db_path` (string): SQLite store. Default `~/.local/share/opencode/opencode.db`.
- `monthly_budget_usd` (number): opt-in cost meter (see below).

Requirements:

- OpenCode has **no hooks**; codelight follows its local HTTP server's event
  stream instead. Run the server on a known port — `opencode serve --port 4096`
  (or the TUI with `--port 4096`) — or point `server_url` at it. A TUI started
  without `--port` picks a random port codelight can't discover.

What works: status (working/waiting/idle), remote permission approval **for
API-initiated prompts** (see the TUI caveat below), **remote question
answering**, **conversation following**, and **remote steering** — OpenCode is
the one agent codelight can actively drive, not just observe.

Behavior and quirks:

- Status: working/idle come from polling the authoritative active-session set
  (`GET /api/session/active`) — OpenCode (v1.17) emits no idle event, only
  activity events + heartbeats. The SSE bus (`GET /event`) supplies the waiting
  edge, routed to remote control; the reply is POSTed back.
- **Permission caveat — TUI vs API (v1 vs v2).** The permission form depends on
  what initiated the turn. A prompt sent through the *server API* (including
  codelight's own remote steering) raises `permission.v2.asked`, answered at
  `/api/session/{id}/permission/{id}/reply` `{reply: once|always|reject}` — this
  round-trips correctly (verified: reply → 204 → the tool runs). A prompt typed
  in the **interactive TUI** instead raises the legacy `permission.asked`
  (v1, `permission`/`patterns` fields); codelight replies at
  `/api/session/{id}/permissions/{id}` `{response: …}` and the server accepts it
  (200), **but the TUI owns that prompt locally and does not dismiss/proceed on
  an external reply** (the permission isn't even in the server's
  `/api/permission/request` list). So remote approval works for prompts you
  *drive from codelight* (steering) or the API, not for prompts typed at the
  desktop TUI — analogous to the Cursor-CLI caveat. codelight handles both v1
  and v2 shapes; the TUI limitation is on OpenCode's side.
- Question answering + conversation use the same SSE/HTTP path
  (`/question/{id}/reply`, `/api/session/{id}/message`).
- **Usage — no provider quota (BYOK):** the only metric is cost. Opt in with
  `monthly_budget_usd` to show this calendar month's spend (summed from the
  store's per-session `cost`, no pricing table) vs that budget. Hidden when
  unset. This is a self-set **tracking** budget — codelight cannot cap
  OpenCode spend (the real bill is at your provider).
- Conversation: read on demand from the server API (active session's
  `GET /api/session/{id}/message`, else the most-recently-updated session) —
  not a JSONL file, so it needs the server running (like status). System
  messages are dropped; assistant tool calls show as a `⚙ <tool>` line.
- Detection: `opencode` on PATH.

## Ollama (`agents.ollama`)

Keys:

- `api_key_file` (string): file containing an Ollama Cloud API key, used for
  the usage meter (or set `OLLAMA_API_KEY`).
  - Default: empty (no meter)
- `usage` (boolean): show the usage meters. Default: `true`.

Ollama is a **usage meter and nothing else** — no status, permissions,
questions, conversation or hooks. codelight deliberately does *not* probe for a
local `ollama` binary: a local model server is not a coding-agent session, so
detecting it would only produce a permanently-idle card with nothing to report.
The card appears once a key is configured and the meter reads.

Behavior and quirks:

- **Usage meter:** session and weekly percentages from
  `GET https://ollama.com/api/usage`, authed with `Authorization: Bearer`.
  Ollama reports these as 0–1 fractions already — unlike Claude's 0–100, they
  are not divided by 100.
- The endpoint is **undocumented** (absent from Ollama's OpenAPI spec), so the
  fetcher fails closed exactly like Cursor's: no key, a rejected key, a changed
  schema or an offline host all hide the meter instead of showing a number.
- **No reset countdown — clients render an empty reset.** The response carries
  no reset timestamp for either window; the state layer's `"--"` default stands.
  `activity.period` is a 4-week *activity* range,
  not a quota reset: a countdown built from it would be wrong by up to three
  weeks on weekly and always wrong on session. As with the Grok meter above,
  codelight shows nothing rather than a number that means something other than
  its label.
- Key resolution: `OLLAMA_API_KEY`, then `agents.ollama.api_key_file`.
  Env-or-file only — no inline secret in config. The key is re-read on every
  poll, so creating the file later starts the meter without a restart, and it
  is never logged (nor is the response body).
- A window that is missing or unreadable drops only its own bar — the same
  behavior Codex got when OpenAI removed its 5-hour window. If neither window
  reads, the meter hides entirely.
- Ollama is a model host, so its meter is usage-only. **It no longer holds one of
  the ESP8266 screen's six branding slots:** the pool is the first six agents in
  registry order (alphabetical by module), which is now
  `claude, cline, codex, copilot, cursor, grok`. Ollama, OpenCode, OpenRouter and
  z.ai all fall outside it, so the sleep-screen logo pool loses Ollama's logo.
  The fix is a firmware change — raise `MAX_AGENT_LOGOS` and reflash — or a
  deliberate reordering of module names; it is cosmetic either way.

Example:

```json
{
  "agents": {
    "ollama": {
      "api_key_file": "~/.config/codelight/ollama-api-key"
    }
  }
}
```

## OpenRouter (`agents.openrouter`)

Keys:

- `api_key_file` (string): file containing an OpenRouter API key, used for the
  usage meter (or set `OPENROUTER_API_KEY`).
  - Default: empty (no meter)
- `usage` (boolean): show the usage meter. Default: `true`.

OpenRouter is a **usage meter and nothing else** — no status, permissions,
questions, conversation or hooks. Like the other model-host meters it declares
no `executables`: probing for a binary would only produce a permanently-idle
card.

Behavior and quirks:

- **Usage meter:** the **per-key monthly spend cap** from
  `GET /api/v1/key` — `(limit - limit_remaining) / limit`, reset derived from
  the response's `"monthly"` cadence (it carries no reset timestamp). A key with
  no cap (`limit: null`) has no monthly scope to measure, so the meter hides
  rather than showing a ratio the label would contradict.
- Deliberately **not** the account balance from `GET /api/v1/credits`: those are
  lifetime totals, so the ratio creeps toward 100% forever and never resets —
  misleading under a "Monthly" label. It is logged for context only.
- Fails closed: no key, rejected key, changed schema or offline host all hide the
  meter instead of showing a number.

Example:

```json
{
  "agents": {
    "openrouter": {
      "api_key_file": "~/.config/codelight/openrouter-api-key"
    }
  }
}
```

## z.ai (`agents.zai`)

Keys:

- `api_key_file` (string): file containing a z.ai API key, used for the usage
  meter (or set `ZAI_API_KEY`).
  - Default: empty (no meter)
- `usage` (boolean): show the usage meter. Default: `true`.

A model host, not a coding agent: usage only, no status, hooks, transcripts or
`executables`.

Behavior and quirks:

- **Usage meter:** the plan's **5-hour and weekly** windows from
  `GET /api/monitor/usage/quota/limit`, including a real weekly reset countdown.
  `percentage` is already a percent *used*; `nextResetTime` is epoch
  milliseconds.
- The endpoint's undocumented `unit`/`number` pair is **deliberately not
  decoded**: windows are ordered by total allowance (the smaller allowance is
  the shorter window), and every raw limit is logged each poll so a mis-mapping
  is visible rather than silent.
- Fails closed on anything unexpected, like the other undocumented-endpoint
  meters.

Example:

```json
{
  "agents": {
    "zai": {
      "api_key_file": "~/.config/codelight/zai-api-key"
    }
  }
}
```

## Cline / ClinePass (`agents.cline`)

Keys:

- `api_key_file` (string): file containing a Cline API key (app.cline.bot →
  Account → API Keys), used for the usage meter (or set `CLINE_API_KEY`).
  - Default: empty (no meter)
- `usage` (boolean): show the usage meter. Default: `true`.

Cline is a coding agent, but this meter reports the **account's subscription
windows** rather than a session, so the integration is usage-only: no hooks, no
listener, no transcripts, no `executables`.

Behavior and quirks:

- **Usage meter:** five-hour, weekly and monthly windows from
  `GET /api/v1/users/me/plan/usage-limits`, with per-window reset countdowns
  (`resetsAt` is ISO-8601, absent while a window is at 0%).
- This endpoint is **not in Cline's public API reference** — it is used by the
  Cline dashboard — so the parse is deliberately narrow and fails closed.
- A successful **`null` body is meaningful**: the account has no active
  ClinePass, so the meter hides instead of reading 0%.
- The durable credential is the API key. Local ClinePass OAuth tokens
  (`~/.cline/data/settings/providers.json`, WorkOS OAuth, ~1h lifetime) are not
  used: they would need refresh handling.

Example:

```json
{
  "agents": {
    "cline": {
      "api_key_file": "~/.config/codelight/cline-api-key"
    }
  }
}
```

## Charm Hyper (`agents.hyper`)

Keys:

- `api_key_file` (string): file containing a Charm Hyper API key
  (hyper.charm.land → dashboard, prefixed `sk-hyper-`), used for the usage
  meter (or set `HYPER_API_KEY`).
  - Default: empty (no meter)
- `usage` (boolean): show the usage meter. Default: `true`.

Hyper is Charm's coding-optimized inference provider and the official provider
for Crush — a model host, not a coding agent — so this is usage-only: no status,
hooks, permissions, questions, transcripts or `executables`. Crush is the agent,
and following *its* session is a separate integration.

Behavior and quirks:

- **Balance only, deliberately.** `GET /v1/credits` answers
  `{"balance": 100}` — Hypercredits (HC) left for the team — or `balance_usd`
  for a team with hypercredit display switched off. There is no allowance, plan,
  window or reset in the response, and Hyper publishes none on its API either,
  so **none is inferred**: no `*_pct`, no reset countdown, no plan label. That
  includes *not* dividing by Hyper's documented free 100 HC/month: a balance
  pools that grant with prepaid bundles that never expire and with whatever an
  earlier cycle left behind, so `grant - balance` is not "spent this cycle" —
  the mislabelled-ratio failure the OpenRouter and Ollama meters above already
  guard against.
- **Verified live 2026-10-16** with this account's key: `{"balance": 250}` →
  `{"balance_hc": 250.0, "balance_display": "250 HC"}`, no `limits`, no reset —
  which is what the daemon serves clients in `per_agent_usage.hyper`. A rejected
  key fails closed (`HTTP 401`). The `balance_usd` arm has not been observed
  live (it only reaches teams with hypercredit display off).
- **Related:** every `/v1/chat/completions`
  reply carries the account's own accounting in `usage` —
  `usage.cost.hypercredits` for that request and
  `usage.remaining.hypercredits` for the balance after it (observed live). That
  is a per-request figure, not a quota window, so it is not used by the meter,
  but a client that wants a live balance can read it without a second call.
- **It is the only account route an API key can reach.** Checked 2026-10-16:
  `/v1/usage`, `/v1/me`, `/v1/account`, `/v1/plan`, `/v1/subscription`,
  `/v1/billing` and `/v1/limits` (and their `/api/v1/` twins) are 404;
  `/v1/credits` and `/v1/teams` answer 401 without a key, `/v1/models` and
  `/api/v1/provider` are public.
- **No bar, and no invented one.** Clients draw `limits` (label / pct / reset)
  bars, and a balance is not a percentage, so instead the state layer normalizes
  the fetcher's own figure into a **`balance`** entry —
  `{"text": "249 HC", "hc": 249.0}` — and the clients (KDE, GNOME, VSCode,
  Android + its Glance widget, and the CLI text view) render it as a plain text
  row. A client that does not know the key ignores it, so nothing anywhere shows
  a wrong number, and no `pct` is ever manufactured from a balance.
- Auth is `Authorization: Bearer sk-hyper-…`. Key resolution is
  `HYPER_API_KEY`, then `agents.hyper.api_key_file`, re-read on every poll, so
  creating the file later starts the meter without a restart; the key and the
  response body are never logged.
- Fails closed on no key, a rejected key, Hyper's `{"error": {...}}` envelope, a
  non-numeric or missing balance, or an offline host.
- Like the other model-host meters it sits outside the ESP8266 screen's six
  branding slots (registry order is alphabetical: `claude, cline, codex,
  copilot, cursor, grok`), so its logo pool entry is the desktop/web/KDE one only.

Example:

```json
{
  "agents": {
    "hyper": {
      "api_key_file": "~/.config/codelight/hyper-api-key"
    }
  }
}
```

## Combined example

```json
{
  "agents": {
    "claude": {
      "settings_path": "~/.claude/settings.json",
      "credentials_path": "~/.claude/.credentials.json"
    },
    "copilot": {
      "github_org": "Sensnology-AB",
      "github_token_file": "~/.config/codelight/github-token.txt"
    },
    "codex": {
      "home": "~/.codex"
    }
  }
}
```

## After changing config

Restart the companion service:

```bash
# Linux
systemctl --user restart codelight.service
systemctl --user is-active codelight.service

# macOS
launchctl kickstart -k gui/$(id -u)/se.sensnology.codelight
launchctl print gui/$(id -u)/se.sensnology.codelight | grep state
```

## Persistent approvals

Folder and exact-command approvals are not agent-specific: they are stored
once in `~/.config/codelight/policy.json` and enforced for every agent before
a request is sent to clients. Each agent section above notes how its own
permission and question prompts behave.
