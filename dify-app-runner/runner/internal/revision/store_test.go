package revision

import (
	"net"
	"strconv"
	"sync"
	"sync/atomic"
	"testing"

	rt "github.com/langgenius/dify/dify-app-proto/go/runtime/v1"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/credentials/insecure"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/status"
	"google.golang.org/protobuf/proto"
)

type host struct {
	rt.UnimplementedRevisionServiceServer
	calls atomic.Int32
}

func (h *host) FetchRevisionBundle(req *rt.FetchRevisionBundleRequest, stream grpc.ServerStreamingServer[rt.BundleChunk]) error {
	h.calls.Add(1)
	keys := metadata.ValueFromIncomingContext(stream.Context(), "x-inner-api-key")
	if len(keys) != 1 || keys[0] != "secret" {
		return status.Error(codes.Unauthenticated, "missing key")
	}
	switch req.RevisionId {
	case "large":
		chunk := &rt.BundleChunk{Data: make([]byte, 1<<20)}
		for range 5 {
			if err := stream.Send(chunk); err != nil {
				return err
			}
		}
		return nil
	case "bad":
		return stream.Send(&rt.BundleChunk{Data: []byte{0xff}})
	case "offline":
		return status.Error(codes.Unavailable, "offline")
	}
	data, err := proto.Marshal(&rt.RevisionBundle{RevisionId: req.RevisionId, Dsl: []byte("graph")})
	if err != nil {
		return err
	}
	return stream.Send(&rt.BundleChunk{Data: data})
}

func newStore(t *testing.T) (*Store, *host) {
	t.Helper()
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	server := grpc.NewServer()
	h := &host{}
	rt.RegisterRevisionServiceServer(server, h)
	go func() {
		if err := server.Serve(listener); err != nil {
			t.Errorf("serve revisions: %v", err)
		}
	}()
	t.Cleanup(server.Stop)
	conn, err := grpc.NewClient(listener.Addr().String(), grpc.WithTransportCredentials(insecure.NewCredentials()))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = conn.Close() })
	return New(rt.NewRevisionServiceClient(conn), "secret"), h
}

func TestConcurrentFetch(t *testing.T) {
	store, h := newStore(t)
	key := Key{"tenant", "default", "app", "rev", 1}
	var group sync.WaitGroup
	for range 32 {
		group.Add(1)
		go func() {
			defer group.Done()
			if data, err := store.Get(t.Context(), key); err != nil || data == "" {
				t.Errorf("fetch: %v", err)
			}
		}()
	}
	group.Wait()
	if h.calls.Load() != 1 {
		t.Fatalf("got %d fetches", h.calls.Load())
	}
	key.Generation++
	if _, err := store.Get(t.Context(), key); err != nil {
		t.Fatal(err)
	}
	if _, err := store.Lookup("default", "app", "rev"); status.Code(err) != codes.FailedPrecondition {
		t.Fatalf("ambiguous lookup: %v", err)
	}
}

func TestEviction(t *testing.T) {
	for _, limit := range []string{"entries", "bytes"} {
		t.Run(limit, func(t *testing.T) {
			store, h := newStore(t)
			get := func(id string) string {
				t.Helper()
				data, err := store.Get(t.Context(), Key{"tenant", "default", "app", id, 1})
				if err != nil {
					t.Fatal(err)
				}
				return data
			}
			first := get("a")
			if limit == "entries" {
				store.maxEntries = 2
			} else {
				store.maxBytes = 2 * len(first)
			}
			get("b")
			get("a")
			get("c")
			get("a")
			if h.calls.Load() != 3 {
				t.Fatal("recent entry evicted")
			}
			get("b")
			if h.calls.Load() != 4 {
				t.Fatal("oldest entry retained")
			}
		})
	}
}

func TestLRUChurn(t *testing.T) {
	store, h := newStore(t)
	key := Key{"tenant", "default", "app", "hot", 1}
	for i := 1; i < 1000; i++ {
		// Touch the same revision between cold reads so FIFO eviction would refetch it.
		for _, id := range []string{"hot", strconv.Itoa(i)} {
			key.Revision = id
			if _, err := store.Get(t.Context(), key); err != nil {
				t.Fatal(err)
			}
		}
		if len(store.entries) != min(i+1, 128) || store.recent.Len() != len(store.entries) {
			t.Fatalf("revision %d: %d entries, %d LRU elements", i, len(store.entries), store.recent.Len())
		}
		var size int
		for e := store.recent.Front(); e != nil; e = e.Next() {
			item := e.Value.(entry)
			if store.entries[item.key] != e {
				t.Fatalf("revision %d: unindexed LRU entry %v", i, item.key)
			}
			size += len(item.data)
		}
		if store.bytes != size || store.bytes > store.maxBytes {
			t.Fatalf("revision %d: accounted %d bytes, retained %d, limit %d", i, store.bytes, size, store.maxBytes)
		}
	}
	if h.calls.Load() != 1000 {
		t.Fatalf("expected one fetch per revision, got %d", h.calls.Load())
	}
}

func TestFailuresNotCached(t *testing.T) {
	store, h := newStore(t)
	for id, code := range map[string]codes.Code{"large": codes.ResourceExhausted, "bad": codes.DataLoss, "offline": codes.Unavailable} {
		before := h.calls.Load()
		for range 2 {
			_, err := store.Get(t.Context(), Key{"tenant", "default", "app", id, 1})
			if status.Code(err) != code {
				t.Fatalf("%s: %v", id, err)
			}
		}
		if h.calls.Load() != before+2 {
			t.Fatalf("cached %s", id)
		}
	}
}
