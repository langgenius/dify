// Package revision loads immutable host bundles. Cache keys select content;
// they never authorize execution. Each worker checks StartRun's verified scope.
package revision

import (
	"container/list"
	"context"
	"errors"
	"io"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	rt "github.com/langgenius/dify/dify-app-proto/go/runtime/v1"
	"google.golang.org/grpc/metadata"
	"google.golang.org/protobuf/proto"
)

type Key struct {
	Tenant, Environment, App, Revision string
	Generation                         int64
	EvaluationAccount                  string
	InternalSource                     string
}

func (k Key) Valid() bool {
	for _, id := range []string{k.Tenant, k.Environment, k.App, k.Revision} {
		if strings.TrimSpace(id) == "" || len(id) > 256 {
			return false
		}
	}
	return k.Generation >= 0
}

const maxBundleBytes = 4 << 20

type entry struct {
	key    Key
	bundle []byte
	size   int
}

type Store struct {
	client                     rt.RevisionServiceClient
	innerKey                   string
	mu                         sync.Mutex
	items                      map[Key]*list.Element
	order                      list.List
	loading                    map[Key]chan struct{}
	used, maxBytes, maxEntries int
}

func New(client rt.RevisionServiceClient, innerKey string) *Store {
	return &Store{client: client, innerKey: innerKey, items: make(map[Key]*list.Element),
		loading: make(map[Key]chan struct{}), maxBytes: 64 << 20, maxEntries: 128}
}

func (s *Store) Warmup(ctx context.Context, k Key) error {
	_, err := s.load(ctx, k)
	return err
}

// Bundle returns a private copy of the exact bytes authenticated by StartRun.
func (s *Store) Bundle(ctx context.Context, k Key) ([]byte, error) {
	b, err := s.load(ctx, k)
	if err != nil {
		return nil, err
	}
	return append([]byte(nil), b...), nil
}

// DraftBundle bypasses the immutable cache: the root graph generation does
// not include changes to the active versions of its workflow tools.
func (s *Store) DraftBundle(ctx context.Context, k Key) ([]byte, error) {
	if !k.Valid() || strings.TrimSpace(s.innerKey) == "" {
		return nil, errors.New("invalid revision request")
	}
	b, _, err := s.fetch(ctx, k)
	return b, err
}

func (s *Store) load(ctx context.Context, k Key) ([]byte, error) {
	if !k.Valid() || strings.TrimSpace(s.innerKey) == "" {
		return nil, errors.New("invalid revision request")
	}
	for {
		if err := ctx.Err(); err != nil {
			return nil, err
		}
		s.mu.Lock()
		if element := s.items[k]; element != nil {
			s.order.MoveToFront(element)
			b := element.Value.(entry).bundle
			s.mu.Unlock()
			return b, nil
		}
		if done := s.loading[k]; done != nil {
			s.mu.Unlock()
			select {
			case <-ctx.Done():
				return nil, ctx.Err()
			case <-done:
				// A failed or cancelled owner must not poison other callers.
				continue
			}
		}
		done := make(chan struct{})
		s.loading[k] = done
		s.mu.Unlock()

		b, size, err := s.fetch(ctx, k)
		s.mu.Lock()
		delete(s.loading, k)
		if err == nil {
			s.items[k] = s.order.PushFront(entry{k, b, size})
			s.used += size
			for s.used > s.maxBytes || s.order.Len() > s.maxEntries {
				old := s.order.Remove(s.order.Back()).(entry)
				delete(s.items, old.key)
				s.used -= old.size
			}
		}
		close(done)
		s.mu.Unlock()
		return b, err
	}
}

func (s *Store) fetch(ctx context.Context, k Key) ([]byte, int, error) {
	ctx, cancel := context.WithTimeout(ctx, 10*time.Second)
	defer cancel()
	ctx = metadata.NewOutgoingContext(ctx, metadata.Pairs("x-inner-api-key", s.innerKey))
	stream, err := s.client.FetchRevisionBundle(ctx, &rt.FetchRevisionBundleRequest{
		TenantId: k.Tenant, EnvironmentId: k.Environment, AppId: k.App, RevisionId: k.Revision, Generation: k.Generation,
		EvaluationAccountId: k.EvaluationAccount,
		InternalSource:      k.InternalSource,
	})
	if err != nil {
		return nil, 0, errors.New("revision fetch failed")
	}
	var data []byte
	for {
		chunk, err := stream.Recv()
		if err == io.EOF {
			break
		}
		if err != nil {
			return nil, 0, errors.New("revision stream failed")
		}
		if len(chunk.Data) == 0 || len(data)+len(chunk.Data) > maxBundleBytes {
			return nil, 0, errors.New("invalid revision chunk size")
		}
		data = append(data, chunk.Data...)
	}
	var bundle rt.RevisionBundle
	if proto.Unmarshal(data, &bundle) != nil || bundle.RevisionId != k.Revision ||
		len(bundle.Dsl) == 0 || !utf8.Valid(bundle.Dsl) || len(bundle.WorkflowTemplates) != 0 {
		return nil, 0, errors.New("invalid revision bundle")
	}
	return data, len(data), nil
}
