import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from dify_runner_core.file_runtime import (
    HostFileReferenceFactory,
    HostWorkflowFileRuntime,
)
from dify_runner_core.host_chat import HostChat, HostMemory, _extract_json_object
from dify_runner_worker import __main__ as supervisor
from dify_runner_worker.job import DEFAULT_MAX_RUNS


class HostBoundaryTest(unittest.TestCase):
    def test_failed_replacement_preserves_healthy_sibling(self):
        for failure in ("eof", "timeout"):
            with self.subTest(failure=failure):
                ctx = Mock()
                healthy, retired, broken, replacement = [
                    Mock(sentinel=i) for i in range(4)
                ]
                ctx.Process.side_effect = [healthy, retired, broken, replacement]
                readers = [MagicMock() for _ in range(4)]
                for reader in readers:
                    reader.recv_bytes.return_value = b"ready"
                readers[2].recv_bytes.side_effect = EOFError
                ctx.Pipe.side_effect = [(reader, Mock()) for reader in readers]
                waits = [
                    [readers[0]],
                    [readers[1]],
                    [retired.sentinel],
                    [readers[2]] if failure == "eof" else [],
                    [],
                    [readers[3]],
                    [supervisor.sys.stdin],
                ]
                with (
                    patch.object(supervisor, "mp") as mp,
                    patch.object(supervisor, "socket"),
                    patch.object(supervisor, "wait", side_effect=waits),
                    patch("builtins.print"),
                ):
                    mp.get_context.return_value = ctx
                    supervisor.supervise("unused", 2, 0)
                broken.kill.assert_called_once()
                retired.kill.assert_not_called()
                replacement.start.assert_called_once()
                # The healthy sibling is only killed by final shutdown.
                healthy.kill.assert_called_once()
                healthy.join.assert_called_once()

    def test_file_mapping_does_not_grant_access(self):
        runtime = HostWorkflowFileRuntime()
        HostFileReferenceFactory(runtime).build_from_mapping(
            mapping={
                "transfer_method": "tool_file",
                "tool_file_id": "untrusted",
                "url": "https://example.org/file.txt",
                "filename": "file.txt",
            }
        )
        self.assertFalse(runtime.known_files)
        self.assertEqual(DEFAULT_MAX_RUNS, 1)

    def test_history_keeps_longest_suffix_with_bounded_token_calls(self):
        count = Mock(side_effect=len)
        memory = HostMemory(
            conversation_id="chat",
            initial_history=[
                rt.ChatMessage(query=str(i), answer="a") for i in range(64)
            ],
            token_counter=count,
        )
        kept = memory.get_history_prompt_messages(max_token_limit=7)
        self.assertEqual(len(kept), 6)
        self.assertEqual(kept[0].content, "61")
        self.assertLessEqual(count.call_count, 7)

    def test_model_parameters_and_reasoning(self):
        model = SimpleNamespace(
            name="model",
            provider="provider",
            mode="chat",
            completion_params={"temperature": "{{#s.temp#}}", "stop": ["end"]},
        )
        chat = HostChat(model, "node", Mock())
        self.assertEqual(chat.parameters, {"temperature": "{{#s.temp#}}"})
        self.assertEqual(chat.stop, ["end"])
        self.assertIn("stop", model.completion_params)
        self.assertEqual(
            _extract_json_object('<think>reason</think>\n```json\n{"a":1}\n```'),
            {"a": 1},
        )
