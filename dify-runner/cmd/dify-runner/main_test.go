package main

import (
	"testing"

	"github.com/langgenius/dify/dify-runner/internal/worker"
)

func TestRuntimeTransportDefaults(t *testing.T) {
	for _, tc := range []struct {
		target    string
		plaintext bool
		protocol  string
	}{
		{"127.0.0.1:50052", false, "local"},
		{"[::1]:50052", false, "local"},
		{"runtime.internal:50052", false, "tls"},
		{"app_runtime:50052", true, "insecure"},
	} {
		creds, err := buildRuntimeTransportCredentials(tc.target, "", tc.plaintext)
		if err != nil {
			t.Fatal(err)
		}
		if got := creds.Info().SecurityProtocol; got != tc.protocol {
			t.Errorf("%s: got %q, want %q", tc.target, got, tc.protocol)
		}
	}
	if worker.ValidateRuntimeTarget("runtime.internal:50052", "ca.pem", true) == nil {
		t.Fatal("cannot mix TLS CA and explicit plaintext")
	}
}
