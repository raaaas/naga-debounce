#!/bin/sh
# Install or remove the per-user XDG autostart entry for naga-debounce.
# Usage:
#   ./install-autostart.sh          # install and start now
#   ./install-autostart.sh --remove # remove and stop
set -eu

DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
AUTOSTART_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/autostart"
ENTRY="$AUTOSTART_DIR/naga-debounce.desktop"

if [ "${1:-}" = "--remove" ]; then
    rm -f "$ENTRY"
    pkill -f "$DIR/naga-debounce-autostart.sh" 2>/dev/null || true
    pkill -f "$DIR/mouse_debounce.py" 2>/dev/null || true
    echo "Removed $ENTRY"
    exit 0
fi

chmod +x "$DIR/naga-debounce-autostart.sh" "$DIR/mouse_debounce.py"
mkdir -p "$AUTOSTART_DIR"

cat > "$ENTRY" <<EOF
[Desktop Entry]
Type=Application
Name=Naga Debounce
Comment=Fix Razer Naga mouse chatter and bad-surface tracking
Exec="$DIR/naga-debounce-autostart.sh"
Icon=input-mouse
Terminal=false
NoDisplay=true
StartupNotify=false
X-GNOME-Autostart-enabled=true
EOF

echo "Installed $ENTRY"
echo "Logs: ${XDG_STATE_HOME:-$HOME/.local/state}/naga-debounce.log"

# Stop any old instance and start the supervisor right away.
pkill -f "$DIR/mouse_debounce.py" 2>/dev/null || true
pkill -f "$DIR/naga-debounce-autostart.sh" 2>/dev/null || true
sleep 0.3
setsid "$DIR/naga-debounce-autostart.sh" >/dev/null 2>&1 </dev/null &
echo "Started naga-debounce-autostart.sh"
