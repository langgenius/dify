//go:build !linux

package landlock

import "errors"

// ErrNotSupported is returned when the kernel does not support Landlock.
var ErrNotSupported = errors.New("landlock: not supported by kernel")

// CheckSupport always returns ErrNotSupported on non-Linux platforms.
func CheckSupport() error {
	return ErrNotSupported
}

// Restrict is a no-op on non-Linux platforms; always returns ErrNotSupported.
func Restrict(cfg *Config) error {
	return ErrNotSupported
}
