#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

mkdir -p "$HOME/.config/autostart"

cat > "$HOME/.config/autostart/voice-clipboard.desktop" <<EOF
[Desktop Entry]
Type=Application
Version=1.0
Name=Voice Clipboard
Comment=Hold Ctrl+Space to record speech to clipboard
Exec=$SCRIPT_DIR/run_voice_clipboard.sh
Terminal=false
X-GNOME-Autostart-enabled=true
EOF

echo "Installed: $HOME/.config/autostart/voice-clipboard.desktop"
