//go:build linux

package server

import "golang.org/x/sys/unix"

// HardenProcess disables core dumps and ptrace/procfs visibility for same-UID
// processes by setting PR_SET_DUMPABLE=0, preventing sandbox jobs from reading
// /proc/<shellctl_pid>/* memory or environment.
func HardenProcess() error {
	return unix.Prctl(unix.PR_SET_DUMPABLE, 0, 0, 0, 0)
}
