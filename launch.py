"""Prepare this receiver, determine the LAN address and launch the control panel."""
import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from server import DEFAULT_USB, paths_for

ROOT = Path(__file__).resolve().parent


def lan():
    def ip(*args):
        return json.loads(subprocess.check_output(["ip","-j","-4",*args]))
    # 192.0.2.1 (TEST-NET-1) only selects the default route; nothing is sent to it.
    routes = ip("route","get",os.environ.get("LANSWITCH_ROUTE_TARGET","192.0.2.1"))
    iface = routes[0]["dev"]
    addr = routes[0].get("prefsrc") or routes[0].get("src")
    info = ip("addr","show","dev",iface)[0]["addr_info"]
    entry = next(x for x in info if x["local"]==addr)
    network=ipaddress.ip_interface(f"{addr}/{entry['prefixlen']}").network
    return iface,addr,network


def grant_receiver(nodes):
    missing = [str(p) for p in nodes if not os.access(p,os.R_OK)]
    if not nodes or any(not p.is_char_device() for p in nodes):
        sys.exit("Brak dostępu do odbiornika USB. Uruchom aplikację w lokalnej sesji Linuksa.")
    if missing:
        print("Nadaję użytkownikowi odczyt wyłącznie węzłów tego odbiornika, do odłączenia USB.",flush=True)
        subprocess.run(["sudo","setfacl","-m",f"u:{os.getuid()}:r","--",*missing],check=True)


def allow_lan_port(iface,addr,net):
    ufw=Path("/etc/ufw/ufw.conf")
    if not (ufw.is_file() and re.search(r"^ENABLED=yes$",ufw.read_text(),re.M)):
        return
    lan_ranges=("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16")
    if not any(net.subnet_of(ipaddress.ip_network(n)) for n in lan_ranges):
        print("Zapora: automatyczne dodanie reguły dotyczy tylko sieci prywatnych.")
        return
    rules=Path("/etc/ufw/user.rules")
    expected=f"### tuple ### allow tcp 24821 {addr} any {net} in_{iface}"
    if os.access(rules,os.R_OK) and any(line==expected or line.startswith(expected+" ") for line in rules.read_text().splitlines()):
        return
    print(f"Zezwalam w UFW na połączenia z {net} przez {iface} do {addr}:24821/TCP.",flush=True)
    subprocess.run(["sudo","ufw","allow","in","on",iface,"from",str(net),"to",addr,"port","24821","proto","tcp",
                    "comment","LanSwitch LAN"],check=True)


def install_shortcut():
    folder = Path(os.environ.get("XDG_DATA_HOME",Path.home()/".local/share"))/"applications"
    folder.mkdir(parents=True,exist_ok=True)
    exe=str(ROOT/"Start-Linux.sh").replace("\\","\\\\").replace('"','\\"').replace("%","%%").replace("`","\\`").replace("$","\\$")
    entry=f'[Desktop Entry]\nType=Application\nName=LanSwitch\nComment=Przełącz mysz i klawiaturę\nExec="{exe}"\nTerminal=true\nIcon=input-mouse\nCategories=Utility;\n'
    (folder/"lanswitch.desktop").write_text(entry)


def main():
    iface,addr,net=lan()
    if "--logowanie" not in sys.argv:
        grant_receiver(paths_for(DEFAULT_USB)+paths_for(DEFAULT_USB,True))
    allow_lan_port(iface,addr,net)
    install_shortcut()
    service=["systemctl","--user"]
    desk="deskflow-kvm.service"
    was_running=subprocess.run([*service,"is-active","--quiet",desk]).returncode==0
    if was_running:
        subprocess.run([*service,"stop",desk],check=True)
    try:
        if "--logowanie" in sys.argv:
            from login_mode import run
            return run(addr)
        gui=("--console" not in sys.argv and bool(os.getenv("WAYLAND_DISPLAY") or os.getenv("DISPLAY")))
        if gui:
            try:
                import gi
                gi.require_version("Gtk","4.0")
            except (ImportError,ValueError):
                gui=False
        prog="panel.py" if gui else "server.py"
        return subprocess.run([sys.executable,"-u",str(ROOT/prog),"--bind",addr]).returncode
    finally:
        if was_running:
            subprocess.run([*service,"start",desk],check=False)

if __name__=="__main__":
    try:
        sys.exit(main())
    except (OSError,ValueError,KeyError,IndexError,StopIteration,subprocess.CalledProcessError) as exc:
        sys.exit(f"Nie można uruchomić LanSwitch: {exc}")
