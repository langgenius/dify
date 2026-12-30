package main

import (
	"context"
	"net"
	"time"

	"google.golang.org/grpc/resolver"
)

// A healthy HTTP/2 connection does not trigger re-resolution on scale-out.
// Keep the configured authority for TLS and refresh only the transport addresses.
type runtimeDNS struct{}

func (runtimeDNS) Scheme() string { return "runtime-dns" }

type runtimeWatch struct {
	cancel context.CancelFunc
}

func (w runtimeWatch) Close()                              { w.cancel() }
func (runtimeWatch) ResolveNow(resolver.ResolveNowOptions) {}

func (runtimeDNS) Build(target resolver.Target, cc resolver.ClientConn, _ resolver.BuildOptions) (resolver.Resolver, error) {
	host, port, err := net.SplitHostPort(target.Endpoint())
	if err != nil {
		return nil, err
	}
	ctx, cancel := context.WithCancel(context.Background())
	go func() {
		for {
			lookup, stop := context.WithTimeout(ctx, 5*time.Second)
			ips, err := net.DefaultResolver.LookupHost(lookup, host)
			stop()
			if ctx.Err() != nil {
				return
			}
			if err == nil {
				state := resolver.State{}
				for _, ip := range ips {
					state.Addresses = append(state.Addresses, resolver.Address{Addr: net.JoinHostPort(ip, port)})
				}
				err = cc.UpdateState(state)
			}
			delay := 15 * time.Second
			if err != nil {
				cc.ReportError(err)
				delay = time.Second
			} else if net.ParseIP(host) != nil {
				return
			}
			select {
			case <-ctx.Done():
				return
			case <-time.After(delay):
			}
		}
	}()
	return runtimeWatch{cancel}, nil
}
