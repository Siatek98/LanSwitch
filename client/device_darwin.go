package main

/*
#cgo LDFLAGS: -framework ApplicationServices
#include <ApplicationServices/ApplicationServices.h>
static int permission(void) { return CGPreflightPostEventAccess() || CGRequestPostEventAccess(); }
static void post(CGEventRef e) { if (e) { CGEventPost(kCGHIDEventTap,e); CFRelease(e); } }
static CGPoint cursor(void) {
    CGEventRef e=CGEventCreate(NULL); CGPoint p=CGEventGetLocation(e); CFRelease(e);return p;
}
static void move_pointer(int dx,int dy,int button) {
    CGPoint p=cursor();p.x+=dx;p.y+=dy;
    CGEventType type=kCGEventMouseMoved;
    if(button>=0)type=button==0?kCGEventLeftMouseDragged:button==1?kCGEventRightMouseDragged:kCGEventOtherMouseDragged;
    CGEventRef e=CGEventCreateMouseEvent(NULL,type,p,button<0?0:button);
    CGEventSetIntegerValueField(e,kCGMouseEventDeltaX,dx);
    CGEventSetIntegerValueField(e,kCGMouseEventDeltaY,dy);post(e);
}
static void button_event(int b,int down){
    CGEventType t=b==0?(down?kCGEventLeftMouseDown:kCGEventLeftMouseUp):
        b==1?(down?kCGEventRightMouseDown:kCGEventRightMouseUp):(down?kCGEventOtherMouseDown:kCGEventOtherMouseUp);
    post(CGEventCreateMouseEvent(NULL,t,cursor(),b));
}
static void scroll_event(int x,int y){post(CGEventCreateScrollWheelEvent(NULL,kCGScrollEventUnitLine,2,y,x));}
static void key_event(int k,int down,int repeat, CGEventFlags flags){
    CGEventRef e=CGEventCreateKeyboardEvent(NULL,k,down);
    CGEventSetFlags(e,flags);
    if(repeat)CGEventSetIntegerValueField(e,kCGKeyboardEventAutorepeat,1);
    post(e);
}
*/
import "C"
import "errors"

type macDevice struct {
	buttons [5]bool
	held    map[uint16]bool
}

func openDevice() (device, error) {
	if C.permission() == 0 {
		return nil, errors.New("włącz dostęp w Ustawienia systemowe → Prywatność i ochrona → Dostępność")
	}
	return &macDevice{held: make(map[uint16]bool)}, nil
}
func (d *macDevice) close() {}

var apple = map[uint16]int{1: 53, 2: 18, 3: 19, 4: 20, 5: 21, 6: 23, 7: 22, 8: 26, 9: 28, 10: 25, 11: 29, 12: 27, 13: 24, 14: 51, 15: 48,
	16: 12, 17: 13, 18: 14, 19: 15, 20: 17, 21: 16, 22: 32, 23: 34, 24: 31, 25: 35, 26: 33, 27: 30, 28: 36, 29: 59,
	30: 0, 31: 1, 32: 2, 33: 3, 34: 5, 35: 4, 36: 38, 37: 40, 38: 37, 39: 41, 40: 39, 41: 50, 42: 56, 43: 42,
	44: 6, 45: 7, 46: 8, 47: 9, 48: 11, 49: 45, 50: 46, 51: 43, 52: 47, 53: 44, 54: 60, 55: 67, 56: 58, 57: 49, 58: 57,
	59: 122, 60: 120, 61: 99, 62: 118, 63: 96, 64: 97, 65: 98, 66: 100, 67: 101, 68: 109, 69: 71,
	71: 89, 72: 91, 73: 92, 74: 78, 75: 86, 76: 87, 77: 88, 78: 69, 79: 83, 80: 84, 81: 85, 82: 82, 83: 65,
	86: 10, 87: 103, 88: 111, 96: 76, 97: 62, 98: 75, 100: 61, 102: 115, 103: 126, 104: 116, 105: 123, 106: 124,
	107: 119, 108: 125, 109: 121, 110: 114, 111: 117, 125: 55, 126: 54}

func (d *macDevice) emit(events []event) error {
	var dx, dy int32
	flush := func() {
		if dx == 0 && dy == 0 {
			return
		}
		b := -1
		for i, down := range d.buttons {
			if down {
				b = i
				break
			}
		}
		C.move_pointer(C.int(dx), C.int(dy), C.int(b))
		dx = 0
		dy = 0
	}
	for _, e := range events {
		if e.kind == 2 {
			switch e.code {
			case 0:
				dx += e.value
			case 1:
				dy += e.value
			case 6:
				flush()
				C.scroll_event(C.int(e.value), 0)
			case 8:
				flush()
				C.scroll_event(0, C.int(e.value))
			}
			continue
		}
		flush()
		if e.code >= 272 && e.code <= 276 {
			b := e.code - 272
			d.buttons[b] = e.value != 0
			C.button_event(C.int(b), C.int(e.value))
			continue
		}
		k, ok := apple[e.code]
		if !ok {
			continue
		}
		d.held[e.code] = e.value != 0
		var flags C.CGEventFlags
		if d.held[42] || d.held[54] {
			flags |= C.kCGEventFlagMaskShift
		}
		if d.held[29] || d.held[97] {
			flags |= C.kCGEventFlagMaskControl
		}
		if d.held[56] || d.held[100] {
			flags |= C.kCGEventFlagMaskAlternate
		}
		if d.held[125] || d.held[126] {
			flags |= C.kCGEventFlagMaskCommand
		}
		repeat := 0
		if e.value == 2 {
			repeat = 1
		}
		down := 0
		if e.value != 0 {
			down = 1
		}
		C.key_event(C.int(k), C.int(down), C.int(repeat), flags)
	}
	flush()
	return nil
}
