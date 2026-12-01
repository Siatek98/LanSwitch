package main

import (
	"bufio"
	"bytes"
	"crypto/tls"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"net"
	"os"
	"reflect"
	"strconv"
	"testing"
	"time"
)

type recording struct{ got []event }

func (r *recording) emit(a []event) error { r.got = append(r.got, a...); return nil }
func (r *recording) close()               {}
func encoded(events []event) []byte {
	var b bytes.Buffer
	for _, v := range events {
		binary.Write(&b, binary.LittleEndian, v.kind)
		binary.Write(&b, binary.LittleEndian, v.code)
		binary.Write(&b, binary.LittleEndian, v.value)
	}
	return b.Bytes()
}
func TestResetAndLoss(t *testing.T) {
	input := []event{{1, 30, 1}, {0, 0, 0}, {65535, 1, 0}, {2, 0, -21}, {2, 1, 6}, {1, 272, 1}, {0, 0, 0}, {65535, 2, 0}}
	r := new(recording)
	pings := 0
	e := receive(bytes.NewReader(encoded(input)), r, func() error { pings++; return nil }, nil)
	want := []event{{1, 30, 1}, {1, 30, 0}, {2, 0, -21}, {2, 1, 6}, {1, 272, 1}, {1, 272, 0}}
	if !errors.Is(e, io.EOF) || pings != 1 || !reflect.DeepEqual(r.got, want) {
		t.Fatalf("received %#v, pings %d, error %v", r.got, pings, e)
	}
}

type pipeWire struct{ reader, writer *os.File }

func (p pipeWire) Read(b []byte) (int, error)       { return p.reader.Read(b) }
func (p pipeWire) Write(b []byte) (int, error)      { return p.writer.Write(b) }
func (p pipeWire) Close() error                     { p.reader.Close(); return p.writer.Close() }
func (p pipeWire) LocalAddr() net.Addr              { return &net.TCPAddr{} }
func (p pipeWire) RemoteAddr() net.Addr             { return &net.TCPAddr{} }
func (p pipeWire) SetDeadline(time.Time) error      { return nil }
func (p pipeWire) SetReadDeadline(time.Time) error  { return nil }
func (p pipeWire) SetWriteDeadline(time.Time) error { return nil }

// The Python interoperability runner supplies a TLS 1.3 stream over OS pipes.
func TestPipeTLS(t *testing.T) {
	if os.Getenv("LANSWITCH_TEST_PIN") == "" {
		t.Skip("requires interoperability runner")
	}
	fd1, _ := strconv.Atoi(os.Getenv("LANSWITCH_TEST_R"))
	fd2, _ := strconv.Atoi(os.Getenv("LANSWITCH_TEST_W"))
	wire := pipeWire{os.NewFile(uintptr(fd1), "read"), os.NewFile(uintptr(fd2), "write")}
	defer wire.Close()
	pin, _ := hex.DecodeString(os.Getenv("LANSWITCH_TEST_PIN"))
	c := tls.Client(wire, pinnedTLS(pin))
	err := c.Handshake()
	if os.Getenv("LANSWITCH_TEST_REJECT") != "" {
		if err == nil {
			t.Fatal("incorrect pin accepted")
		}
		return
	}
	if err != nil {
		t.Fatal(err)
	}
	if err = json.NewEncoder(c).Encode([]string{string(bytes.Repeat([]byte{'1'}, 64)), "Windows-test", "31415926"}); err != nil {
		t.Fatal(err)
	}
	reader := bufio.NewReader(c)
	line, err := reader.ReadString('\n')
	if err != nil || line != "OK\n" {
		t.Fatal(line, err)
	}
	r := new(recording)
	err = receive(reader, r, func() error { _, e := c.Write([]byte{'P'}); return e }, nil)
	want := []event{{2, 0, 7}, {2, 1, -3}, {1, 30, 1}, {1, 30, 0}}
	if !reflect.DeepEqual(r.got, want) {
		t.Fatalf("got %#v err %v", r.got, err)
	}
}

type gatedDevice struct {
	recording
	blocked bool
}

func (d *gatedDevice) emit(es []event) error {
	if d.blocked {
		return errInputUnavailable
	}
	return d.recording.emit(es)
}
func TestProtectedDesktopThenUnlock(t *testing.T) {
	d := &gatedDevice{}
	seq := []event{
		{1, 42, 1}, {0, 0, 0}, {65535, 2, 0},
		{2, 0, 17}, {1, 30, 1}, {0, 0, 0}, {1, 30, 2}, {0, 0, 0}, {65535, 1, 0}, {65535, 2, 0},
		{1, 30, 2}, {1, 30, 0}, {1, 42, 0}, {0, 0, 0}, {2, 0, 5}, {0, 0, 0},
		{1, 30, 1}, {1, 30, 0}, {0, 0, 0}, {65535, 2, 0},
	}
	pings := 0
	err := receive(bytes.NewReader(encoded(seq)), d, func() error { pings++; d.blocked = pings == 1; return nil }, nil)
	want := []event{{1, 42, 1}, {1, 42, 0}, {2, 0, 5}, {1, 30, 1}, {1, 30, 0}}
	if pings != 3 || !errors.Is(err, io.EOF) || !reflect.DeepEqual(d.got, want) {
		t.Fatalf("pings=%d err=%v delivered=%v", pings, err, d.got)
	}
}

func TestJiggleControl(t *testing.T) {
	var got []bool
	seq := []event{{65535, 3, 1}, {2, 0, 4}, {0, 0, 0}, {65535, 3, 0}}
	err := receive(bytes.NewReader(encoded(seq)), new(recording), func() error { return nil }, func(on bool) { got = append(got, on) })
	if !errors.Is(err, io.EOF) || !reflect.DeepEqual(got, []bool{true, false}) {
		t.Fatalf("err=%v got=%v", err, got)
	}
}
func TestMonitorControlKeepsSession(t *testing.T) {
	input := []event{{65535, 4, 0x10}, {1, 30, 1}, {0, 0, 0}}
	r := new(recording)
	e := receive(bytes.NewReader(encoded(input)), r, func() error { return nil }, nil)
	if !errors.Is(e, io.EOF) || len(r.got) == 0 {
		t.Fatalf("received %#v, error %v", r.got, e)
	}
}
