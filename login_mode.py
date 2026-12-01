"""Launch the official Deskflow GUI with an isolated profile for the Windows sign-in screen."""
import configparser
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tempfile

PORT = 24821
LAPTOP = "windows-laptop"


def write_private(path, text):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
        f.write(text)
    Path(f.name).replace(path)


def prepare_profile(address, config_home, hostname):
    address = str(ipaddress.IPv4Address(address))
    host = hostname if re.fullmatch(r"[A-Za-z0-9_.-]+", hostname) else "linux-pc"
    if host.lower() == LAPTOP:
        host = "linux-pc"
    base = config_home / "lanswitch" / "deskflow-profile"
    profile = base / "Deskflow"
    profile.mkdir(mode=0o700, parents=True, exist_ok=True)
    tls = profile / "tls"
    tls.mkdir(mode=0o700, exist_ok=True)
    old = config_home / "Deskflow" / "tls"
    cert = tls / "deskflow.pem"
    if not cert.exists() and not cert.is_symlink() and (old / cert.name).is_file():
        cert.symlink_to(old / cert.name)
    trust = tls / "trusted-clients"
    if not trust.exists() and (old / trust.name).is_file():
        write_private(trust, (old / trust.name).read_text())

    aliases = set()
    try:
        settings = json.loads((config_home / "lanswitch" / "settings.json").read_text())
        # Only use the selected laptop, or the sole paired device. Pairing other
        # computers in LanSwitch does not assign them this Deskflow screen.
        trusted = settings.get("trusted", {})
        name = trusted.get(settings.get("preferred"))
        if name is None and len(trusted) == 1:
            name = next(iter(trusted.values()))
        if name and re.fullmatch(r"[A-Za-z0-9_.-]+", name) and name.lower() not in (host.lower(), LAPTOP):
            aliases.add(name)
    except (OSError, ValueError):
        pass
    layout = f"section: screens\n  {host}:\n  {LAPTOP}:\nend\n"
    if aliases:
        layout += "section: aliases\n  windows-laptop:\n" + "".join(f"    {n}\n" for n in sorted(aliases)) + "end\n"
    layout += (f"section: links\n  {host}:\n    right = {LAPTOP}\n"
               f"  {LAPTOP}:\n    left = {host}\nend\n")
    layout_path = profile / "login-layout.conf"
    write_private(layout_path, layout)
    settings_file = profile / "Deskflow.conf"
    ini = configparser.ConfigParser(interpolation=None, strict=False)
    ini.optionxform = str
    ini.read(settings_file)
    required = {
        "core":{"coreMode":"2","processMode":"1","computerName":host,"interface":address,"port":str(PORT)},
        "server":{"externalConfig":"true","externalConfigFile":str(layout_path),"enableClipboard":"false",
                  "enableSwitchDelay":"false","enableSwitchDoubleTap":"false"},
        "security":{"tlsEnabled":"true","checkPeerFingerprints":"true","certificate":str(cert)},
        "gui":{"autoHide":"false","closeToTray":"false","startCoreWithGui":"true"},
    }
    for section,values in required.items():
        if not ini.has_section(section):
            ini.add_section(section)
        ini[section].update(values)
    with tempfile.NamedTemporaryFile(mode="w", dir=profile, delete=False) as f:
        ini.write(f, space_around_delimiters=False)
    Path(f.name).replace(settings_file)
    return base


def run(address):
    executable = shutil.which("deskflow")
    if not executable:
        raise RuntimeError("Brak zainstalowanego Deskflow na tym PC.")
    # This mode uses the same, already-open LAN port as the native server.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind((address, PORT))
        except OSError as exc:
            raise RuntimeError(f"Adres {address}:{PORT} jest niedostępny. Zamknij poprzednie okno LanSwitch lub Deskflow. {exc}") from exc
    config = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    profile = prepare_profile(address, config, socket.gethostname())
    print(f"Deskflow • {address}:{PORT} • laptop po prawej. Na Windows uruchom Deskflow w trybie Service.",flush=True)
    result = subprocess.run([executable], env={**os.environ, "XDG_CONFIG_HOME":str(profile)})
    return result.returncode


if __name__ == "__main__":
    try:
        sys.exit(run(sys.argv[1]))
    except (RuntimeError, OSError, ValueError) as exc:
        sys.exit(str(exc))
