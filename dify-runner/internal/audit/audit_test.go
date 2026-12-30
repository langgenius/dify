package audit

import (
	"context"
	"encoding/json"
	"strings"
	"testing"

	app "github.com/langgenius/dify/dify-app-proto/go/application/v1"
)

func TestRunSamplingAndStreamSummary(t *testing.T) {
	const id = "11111111-1111-1111-1111-111111111111"
	old := percent
	t.Cleanup(func() { percent = old })
	percent = 32
	if Sampled(id) {
		t.Fatal("bucket 32 must be excluded")
	}
	percent = 33
	if !Sampled(id) || Sampled("private") {
		t.Fatal("run sampling differs from API")
	}
	c := Begin(context.Background(), "runner_server", "InvokeStream", id, &app.InvokeRequest{Query: "private"})
	c.Response(&app.ApplicationEvent{TaskId: id, PayloadJson: []byte("private")})
	c.Response(&app.ApplicationEvent{EventType: "workflow_finished"})
	raw, err := json.Marshal(c)
	if err != nil || strings.Contains(string(raw), "private") || c.Count != 2 || c.First == nil || c.Terminal == nil || *c.Terminal < *c.First || c.Attempt != id {
		t.Fatal("invalid stream summary")
	}
}
