#!/usr/bin/env python3
"""LanSwitch Linux host. Input is kept in memory and forwarded only while selected."""
import argparse
import asyncio
import contextlib
import errno
import fcntl
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import time

INPUT = struct.Struct("@llHHi")
FRAME = struct.Struct("<HHi")
SYN, KEY, REL, CONTROL = 0, 1, 2, 65535
RESET, PING, JIGGLE, MONITOR = 1, 2, 3, 4
GRAB = 0x40044590
CONF = Path(os.environ.get("XDG_CONFIG_HOME", Path.home()/".config")) / "lanswitch"
DEFAULT_USB = "3554:fc03"
DEFAULT_IP = os.environ.get("LANSWITCH_BIND", "127.0.0.1")
SCROLL_LOCK = 70
SUPER_KEYS = {125, 126}
LEFT_CTRL = 29
# Super+Scroll Lock switches only the monitor's input source (DDC). Exit code 3 means
# the monitor shows the laptop and ignores DDC from here, so the laptop switches it back.
MONITOR_TOGGLE = [str(Path.home()/".local/bin/deskflow-kvm"), "toggle"]
MONITOR_SETTINGS = Path.home()/".config/deskflow-kvm/settings.json"


def say(msg):
    print(msg, flush=True)


def save_config(config):
    CONF.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=CONF, delete=False) as f:
        json.dump(config, f, indent=2)
        f.write("\n")
    Path(f.name).replace(CONF/"settings.json")


def load_config():
    try:
        return json.loads((CONF/"settings.json").read_text())
    except FileNotFoundError:
        return {"trusted": {}, "trigger": None}


def receiver_nodes(usb, raw=False):
    vendor, product = usb.lower().split(":")
    kind = "hidraw" if raw else "input"
    pattern = "hidraw*" if raw else "event*"
    found = {}
    for entry in Path("/sys/class", kind).glob(pattern):
        dev = (entry/"device").resolve()
        if raw:
            idline = next((s for s in (dev/"uevent").read_text().splitlines() if s.startswith("HID_ID=")), "")
            if not idline.lower().endswith(f":0000{vendor}:0000{product}"):
                continue
            # Only the receiver interface that also reports a physical mouse.
            if not any(dev.glob("input/input*/mouse*")):
                continue
        else:
            if ((dev/"id/vendor").read_text().strip(), (dev/"id/product").read_text().strip()) != (vendor, product):
                continue
        physical = next((p for p in dev.parents if (p/"idVendor").exists()), None)
        if physical is None:
            continue
        path = Path("/dev", "" if raw else "input", entry.name)
        found[path] = physical.name
    return found


def paths_for(usb, raw=False):
    nodes = receiver_nodes(usb, raw)
    if len(set(nodes.values())) > 1:
        raise RuntimeError("Wykryto dwa identyczne odbiorniki. Odłącz drugi przed uruchomieniem.")
    return sorted(nodes)


def tls_context():
    cert = Path.home()/".config/Deskflow/tls/deskflow.pem"
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    if cert.is_file():
        context.load_cert_chain(cert)
    else:
        CONF.mkdir(mode=0o700, parents=True, exist_ok=True)
        cert, key = CONF/"server.crt", CONF/"server.key"
        if not cert.exists():
            subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt",
                            "ec_paramgen_curve:P-256", "-nodes", "-days", "1825",
                            "-subj", "/CN=LanSwitch", "-keyout", str(key), "-out", str(cert)],
                           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        context.load_cert_chain(cert, key)
    pem = re.search(r"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----",cert.read_text(), re.S).group()
    return context, hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest()


