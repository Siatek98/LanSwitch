#!/usr/bin/env bash
# Builds the Windows and Linux clients into dist/, with optional defaults from build.env.
set -euo pipefail
cd -- "$(dirname -- "$(realpath -- "$0")")"
if [[ -f build.env ]]; then set -a; . ./build.env; set +a; fi
flags="-s -w -X main.defaultServer=${LANSWITCH_SERVER:-} -X main.defaultPin=${LANSWITCH_PIN:-}"
mkdir -p dist
(cd client
 CGO_ENABLED=0 GOOS=windows GOARCH=amd64 go build -buildvcs=false -trimpath -ldflags "$flags" -o ../dist/LanSwitch-Windows.exe .
 CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -buildvcs=false -trimpath -ldflags "$flags" -o ../dist/LanSwitch-Linux .)
echo "Built: dist/LanSwitch-Windows.exe, dist/LanSwitch-Linux"
