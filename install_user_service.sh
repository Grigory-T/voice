#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
USER_SYSTEMD_DIR="$HOME/.config/systemd/user"
SERVICE_PATH="$USER_SYSTEMD_DIR/voice-clipboard.service"

mkdir -p "$USER_SYSTEMD_DIR"
sed \
  -e "s|__WORKDIR__|$SCRIPT_DIR|g" \
  -e "s|__EXECSTART__|$SCRIPT_DIR/run_voice_clipboard.sh|g" \
  "$SCRIPT_DIR/voice-clipboard.service" > "$SERVICE_PATH"

systemctl --user daemon-reload
systemctl --user enable --now voice-clipboard.service
systemctl --user status --no-pager voice-clipboard.service || true