class Hub:
    def __init__(self, config):
        self.config = config
        self.peers = {}
        self.selected = None
        self.preferred = config.get("preferred")
        self.active = False
        self.inputs = None
        self.code = ""
        self.expires = 0
        self.attempts = 0
        self.latency = {}
        self.desktop_unlocked = False
        self.jigglers = set()
        self.monitors = set()

    def jiggle(self, identifier):
        return bool(self.config.get("jiggle", {}).get(identifier))

    def set_jiggle(self, identifier, on):
        self.config.setdefault("jiggle", {})[identifier] = on
        save_config(self.config)
        if identifier in self.jigglers and identifier in self.peers:
            with contextlib.suppress(OSError, RuntimeError):
                self.peers[identifier].write(FRAME.pack(CONTROL, JIGGLE, int(on)))
        say(("Podtrzymywanie aktywności włączone: " if on else "Podtrzymywanie aktywności wyłączone: ")
            + self.config["trusted"][identifier])

    def pair(self):
        self.code = f"{secrets.randbelow(100000000):08d}"
        self.expires = time.monotonic()+300
        self.attempts = 0
        say(f"Kod parowania na laptop: {self.code}  (5 minut, jedno urządzenie)")

    def authenticate(self, token, name, code):
        if not re.fullmatch(r"[0-9a-f]{64}", token) or not re.fullmatch(r"[\w .-]{1,64}", name):
            return "INVALID", None
        identifier = hashlib.sha256(bytes.fromhex(token)).hexdigest()
        if identifier in self.config["trusted"]:
            return "OK", identifier
        if not code:
            return "PAIR", None
        if time.monotonic() >= self.expires or self.attempts >= 8:
            return "EXPIRED", None
        self.attempts += 1
        if not hmac.compare_digest(self.code.encode(), code.encode()):
            return "WRONG", None
        self.config["trusted"][identifier] = name
        try:
            save_config(self.config)
        except OSError:
            del self.config["trusted"][identifier]
            raise
        self.expires = 0
        return "OK", identifier

    def local(self):
        if not self.active:
            return
        self.active = False
        self.inputs.grab(False)
        if self.selected in self.peers:
            with contextlib.suppress(OSError, RuntimeError):
                self.peers[self.selected].write(FRAME.pack(CONTROL, RESET, 0))
        say("● Sterowanie: ten komputer")

    def switch(self):
        if self.active:
            self.local()
        elif not self.desktop_unlocked:
            say("Odblokuj sesję Linuksa przed przełączeniem.")
        elif self.selected not in self.peers:
            say("Laptop nie jest połączony. Sterowanie pozostaje tutaj.")
        elif self.inputs.grab(True):
            self.active = True
            say("● Sterowanie: " + self.config["trusted"][self.selected])

    def monitor(self):
        asyncio.get_running_loop().create_task(self.toggle_monitor())

    async def toggle_monitor(self):
        try:
            proc = await asyncio.create_subprocess_exec(*MONITOR_TOGGLE, stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            code = await asyncio.wait_for(proc.wait(), 30)
        except (OSError, TimeoutError) as error:
            say("Przełączenie monitora nie powiodło się: " + str(error))
            return
        # Keyboard and mouse follow the picture: 0 = monitor now shows the laptop, 3 = it should return here.
        if code == 0:
            if not self.active:
                for _ in range(20):
                    if not any(self.inputs.held.values()):
                        break
                    await asyncio.sleep(.1)
                self.switch()
            return
        if code != 3:
            return
        self.local()
        peer = self.selected if self.selected in self.monitors else next(iter(self.monitors), None)
        if peer is None:
            say("Monitor pokazuje laptop, a żaden połączony klient nie umie go przełączyć.")
            return
        try:
            value = int(json.loads(MONITOR_SETTINGS.read_text())["linux_input"], 16)
            self.peers[peer].write(FRAME.pack(CONTROL, MONITOR, value))
        except (OSError, ValueError, KeyError, RuntimeError) as error:
            say("Przełączenie monitora nie powiodło się: " + str(error))

    def mask_super(self):
        # A lone Super press/release opens the Windows Start menu; a Ctrl tap in between cancels it.
        self.send(FRAME.pack(KEY,LEFT_CTRL,1)+FRAME.pack(0,0,0)+FRAME.pack(KEY,LEFT_CTRL,0)+FRAME.pack(0,0,0))

    def send(self, data):
        if self.active:
            peer = self.peers[self.selected]
            if peer.transport.get_write_buffer_size() > 32768:
                self.local()
                peer.close()
                return
            peer.write(data)

    async def client(self, reader, writer):
        identifier = None
        try:
            sock = writer.get_extra_info("socket")
            if sock is not None:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            line = await asyncio.wait_for(reader.readline(), 8)
            # Optional trailing entries list client features, e.g. "jiggle".
            token, name, code, *features = json.loads(line)
            if not all(isinstance(x,str) for x in (token,name,code,*features)) or len(code)>8 or len(features)>8:
                return
            status, identifier = self.authenticate(token,name,code)
            if identifier in self.peers:
                status = "BUSY"
            writer.write((status+"\n").encode())
            await writer.drain()
            if status != "OK":
                return
            self.peers[identifier] = writer
            if "jiggle" in features:
                self.jigglers.add(identifier)
                writer.write(FRAME.pack(CONTROL, JIGGLE, int(self.jiggle(identifier))))
            if "monitor" in features:
                self.monitors.add(identifier)
            if self.selected is None and self.preferred in (None, identifier):
                self.selected = self.preferred = identifier
            say("Połączono: " + self.config["trusted"][identifier])
            while True:
                sent = time.monotonic()
                writer.write(FRAME.pack(CONTROL, PING, 0))
                await asyncio.wait_for(writer.drain(), 2)
                if await asyncio.wait_for(reader.readexactly(1), 2) != b"P":
                    break
                self.latency[identifier] = round((time.monotonic()-sent)*1000,1)
                await asyncio.sleep(.4)
        except (OSError, ValueError, TypeError, asyncio.IncompleteReadError, TimeoutError):
            pass
        finally:
            if self.peers.get(identifier) is writer:
                if self.selected == identifier:
                    self.local()
                    self.selected = None
                del self.peers[identifier]
                self.jigglers.discard(identifier)
                self.monitors.discard(identifier)
                self.latency.pop(identifier,None)
                say("Rozłączono: " + self.config["trusted"][identifier])
            writer.close()
            with contextlib.suppress(OSError, TimeoutError):
                await asyncio.wait_for(writer.wait_closed(), 1)


class Inputs:
    def __init__(self, hub, usb):
        self.hub, self.usb = hub, usb
        self.nodes = {}
        self.pending = {}
        self.held = {}
        self.learn = None
        self.quiet_until = 0
        self.last_raw = {}
        self.dropped = set()
        self.monitor_combo = False
        self.loop = asyncio.get_running_loop()

    def refresh(self):
        for raw in (False, True):
            for path in paths_for(self.usb, raw):
                if path in self.nodes:
                    continue
                try:
                    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
                except (PermissionError, FileNotFoundError):
                    continue
                if self.hub.active:
                    self.hub.local()
                self.nodes[path] = (fd,raw)
                self.held[fd] = set()
                self.pending[fd] = bytearray()
                self.loop.add_reader(fd, self.read, path)

    def complete(self):
        try:
            paths = paths_for(self.usb)
        except (OSError,RuntimeError):
            return False
        mouse = any(list((Path("/sys/class/input")/p.name/"device").glob("mouse*")) for p in paths)
        keyboard = any(int((Path("/sys/class/input")/p.name/"device/capabilities/key").read_text().split()[-1],16) & (1<<30) for p in paths)
        return bool(mouse and keyboard and all(p in self.nodes for p in paths))

    def grab(self, on):
        if on and not self.complete():
            say("Brak dostępu do pełnego odbiornika myszy i klawiatury.")
            return False
        if on and any(self.held.values()):
            say("Puść pozostałe klawisze i przyciski przed przełączeniem.")
            return False
        changed = []
        try:
            for fd, raw in self.nodes.values():
                if raw:
                    continue
                self.pending[fd].clear()
                if on:
                    # Recheck kernel state, including keys held before launch.
                    bitmap = bytearray(96)
                    fcntl.ioctl(fd, 0x80604518, bitmap)
                    if any(bitmap):
                        raise OSError(errno.EBUSY,"Przytrzymany przycisk lub klawisz")
                try:
                    fcntl.ioctl(fd, GRAB, int(on))
                except OSError:
                    if on:
                        raise
                changed.append(fd)
        except OSError as error:
            for fd in changed:
                with contextlib.suppress(OSError):
                    fcntl.ioctl(fd, GRAB, 0)
            say("Przejęcie odbiornika nie powiodło się: " + str(error))
            return False
        return True

    def remove(self, path):
        fd, raw = self.nodes.pop(path)
        self.loop.remove_reader(fd)
        os.close(fd)
        self.pending.pop(fd)
        self.dropped.discard(fd)
        self.held.pop(fd)
        if self.hub.active:
            self.hub.local()
        if raw:
            self.last_raw = {}

    def read(self, path):
        fd, raw = self.nodes[path]
        try:
            data = os.read(fd, 64 if raw else INPUT.size*64)
            if not data:
                self.remove(path)
                return
        except BlockingIOError:
            return
        except OSError:
            self.remove(path)
            return
        if raw:
            self.raw(data)
        else:
            for _, _, typ, code, value in INPUT.iter_unpack(data):
                self.event(fd,typ,code,value)

    def start_learning(self):
        self.hub.local()
        self.learn = (time.monotonic()+10, {})
        say("Naciśnij i puść DPI dwa razy, z sekundową przerwą. Nie naciskaj innych przycisków.")

    def candidate(self, key):
        if not self.learn:
            return
        deadline, seen = self.learn
        when = seen.get(key)
        now = time.monotonic()
        if when is None:
            seen[key] = now
        elif now-when >= .45:
            self.hub.config["trigger"] = key
            save_config(self.hub.config)
            self.learn = None
            self.quiet_until = now+.45
            say("Przycisk zapisany. Kolejne naciśnięcie przełączy sterowanie.")

    def raw(self, data):
        # IDs 2/4 are vendor INPUT reports on the CX mouse interface.
        if self.usb != DEFAULT_USB or not data or data[0] not in (2,4):
            return
        now = time.monotonic()
        key = "hid:"+data.hex()
        previous = self.last_raw.get(data[0])
        self.last_raw[data[0]] = (key,now)
        if previous and previous[0] == key and now-previous[1] < .4:
            return
        if self.learn:
            self.candidate(key)
        elif key == self.hub.config.get("trigger") and now >= self.quiet_until:
            self.quiet_until = now+.25
            self.hub.switch()

    def event(self, fd, typ, code, value):
        if typ == SYN and code == 3:
            self.hub.local()
            self.held[fd].clear()
            self.pending[fd].clear()
            self.dropped.add(fd)
            return
        if fd in self.dropped:
            if typ == SYN and code == 0:
                self.dropped.discard(fd)
                bitmap = bytearray(96)
                with contextlib.suppress(OSError):
                    fcntl.ioctl(fd,0x80604518,bitmap)
                    self.held[fd] = {n for n in range(len(bitmap)*8) if bitmap[n//8] & (1<<(n%8))}
            return
        if typ == KEY:
            if value == 1:
                self.held[fd].add(code)
            elif value == 0:
                self.held[fd].discard(code)
            key = f"key:{code}"
            if self.learn:
                if value == 0 and code not in (28,29,42,54,56,97,100,125,126,272,273,274):
                    self.candidate(key)
                return
            if code == SCROLL_LOCK or key == self.hub.config.get("trigger"):
                if code == SCROLL_LOCK and value == 1 and SUPER_KEYS & set().union(*self.held.values()):
                    self.monitor_combo = True
                    if self.hub.active:
                        self.hub.mask_super()
                elif value == 0 and self.monitor_combo:
                    self.monitor_combo = False
                    self.hub.monitor()
                elif value == 0 and time.monotonic() >= self.quiet_until:
                    self.hub.switch()
                return
            if self.hub.active and code == 1 and value == 1:
                held = set().union(*self.held.values())
                if 42 in held and 54 in held:
                    self.hub.local()
                    return
        if not self.hub.active:
            return
        packet = self.pending[fd]
        if typ == KEY or (typ==REL and code in (0,1,6,8)):
            packet.extend(FRAME.pack(typ,code,value))
        elif typ == SYN and code == 0 and packet:
            packet.extend(FRAME.pack(0,0,0))
            self.hub.send(bytes(packet))
            packet.clear()

    async def watch(self):
        session = os.environ.get("XDG_SESSION_ID") or "auto"
        while True:
            if session:
                try:
                    proc = await asyncio.create_subprocess_exec("loginctl","show-session",session,
                        "-p","LockedHint","-p","Active",stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
                    data,_ = await asyncio.wait_for(proc.communicate(),2)
                    self.hub.desktop_unlocked = proc.returncode == 0 and b"Active=yes" in data and b"LockedHint=yes" not in data
                except (OSError,TimeoutError):
                    self.hub.desktop_unlocked = False
                if not self.hub.desktop_unlocked:
                    self.hub.local()
            try:
                self.refresh()
            except (FileNotFoundError,RuntimeError):
                self.hub.local()
            if self.learn and time.monotonic() >= self.learn[0]:
                self.learn = None
                say("Brak dwóch zgodnych sygnałów. Wpisz d i spróbuj bocznego przycisku lub użyj Scroll Lock.")
            await asyncio.sleep(1)


def runtime_status(args, inputs, hub):
    runtime=os.environ.get("XDG_RUNTIME_DIR")
    if not runtime:
        return
    path=Path(runtime)/"lanswitch-status.json"
    data={"pid":os.getpid(),"updated":round(time.time()),"address":args.bind,"port":args.port,
          "receiver_ready":inputs.complete(),"connected":len(hub.peers),"remote":hub.active}
    temp=path.with_suffix(".tmp")
    try:
        temp.write_text(json.dumps(data))
        temp.replace(path)
    except OSError:
        pass

async def run(args):
    hub = Hub(load_config())
    inputs = hub.inputs = Inputs(hub,args.usb)
    context, pin = tls_context()
    try:
        server = await asyncio.start_server(hub.client,args.bind,args.port,ssl=context,
                ssl_handshake_timeout=5,ssl_shutdown_timeout=1,limit=1024)
    except OSError as exc:
        raise RuntimeError(f"Nie można nasłuchiwać na {args.bind}:{args.port}: {exc}") from exc
    inputs.refresh()
    runtime_status(args,inputs,hub)
    say(f"LanSwitch   {args.bind}:{args.port}\nOdcisk SHA-256 serwera: {pin}")
    if not inputs.complete():
        say("Brakuje dostępu do odbiornika. Uruchom Start-Linux.sh z pulpitu w sesji użytkownika.")
    if not hub.config.get("trusted"):
        hub.pair()
    say("Scroll Lock przełącza. Oba Shifty + Esc przywracają PC.\nPolecenia: d – wykryj przycisk, p – paruj, s – stan, t – przełącz, pc – powrót, j – podtrzymywanie aktywności laptopa, u NUMER – wybór komputera, q – zakończ.")
    stop = asyncio.Event()
    def command():
        line = sys.stdin.readline()
        if not line:
            if args.panel:
                stop.set()
            asyncio.get_running_loop().remove_reader(sys.stdin.fileno())
            return
        cmd = line.strip().lower()
        if cmd == "i" and args.panel:
            say("@state "+json.dumps({
                "active":hub.active, "selected":hub.selected, "complete":inputs.complete(), "unlocked":hub.desktop_unlocked,
                "peers":[[k,hub.config["trusted"][k],hub.latency.get(k)] for k in hub.peers],
                "pin":pin, "address":f"{args.bind}:{args.port}",
                "code":hub.code if time.monotonic()<hub.expires else "",
                "learning":bool(inputs.learn), "button":bool(hub.config.get("trigger")),
                "jiggle":hub.jiggle(hub.selected) if hub.selected in hub.jigglers else None
            }))
        elif cmd == "d":
            inputs.start_learning()
        elif cmd == "p":
            hub.pair()
        elif cmd == "t":
            asyncio.get_running_loop().call_later(.15,hub.switch)
        elif cmd == "pc":
            hub.local()
        elif cmd in ("j","j on","j off"):
            if hub.selected not in hub.jigglers:
                say("Wybrany komputer nie obsługuje podtrzymywania aktywności (zaktualizuj klienta).")
            else:
                hub.set_jiggle(hub.selected, cmd=="j on" or (cmd=="j" and not hub.jiggle(hub.selected)))
        elif cmd == "q":
            stop.set()
        elif cmd == "s":
            say("Sterowanie: " + (hub.config["trusted"][hub.selected] if hub.active else "ten komputer"))
            for i,key in enumerate(hub.peers,1):
                say(f"{i}. {hub.config['trusted'][key]}" + ("  [wybrany]" if key==hub.selected else ""))
            if not hub.peers:
                say("Brak połączonych klientów.")
        elif cmd.startswith("id ") and args.panel:
            ident = cmd[3:]
            if ident in hub.peers:
                choose(ident)
        elif cmd.startswith("u ") and cmd[2:].isdigit():
            choices=list(hub.peers)
            n=int(cmd[2:])
            if 1<=n<=len(choices):
                choose(choices[n-1])
    def choose(identifier):
        hub.local()
        hub.selected = hub.preferred = identifier
        hub.config["preferred"] = identifier
        save_config(hub.config)
        say("Wybrany: "+hub.config["trusted"][identifier])
    if sys.stdin.isatty() or args.panel:
        asyncio.get_running_loop().add_reader(sys.stdin.fileno(),command)
    async def status_updates():
        while True:
            await asyncio.sleep(2)
            runtime_status(args,inputs,hub)
    status_task = asyncio.create_task(status_updates())
    timer = asyncio.create_task(inputs.watch())
    if (sys.stdin.isatty() or args.panel) and not hub.config.get("trigger"):
        inputs.start_learning()
    try:
        async with server:
            await stop.wait()
    finally:
        hub.local()
        timer.cancel()
        status_task.cancel()
        if os.environ.get("XDG_RUNTIME_DIR"):
            with contextlib.suppress(OSError):
                (Path(os.environ["XDG_RUNTIME_DIR"])/"lanswitch-status.json").unlink()
        for path in list(inputs.nodes):
            inputs.remove(path)
        for stream in list(hub.peers.values()):
            stream.close()


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("--usb",default=DEFAULT_USB)
    parser.add_argument("--bind",default=DEFAULT_IP)
    parser.add_argument("--port",type=int,default=24821)
    parser.add_argument("--panel",action="store_true",help=argparse.SUPPRESS)
    parser.add_argument("--paths",action="store_true")
    args = parser.parse_args()
    if not re.fullmatch(r"[0-9a-f]{4}:[0-9a-f]{4}",args.usb):
        parser.error("USB: cztery cyfry szesnastkowe:cztery cyfry szesnastkowe")
    try:
        if args.paths:
            for raw in (False,True):
                for path in paths_for(args.usb,raw):
                    print(path)
        else:
            asyncio.run(run(args))
    except KeyboardInterrupt:
        pass
    except (OSError,RuntimeError,ValueError) as exc:
        sys.exit(str(exc))
