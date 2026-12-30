import json
import unittest

from dify_app_proto.application.v1.application_pb2 import InvokeRequest
from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from dify_runner_core.capabilities import HostCapabilities
from dify_runner_core.node_factory import single_step_graph
from dify_runner_worker.execution import execute


class SingleStepTest(unittest.TestCase):
    def test_only_target_runs_and_writes_draft(self):
        graph = {
            "nodes": [
                {
                    "id": "start",
                    "data": {"type": "start", "title": "Start", "variables": []},
                },
                {
                    "id": "target",
                    "data": {
                        "type": "end",
                        "title": "Result",
                        "outputs": [
                            {"variable": key, "value_selector": ["start", key]}
                            for key in ("a", "b")
                        ],
                    },
                },
                {
                    "id": "other",
                    "data": {"type": "end", "title": "Other", "outputs": []},
                },
            ],
            "edges": [
                {"id": "first", "source": "start", "target": "target"},
                {"id": "second", "source": "target", "target": "other"},
            ],
        }
        source = {
            "kind": "app",
            "app": {"mode": "workflow"},
            "workflow": {"graph": graph},
        }
        request = InvokeRequest(
            execution_mode="single_step",
            target_node_id="target",
            revision_id="draft",
            inline_dsl=json.dumps(source).encode(),
        )
        context = rt.StartRunContext(
            prepopulated_variables_json=b'{"entries":[[["start","b"],"override"]]}'
        )
        writes = []
        events = []
        caps = HostCapabilities(
            load_draft_vars=lambda _: rt.DraftVariables(
                variables_json_by_node={"start": b'{"a":"upstream","b":"old"}'}
            ),
            save_draft_vars=writes.append,
        )
        execute(
            request, context, lambda name, **values: events.append((name, values)), caps
        )
        self.assertEqual(events[-1][0], "workflow_finished", events)
        self.assertEqual(events[-1][1]["total_steps"], 1)
        self.assertEqual(events[-1][1]["outputs"], {"a": "upstream", "b": "override"})
        self.assertEqual(len(writes), 1)
        self.assertEqual(set(writes[0].variables.variables_json_by_node), {"target"})

    def test_ambiguous_missing_and_container_targets_are_rejected(self):
        node = {"id": "x", "data": {"type": "start"}}
        for nodes in ([], [node, node], [{"id": "x", "data": {"type": "loop"}}]):
            with self.assertRaises(ValueError):
                single_step_graph({"nodes": nodes}, "x")
