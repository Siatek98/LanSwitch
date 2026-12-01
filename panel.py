#!/usr/bin/env python3
import json
import subprocess
import sys
import threading
from pathlib import Path
import gi
gi.require_version("Gtk","4.0")
from gi.repository import GLib, Gtk

class Panel(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="pl.lanswitch.Panel")
        self.peer_ids=[]
        self.syncing=False
        self.proc=None
        self.login_mode = False
        self.bind_address = None
        self.connect("activate",self.activate)

    def activate(self,_):
        if self.get_active_window():
            self.get_active_window().present()
            return
        win=Gtk.ApplicationWindow(application=self,title="LanSwitch")
        win.set_default_size(500,360)
        box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=12)
        for edge in ("top","bottom","start","end"):
            getattr(box,"set_margin_"+edge)(20)
        win.set_child(box)
        self.target=Gtk.Label(label="Łączenie z odbiornikiem…",xalign=0)
        self.target.add_css_class("title-2")
        box.append(self.target)
        self.address=Gtk.Label(xalign=0,selectable=True);box.append(self.address)
        self.peers=Gtk.DropDown.new_from_strings(["Oczekiwanie na laptop"])
        self.peers.connect("notify::selected",self.select);box.append(self.peers)
        row=Gtk.Box(spacing=8);box.append(row)
        self.toggle=self.button(row,"Przełącz sterowanie","t");self.toggle.add_css_class("suggested-action")
        self.button(row,"Wróć na PC","pc")
        row=Gtk.Box(spacing=8);box.append(row)
        self.button(row,"Wykryj przycisk DPI","d");self.button(row,"Paruj komputer","p")
        self.jiggle=Gtk.CheckButton(label="Podtrzymuj aktywność laptopa (losowe ruchy, przewijanie, pisanie)")
        self.jiggle.set_sensitive(False)
        self.jiggle.connect("toggled",self.toggle_jiggle)
        box.append(self.jiggle)
        self.login_button=Gtk.Button(label="Logowanie Windows (Deskflow)")
        self.login_button.set_sensitive(False)
        self.login_button.connect("clicked",self.open_login_mode)
        box.append(self.login_button)
        self.pair=Gtk.Label(xalign=0,selectable=True);box.append(self.pair)
        self.detail=Gtk.Label(xalign=0,wrap=True);box.append(self.detail)
        self.message=Gtk.Label(xalign=0,wrap=True,selectable=True);box.append(self.message)
        server_args = sys.argv[1:]
        if not server_args:
            from launch import lan
            try:
                _, address, _ = lan()
                server_args = ["--bind",address]
            except (OSError,ValueError,KeyError,IndexError,StopIteration,subprocess.CalledProcessError):
                pass
        self.proc=subprocess.Popen([sys.executable,"-u",str(Path(__file__).with_name("server.py")),
            "--panel",*server_args],stdout=subprocess.PIPE,stdin=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,bufsize=1)
        threading.Thread(target=self.listen,daemon=True).start()
        self.send("i")
        GLib.timeout_add(500,self.poll)
        win.present()

    def button(self,row,title,cmd):
        b=Gtk.Button(label=title);b.connect("clicked",lambda *_:self.send(cmd));row.append(b);return b

    def send(self,cmd):
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.stdin.write(cmd+"\n")
                self.proc.stdin.flush()
            except BrokenPipeError:
                pass

    def open_login_mode(self,*_):
        if self.bind_address:
            self.login_mode = True
            self.quit()

    def toggle_jiggle(self,button):
        if not self.syncing:
            self.send("j on" if button.get_active() else "j off")

    def select(self,widget,*_):
        i=widget.get_selected()
        if not self.syncing and i<len(self.peer_ids):
            self.send("id "+self.peer_ids[i])

    def poll(self):
        if self.proc.poll() is not None:
            self.target.set_text("Serwer zakończył pracę");self.toggle.set_sensitive(False);return False
        self.send("i");return True

    def listen(self):
        for line in self.proc.stdout:
            GLib.idle_add(self.display,line.rstrip())

    def display(self,line):
        if not line.startswith("@state "):
            self.message.set_text(line);return False
        s=json.loads(line[7:])
        self.bind_address=s["address"].rsplit(":",1)[0]
        self.login_button.set_sensitive(True)
        rows=s["peers"]
        ids=[r[0] for r in rows]
        selected=next((r for r in rows if r[0]==s["selected"]),None)
        self.target.set_text("Sterowanie · "+(selected[1] if s["active"] and selected else "ten komputer"))
        latency=f"    RTT {selected[2]:.1f} ms" if selected and selected[2] is not None else ""
        self.address.set_text(s["address"]+latency)
        self.address.set_tooltip_text("Odcisk certyfikatu PC (SHA-256)\n"+s["pin"])
        self.pair.set_text("Kod na laptop: "+s["code"] if s["code"] else "")
        self.detail.set_text("Naciśnij i puść DPI dwukrotnie, z sekundą przerwy." if s["learning"] else
            ("Zapisany przycisk lub Scroll Lock przełącza oba urządzenia." if s["button"] else
             "Scroll Lock przełącza oba urządzenia. Możesz też przypisać boczny przycisk.")+" Oba Shifty + Esc przywracają PC.")
        if not s["complete"]:
            self.detail.set_text("Brak dostępu do odbiornika USB. Pierwsza konfiguracja wymaga uruchomienia Start-Linux.sh w terminalu.")
        self.syncing=True
        if ids!=self.peer_ids:
            self.peers.set_model(Gtk.StringList.new([r[1] for r in rows] or ["Oczekiwanie na laptop"]))
            self.peer_ids=ids
        self.peers.set_sensitive(bool(rows))
        self.peers.set_selected(ids.index(selected[0]) if selected else Gtk.INVALID_LIST_POSITION if ids else 0)
        self.jiggle.set_sensitive(s["jiggle"] is not None)
        self.jiggle.set_active(bool(s["jiggle"]))
        self.jiggle.set_tooltip_text(None if s["jiggle"] is not None else
            "Dostępne po połączeniu zaktualizowanego klienta Windows.")
        self.syncing=False
        self.toggle.set_sensitive(bool(selected) and s["complete"] and s["unlocked"] and not s["learning"])
        return False

    def do_shutdown(self):
        if self.proc:
            self.send("q")
            try:self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.proc.terminate()
                self.proc.wait(timeout=3)
        Gtk.Application.do_shutdown(self)

if __name__=="__main__":
    panel = Panel()
    result = panel.run([sys.argv[0]])
    if panel.login_mode:
        from login_mode import run
        try:
            result = run(panel.bind_address)
        except (RuntimeError,OSError,ValueError) as exc:
            sys.exit(str(exc))
    sys.exit(result)
