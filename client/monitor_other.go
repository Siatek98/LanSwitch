//go:build !windows

package main

import "errors"

const monitorSupported = false

func setInputSource(uint32) (int, error) {
	return 0, errors.New("przełączanie monitora działa tylko w kliencie Windows")
}
