# LanSwitch

[![CI](https://github.com/Siatek98/LanSwitch/actions/workflows/ci.yml/badge.svg)](https://github.com/Siatek98/LanSwitch/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

[Wersja polska](README.pl.md)

LanSwitch is a software KVM. A wireless mouse and keyboard receiver stays plugged into a Linux PC, and
a key or mouse button redirects its input to another computer over the local network. Unlike edge-based
tools, the cursor never crosses a screen border: each computer keeps its own cursor position.

## Architecture

```mermaid
flowchart LR
    R[USB receiver] -->|evdev and hidraw| I
    subgraph H[Linux host, Python]
        I[Input reader<br/>EVIOCGRAB] --> U[Hub<br/>pairing, switching]
        G[GTK 4 panel] <--> U
    end
    U <-->|TLS 1.3, pinned certificate<br/>8-byte frames, heartbeat| C
    subgraph L[Client, Go]
        C[Session] --> D[SendInput on Windows<br/>uinput on Linux<br/>native API on macOS]
    end
```

## Features

- Switches with Scroll Lock or a learned button, including vendor HID reports such as a DPI button.
- Grabs the receiver only while a remote computer is selected. A partial grab is rolled back.
- Forwards complete input reports, so movement and key state stay in step.
- Both Shift keys and Esc return control. So do a lost connection, a locked Linux session and
  dropped kernel events.
- Releases held keys on the client when a connection ends.
- Continues through the Windows secure desktop without leaving keys pressed.
- Optionally switches a shared monitor input over DDC/CI. The Linux side needs an external
  `~/.local/bin/deskflow-kvm` helper, which is not part of this repository.
- Optional Deskflow mode for the Windows sign-in screen.

The host uses only the Python standard library, plus GTK 4 for the panel. The client has no Go dependencies.

## Security model

- TLS 1.3 only. The client pins the SHA-256 fingerprint of the host certificate.
- Pairing uses an eight-digit code that is valid for five minutes, one device and eight attempts.
- Each client has a random 256-bit identity. The host stores only its SHA-256 hash.
- The host binds to one LAN address. `Start-Linux.sh` can add a UFW rule limited to the local private subnet.
- Read access to the receiver is granted with an ACL for its device nodes, so the host does not run as root.
- A paired host can type on the client. Pair only with a computer you control.

## Quick Start

Requirements: Linux with systemd, Python 3.11+, GTK 4 with PyGObject for the panel, `openssl`, `acl`,
and Go 1.22+ to build the clients. The default receiver is `3554:fc03`; `server.py --usb VENDOR:PRODUCT`
selects another one.

1. Start the host and note the address, fingerprint and pairing code:

   ```bash
   bash Start-Linux.sh
   ```

2. Optional: embed your host in the client.

   ```bash
   cp build.env.example build.env
   ```

   ```ini
   LANSWITCH_SERVER=192.168.1.10:24821
   LANSWITCH_PIN=<SHA-256 fingerprint shown by the server>
   ```

3. Build the clients into `dist/`:

   ```bash
   ./build.sh
   ```

4. Start the client on the other computer and enter the pairing code. Without `build.env`:

   ```bash
   LanSwitch-Windows.exe -server 192.168.1.10:24821 -pin <fingerprint>
   ```

5. Press Scroll Lock to switch.

Host settings are kept in `~/.config/lanswitch/settings.json`. `LANSWITCH_BIND` sets the default address
of `server.py` (otherwise `127.0.0.1`); the launcher detects the LAN address. `LANSWITCH_ROUTE_TARGET`
changes the address used to choose the network interface.

The macOS client is included as source and has not been tested on a physical Mac.

## Tests

```bash
python -m unittest
(cd client && go vet ./... && go test ./...)
```

To include the TLS test between the Python host and the Go client:

```bash
(cd client && go test -buildvcs=false -c -o /tmp/lanswitch-client.test .)
LANSWITCH_TEST_BINARY=/tmp/lanswitch-client.test python -m unittest
```

## Screenshots

Add to `docs/screenshots/` and link here, with addresses, hostnames and fingerprints hidden:

1. `panel.png`: the GTK panel with a connected computer.
2. `pairing.png`: the pairing code in the panel next to the client asking for it.
3. `client.png`: the Windows client after connecting.

## License

[MIT](LICENSE)
