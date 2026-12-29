package endpoint

import (
	"context"
	"crypto/subtle"
	"errors"
	"strings"

	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/status"
)

// NewGRPCServer authenticates every RPC, including status, health and replay.
func NewGRPCServer(key string, extraOpts ...grpc.ServerOption) (*grpc.Server, error) {
	if key == "" || strings.IndexFunc(key, func(r rune) bool { return r < 33 || r > 126 }) >= 0 {
		return nil, errors.New("INNER_API_KEY must be nonempty printable ASCII without whitespace")
	}
	check := func(ctx context.Context) error {
		values := metadata.ValueFromIncomingContext(ctx, "x-inner-api-key")
		if len(values) != 1 || subtle.ConstantTimeCompare([]byte(key), []byte(values[0])) != 1 {
			return status.Error(codes.Unauthenticated, "invalid inner API key")
		}
		return nil
	}
	opts := []grpc.ServerOption{
		grpc.UnaryInterceptor(func(ctx context.Context, req any, _ *grpc.UnaryServerInfo, next grpc.UnaryHandler) (any, error) {
			if err := check(ctx); err != nil {
				return nil, err
			}
			return next(ctx, req)
		}),
		grpc.StreamInterceptor(func(srv any, stream grpc.ServerStream, _ *grpc.StreamServerInfo, next grpc.StreamHandler) error {
			if err := check(stream.Context()); err != nil {
				return err
			}
			return next(srv, stream)
		}),
	}
	opts = append(opts, extraOpts...)
	return grpc.NewServer(opts...), nil
}
