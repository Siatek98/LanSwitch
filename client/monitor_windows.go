package main

import (
	"errors"
	"syscall"
	"unsafe"
)

// The PC can ask the laptop to switch the shared monitor's input (DDC/CI VCP 0x60),
// because the monitor only listens to DDC on its active input.
const monitorSupported = true

var (
	dxva2                       = syscall.NewLazyDLL("dxva2.dll")
	procEnumDisplayMonitors     = user32.NewProc("EnumDisplayMonitors")
	procGetNumberOfPhysical     = dxva2.NewProc("GetNumberOfPhysicalMonitorsFromHMONITOR")
	procGetPhysicalMonitors     = dxva2.NewProc("GetPhysicalMonitorsFromHMONITOR")
	procSetVCPFeature           = dxva2.NewProc("SetVCPFeature")
	procDestroyPhysicalMonitors = dxva2.NewProc("DestroyPhysicalMonitors")
)

type physicalMonitor struct {
	handle      syscall.Handle
	description [128]uint16
}

// setInputSource sends the input code to every monitor that accepts DDC and
// returns how many did; the laptop's own panel simply refuses it.
func setInputSource(value uint32) (int, error) {
	var handles []uintptr
	callback := syscall.NewCallback(func(mon, hdc, clip, data uintptr) uintptr {
		handles = append(handles, mon)
		return 1
	})
	if ok, _, err := procEnumDisplayMonitors.Call(0, 0, callback, 0); ok == 0 {
		return 0, err
	}
	switched := 0
	for _, mon := range handles {
		var count uint32
		if ok, _, _ := procGetNumberOfPhysical.Call(mon, uintptr(unsafe.Pointer(&count))); ok == 0 || count == 0 {
			continue
		}
		monitors := make([]physicalMonitor, count)
		if ok, _, _ := procGetPhysicalMonitors.Call(mon, uintptr(count), uintptr(unsafe.Pointer(&monitors[0]))); ok == 0 {
			continue
		}
		for _, m := range monitors {
			if ok, _, _ := procSetVCPFeature.Call(uintptr(m.handle), 0x60, uintptr(value)); ok != 0 {
				switched++
			}
		}
		procDestroyPhysicalMonitors.Call(uintptr(count), uintptr(unsafe.Pointer(&monitors[0])))
	}
	if switched == 0 {
		return 0, errors.New("żaden monitor nie przyjął polecenia DDC")
	}
	return switched, nil
}
