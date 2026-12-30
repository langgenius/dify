package revision

import (
	"context"
	"errors"
	"io"
	"sync"
	"sync/atomic"
	"testing"

	rt "github.com/langgenius/dify/dify-app-proto/go/runtime/v1"
	"google.golang.org/grpc"
	"google.golang.org/protobuf/proto"
)

type chunks struct {
	grpc.ServerStreamingClient[rt.BundleChunk]
	data []byte
	end  error
}

func (s *chunks) Recv() (*rt.BundleChunk, error) {
	if s.data == nil {
		return nil, s.end
	}
	b := s.data
	s.data = nil
	return &rt.BundleChunk{Data: b}, nil
}

type source struct {
	calls atomic.Int32
	first *chunks
}

func (s *source) FetchRevisionBundle(_ context.Context, req *rt.FetchRevisionBundleRequest, _ ...grpc.CallOption) (grpc.ServerStreamingClient[rt.BundleChunk], error) {
	if s.calls.Add(1) == 1 && s.first != nil {
		return s.first, nil
	}
	data, err := proto.Marshal(&rt.RevisionBundle{RevisionId: req.RevisionId, Dsl: []byte(req.TenantId)})
	return &chunks{data: data, end: io.EOF}, err
}

func TestConcurrentLoadsAndIsolation(t *testing.T) {
	client := &source{}
	cache := New(client, "test")
	k := Key{"tenant", "env", "app", "rev", 1, "", ""}
	var group sync.WaitGroup
	for range 32 {
		group.Add(1)
		go func() {
			defer group.Done()
			b, err := cache.Bundle(context.Background(), k)
			var bundle rt.RevisionBundle
			if err != nil || proto.Unmarshal(b, &bundle) != nil || string(bundle.Dsl) != k.Tenant {
				t.Error(string(b), err)
				return
			}
			b[0] = 'x'
		}()
	}
	group.Wait()
	if n := client.calls.Load(); n != 1 {
		t.Fatalf("%d concurrent fetches", n)
	}
	for _, key := range []Key{
		{"other", "env", "app", "rev", 1, "", ""}, {"tenant", "prod", "app", "rev", 1, "", ""},
		{"tenant", "env", "other", "rev", 1, "", ""}, {"tenant", "env", "app", "rev", 2, "", ""},
		{"tenant", "env", "app", "rev", 1, "creator", ""},
		{"tenant", "env", "app", "rev", 1, "", "workflow-tool"},
	} {
		var bundle rt.RevisionBundle
		if b, err := cache.Bundle(context.Background(), key); err != nil || proto.Unmarshal(b, &bundle) != nil || string(bundle.Dsl) != key.Tenant {
			t.Fatal(string(b), err)
		}
	}
	if client.calls.Load() != 7 {
		t.Fatal("shared bundle across scopes")
	}
}

func TestDraftRefreshesWithUnchangedRoot(t *testing.T) {
	old, err := proto.Marshal(&rt.RevisionBundle{RevisionId: "rev", Dsl: []byte("old")})
	if err != nil {
		t.Fatal(err)
	}
	client := &source{first: &chunks{data: old, end: io.EOF}}
	cache := New(client, "test")
	k := Key{"tenant", "env", "app", "rev", 1, "", ""}
	for _, want := range []string{"old", "tenant"} {
		b, err := cache.DraftBundle(context.Background(), k)
		var bundle rt.RevisionBundle
		if err != nil || proto.Unmarshal(b, &bundle) != nil || string(bundle.Dsl) != want {
			t.Fatalf("expected fresh draft %q, got %q (%v)", want, bundle.Dsl, err)
		}
	}
}

func TestEviction(t *testing.T) {
	for _, limit := range []string{"entries", "bytes"} {
		t.Run(limit, func(t *testing.T) {
			client := &source{}
			cache := New(client, "test")
			if limit == "entries" {
				cache.maxEntries = 2
			} else {
				cache.maxBytes = 2 * proto.Size(&rt.RevisionBundle{RevisionId: "a", Dsl: []byte("tenant")})
			}
			for _, rev := range []string{"a", "b", "a", "c", "a", "b"} {
				if _, err := cache.Bundle(context.Background(), Key{"tenant", "env", "app", rev, 1, "", ""}); err != nil {
					t.Fatal(err)
				}
			}
			if client.calls.Load() != 4 {
				t.Fatalf("unexpected fetch count %d", client.calls.Load())
			}
		})
	}
}

func TestRejectedStreamsNeverPopulateCache(t *testing.T) {
	data, _ := proto.Marshal(&rt.RevisionBundle{RevisionId: "rev", Dsl: []byte("dsl")})
	wrong, _ := proto.Marshal(&rt.RevisionBundle{RevisionId: "other", Dsl: []byte("dsl")})
	for name, first := range map[string]*chunks{
		"truncated":      {data: data[:len(data)-1], end: io.EOF},
		"failed trailer": {data: data, end: errors.New("private host failure")},
		"oversized":      {data: make([]byte, maxBundleBytes+1), end: io.EOF},
		"empty":          {end: io.EOF},
		"wrong revision": {data: wrong, end: io.EOF},
	} {
		t.Run(name, func(t *testing.T) {
			cache := New(&source{first: first}, "test")
			k := Key{"tenant", "env", "app", "rev", 1, "", ""}
			if _, err := cache.Bundle(context.Background(), k); err == nil || cache.used != 0 {
				t.Fatal("accepted invalid stream")
			}
			if _, err := cache.Bundle(context.Background(), k); err != nil {
				t.Fatal(err)
			}
		})
	}
}
