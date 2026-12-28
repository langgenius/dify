package revision

import (
	"container/list"
	"context"
	"fmt"
	"io"
	"sync"
	"time"

	rt "github.com/langgenius/dify/dify-app-proto/go/runtime/v1"
	"golang.org/x/sync/singleflight"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/status"
	"google.golang.org/protobuf/proto"
)

const (
	defaultMaxBytes   = 64 << 20
	defaultMaxEntries = 128
	fetchTimeout      = 10 * time.Second
	maxBundleBytes    = 4 << 20
)

type Key struct {
	Tenant, Environment, App, Revision string
	Generation                         int64
}

type entry struct {
	key  Key
	data string // Preserve the exact bytes authorized by StartRun, including wire order.
}

type Store struct {
	client                      rt.RevisionServiceClient
	apiKey                      string
	flights                     singleflight.Group
	mu                          sync.Mutex
	entries                     map[Key]*list.Element
	recent                      list.List
	bytes, maxBytes, maxEntries int
}

func New(client rt.RevisionServiceClient, apiKey string) *Store {
	return &Store{
		client:     client,
		apiKey:     apiKey,
		entries:    make(map[Key]*list.Element),
		maxBytes:   defaultMaxBytes,
		maxEntries: defaultMaxEntries,
	}
}

func (s *Store) cached(key Key) string {
	s.mu.Lock()
	defer s.mu.Unlock()
	if e := s.entries[key]; e != nil {
		s.recent.MoveToFront(e)
		return e.Value.(entry).data
	}
	return ""
}

// Describe has no tenant or generation. Never guess between matching publications.
func (s *Store) Lookup(environment, app, revision string) (string, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	var match *list.Element
	for key, e := range s.entries {
		if key.Environment == environment && key.App == app && key.Revision == revision {
			if match != nil {
				return "", status.Error(codes.FailedPrecondition, "ambiguous revision")
			}
			match = e
		}
	}
	if match == nil {
		return "", status.Error(codes.FailedPrecondition, "warm up revision before Describe")
	}
	s.recent.MoveToFront(match)
	return match.Value.(entry).data, nil
}

func (s *Store) Get(ctx context.Context, key Key) (string, error) {
	if key.Tenant == "" || key.Environment == "" || key.App == "" || key.Revision == "" || key.Generation < 0 {
		return "", status.Error(codes.InvalidArgument, "invalid revision scope")
	}
	if data := s.cached(key); data != "" {
		return data, nil
	}
	result := s.flights.DoChan(fmt.Sprintf("%#v", key), func() (any, error) {
		if data := s.cached(key); data != "" {
			return data, nil
		}
		// One observer disconnecting must not cancel other callers' fetches.
		data, err := s.fetch(key)
		if err != nil {
			return nil, err
		}
		s.mu.Lock()
		defer s.mu.Unlock()
		s.entries[key] = s.recent.PushFront(entry{key, data})
		s.bytes += len(data)
		for s.bytes > s.maxBytes || len(s.entries) > s.maxEntries {
			oldest := s.recent.Remove(s.recent.Back()).(entry)
			delete(s.entries, oldest.key)
			s.bytes -= len(oldest.data)
		}
		return data, nil
	})
	select {
	case <-ctx.Done():
		return "", ctx.Err()
	case r := <-result:
		if r.Err != nil {
			return "", r.Err
		}
		return r.Val.(string), nil
	}
}

func (s *Store) fetch(key Key) (string, error) {
	ctx, cancel := context.WithTimeout(context.Background(), fetchTimeout)
	defer cancel()
	ctx = metadata.AppendToOutgoingContext(ctx, "x-inner-api-key", s.apiKey)
	stream, err := s.client.FetchRevisionBundle(ctx, &rt.FetchRevisionBundleRequest{
		TenantId: key.Tenant, EnvironmentId: key.Environment, AppId: key.App, RevisionId: key.Revision, Generation: key.Generation,
	})
	if err != nil {
		return "", err
	}
	var data []byte
	for {
		chunk, err := stream.Recv()
		if err == io.EOF {
			break
		}
		if err != nil {
			return "", err
		}
		if len(data)+len(chunk.Data) > maxBundleBytes {
			return "", status.Error(codes.ResourceExhausted, "revision exceeds 4 MiB")
		}
		data = append(data, chunk.Data...)
	}
	var bundle rt.RevisionBundle
	if proto.Unmarshal(data, &bundle) != nil || bundle.RevisionId != key.Revision || len(bundle.Dsl) == 0 {
		return "", status.Error(codes.DataLoss, "invalid revision bundle")
	}
	return string(data), nil
}
