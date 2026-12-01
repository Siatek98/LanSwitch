#!/usr/bin/env python3
"""LanSwitch user-service launcher and periodic process watchdog."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from launch import lan

ROOT = Path(__file__).resolve().parent
SERVER = ROOT / "server.py"
UNIT = "lanswitch.service"
STATUS = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "lanswitch-status.json"


def lan_server_pids():
    found = []
    for entry in Path("/proc").glob("[0-9]*"):
        try:
            args = (entry / "cmdline").read_bytes().split(b"\0")
            args = [arg.decode(errors="replace") for arg in args if arg]
            if str(SERVER) in args and "--bind" in args:
                found.append(int(entry.name))
        except (OSError, ValueError):
            continue
    return found


def healthy(pid, address, now):
    try:
        data = json.loads(STATUS.read_text())
        if data.get("pid") != pid or data.get("address") != address or data.get("port") != 24821:
            return False
        if now - data.get("updated", 0) > 10:
            return False
        args = (Path("/proc") / str(pid) / "cmdline").read_bytes().split(b"\0")
        return str(SERVER).encode() in args and b"--bind" in args
    except (OSError, ValueError, TypeError):
        return False


def check():
    _, address, _ = lan()
    now = time.time()
    pids = lan_server_pids()
    if any(healthy(pid, address, now) for pid in pids):
        return 0
    for pid in pids:
        # Recover only a LanSwitch server whose own heartbeat has stopped.
        if healthy(pid, address, now):
            continue
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            continue
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                break
            time.sleep(.1)
        else:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
    state = subprocess.run(["systemctl", "--user", "is-active", "--quiet", UNIT]).returncode
    action = "restart" if state == 0 else "start"
    print(f"LanSwitch watchdog: {action} serwera na {address}.", flush=True)
    return subprocess.run(["systemctl", "--user", action, UNIT]).returncode


if __name__ == "__main__":
    if "--check" in sys.argv:
        sys.exit(check())
    _, address, _ = lan()
    os.execv(sys.executable, [sys.executable, str(SERVER), "--bind", address])
