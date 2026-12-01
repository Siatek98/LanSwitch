package main

import (
	"fmt"
	"math/rand/v2"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

// fakeScreen has two monitors side by side; the cursor starts on the right one.
type fakeScreen struct {
	x, y    int32
	tick    uint32
	last    uint32
	log     []string
	outside int
}

var monitors = []rect{{0, 0, 1920, 1040}, {1920, 0, 3200, 760}}

func (f *fakeScreen) cursor() (int32, int32, bool) { return f.x, f.y, true }
func (f *fakeScreen) workArea(x, y int32) (rect, bool) {
	for _, m := range monitors {
		if x >= m.left && x < m.right && y >= m.top && y < m.bottom {
			return m, true
		}
	}
	return rect{}, false
}
func (f *fakeScreen) input(s string) error {
	f.tick++
	f.last = f.tick
	f.log = append(f.log, s)
	return nil
}
func (f *fakeScreen) moveTo(x, y int32) error {
	if x < monitors[1].left || x >= monitors[1].right || y < monitors[1].top || y >= monitors[1].bottom {
		f.outside++
	}
	f.x, f.y = x, y
	return f.input("m")
}
func (f *fakeScreen) wheel(d int32) error { return f.input(fmt.Sprint("w", d)) }
func (f *fakeScreen) key(vk uint16, down bool) error {
	if vk < 0x7c || vk > 0x87 {
		return fmt.Errorf("unsafe key %x", vk)
	}
	return f.input(fmt.Sprint("k", down))
}
func (f *fakeScreen) lastInput() uint32 { return f.last }
func (f *fakeScreen) now() uint32       { return f.tick }
func (f *fakeScreen) keepAwake(bool)    {}

func testJiggler(f *fakeScreen, seed uint64) *jiggler {
	var on atomic.Bool
	on.Store(true)
	j := newJiggler(f, &on)
	j.rnd = rand.New(rand.NewPCG(seed, seed))
	j.sleep = func(time.Duration) {}
	return j
}

func TestJiggleStaysOnMonitor(t *testing.T) {
	for seed := uint64(0); seed < 200; seed++ {
		f := &fakeScreen{x: 3150, y: 20}
		if err := testJiggler(f, seed).burst(); err != nil {
			t.Fatalf("seed %d: %v", seed, err)
		}
		if f.outside != 0 {
			t.Fatalf("seed %d: %d moves left the monitor", seed, f.outside)
		}
	}
}

func TestJiggleVaries(t *testing.T) {
	seen := map[string]bool{}
	kinds := map[byte]bool{}
	for seed := uint64(0); seed < 30; seed++ {
		f := &fakeScreen{x: 2500, y: 300}
		testJiggler(f, seed).burst()
		seen[strings.Join(f.log, ",")] = true
		for _, s := range f.log {
			kinds[s[0]] = true
		}
	}
	if len(seen) != 30 || len(kinds) != 3 {
		t.Fatalf("%d distinct bursts, kinds %v", len(seen), kinds)
	}
}

func TestJiggleStopsOnUserInput(t *testing.T) {
	f := &fakeScreen{x: 2500, y: 300}
	j := testJiggler(f, 7)
	j.sleep = func(time.Duration) {
		if len(f.log) == 3 {
			f.tick++
			f.last = f.tick // someone touched the touchpad
		}
	}
	if err := j.burst(); err != errUserActive {
		t.Fatalf("burst returned %v", err)
	}
	if len(f.log) > 4 {
		t.Fatalf("kept going after user input: %d events", len(f.log))
	}
}
