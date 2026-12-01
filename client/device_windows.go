package main

import (
	"fmt"
	"syscall"
	"unsafe"
)

// INPUT for 64-bit Windows (x64 / ARM64). The native union starts at offset 8.
type nativeInput struct {
	kind    uint32
	padding uint32
	payload [32]byte
}
type mouseInput struct {
	dx, dy            int32
	data, flags, time uint32
	extra             uintptr
}
type keyInput struct {
	vk, scan    uint16
	flags, time uint32
	extra       uintptr
}
type windowsDevice struct{ send *syscall.LazyProc }

func openDevice() (device, error) {
	return &windowsDevice{syscall.NewLazyDLL("user32.dll").NewProc("SendInput")}, nil
}
func (w *windowsDevice) close() {}
func mouse(dx, dy int32, data, flags uint32) nativeInput {
	var i nativeInput
	*(*mouseInput)(unsafe.Pointer(&i.payload[0])) = mouseInput{dx: dx, dy: dy, data: data, flags: flags}
	return i
}

// Extended set-1 scans use 0x100 as a local flag for KEYEVENTF_EXTENDEDKEY.
var extended = map[uint16]uint16{86: 0x56, 87: 0x57, 88: 0x58, 96: 0x11c, 97: 0x11d, 98: 0x135, 99: 0x137, 100: 0x138,
	102: 0x147, 103: 0x148, 104: 0x149, 105: 0x14b, 106: 0x14d, 107: 0x14f, 108: 0x150, 109: 0x151, 110: 0x152, 111: 0x153,
	125: 0x15b, 126: 0x15c, 127: 0x15d, 139: 0x15d}
var virtual = map[uint16]uint16{113: 0xad, 114: 0xae, 115: 0xaf, 119: 0x13, 128: 0xb2, 140: 0xb7, 155: 0xb4, 158: 0xa6, 159: 0xa7,
	163: 0xb0, 164: 0xb3, 165: 0xb1, 166: 0xb2, 172: 0xac, 173: 0xa8}

func key(code uint16, value int32) (nativeInput, bool) {
	i := nativeInput{kind: 1}
	k := (*keyInput)(unsafe.Pointer(&i.payload[0]))
	if value == 0 {
		k.flags = 2
	}
	if vk, ok := virtual[code]; ok {
		k.vk = vk
		return i, true
	}
	if code >= 183 && code <= 194 {
		k.vk = 0x7c + code - 183
		return i, true
	}
	s := code
	if s == 0 || s > 83 {
		var ok bool
		s, ok = extended[code]
		if !ok {
			return i, false
		}
	}
	k.flags |= 8
	if s&0x100 != 0 {
		k.flags |= 1
	}
	k.scan = s & 0xff
	return i, true
}
func (w *windowsDevice) emit(events []event) error {
	out := make([]nativeInput, 0, len(events))
	var dx, dy int32
	flush := func() {
		if dx != 0 || dy != 0 {
			out = append(out, mouse(dx, dy, 0, 1))
			dx = 0
			dy = 0
		}
	}
	for _, e := range events {
		if e.kind == 2 {
			switch e.code {
			case 0:
				dx += e.value
			case 1:
				dy += e.value
			case 6, 8:
				flush()
				flag := uint32(0x800)
				if e.code == 6 {
					flag = 0x1000
				}
				out = append(out, mouse(0, 0, uint32(e.value*120), flag))
			}
			continue
		}
		flush()
		if e.code >= 272 && e.code <= 276 {
			idx := e.code - 272
			flags := [5]uint32{2, 8, 32, 128, 128}
			f := flags[idx]
			if e.value == 0 {
				f *= 2
			}
			var data uint32
			if idx >= 3 {
				data = uint32(idx - 2)
			}
			out = append(out, mouse(0, 0, data, f))
		} else if i, ok := key(e.code, e.value); ok {
			out = append(out, i)
		}
	}
	flush()
	if len(out) == 0 {
		return nil
	}
	n, _, err := w.send.Call(uintptr(len(out)), uintptr(unsafe.Pointer(&out[0])), unsafe.Sizeof(out[0]))
	if n == 0 {
		// SendInput cannot identify UIPI failures through GetLastError. Nothing was delivered.
		return errInputUnavailable
	}
	if int(n) != len(out) {
		return fmt.Errorf("Windows przyjął %d/%d zdarzeń (sprawdź aktywny pulpit i uprawnienia okna): %v", n, len(out), err)
	}
	return nil
}
