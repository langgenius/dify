package endpoint

import (
	"context"
	"encoding/json"

	app "github.com/langgenius/dify/dify-app-proto/go/application/v1"
	rt "github.com/langgenius/dify/dify-app-proto/go/runtime/v1"
	"github.com/langgenius/dify/dify-app-runner/runner/internal/revision"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
	"google.golang.org/protobuf/proto"
)

func (s *service) Warmup(ctx context.Context, req *app.WarmupRequest) (*app.WarmupResponse, error) {
	if s.revisions == nil {
		return nil, status.Error(codes.Unimplemented, "runtime not configured")
	}
	_, err := s.revisions.Get(ctx, revision.Key{
		Tenant:      req.TenantId,
		Environment: req.EnvironmentId,
		App:         req.AppId,
		Revision:    req.RevisionId,
		Generation:  req.Generation,
	})
	if err != nil {
		return nil, err
	}
	return &app.WarmupResponse{Ready: true}, nil
}

func (s *service) Describe(_ context.Context, req *app.DescribeRequest) (*app.ApplicationDescriptor, error) {
	if s.revisions == nil {
		return nil, status.Error(codes.Unimplemented, "runtime not configured")
	}
	data, err := s.revisions.Lookup(req.EnvironmentId, req.AppId, req.RevisionId)
	if err != nil {
		return nil, err
	}
	var bundle rt.RevisionBundle
	// The host exports a JSON graph, not a full application archive.
	var doc struct {
		Graph struct {
			Nodes []struct {
				ID   string
				Type string
				Data struct {
					Type               string
					Variables, Outputs json.RawMessage
					Contract           json.RawMessage
				}
			}
		}
	}
	if proto.Unmarshal([]byte(data), &bundle) != nil || json.Unmarshal(bundle.Dsl, &doc) != nil || len(doc.Graph.Nodes) == 0 {
		return nil, status.Error(codes.DataLoss, "invalid published graph")
	}
	desc := &app.ApplicationDescriptor{
		ProtocolVersion: "dify.application.v1",
		AppId:           req.AppId,
		RevisionId:      req.RevisionId,
		AppMode:         "workflow",
		Capabilities: []string{
			"start", "invoke", "invoke_stream", "attach_event_stream", "get_run_status", "stop", "warmup",
			"detail_view", "hosted_files", "hosted_model", "hosted_knowledge", "hosted_compute",
			"hosted_tool", "workflow_tools", "triggers", "pause_resume",
		},
		SupportedEvents: []string{
			"workflow_started", "workflow_finished", "node_started", "node_finished", "node_retry",
			"iteration_started", "iteration_next", "iteration_completed", "loop_started", "loop_next", "loop_completed",
			"text_chunk", "reasoning_chunk", "message", "message_end", "error",
			"workflow_paused", "human_input_form_filled", "human_input_form_timeout",
		},
	}
	for _, node := range doc.Graph.Nodes {
		if node.Type == "custom-note" {
			continue
		}
		switch node.Data.Type {
		case "start":
			desc.InputSchemaJson = node.Data.Variables
		case "end":
			desc.OutputSchemaJson = node.Data.Outputs
		case "trigger-webhook", "trigger-schedule", "trigger-plugin":
			desc.Triggers = append(desc.Triggers, &app.TriggerDescriptor{NodeId: node.ID, TriggerType: node.Data.Type, ContractJson: node.Data.Contract})
		}
	}
	return desc, nil
}
