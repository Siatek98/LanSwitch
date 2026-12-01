package main

import (
	"context"
	"errors"
	"math"
	"math/rand/v2"
	"os"
	"runtime"
	"strings"
	"sync/atomic"
	"time"
)

type rect struct{ left, top, right, bottom int32 }

// jiggleSink is the native side of the activity keeper.
type jiggleSink interface {
	cursor() (x, y int32, ok bool)
	// workArea returns the work area of the monitor that contains the point.
	workArea(x, y int32) (rect, bool)
	moveTo(x, y int32) error
	wheel(delta int32) error
	key(vk uint16, down bool) error
	// lastInput is the system tick of the most recent input from any source.
	lastInput() uint32
	now() uint32
	keepAwake(on bool)
}

var errUserActive = errors.New("wykryto aktywność użytkownika")

type jiggler struct {
	sink    jiggleSink
	rnd     *rand.Rand
	enabled *atomic.Bool
	ctx     context.Context
	mark    uint32 // lastInput right after our own injection
	sleep   func(time.Duration)
}

func newJiggler(sink jiggleSink, enabled *atomic.Bool) *jiggler {
	return &jiggler{sink: sink, rnd: rand.New(rand.NewPCG(rand.Uint64(), rand.Uint64())), enabled: enabled, sleep: time.Sleep}
}

func loadJiggle(path string) bool {
	data, _ := os.ReadFile(path)
	return strings.TrimSpace(string(data)) == "1"
}
func saveJiggle(path string, on bool) error {
	v := "0"
	if on {
		v = "1"
	}
	return os.WriteFile(path, []byte(v), 0600)
}

func (j *jiggler) run(ctx context.Context) {
	// SetThreadExecutionState applies to the calling thread.
	runtime.LockOSThread()
	j.ctx = ctx
	awake := false
	defer func() {
		if awake {
			j.sink.keepAwake(false)
		}
	}()
	// Each burst waits for its own idle threshold, so the rhythm never settles into a period.
	threshold := j.between(20*time.Second, 55*time.Second)
	for {
		select {
		case <-ctx.Done():
			return
		case <-time.After(j.between(700*time.Millisecond, 1900*time.Millisecond)):
		}
		on := j.enabled.Load()
		if on != awake {
			j.sink.keepAwake(on)
			awake = on
		}
		if !on || time.Duration(j.sink.now()-j.sink.lastInput())*time.Millisecond < threshold {
			continue
		}
		j.burst()
		threshold = j.between(20*time.Second, 55*time.Second)
	}
}

// burst performs a short, randomly composed sequence of human-like actions.
// Any input that did not come from the jiggler (local or from the PC) ends it.
func (j *jiggler) burst() error {
	j.mark = j.sink.lastInput()
	n := 2 + j.rnd.IntN(5)
	for i := 0; i < n; i++ {
		var err error
		switch p := j.rnd.IntN(100); {
		case p < 40:
			err = j.glide()
		case p < 65:
			err = j.scroll()
		case p < 87:
			err = j.typing()
		default:
			err = j.fidget()
		}
		if err != nil {
			return err
		}
		if err = j.pause(j.human(900 * time.Millisecond)); err != nil {
			return err
		}
	}
	return nil
}

func (j *jiggler) interrupted() error {
	if j.ctx != nil && j.ctx.Err() != nil {
		return j.ctx.Err()
	}
	if !j.enabled.Load() || j.sink.lastInput() != j.mark {
		return errUserActive
	}
	return nil
}
func (j *jiggler) pause(d time.Duration) error {
	j.sleep(d)
	return j.interrupted()
}
func (j *jiggler) injected(err error) error {
	j.mark = j.sink.lastInput()
	return err
}

// between returns a uniform duration in [lo, hi).
func (j *jiggler) between(lo, hi time.Duration) time.Duration {
	return lo + time.Duration(j.rnd.Int64N(int64(hi-lo)))
}

// human returns a log-normally spread duration around base, like human reaction times.
func (j *jiggler) human(base time.Duration) time.Duration {
	f := math.Exp(j.rnd.NormFloat64() * 0.45)
	return time.Duration(float64(base) * math.Min(math.Max(f, 0.25), 4))
}

func (j *jiggler) area() (int32, int32, rect, error) {
	x, y, ok := j.sink.cursor()
	if !ok {
		return 0, 0, rect{}, errUserActive
	}
	r, ok := j.sink.workArea(x, y)
	if !ok || r.right-r.left < 40 || r.bottom-r.top < 40 {
		return 0, 0, rect{}, errUserActive
	}
	return x, y, r, nil
}
func clamp(v float64, lo, hi int32) int32 {
	return int32(math.Min(math.Max(math.Round(v), float64(lo)), float64(hi-1)))
}

// glide moves the cursor along a randomly bent curve to a point on the same monitor.
func (j *jiggler) glide() error {
	x, y, r, err := j.area()
	if err != nil {
		return err
	}
	margin := float64(min(r.right-r.left, r.bottom-r.top)) / 12
	w, h := float64(r.right-r.left), float64(r.bottom-r.top)
	reach := 80 + j.rnd.Float64()*math.Min(600, math.Min(w, h)/2)
	angle := j.rnd.Float64() * 2 * math.Pi
	tx := math.Min(math.Max(float64(x)+reach*math.Cos(angle), float64(r.left)+margin), float64(r.right)-margin)
	ty := math.Min(math.Max(float64(y)+reach*math.Sin(angle), float64(r.top)+margin), float64(r.bottom)-margin)
	if err = j.curve(r, float64(x), float64(y), tx, ty); err != nil {
		return err
	}
	if j.rnd.IntN(4) == 0 {
		// Overshoot slightly and come back, as a hand does.
		ox := tx + (tx-float64(x))*(0.02+j.rnd.Float64()*0.06)
		oy := ty + (ty-float64(y))*(0.02+j.rnd.Float64()*0.06)
		if err = j.curve(r, tx, ty, ox, oy); err != nil {
			return err
		}
		return j.curve(r, ox, oy, tx+j.rnd.NormFloat64()*2, ty+j.rnd.NormFloat64()*2)
	}
	return nil
}

