# herdr-agent-quota

Live AI coding agent quota in your [Herdr](https://herdr.dev) tab bar — plus a full-color popup for `agy` (Antigravity / Gemini), `grok`, `claude`, `codex`, `cursor`, `copilot`, and every other agent tracked by Omarchy.

Automatically detects whichever agent is running in your focused Herdr pane (or a sibling pane in the same tab) and shows remaining limits, mini progress bars, and reset countdowns.

## What it looks like

**Top tab bar (`tab_bar_right`)**:

```text
agy: 5h ███░ 96% 4h53m · wk ███░ 89% 11h44m
grok: wk ███░ 99% 3d22h · mo ████ 100%
claude~: 5h ████ 100% · wk ████ 100%
codex: 5h ████ 100% · wk ████ 100%
cursor~: mo ████ 100% · auto ████ 100%
```

- `~` next to the agent name marks cached/stale limits (for example, when an account's sign-in needs refreshing).
- Plain shell tabs with no active agent hide the quota segment automatically.

**Popup (`prefix+u`)**:

```text
  Account: you@example.com  ● active pane

  GEMINI (AGY)
  Recent models: gemini-4-neon-high

  Weekly Limit Remaining
  [█████████████████████████████████████████░░░░░]  89.04%
  Refreshes in 11h 44m

  Five Hour Limit Remaining
  [████████████████████████████████████████████░░]  95.92%
  Refreshes in 4h 53m

  Updated just now
──────────────────────────────────────────────────────────────────────
  [a] all agents  ·  [r] refresh  ·  [q] close
```

## Requirements

- [Herdr](https://herdr.dev) (`herdr` CLI & socket API)
- [Omarchy](https://omarchy.org) agent usage collectors (`~/.local/state/omarchy/agents/usage/*.json` and `omarchy-agent-usage-update`)
- Python 3.10+ (standard library only — zero external dependencies)

## Install

```bash
git clone https://github.com/tqdesign/herdr-agent-quota.git
cd herdr-agent-quota
./install.sh
```

`install.sh` symlinks `agent-quota.py` into `~/.config/herdr/agent-quota.py` and makes it executable.

## Configure Herdr

Add the tab bar entry and popup keybinding to `~/.config/herdr/config.toml`:

```toml
# Under [keys] (after your scalar keybindings)
[[keys.command]]
key = "prefix+u"
type = "popup"
command = "~/.config/herdr/agent-quota.py --popup"
width = "70%"
height = "65%"
```

```toml
# Under [ui]
tab_bar_right = [
  { type = "command", command = "~/.config/herdr/agent-quota.py --bar", interval_seconds = 2, timeout_seconds = 2 },
  { type = "zoom" },
  { type = "hostname" },
]
tab_bar_right_separator = " · "
```

Validate and reload your running Herdr session:

```bash
herdr config check
herdr server reload-config
```

> Note: If your Herdr version doesn't expand `~` in `command`, use the full path `/home/<user>/.config/herdr/agent-quota.py`.

## Popup controls

| Key | Action |
| --- | --- |
| `a` | Toggle between the active pane's agent and all agents |
| `r` | Refresh limits live via `omarchy-agent-usage-update --limits-only` |
| `↑` / `↓` or `k` / `j` | Scroll when viewing all agents |
| `q` / `Esc` / `Enter` | Close popup |

## CLI usage

```bash
# Compact line for the currently focused Herdr pane
~/.config/herdr/agent-quota.py --bar

# Force a specific agent
~/.config/herdr/agent-quota.py --bar --agent grok
~/.config/herdr/agent-quota.py --popup --agent agy

# Print the popup once without entering raw TTY mode
~/.config/herdr/agent-quota.py --popup --all --once
```

## How it works

1. Queries `herdr api snapshot` over `HERDR_SOCKET_PATH` (~30–40ms) to identify the agent running in the focused pane (or a sibling pane in the same tab).
2. Reads the matching Omarchy usage JSON from `~/.local/state/omarchy/agents/usage/<agent>.json` (supporting multi-account records like Claude's active account, reset expiry, and prepaid credit balances).
3. If the active agent's cached limits are older than 5 minutes, triggers a non-blocking, cooldown-throttled `omarchy-agent-usage-update --limits-only <agent>` in the background so the tab bar never stalls.

## License

MIT
