package endpoint

import (
	"context"
	"fmt"
	"slices"
	"testing"
	"time"

	app "github.com/langgenius/dify/dify-app-proto/go/application/v1"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
)

func TestObserverIsolation(t *testing.T) {
	r := newSession("app", "run")
	ctx, cancel := context.WithTimeout(t.Context(), 3*time.Second)
	defer cancel()
	r.publish(&app.ApplicationEvent{})
	blocked, release := make(chan struct{}), make(chan struct{})
	slow := make(chan error, 1)
	go func() {
		slow <- r.stream(ctx, 0, func(*app.ApplicationEvent) error {
			close(blocked)
			select {
			case <-release:
				return context.Canceled
			case <-ctx.Done():
				return ctx.Err()
			}
		})
	}()
	<-blocked
	fast := make(chan error, 1)
	var seq []uint64
	go func() {
		fast <- r.stream(ctx, 1, func(e *app.ApplicationEvent) error {
			seq = append(seq, e.Seq)
			return nil
		})
	}()
	r.publish(&app.ApplicationEvent{})
	r.finish(nil, nil)
	if err := <-fast; err != nil || !slices.Equal(seq, []uint64{2, 3}) {
		t.Fatal(seq, err)
	}
	close(release)
	if err := <-slow; err != context.Canceled {
		t.Fatal(err)
	}
	if err := r.stream(ctx, 3, nil); err != nil {
		t.Fatal(err)
	}
}

func TestReplayWindow(t *testing.T) {
	for _, tc := range []struct{ count, payload int }{
		{maxReplayEvents, 0},
		{2, maxReplayBytes / 3},
		// One tag and four length bytes fill the frame exactly before Seq is assigned.
		{1, maxReplayBytes - 5},
	} {
		r := newSession("app", "run")
		for range tc.count + 1 {
			r.publish(&app.ApplicationEvent{PayloadJson: make([]byte, tc.payload)})
		}
		if err := r.stream(t.Context(), 0, nil); status.Code(err) != codes.OutOfRange {
			t.Fatal(err)
		}
		err := r.stream(t.Context(), 1, func(e *app.ApplicationEvent) error {
			if e.Seq != 2 {
				t.Fatalf("expected first retained seq 2, got %d", e.Seq)
			}
			return context.Canceled
		})
		if err != context.Canceled {
			t.Fatal(err)
		}
	}
}

func TestTerminalRetention(t *testing.T) {
	s := &service{sessions: make(map[string]*RunSession)}
	for i := range maxRetainedRuns + 1 {
		id := fmt.Sprint(i)
		r := newSession("app", id)
		r.finish(nil, nil)
		s.sessions[id] = r
		s.completed = append(s.completed, id)
	}
	if _, err := s.lookup("app", "0"); status.Code(err) != codes.NotFound {
		t.Fatal(err)
	}
	if _, err := s.lookup("app", "1"); err != nil {
		t.Fatal(err)
	}
	if _, err := s.lookup("other", "1"); status.Code(err) != codes.NotFound {
		t.Fatal(err)
	}
	s.evict(time.Now().Add(retention))
	if _, err := s.lookup("app", "1"); status.Code(err) != codes.NotFound {
		t.Fatal(err)
	}
}