func (j *jiggler) curve(r rect, x0, y0, x1, y1 float64) error {
	dx, dy := x1-x0, y1-y0
	dist := math.Hypot(dx, dy)
	if dist < 1 {
		return nil
	}
	// Control points lie off the straight line by a random fraction of its length.
	nx, ny := -dy/dist, dx/dist
	b1, b2 := j.rnd.NormFloat64()*0.25*dist, j.rnd.NormFloat64()*0.25*dist
	c1x, c1y := x0+dx*(0.2+j.rnd.Float64()*0.2)+nx*b1, y0+dy*(0.2+j.rnd.Float64()*0.2)+ny*b1
	c2x, c2y := x0+dx*(0.6+j.rnd.Float64()*0.2)+nx*b2, y0+dy*(0.6+j.rnd.Float64()*0.2)+ny*b2
	total := j.human(time.Duration(180+math.Log2(1+dist)*90) * time.Millisecond)
	tick := j.between(7*time.Millisecond, 16*time.Millisecond)
	steps := max(int(total/tick), 3)
	skew := 0.35 + j.rnd.Float64()*0.3
	for i := 1; i <= steps; i++ {
		t := float64(i) / float64(steps)
		// Asymmetric ease: quick start, slower landing (or the reverse).
		t = math.Pow(t, 2*skew) / (math.Pow(t, 2*skew) + math.Pow(1-t, 2*(1-skew)))
		u := 1 - t
		px := u*u*u*x0 + 3*u*u*t*c1x + 3*u*t*t*c2x + t*t*t*x1
		py := u*u*u*y0 + 3*u*u*t*c1y + 3*u*t*t*c2y + t*t*t*y1
		if i < steps {
			px += j.rnd.NormFloat64() * 0.6
			py += j.rnd.NormFloat64() * 0.6
		}
		if err := j.injected(j.sink.moveTo(clamp(px, r.left, r.right), clamp(py, r.top, r.bottom))); err != nil {
			return err
		}
		if err := j.pause(tick + time.Duration(j.rnd.IntN(4))*time.Millisecond); err != nil {
			return err
		}
	}
	return nil
}

// scroll reads "down the page" in irregular notches, sometimes going back up.
func (j *jiggler) scroll() error {
	dir := int32(-1)
	if j.rnd.IntN(10) < 3 {
		dir = 1
	}
	notches := 1 + j.rnd.IntN(7)
	for i := 0; i < notches; i++ {
		parts := []int32{120}
		if j.rnd.IntN(3) == 0 {
			// Precision touchpads deliver a notch as several small deltas.
			parts = parts[:0]
			left := int32(120)
			for left > 0 {
				p := min(left, int32(15+j.rnd.IntN(50)))
				parts = append(parts, p)
				left -= p
			}
		}
		for _, p := range parts {
			if err := j.injected(j.sink.wheel(dir * p)); err != nil {
				return err
			}
			if err := j.pause(j.between(8*time.Millisecond, 30*time.Millisecond)); err != nil {
				return err
			}
		}
		if err := j.pause(j.human(170 * time.Millisecond)); err != nil {
			return err
		}
	}
	if j.rnd.IntN(4) == 0 {
		if err := j.pause(j.human(700 * time.Millisecond)); err != nil {
			return err
		}
		return j.injected(j.sink.wheel(-dir * 120))
	}
	return nil
}

// typing produces keystrokes with a typing rhythm using F13-F24. These keys exist
// in Windows but not on laptop keyboards, so they never insert text into the focused window.
func (j *jiggler) typing() error {
	words := 1 + j.rnd.IntN(4)
	for w := 0; w < words; w++ {
		letters := 2 + j.rnd.IntN(7)
		for l := 0; l < letters; l++ {
			vk := uint16(0x7c + j.rnd.IntN(12))
			if err := j.injected(j.sink.key(vk, true)); err != nil {
				return err
			}
			j.sleep(j.between(35*time.Millisecond, 110*time.Millisecond))
			if err := j.injected(j.sink.key(vk, false)); err != nil {
				return err
			}
			if err := j.pause(j.human(140 * time.Millisecond)); err != nil {
				return err
			}
		}
		if err := j.pause(j.human(380 * time.Millisecond)); err != nil {
			return err
		}
	}
	return nil
}

// fidget makes a few tiny movements, like a resting hand on the touchpad.
func (j *jiggler) fidget() error {
	x, y, r, err := j.area()
	if err != nil {
		return err
	}
	fx, fy := float64(x), float64(y)
	for i := 3 + j.rnd.IntN(6); i > 0; i-- {
		fx += j.rnd.NormFloat64() * 2
		fy += j.rnd.NormFloat64() * 2
		if err = j.injected(j.sink.moveTo(clamp(fx, r.left, r.right), clamp(fy, r.top, r.bottom))); err != nil {
			return err
		}
		if err = j.pause(j.between(20*time.Millisecond, 90*time.Millisecond)); err != nil {
			return err
		}
	}
	return nil
}
