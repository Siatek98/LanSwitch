package main

import (
	"bytes"
	"crypto/sha256"
	"crypto/x509"
	"errors"
	"io"
	"strings"
	"testing"
)

func noPong() error { return nil }

func TestVerifyPin(t *testing.T) {
	cert := &x509.Certificate{Raw: []byte("certificate")}
	sum := sha256.Sum256(cert.Raw)
	if err := verifyPin(cert, sum[:]); err != nil {
		t.Fatal(err)
	}
	sum[0] ^= 1
	if verifyPin(cert, sum[:]) == nil || verifyPin(cert, nil) == nil {
		t.Fatal("wrong pin accepted")
	}
}

func TestRejectsMalformedStream(t *testing.T) {
	long := make([]event, 129)
	for i := range long {
		long[i] = event{2, 0, 1}
	}
	cases := map[string][]event{
		"frame":   {{7, 0, 0}},
		"control": {{65535, 99, 0}},
		"report":  long,
	}
	for name, events := range cases {
		r := new(recording)
		err := receive(bytes.NewReader(encoded(events)), r, noPong, nil)
		if err == nil || errors.Is(err, io.EOF) || len(r.got) != 0 {
			t.Errorf("%s: err=%v delivered=%v", name, err, r.got)
		}
	}
}

func TestDisconnectReleasesHeldKeys(t *testing.T) {
	r := new(recording)
	receive(bytes.NewReader(encoded([]event{{1, 30, 1}, {0, 0, 0}})), r, noPong, nil)
	if len(r.got) != 2 || r.got[1] != (event{1, 30, 0}) {
		t.Fatalf("key left pressed: %v", r.got)
	}
}

func TestNoDefaultsInSource(t *testing.T) {
	if strings.TrimSpace(defaultPin+defaultServer) != "" {
		t.Fatal("defaults must come from -ldflags")
	}
}
