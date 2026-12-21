#!/usr/bin/env python3
"""Herdr agent quota display for Omarchy.

Modes:
  --bar     Print one plain-text line for Herdr's ui.tab_bar_right (default)
  --popup   Open an interactive color quota popup (for [[keys.command]] popup)
  --once    With --popup, render once and exit (useful for testing/piping)
  --all     Show all agents with quota data in popup mode
  --agent X Force displaying a specific agent ID (agy, grok, claude, codex, ...)
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import select
import shutil
import subprocess
import sys
import termios
import time
import tty
from typing import Any

USAGE_DIR = Path(os.environ.get("XDG_STATE_HOME") or (Path.home() / ".local" / "state")) / "omarchy" / "agents" / "usage"
REFRESH_AGE_SEC = 300
REFRESH_COOLDOWN_SEC = 180

AGENT_ALIASES: dict[str, str] = {
    "agy": "agy",
    "antigravity": "agy",
    "antigravity-cli": "agy",
    "gemini": "agy",
    "claude": "claude",
    "claude-code": "claude",
    "grok": "grok",
    "grokbot": "grokbot",
    "codex": "codex",
    "cursor": "cursor",
    "cursor-agent": "cursor",
    "copilot": "copilot",
    "github-copilot": "copilot",
    "opencode": "opencode",
    "devin": "devin",
    "kimi": "kimi",
    "kimi-code": "kimi",
    "qwen": "qwen",
    "qwen-code": "qwen",
    "hermes": "hermes",
    "deepseek": "deepseek",
    "minimax": "minimax",
    "fireworks": "fireworks",
    "openrouter": "openrouter",
    "synthetic": "synthetic",
    "vibe": "vibe",
    "zai": "zai",
    "ollama": "ollama",
    "local": "local",
    "muse": "muse",
    "kimchi": "kimchi",
}

# TrueColor ANSI helpers (Tokyo Night + Antigravity amber aesthetic)
RESET = "\x1b[0m"
BOLD = "\x1b[1m"
DIM = "\x1b[2m"


def fg_hex(color: str) -> str:
    c = color.lstrip("#")
    r, g, b = int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
    return f"\x1b[38;2;{r};{g};{b}m"


C_WHITE = fg_hex("#e6edf3")
C_TEXT = fg_hex("#c0caf5")
C_MUTED = fg_hex("#7f859c")
C_DIM = fg_hex("#565f89")
C_BLUE = fg_hex("#6ea8fe")
C_ORANGE = fg_hex("#ff9e00")
C_YELLOW = fg_hex("#e0af68")
C_RED = fg_hex("#f7768e")
C_GREEN = fg_hex("#9ece6a")
C_TRACK = fg_hex("#3b3d4a")


def canonical_agent(raw: str | None) -> str | None:
    if not raw:
        return None
    key = raw.strip().lower()
    if key in AGENT_ALIASES:
        return AGENT_ALIASES[key]
    if (USAGE_DIR / f"{key}.json").is_file():
        return key
    return None


def fetch_herdr_snapshot() -> dict[str, Any] | None:
    herdr_bin = os.environ.get("HERDR_BIN_PATH") or shutil.which("herdr") or "herdr"
    try:
        proc = subprocess.run(
            [herdr_bin, "api", "snapshot"],
            capture_output=True,
            text=True,
            timeout=1.5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0 or not proc.stdout:
        return None
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return None
    snap = payload.get("result", {}).get("snapshot")
    return snap if isinstance(snap, dict) else None


def detect_active_agent() -> str | None:
    snap = fetch_herdr_snapshot()
    if not snap:
        return None

    agents = snap.get("agents")
    if not isinstance(agents, list) or not agents:
        return None

    target_pane = (
        os.environ.get("HERDR_ACTIVE_PANE_ID")
        or snap.get("focused_pane_id")
        or os.environ.get("HERDR_PANE_ID")
        or ""
    )
    target_tab = (
        os.environ.get("HERDR_ACTIVE_TAB_ID")
        or snap.get("focused_tab_id")
        or os.environ.get("HERDR_TAB_ID")
        or ""
    )

    if target_pane:
        for entry in agents:
            if isinstance(entry, dict) and entry.get("pane_id") == target_pane:
                found = canonical_agent(entry.get("agent"))
                if found:
                    return found

    for entry in agents:
        if isinstance(entry, dict) and entry.get("focused") is True:
            found = canonical_agent(entry.get("agent"))
            if found:
                return found

    # If the user is in a sibling shell pane inside the same tab as a single agent,
    # surface that tab's agent quota.
    if target_tab:
        tab_agents = [
            canonical_agent(entry.get("agent"))
            for entry in agents
            if isinstance(entry, dict) and entry.get("tab_id") == target_tab
        ]
        tab_agents = [a for a in tab_agents if a]
        if len(set(tab_agents)) == 1:
            return tab_agents[0]

    return None


def parse_iso(value: Any) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def format_duration(seconds: float | None, compact: bool = False) -> str:
    if seconds is None or seconds <= 0:
        return ""
    total_mins = int((seconds + 30) // 60)
    if total_mins <= 0:
        return "<1m"
    days, rem = divmod(total_mins, 24 * 60)
    hours, mins = divmod(rem, 60)
    if days > 0:
        if compact:
            return f"{days}d{hours}h" if hours else f"{days}d"
        return f"{days}d {hours}h" if hours else f"{days}d"
    if hours > 0:
        if compact:
            return f"{hours}h{mins:02d}m" if mins else f"{hours}h"
        return f"{hours}h {mins}m" if mins else f"{hours}h"
    return f"{mins}m"


def format_age(fetched_at_ms: int) -> str:
    if not fetched_at_ms or fetched_at_ms <= 0:
        return ""
    age = max(0, int(time.time() - fetched_at_ms / 1000.0))
    if age < 60:
        return "just now"
    mins = age // 60
    if mins < 60:
        return f"{mins}m ago"
    hours = mins // 60
    if hours < 24:
        return f"{hours}h ago"
    days = hours // 24
    return f"{days}d ago"


def short_window_label(label: str, title: str) -> str:
    hay = f"{title} {label}".lower()
    if "auto models" in hay:
        return "auto"
    if "named models" in hay:
        return "named"
    if "on-demand" in hay:
        return "extra"
    if "5-hour" in hay or "5h" in hay or "five hour" in hay or "session" in hay:
        return "5h"
    if "weekly" in hay or "7-day" in hay or "7d" in hay or "week" in hay:
        return "wk"
    if "monthly" in hay or "included total" in hay or "month" in hay:
        return "mo"
    if "daily" in hay or "24h" in hay or "1-day" in hay:
        return "1d"
    base = (title or label or "lim").strip()
    return base[:6]


def long_window_label(label: str, title: str) -> str:
    hay = f"{title} {label}".lower()
    if "5-hour" in hay or "5h" in hay or "five hour" in hay or "session" in hay:
        return "Five Hour Limit Remaining"
    if "weekly" in hay or "7-day" in hay or "7d" in hay:
        return "Weekly Limit Remaining"
    if label.lower() == "monthly" or title.lower() == "monthly":
        return "Monthly Limit Remaining"
    clean = (label or title or "Limit").strip()
    if "remaining" in clean.lower():
        return clean
    return f"{clean} Remaining"


def mini_bar(remaining: float, width: int = 4) -> str:
    rem = max(0.0, min(1.0, remaining))
    if rem >= 0.995:
        filled = width
    elif rem <= 0.005:
        filled = 0
    else:
        filled = max(1, min(width - 1, int(round(rem * width))))
    return "█" * filled + "░" * (width - filled)


def load_agent_record(agent_id: str) -> dict[str, Any] | None:
    path = USAGE_DIR / f"{agent_id}.json"
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(raw, dict):
        return None

    now = datetime.now(timezone.utc)

    # Pick active account when multi-account records exist (e.g. claude.json).
    acct: dict[str, Any] | None = None
    accounts = raw.get("accounts")
    if isinstance(accounts, list) and accounts:
        for item in accounts:
            if isinstance(item, dict) and item.get("active") is True:
                acct = item
                break
        if acct is None:
            for item in accounts:
                if isinstance(item, dict) and item.get("primary") is True:
                    acct = item
                    break
        if acct is None and isinstance(accounts[0], dict):
            acct = accounts[0]

    raw_limits = (acct.get("limits") if acct else None) or raw.get("limits") or []
    stale = bool(acct.get("stale")) if acct is not None else bool(raw.get("limitsStale"))
    fetched_at = int((acct.get("fetchedAt") if acct else 0) or raw.get("limitsFetchedAt") or 0)
    account_name = (
        (acct.get("email") or acct.get("label")) if acct else ""
    ) or str(raw.get("accountName") or raw.get("account") or "")
    plan = (acct.get("plan") if acct else "") or str(raw.get("tierLabel") or raw.get("plan") or "")
    status_text = (acct.get("usageStatusText") if acct else "") or str(raw.get("usageStatusText") or "")
    auth_help = (acct.get("authHelpText") if acct else "") or str(raw.get("authHelpText") or "")

    limits: list[dict[str, Any]] = []
    if isinstance(raw_limits, list):
        for entry in raw_limits:
            if not isinstance(entry, dict):
                continue
            pct = entry.get("percent")
            if not isinstance(pct, (int, float)):
                continue
            label = str(entry.get("label") or "")
            title = str(entry.get("title") or "")
            reset_dt = parse_iso(entry.get("resetsAt"))
            secs_left: float | None = None
            used = max(0.0, min(1.0, float(pct)))
            if reset_dt is not None:
                delta = (reset_dt - now).total_seconds()
                if delta <= 0:
                    used = 0.0
                    secs_left = None
                else:
                    secs_left = delta
            remaining = max(0.0, min(1.0, 1.0 - used))
            limits.append(
                {
                    "label": label,
                    "title": title,
                    "short": short_window_label(label, title),
                    "long": long_window_label(label, title),
                    "used": used,
                    "remaining": remaining,
                    "secs_left": secs_left,
                }
            )

    balance = raw.get("balance") if isinstance(raw.get("balance"), dict) else None
    models = sorted((raw.get("modelUsage") or {}).keys()) if isinstance(raw.get("modelUsage"), dict) else []

    name = str(raw.get("name") or agent_id).strip()
    return {
        "id": agent_id,
        "name": name,
        "account": account_name,
        "plan": plan,
        "stale": stale,
        "fetched_at": fetched_at,
        "status_text": status_text,
        "auth_help": auth_help,
        "limits": limits,
        "balance": balance,
        "models": models,
        "ready": bool(raw.get("ready")),
    }


def maybe_trigger_background_refresh(agent_id: str, fetched_at_ms: int) -> None:
    updater = shutil.which("omarchy-agent-usage-update")
    if not updater:
        return
    now = time.time()
    age = (now - fetched_at_ms / 1000.0) if fetched_at_ms > 0 else REFRESH_AGE_SEC + 1
    if age < REFRESH_AGE_SEC:
        return

    stamp = Path(f"/tmp/herdr-quota-refresh-{os.getuid()}-{agent_id}.stamp")
    try:
        if stamp.exists() and (now - stamp.stat().st_mtime) < REFRESH_COOLDOWN_SEC:
            return
        stamp.write_text(str(int(now)), encoding="utf-8")
    except OSError:
        return

    try:
        subprocess.Popen(
            [updater, "--limits-only", agent_id],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError:
        pass


def format_money(amount: float, currency: str = "USD") -> str:
    sym = "$" if (currency or "USD").upper() == "USD" else f"{currency} "
    return f"{sym}{amount:.2f}"


def format_bar_line(rec: dict[str, Any]) -> str:
    tag = rec["id"]
    if rec["stale"]:
        tag += "~"

    limits = rec["limits"]
    if limits:
        parts: list[str] = []
        for lim in limits[:2]:
            rem_pct = int(round(lim["remaining"] * 100))
            piece = f"{lim['short']} {mini_bar(lim['remaining'])} {rem_pct}%"
            if lim["used"] > 0.0001 and lim["secs_left"]:
                cd = format_duration(lim["secs_left"], compact=True)
                if cd:
                    piece += f" {cd}"
            parts.append(piece)
        return f"{tag}: " + " · ".join(parts)

    bal = rec.get("balance")
    if isinstance(bal, dict) and isinstance(bal.get("remaining"), (int, float)):
        rem_str = format_money(float(bal["remaining"]), str(bal.get("currency") or "USD"))
        funded = bal.get("funded")
        if isinstance(funded, (int, float)) and funded > 0:
            ratio = max(0.0, min(1.0, float(bal["remaining"]) / float(funded)))
            return f"{tag}: {mini_bar(ratio)} {rem_str}"
        return f"{tag}: {rem_str}"

    if rec.get("status_text"):
        return f"{tag}: {rec['status_text']}"

    return ""


def load_all_quota_records(active_id: str | None) -> list[dict[str, Any]]:
    if not USAGE_DIR.is_dir():
        return []
    recs: list[dict[str, Any]] = []
    for path in sorted(USAGE_DIR.glob("*.json")):
        rec = load_agent_record(path.stem)
        if not rec:
            continue
        if rec["limits"] or rec["balance"] or rec["id"] == active_id:
            recs.append(rec)
    recs.sort(key=lambda r: (0 if r["id"] == active_id else 1, 0 if not r["stale"] else 1, r["id"]))
    return recs


def bar_color(remaining: float) -> str:
    if remaining < 0.15:
        return C_RED
    if remaining < 0.35:
        return C_YELLOW
    return C_ORANGE


def render_big_bar(remaining: float, width: int) -> str:
    rem = max(0.0, min(1.0, remaining))
    filled = int(round(rem * width))
    empty = width - filled
    color = bar_color(rem)
    bar_fill = f"{color}{'█' * filled}" if filled > 0 else ""
    bar_rest = f"{C_TRACK}{'█' * empty}" if empty > 0 else ""
    pct_str = f"{rem * 100:6.2f}%"
    return f"  {C_TEXT}[{bar_fill}{bar_rest}{C_TEXT}]{RESET} {C_MUTED}{pct_str}{RESET}"


def render_agent_card(rec: dict[str, Any], is_active: bool, cols: int, compact_card: bool) -> list[str]:
    lines: list[str] = []
    bar_width = max(18, min(46, cols - 18))

    # Account header
    acct = rec["account"]
    plan = rec["plan"]
    badges: list[str] = []
    if plan:
        badges.append(f"{C_MUTED}{plan}{RESET}")
    if is_active:
        badges.append(f"{C_GREEN}● active pane{RESET}")
    if rec["stale"]:
        badges.append(f"{C_YELLOW}stale{RESET}")
    badge_str = ("  " + " · ".join(badges)) if badges else ""

    if acct:
        lines.append(f"  {C_TEXT}Account:{RESET} {C_BLUE}{acct}{RESET}{badge_str}")
    elif badge_str:
        lines.append(f" {badge_str}")

    title = rec["name"].upper()
    if rec["id"].lower() != rec["name"].lower():
        title = f"{title} ({rec['id'].upper()})"
    lines.append("")
    lines.append(f"  {BOLD}{C_WHITE}{title}{RESET}")

    if not compact_card and rec["models"]:
        shown = ", ".join(rec["models"][:4])
        if len(rec["models"]) > 4:
            shown += f" +{len(rec['models']) - 4}"
        max_w = max(20, cols - 14)
        if len(shown) > max_w:
            shown = shown[: max_w - 1] + "…"
        lines.append(f"  {C_MUTED}Recent models: {shown}{RESET}")

    # Limits (show weekly/session just like the screenshot)
    limits = rec["limits"]
    if limits:
        # Order: if both Weekly and Session exist, show Weekly then Five Hour (matching screenshot)
        ordered = list(limits)
        if len(ordered) == 2 and ordered[0]["short"] == "5h" and ordered[1]["short"] == "wk":
            ordered = [ordered[1], ordered[0]]

        for lim in ordered:
            lines.append("")
            lines.append(f"  {BOLD}{C_WHITE}{lim['long']}{RESET}")
            lines.append(render_big_bar(lim["remaining"], bar_width))
            if lim["used"] <= 0.0001:
                sub = "Quota available"
            elif lim["secs_left"]:
                sub = f"Refreshes in {format_duration(lim['secs_left'], compact=False)}"
            else:
                sub = "Limit active"
            lines.append(f"  {bar_color(lim['remaining'])}{sub}{RESET}")
    elif isinstance(rec.get("balance"), dict):
        bal = rec["balance"]
        rem = float(bal.get("remaining") or 0.0)
        funded = float(bal.get("funded") or 0.0)
        cur = str(bal.get("currency") or "USD")
        lines.append("")
        lines.append(f"  {BOLD}{C_WHITE}Credit Balance Remaining{RESET}")
        if funded > 0:
            lines.append(render_big_bar(rem / funded, bar_width))
        lines.append(f"  {C_ORANGE}{format_money(rem, cur)} remaining{RESET}")
    else:
        lines.append("")
        msg = rec["status_text"] or "No limit data reported for this agent."
        lines.append(f"  {C_MUTED}{msg}{RESET}")

    if rec["stale"] or rec["status_text"]:
        note = rec["status_text"] or "Showing cached limits"
        lines.append("")
        lines.append(f"  {C_YELLOW}⚠ {note}{RESET}")
        if not compact_card and rec["auth_help"]:
            lines.append(f"  {C_DIM}{rec['auth_help']}{RESET}")

    age = format_age(rec["fetched_at"])
    if age:
        lines.append("")
        lines.append(f"  {C_DIM}Updated {age}{RESET}")

    return lines


def build_popup_lines(
    active_id: str | None,
    show_all: bool,
    cols: int,
    status_msg: str = "",
) -> list[str]:
    lines: list[str] = [""]
    if show_all or not active_id:
        recs = load_all_quota_records(active_id)
        if not recs:
            lines.append(f"  {C_MUTED}No Omarchy agent usage data found in {USAGE_DIR}{RESET}")
        else:
            for idx, rec in enumerate(recs):
                if idx > 0:
                    lines.append("")
                    lines.append(f"  {C_DIM}{'─' * max(20, cols - 4)}{RESET}")
                    lines.append("")
                lines.extend(render_agent_card(rec, rec["id"] == active_id, cols, compact_card=True))
    else:
        rec = load_agent_record(active_id)
        if rec:
            lines.extend(render_agent_card(rec, True, cols, compact_card=False))
        else:
            lines.append(f"  {BOLD}{C_WHITE}{active_id.upper()}{RESET}")
            lines.append("")
            lines.append(f"  {C_MUTED}No usage data found yet for '{active_id}'. Press [r] to refresh or [a] for all.{RESET}")

    if status_msg:
        lines.append("")
        lines.append(f"  {C_BLUE}{status_msg}{RESET}")
    return lines


def draw_screen(lines: list[str], scroll: int, show_all: bool, has_active: bool, cols: int, rows: int) -> int:
    body_height = max(3, rows - 3)
    max_scroll = max(0, len(lines) - body_height)
    scroll = max(0, min(scroll, max_scroll))
    visible = lines[scroll : scroll + body_height]

    out: list[str] = ["\x1b[H\x1b[2J"]
    for line in visible:
        out.append(line + "\x1b[K\r\n")
    for _ in range(body_height - len(visible)):
        out.append("\x1b[K\r\n")

    rule = "─" * max(10, cols - 2)
    out.append(f" {C_DIM}{rule}{RESET}\x1b[K\r\n")

    toggle = "[a] current agent" if (show_all and has_active) else "[a] all agents"
    scroll_hint = "  [↑/↓] scroll" if max_scroll > 0 else ""
    footer = f"  {C_MUTED}{toggle}  ·  [r] refresh{scroll_hint}  ·  [q] close{RESET}"
    out.append(footer + "\x1b[K")
    sys.stdout.write("".join(out))
    sys.stdout.flush()
    return scroll


def run_refresh_sync(agent_id: str | None, show_all: bool) -> str:
    updater = shutil.which("omarchy-agent-usage-update")
    if not updater:
        return "omarchy-agent-usage-update not found"
    cmd = [updater, "--limits-only"]
    if agent_id and not show_all:
        cmd.append(agent_id)
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=20, check=False)
        if proc.returncode == 0:
            return "Refreshed limits"
        return f"Refresh finished with exit code {proc.returncode}"
    except subprocess.TimeoutExpired:
        return "Refresh timed out"
    except OSError as exc:
        return f"Refresh failed: {exc}"


def run_popup(forced_agent: str | None, start_all: bool, once: bool) -> int:
    active_id = canonical_agent(forced_agent) if forced_agent else detect_active_agent()
    show_all = start_all or (active_id is None)

    size = shutil.get_terminal_size((72, 24))
    cols, rows = size.columns, size.lines

    if once or not sys.stdin.isatty() or not sys.stdout.isatty():
        lines = build_popup_lines(active_id, show_all, cols)
        sys.stdout.write("\n".join(lines) + "\n")
        return 0

    fd = sys.stdin.fileno()
    old_settings = termios.tcgetattr(fd)
    scroll = 0
    status_msg = ""
    try:
        tty.setraw(fd)
        sys.stdout.write("\x1b[?1049h\x1b[?25l")
        sys.stdout.flush()

        while True:
            size = shutil.get_terminal_size((72, 24))
            cols, rows = size.columns, size.lines
            lines = build_popup_lines(active_id, show_all, cols, status_msg)
            scroll = draw_screen(lines, scroll, show_all, active_id is not None, cols, rows)

            ready, _, _ = select.select([fd], [], [], 15.0)
            if not ready:
                status_msg = ""
                continue

            ch = os.read(fd, 1)
            if not ch:
                break
            status_msg = ""

            if ch in (b"q", b"Q", b"\r", b"\n", b"\x03", b"\x04"):
                break
            if ch == b"\x1b":
                # Check if bare Esc or arrow key sequence
                r2, _, _ = select.select([fd], [], [], 0.03)
                if not r2:
                    break
                seq = os.read(fd, 2)
                if seq == b"[A":  # Up
                    scroll = max(0, scroll - 1)
                elif seq == b"[B":  # Down
                    scroll += 1
                elif seq == b"[5":  # PageUp
                    os.read(fd, 1)
                    scroll = max(0, scroll - 8)
                elif seq == b"[6":  # PageDown
                    os.read(fd, 1)
                    scroll += 8
            elif ch in (b"a", b"A"):
                if active_id is not None:
                    show_all = not show_all
                    scroll = 0
            elif ch in (b"j", b"J"):
                scroll += 1
            elif ch in (b"k", b"K"):
                scroll = max(0, scroll - 1)
            elif ch in (b"r", b"R"):
                lines = build_popup_lines(active_id, show_all, cols, "Refreshing limits…")
                draw_screen(lines, scroll, show_all, active_id is not None, cols, rows)
                status_msg = run_refresh_sync(active_id, show_all)
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)
        sys.stdout.write("\x1b[?25h\x1b[?1049l")
        sys.stdout.flush()

    return 0


def run_bar(forced_agent: str | None) -> int:
    agent_id = canonical_agent(forced_agent) if forced_agent else detect_active_agent()
    if not agent_id:
        return 0
    rec = load_agent_record(agent_id)
    if not rec:
        maybe_trigger_background_refresh(agent_id, 0)
        return 0

    maybe_trigger_background_refresh(agent_id, rec["fetched_at"])
    line = format_bar_line(rec)
    if line:
        print(line)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Herdr agent quota display")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--bar", action="store_true", help="Print compact tab_bar_right line")
    mode.add_argument("--popup", action="store_true", help="Show interactive color quota popup")
    parser.add_argument("--agent", help="Override detected agent ID (agy, grok, claude, codex, ...)")
    parser.add_argument("--all", action="store_true", help="Show all agents in popup mode")
    parser.add_argument("--once", action="store_true", help="Print popup once without raw TTY loop")
    args = parser.parse_args()

    if args.popup:
        return run_popup(args.agent, args.all, args.once)
    return run_bar(args.agent)


if __name__ == "__main__":
    sys.exit(main())
