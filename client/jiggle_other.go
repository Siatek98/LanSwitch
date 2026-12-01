//go:build !windows

package main

import "errors"

func newJiggleSink() (jiggleSink, error) {
	return nil, errors.New("podtrzymywanie aktywności działa tylko w kliencie Windows")
}
