package main

import (
	"syscall"
	"unsafe"
)

var (
	user32                 = syscall.NewLazyDLL("user32.dll")
	kernel32               = syscall.NewLazyDLL("kernel32.dll")
	procSendInput          = user32.NewProc("SendInput")
	procGetCursorPos       = user32.NewProc("GetCursorPos")
	procMonitorFromPoint   = user32.NewProc("MonitorFromPoint")
	procGetMonitorInfo     = user32.NewProc("GetMonitorInfoW")
	procGetSystemMetrics   = user32.NewProc("GetSystemMetrics")
	procGetLastInputInfo   = user32.NewProc("GetLastInputInfo")
	procSetDpiContext      = user32.NewProc("SetProcessDpiAwarenessContext")
	procSetProcessDPIAware = user32.NewProc("SetProcessDPIAware")
	procGetTickCount       = kernel32.NewProc("GetTickCount")
	procSetExecutionState  = kernel32.NewProc("SetThreadExecutionState")
)

type windowsJiggle struct{}

func newJiggleSink() (jiggleSink, error) {
	// Physical pixels keep cursor and monitor coordinates consistent on mixed-DPI setups.
	// Relative moves from the PC are unaffected by the awareness mode.
	if procSetDpiContext.Find() == nil {
		procSetDpiContext.Call(^uintptr(3)) // DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
	} else if procSetProcessDPIAware.Find() == nil {
		procSetProcessDPIAware.Call()
	}
	return windowsJiggle{}, nil
}

func (windowsJiggle) send(in nativeInput) error {
	if n, _, _ := procSendInput.Call(1, uintptr(unsafe.Pointer(&in)), unsafe.Sizeof(in)); n == 0 {
		return errInputUnavailable
	}
	return nil
}
func (windowsJiggle) cursor() (int32, int32, bool) {
	var p struct{ x, y int32 }
	ok, _, _ := procGetCursorPos.Call(uintptr(unsafe.Pointer(&p)))
	return p.x, p.y, ok != 0
}
func (windowsJiggle) workArea(x, y int32) (rect, bool) {
	// POINT is passed by value in a single register on 64-bit Windows.
	mon, _, _ := procMonitorFromPoint.Call(uintptr(uint32(x))|uintptr(uint32(y))<<32, 2) // MONITOR_DEFAULTTONEAREST
	if mon == 0 {
		return rect{}, false
	}
	info := struct {
		size          uint32
		monitor, work rect
		flags         uint32
	}{size: 40}
	ok, _, _ := procGetMonitorInfo.Call(mon, uintptr(unsafe.Pointer(&info)))
	return info.work, ok != 0
}
func metric(i uintptr) int64 {
	v, _, _ := procGetSystemMetrics.Call(i)
	return int64(int32(v))
}
func (w windowsJiggle) moveTo(x, y int32) error {
	vx, vy, vw, vh := metric(76), metric(77), metric(78), metric(79) // virtual desktop
	if vw < 2 || vh < 2 {
		return errInputUnavailable
	}
	nx := (int64(x) - vx) * 65535 / (vw - 1)
	ny := (int64(y) - vy) * 65535 / (vh - 1)
	return w.send(mouse(int32(nx), int32(ny), 0, 0x1|0x4000|0x8000)) // MOVE | VIRTUALDESK | ABSOLUTE
}
func (w windowsJiggle) wheel(delta int32) error {
	return w.send(mouse(0, 0, uint32(delta), 0x800))
}
func (w windowsJiggle) key(vk uint16, down bool) error {
	i := nativeInput{kind: 1}
	k := (*keyInput)(unsafe.Pointer(&i.payload[0]))
	k.vk = vk
	if !down {
		k.flags = 2
	}
	return w.send(i)
}
func (windowsJiggle) lastInput() uint32 {
	info := struct{ size, time uint32 }{size: 8}
	procGetLastInputInfo.Call(uintptr(unsafe.Pointer(&info)))
	return info.time
}
func (windowsJiggle) now() uint32 {
	t, _, _ := procGetTickCount.Call()
	return uint32(t)
}
func (windowsJiggle) keepAwake(on bool) {
	state := uintptr(0x80000000) // ES_CONTINUOUS
	if on {
		state |= 0x2 | 0x1 // ES_DISPLAY_REQUIRED | ES_SYSTEM_REQUIRED
	}
	procSetExecutionState.Call(state)
}
