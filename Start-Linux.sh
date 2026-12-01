#!/usr/bin/env bash
set -eu
cd -- "$(dirname -- "$(realpath -- "$0")")"
if [[ ! -t 0 ]]; then
  for term in foot kitty alacritty xterm; do
    if command -v "$term" >/dev/null; then exec "$term" -e bash "$PWD/Start-Linux.sh" "$@"; fi
  done
  echo "Otwórz Start-Linux.sh w terminalu." >&2
  exit 1
fi
exec python3 -u launch.py "$@"
