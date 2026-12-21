#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/herdr"
TARGET="$TARGET_DIR/agent-quota.py"

mkdir -p "$TARGET_DIR"
chmod +x "$REPO_DIR/agent-quota.py"
ln -sf "$REPO_DIR/agent-quota.py" "$TARGET"

echo "Linked $TARGET -> $REPO_DIR/agent-quota.py"
echo
echo "Add these snippets to $TARGET_DIR/config.toml if not already configured:"
cat <<EOF

# Under [keys]
[[keys.command]]
key = "prefix+u"
type = "popup"
command = "$TARGET --popup"
width = "70%"
height = "65%"

# Under [ui]
tab_bar_right = [
  { type = "command", command = "$TARGET --bar", interval_seconds = 2, timeout_seconds = 2 },
  { type = "zoom" },
  { type = "hostname" },
]
tab_bar_right_separator = " · "

Then run:
  herdr config check && herdr server reload-config
EOF
