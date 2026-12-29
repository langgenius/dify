package endpoint

import (
	"context"
	"testing"
	"time"

	app "github.com/langgenius/dify/dify-app-proto/go/application/v1"
	rt "github.com/langgenius/dify/dify-app-proto/go/runtime/v1"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
)

type invalidClaim struct {
	rt.PauseServiceClient
	calls int
	last  *rt.LoadResumeRequest
}

func (c *invalidClaim) LoadResumeContext(_ context.Context, req *rt.LoadResumeRequest, _ ...grpc.CallOption) (*rt.ResumeContext, error) {
	c.calls++
	c.last = req
	return &rt.ResumeContext{PauseId: "unrelated"}, nil
}

func TestResumeReservesBeforeClaim(t *testing.T) {
	b := blocked{make(chan struct{})}
	s := New("replica-2", 42, b, 1, time.Second)
	s.Endpoint = "127.0.0.1:50052"
	client := &invalidClaim{}
	s.WithPauses(client, "key")
	req := &app.ResumeRunRequest{RunId: "paused", AppId: "app", RevisionId: "rev", PauseId: "pause", PauseType: "hitl_required",
		Actor: &app.ActorContext{TenantId: "tenant", EnvironmentId: "default", UserId: "user"}}
	if _, err := s.admit(request("busy")); err != nil {
		t.Fatal(err)
	}
	if err := s.ResumeRun(req, nil); status.Code(err) != codes.ResourceExhausted || client.calls != 0 {
		t.Fatal(err, client.calls)
	}
	close(b.release)
	s.Wait()
	req.ResumePayloadJson = []byte(`{"action":"approve"}`)
	if err := s.ResumeRun(req, nil); status.Code(err) != codes.InvalidArgument || client.calls != 0 {
		t.Fatal(err, client.calls)
	}
	req.ResumePayloadJson = nil
	if err := s.ResumeRun(req, nil); status.Code(err) != codes.FailedPrecondition || client.calls != 1 {
		t.Fatal(err, client.calls)
	}
	if client.last.GetRunner().GetRunnerId() != "replica-2" || client.last.GetRunner().GetEndpoint() != "127.0.0.1:50052" || client.last.GetRunner().GetRunnerEpoch() != 42 {
		t.Fatal("missing runner ownership on LoadResumeContext:", client.last.GetRunner())
	}
	s.Wait()
	if s.active != 0 || len(s.claiming) != 0 || s.runs[req.RunId] != nil {
		t.Fatal("invalid claim retained admission")
	}
}
