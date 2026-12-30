import socket
import unittest
from unittest.mock import patch

from dify_runner_worker import job


class WorkflowToolOrderTest(unittest.TestCase):
    def test_child_listener_can_run_before_parent_start_is_forwarded(self):
        def execute(request, context, emit, **kwargs):
            emit("workflow_started", previous_steps=3)
            child = {
                "id": "child",
                "node_id": "search",
                "parent_execution_id": "parent",
            }
            emit("node_started", **child)
            emit("node_finished", **child)
            start = job.ApplicationEvent()
            start.node_started.id = "parent"
            emit("app_event", event_pb=start)
            finish = job.ApplicationEvent()
            finish.node_finished.id = "parent"
            finish.node_finished.node_id = "tool"
            emit("app_event", event_pb=finish)
            emit("workflow_finished")

        saved = []
        reader, writer = socket.socketpair()
        with reader, writer, patch.object(job, "execute", execute):
            result = job.run_graph(
                writer,
                job.InvokeRequest(),
                job.rt.StartRunContext(),
                save_nodes=saved.extend,
            )
            result.worker_thread.join(timeout=1)
        self.assertEqual(result.kind, "workflow_finished")
        self.assertEqual(
            [(n.execution_id, n.index) for n in saved], [("parent", 4), ("child", 5)]
        )
