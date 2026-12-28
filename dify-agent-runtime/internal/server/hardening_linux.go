//go:build linux

package server

import "golang.org/x/sys/unix"

// HardenProcess disables core dumps and ptrace/procfs visibility for same-UID
// processes by setting PR_SET_DUMPABLE=0, preventing sandbox jobs from reading
// /proc/<shellctl_pid>/* memory or environment.
//
// Callers must invoke HardenProcess after binding and listening on startup
// sockets (such as proxy.sock and the HTTP API listener) and before serving
// requests. Seccomp user-notification supervisors (such as OpenShell) inspect
// notifying task memory and /proc/<tid>/fd entries during bind/listen, which
// Linux denies to same-UID unprivileged supervisors once dumpable is 0.
func HardenProcess() error {
	return unix.Prctl(unix.PR_SET_DUMPABLE, 0, 0, 0, 0)
}
