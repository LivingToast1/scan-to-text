#!/bin/sh
# Runs tests/gui_models.py in a headless display with an empty home. Usage: tests/gui_models.sh [OUTDIR]
set -eu
T=$(mktemp -d); mkdir -p "$T/home" "$T/cfg" "$T/run"; chmod 700 "$T/run"
export XDG_RUNTIME_DIR="$T/run"
weston --backend=headless --socket=wl-t --width=1200 --height=900 >"$T/weston.log" 2>&1 &
W=$!
trap 'kill "$W" 2>/dev/null || :' EXIT
sleep 2
HOME="$T/home" XDG_CONFIG_HOME="$T/cfg" XDG_DATA_HOME="$T/home/.local/share" WAYLAND_DISPLAY=wl-t GSK_RENDERER=cairo \
  PYTHONDONTWRITEBYTECODE=1 timeout 90 /usr/bin/python3 "$(dirname "$0")/gui_models.py" "${1:-$T/shots}"
echo "shots: ${1:-$T/shots}"
