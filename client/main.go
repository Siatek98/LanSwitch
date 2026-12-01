package main

import (
	"bufio"
	"context"
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	"crypto/tls"
	"crypto/x509"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"net"
	"os"
	"os/signal"
	"path/filepath"
	"strconv"
	"strings"
	"sync/atomic"
	"syscall"
	"time"
)

// Optional build-time defaults, set with -ldflags "-X main.defaultPin=... -X main.defaultServer=...".
var defaultPin, defaultServer string

type event struct {
	kind, code uint16
	value      int32
}
type device interface {
	emit([]event) error
	close()
}
type connectionSettings struct {
	address    string
	pin, token []byte
	name       string
}

func identity(pin []byte) ([]byte, error) {
	dir, e := os.UserConfigDir()
	if e != nil {
		return nil, e
	}
	dir = filepath.Join(dir, "LanSwitch")
	if e = os.MkdirAll(dir, 0700); e != nil {
		return nil, e
	}
	path := filepath.Join(dir, hex.EncodeToString(pin)+".identity")
	data, e := os.ReadFile(path)
	if e == nil {
		if len(data) != 32 {
			return nil, errors.New("uszkodzony plik tożsamości klienta")
		}
		return data, nil
	}
	if !os.IsNotExist(e) {
		return nil, e
	}
	data = make([]byte, 32)
	if _, e = rand.Read(data); e != nil {
		return nil, e
	}
	f, e := os.OpenFile(path, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
	if e != nil {
		return nil, e
	}
	_, e = f.Write(data)
	ce := f.Close()
	if e != nil {
		return nil, e
	}
	return data, ce
}

func pinnedTLS(pin []byte) *tls.Config {
	// The trust anchor is the exact certificate fingerprint shown locally by the host.
	return &tls.Config{MinVersion: tls.VersionTLS13, InsecureSkipVerify: true,
		VerifyConnection: func(s tls.ConnectionState) error {
			if len(s.PeerCertificates) == 0 {
				return errors.New("brak certyfikatu PC")
			}
			return verifyPin(s.PeerCertificates[0], pin)
		}}
}
func verifyPin(cert *x509.Certificate, pin []byte) error {
	actual := sha256.Sum256(cert.Raw)
	if subtle.ConstantTimeCompare(pin, actual[:]) != 1 {
		return errors.New("odcisk certyfikatu PC nie pasuje. Sprawdź odcisk wyświetlony przez serwer")
	}
	return nil
}
func readEvent(r io.Reader) (event, error) {
	var b [8]byte
	if _, e := io.ReadFull(r, b[:]); e != nil {
		return event{}, e
	}
	return event{binary.LittleEndian.Uint16(b[:2]), binary.LittleEndian.Uint16(b[2:4]), int32(binary.LittleEndian.Uint32(b[4:]))}, nil
}

var errInputUnavailable = errors.New("system chwilowo nie przyjmuje wejścia")

type inputStream struct {
	dst     device
	down    map[uint16]bool
	ignored map[uint16]bool
	paused  bool
}

func (s *inputStream) pause(report []event) {
	if !s.paused {
		fmt.Println("Windows chwilowo nie przyjmuje sterowania. Połączenie pozostaje aktywne.")
		for code := range s.down {
			s.ignored[code] = true
		}
	}
	s.paused = true
	for _, e := range report {
		if e.kind != 1 {
			continue
		}
		if e.value == 0 {
			delete(s.ignored, e.code)
		} else {
			s.ignored[e.code] = true
		}
	}
}

func (s *inputStream) release() error {
	if len(s.down) == 0 {
		return nil
	}
	ups := make([]event, 0, len(s.down))
	for code := range s.down {
		ups = append(ups, event{1, code, 0})
	}
	if err := s.dst.emit(ups); err != nil {
		return err
	}
	clear(s.down)
	return nil
}

func (s *inputStream) deliver(report []event) error {
	if s.paused && len(s.down) != 0 {
		if err := s.release(); err != nil {
			if errors.Is(err, errInputUnavailable) {
				s.pause(report)
				return nil
			}
			return err
		}
	}
	filtered := report[:0]
	for _, e := range report {
		if e.kind == 1 && s.ignored[e.code] {
			if e.value != 2 {
				delete(s.ignored, e.code)
			}
			if e.value != 1 {
				continue
			}
		}
		filtered = append(filtered, e)
	}
	if len(filtered) == 0 {
		return nil
	}
	if err := s.dst.emit(filtered); err != nil {
		if errors.Is(err, errInputUnavailable) {
			s.pause(filtered)
			return nil
		}
		// A partial native write may have delivered some of these presses.
		for _, e := range filtered {
			if e.kind == 1 && e.value != 0 {
				s.down[e.code] = true
			}
		}
		return err
	}
	if s.paused {
		fmt.Println("Windows ponownie przyjmuje sterowanie.")
		s.paused = false
	}
	for _, e := range filtered {
		if e.kind != 1 {
			continue
		}
		if e.value == 0 {
			delete(s.down, e.code)
		} else {
			s.down[e.code] = true
		}
	}
	return nil
}

// jiggle receives the PC's activity-keeper setting; it may be nil.
func receive(reader io.Reader, dst device, pong func() error, jiggle func(bool)) error {
	s := inputStream{dst: dst, down: make(map[uint16]bool), ignored: make(map[uint16]bool)}
	defer s.release()
	report := make([]event, 0, 16)
	for {
		e, err := readEvent(reader)
		if err != nil {
			return err
		}
		switch e.kind {
		case 65535:
			switch e.code {
			case 1:
				report = report[:0]
				err = s.release()
			case 2:
				if err = pong(); err != nil {
					return err
				}
				if s.paused {
					err = s.release()
				}
			case 3:
				if jiggle != nil {
					jiggle(e.value != 0)
				}
			case 4:
				if monitorSupported {
					go switchMonitor(uint32(e.value))
				}
			default:
				return errors.New("nieznany komunikat")
			}
			if errors.Is(err, errInputUnavailable) {
				s.pause(nil)
			} else if err != nil {
				return err
			}
		case 1, 2:
			if len(report) >= 128 {
				return errors.New("zbyt duży raport")
			}
			report = append(report, e)
		case 0:
			if err = s.deliver(report); err != nil {
				return err
			}
			report = report[:0]
		default:
			return errors.New("nieprawidłowa ramka")
		}
	}
}

// switchMonitor changes the shared monitor's input source, e.g. 0x10 for the PC.
func switchMonitor(value uint32) {
	if n, err := setInputSource(value); err != nil {
		fmt.Println("Monitor:", err)
	} else {
		fmt.Printf("Monitor: wejście 0x%02x (%d)\n", value, n)
	}
}
func session(ctx context.Context, c connectionSettings, code string, ready func(), jiggle func(bool)) (string, error) {
	d := tls.Dialer{NetDialer: &net.Dialer{Timeout: 4 * time.Second}, Config: pinnedTLS(c.pin)}
	con, e := d.DialContext(ctx, "tcp", c.address)
	if e != nil {
		return "", e
	}
	defer con.Close()
	cancel := context.AfterFunc(ctx, func() { con.Close() })
	defer cancel()
	con.SetDeadline(time.Now().Add(5 * time.Second))
	hello := []string{hex.EncodeToString(c.token), c.name, code}
	if jiggle != nil {
		hello = append(hello, "jiggle")
	}
	if monitorSupported {
		hello = append(hello, "monitor")
	}
	if e = json.NewEncoder(con).Encode(hello); e != nil {
		return "", e
	}
	r := bufio.NewReader(con)
	status, e := r.ReadString('\n')
	if e != nil {
		return "", e
	}
	status = strings.TrimSpace(status)
	if status != "OK" {
		return status, nil
	}
	dst, e := openDevice()
	if e != nil {
		return "DEVICE", e
	}
	defer dst.close()
	ready()
	fmt.Println("Połączono z PC. Przełącz na laptop przyciskiem na odbiorniku lub klawiszem Scroll Lock.")
	// Read deadline is refreshed on each heartbeat, even if no input is sent.
	con.SetDeadline(time.Now().Add(4 * time.Second))
	e = receive(r, dst, func() error {
		con.SetDeadline(time.Now().Add(4 * time.Second))
		_, err := con.Write([]byte{'P'})
		return err
	}, jiggle)
	return status, e
}
func run(ctx context.Context) error {
	addr := flag.String("server", "", "adres i port PC")
	fingerprint := flag.String("pin", defaultPin, "odcisk SHA-256 z ekranu PC")
	host, _ := os.Hostname()
	name := flag.String("name", host, "nazwa klienta")
	dir, e := os.UserConfigDir()
	if e != nil {
		return e
	}
	jiggleFile := filepath.Join(dir, "LanSwitch", "jiggle")
	jiggle := flag.Bool("jiggle", loadJiggle(jiggleFile), "podtrzymuj aktywność laptopa losowymi ruchami (w konsoli: j)")
	flag.Parse()
	pin, e := hex.DecodeString(strings.ReplaceAll(*fingerprint, ":", ""))
	if e != nil || len(pin) != 32 {
		return errors.New("podaj odcisk SHA-256 z ekranu PC: -pin ODCISK (64 cyfry szesnastkowe)")
	}
	lastFile := filepath.Join(dir, "LanSwitch", hex.EncodeToString(pin)+".address")
	saved, _ := os.ReadFile(lastFile)
	if *addr == "" {
		*addr = strings.TrimSpace(string(saved))
		if *addr == "" {
			*addr = defaultServer
		}
	}
	if *addr == "" {
		return errors.New("podaj adres PC: -server ADRES:24821")
	}
	token, e := identity(pin)
	if e != nil {
		return e
	}
	c := connectionSettings{*addr, pin, token, *name}
	fmt.Printf("LanSwitch · %s → %s\n", *name, *addr)
	var jiggling atomic.Bool
	jiggling.Store(*jiggle)
	sink, jiggleErr := newJiggleSink()
	jiggleStatus := func() {
		state := "wyłączone"
		if jiggling.Load() {
			state = "włączone"
		}
		fmt.Printf("Podtrzymywanie aktywności: %s. Przełącznik jest w panelu PC (tutaj: j i Enter).\n", state)
	}
	setJiggle := func(on bool) {
		if jiggling.Swap(on) == on {
			return
		}
		if err := saveJiggle(jiggleFile, on); err != nil {
			fmt.Println("Nie zapisano ustawienia:", err)
		}
		jiggleStatus()
	}
	var fromPC func(bool)
	if jiggleErr == nil {
		go newJiggler(sink, &jiggling).run(ctx)
		jiggleStatus()
		fromPC = setJiggle
	}
	lines := make(chan string)
	go func() {
		scanner := bufio.NewScanner(os.Stdin)
		defer close(lines)
		for scanner.Scan() {
			line := strings.TrimSpace(scanner.Text())
			if strings.EqualFold(line, "j") {
				if jiggleErr != nil {
					fmt.Println(jiggleErr)
					continue
				}
				setJiggle(!jiggling.Load())
				continue
			}
			// "m 10" switches the shared monitor to input 0x10 (manual DDC test).
			if fields := strings.Fields(line); len(fields) == 2 && strings.EqualFold(fields[0], "m") {
				if v, err := strconv.ParseUint(strings.TrimPrefix(strings.ToLower(fields[1]), "0x"), 16, 8); err == nil {
					switchMonitor(uint32(v))
				} else {
					fmt.Println("Użyj: m 10 (kod wejścia szesnastkowo)")
				}
				continue
			}
			select {
			case lines <- line:
			case <-ctx.Done():
				return
			}
		}
	}()
	fmt.Println("Jeśli PC pokazuje inny adres, wpisz go tutaj i naciśnij Enter.")
	code := ""
	last := ""
	for ctx.Err() == nil {
		status, err := session(ctx, c, code, func() {
			if c.address != strings.TrimSpace(string(saved)) {
				if err := os.WriteFile(lastFile, []byte(c.address), 0600); err == nil {
					saved = []byte(c.address)
				}
			}
		}, fromPC)
		code = ""
		if ctx.Err() != nil {
			break
		}
		if err != nil {
			if status == "DEVICE" {
				return err
			}
			if err.Error() != last {
				fmt.Println("Oczekiwanie na PC:", err)
				last = err.Error()
			}
		} else if status == "PAIR" || status == "WRONG" || status == "EXPIRED" {
			fmt.Println("Na PC wpisz p, aby wyświetlić świeży kod. Podaj tutaj osiem cyfr:")
			select {
			case <-ctx.Done():
				return nil
			case line, ok := <-lines:
				if !ok {
					return io.EOF
				}
				if len(line) != 8 || strings.Trim(line, "0123456789") != "" {
					fmt.Println("Potrzebny ośmiocyfrowy kod.")
					continue
				}
				code = line
			}
			last = ""
			continue
		} else if status == "BUSY" {
			if last != status {
				fmt.Println("Ta tożsamość ma już otwarte połączenie.")
				last = status
			}
		} else if status == "INVALID" {
			return errors.New("nieprawidłowa nazwa klienta (użyj -name Laptop)")
		}
		select {
		case <-ctx.Done():
			return nil
		case line, ok := <-lines:
			if !ok {
				lines = nil
				continue
			}
			if line == "" {
				continue
			}
			if !strings.Contains(line, ":") {
				line = net.JoinHostPort(line, "24821")
			}
			if _, _, err := net.SplitHostPort(line); err != nil {
				fmt.Println("Użyj adresu PC, np. 192.168.1.10:24821")
				continue
			}
			c.address = line
			fmt.Println("Łączenie z", line)
			last = ""
		case <-time.After(1500 * time.Millisecond):
		}
	}
	return nil
}
func main() {
	ctx, done := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer done()
	if e := run(ctx); e != nil {
		fmt.Fprintln(os.Stderr, e)
		os.Exit(1)
	}
}
