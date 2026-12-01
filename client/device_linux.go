package main

import (
	"encoding/binary"
	"fmt"
	"os"
	"syscall"
)

type linuxDevice struct{ keyboard, mouse *os.File }

func ioctl(f *os.File, n, v uintptr) error {
	_, _, e := syscall.Syscall(syscall.SYS_IOCTL, f.Fd(), n, v)
	if e != 0 {
		return e
	}
	return nil
}
func virtualDevice(pointer bool) (*os.File, error) {
	f, e := os.OpenFile("/dev/uinput", os.O_WRONLY, 0)
	if e != nil {
		return nil, fmt.Errorf("dostęp do /dev/uinput: %w", e)
	}
	ok := false
	defer func() {
		if !ok {
			f.Close()
		}
	}()
	if e = ioctl(f, 0x40045564, 1); e != nil {
		return nil, e
	}
	first, last := 1, 255
	name := "LanSwitch Keyboard"
	if pointer {
		first = 272
		last = 276
		name = "LanSwitch Mouse"
		if e = ioctl(f, 0x40045564, 2); e != nil {
			return nil, e
		}
		for _, c := range []uintptr{0, 1, 6, 8} {
			if e = ioctl(f, 0x40045566, c); e != nil {
				return nil, e
			}
		}
	}
	for c := first; c <= last; c++ {
		if e = ioctl(f, 0x40045565, uintptr(c)); e != nil {
			return nil, e
		}
	}
	var setup [1116]byte
	copy(setup[:80], name)
	binary.NativeEndian.PutUint16(setup[80:], 3)
	binary.NativeEndian.PutUint16(setup[82:], 0xf055)
	binary.NativeEndian.PutUint16(setup[84:], 1)
	if _, e = f.Write(setup[:]); e != nil {
		return nil, e
	}
	if e = ioctl(f, 0x5501, 0); e != nil {
		return nil, e
	}
	ok = true
	return f, nil
}
func openDevice() (device, error) {
	k, e := virtualDevice(false)
	if e != nil {
		return nil, e
	}
	m, e := virtualDevice(true)
	if e != nil {
		k.Close()
		return nil, e
	}
	return &linuxDevice{k, m}, nil
}
func (d *linuxDevice) close() { d.keyboard.Close(); d.mouse.Close() }
func (d *linuxDevice) emit(events []event) error {
	var key, mouse []byte
	for _, e := range events {
		// Linux input_event on 64-bit systems.
		var buf [24]byte
		binary.NativeEndian.PutUint16(buf[16:], e.kind)
		binary.NativeEndian.PutUint16(buf[18:], e.code)
		binary.NativeEndian.PutUint32(buf[20:], uint32(e.value))
		if e.kind == 2 || e.code >= 272 {
			mouse = append(mouse, buf[:]...)
		} else {
			key = append(key, buf[:]...)
		}
	}
	var syn [24]byte
	if len(key) > 0 {
		if _, e := d.keyboard.Write(append(key, syn[:]...)); e != nil {
			return e
		}
	}
	if len(mouse) > 0 {
		if _, e := d.mouse.Write(append(mouse, syn[:]...)); e != nil {
			return e
		}
	}
	return nil
}
