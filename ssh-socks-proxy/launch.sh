#!/bin/bash
# Launch the SSH SOCKS proxy menu bar app detached from this terminal.
# The app will appear in the menu bar and this terminal window can be closed.

DIR="$(dirname "$(realpath "$0")")"
cd "$DIR"

# Check if already running
if pgrep -f "proxy_app.py" > /dev/null 2>&1; then
    echo "SSH SOCKS proxy is already running."
    exit 0
fi

nohup uv run proxy_app.py > /dev/null 2>&1 &
disown

echo "SSH SOCKS proxy launched. Look for 🔴 in your menu bar."
