//go:build !linux

package server

// HardenProcess is a no-op on non-Linux platforms.
func HardenProcess() error {
	return nil
}
