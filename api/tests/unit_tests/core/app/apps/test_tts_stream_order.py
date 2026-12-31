"""Automatic TTS audio must reach the client before the event that closes its stream."""

import json
import queue
from collections.abc import Callable, Generator
from typing import override

import pytest

from core.app.apps.advanced_chat import generate_task_pipeline as advanced_chat_module
from core.app.apps.streaming_utils import stream_topic_events
from core.app.apps.workflow import generate_task_pipeline as workflow_module
from core.app.entities.task_entities import (
    ErrorStreamResponse,
    PingStreamResponse,
    StreamEvent,
    StreamResponse,
    WorkflowFinishStreamResponse,
    WorkflowPauseStreamResponse,
)
from core.base.tts.app_generator_tts_publisher import AudioTrunk
from graphon.enums import WorkflowExecutionStatus
from tests.unit_tests.core.app.apps.advanced_chat.test_generate_task_pipeline import (
    _make_pipeline as make_advanced_chat_pipeline,
)
from tests.unit_tests.core.app.apps.test_streaming_utils import FakeTopic
from tests.unit_tests.core.app.apps.workflow.test_generate_task_pipeline import _make_pipeline as make_workflow_pipeline

AUDIO = StreamEvent.TTS_MESSAGE
AUDIO_END = StreamEvent.TTS_MESSAGE_END
FINISHED = StreamEvent.WORKFLOW_FINISHED
PAUSED = StreamEvent.WORKFLOW_PAUSED


def _finished(status: WorkflowExecutionStatus) -> WorkflowFinishStreamResponse:
    return WorkflowFinishStreamResponse(
        task_id="task",
        workflow_run_id="run-id",
        data=WorkflowFinishStreamResponse.Data(
            id="run-id",
            workflow_id="workflow-id",
            status=status,
            outputs={},
            error=None,
            elapsed_time=0.1,
            total_tokens=0,
            total_steps=0,
            created_at=1,
            finished_at=2,
        ),
    )


def _paused() -> WorkflowPauseStreamResponse:
    return WorkflowPauseStreamResponse(
        task_id="task",
        workflow_run_id="run-id",
        data=WorkflowPauseStreamResponse.Data(
            workflow_run_id="run-id",
            status=WorkflowExecutionStatus.PAUSED,
            created_at=1,
            elapsed_time=0.1,
            total_tokens=0,
            total_steps=0,
        ),
    )


class _TrailingAudioPublisher:
    """Publisher whose audio is only ready once the run's text is complete.

    Like the real one, it reports nothing more after it is cancelled; a read then would block forever.
    """

    def __init__(self, terminal: AudioTrunk) -> None:
        self._terminal = terminal
        self._trunks: queue.Queue[AudioTrunk] = queue.Queue()
        self.cancelled = False

    def publish(self, message: object) -> None:
        assert message is None
        for trunk in (AudioTrunk("responding", "one"), AudioTrunk("responding", "two"), self._terminal):
            self._trunks.put(trunk)

    def check_and_get_audio(self, *, block: bool = False) -> AudioTrunk | None:
        if block:
            assert not self.cancelled
            return self._trunks.get_nowait()
        return None

    def cancel(self) -> None:
        self.cancelled = True


type RunStream = Callable[..., list[StreamResponse]]


@pytest.fixture(params=["workflow", "advanced-chat"])
def run_stream(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> RunStream:
    """Run one app mode's stream wrapper over scripted responses with auto-play TTS enabled."""
    if request.param == "workflow":
        module, pipeline = workflow_module, make_workflow_pipeline()
    else:
        module, pipeline = advanced_chat_module, make_advanced_chat_pipeline()
    pipeline._base_task_pipeline.stream = True
    pipeline._workflow_features_dict = {"text_to_speech": {"enabled": True, "autoPlay": "enabled"}}

    def run(source: Generator[StreamResponse], terminal: AudioTrunk | None = None) -> list[StreamResponse]:
        publisher = _TrailingAudioPublisher(terminal or AudioTrunk("finish", ""))
        monkeypatch.setattr(module, "AppGeneratorTTSPublisher", lambda *_args: publisher)
        monkeypatch.setattr(pipeline, "_process_stream_response", lambda **_kwargs: source)
        responses = list(pipeline._wrapper_process_stream_response())
        assert publisher.cancelled
        return responses

    return run


def _events(responses: list[StreamResponse]) -> list[StreamEvent]:
    return [response.event for response in responses]


@pytest.mark.parametrize(
    ("closing", "closing_event"),
    [
        pytest.param(_finished(WorkflowExecutionStatus.SUCCEEDED), FINISHED, id="succeeded"),
        pytest.param(_finished(WorkflowExecutionStatus.PARTIAL_SUCCEEDED), FINISHED, id="partial-succeeded"),
        pytest.param(_paused(), PAUSED, id="paused"),
    ],
)
# spec: webapp-runtime-and-conversations/automatic-speech-is-complete-before-the-run-closes
def test_client_receives_all_audio_before_its_stream_closes(
    run_stream: RunStream, closing: StreamResponse, closing_event: StreamEvent
) -> None:
    topic = FakeTopic()
    subscription = topic.subscribe()
    for response in run_stream(iter([PingStreamResponse(task_id="task"), closing])):
        topic.publish(json.dumps({"event": response.event.value}).encode())

    received = list(stream_topic_events(subscription=subscription, idle_timeout=1.0))

    assert [event["event"] for event in received if isinstance(event, dict)] == [
        StreamEvent.PING,
        AUDIO,
        AUDIO,
        AUDIO_END,
        closing_event,
    ]


def test_pause_is_persisted_before_waiting_for_audio(run_stream: RunStream) -> None:
    order: list[str] = []

    def source() -> Generator[StreamResponse]:
        yield _paused()
        order.append("persisted")

    class _Trunk(AudioTrunk):
        @property
        @override
        def status(self) -> str:
            order.append("audio")
            return "finish"

        @status.setter
        @override
        def status(self, value: str) -> None:
            assert value == "finish"

    run_stream(source(), _Trunk("finish", ""))

    assert order[0] == "persisted"
    assert "audio" in order


@pytest.mark.parametrize("status", [WorkflowExecutionStatus.FAILED, WorkflowExecutionStatus.STOPPED])
def test_interrupted_run_closes_without_waiting_for_audio(
    run_stream: RunStream, status: WorkflowExecutionStatus
) -> None:
    assert _events(run_stream(iter([_finished(status)]))) == [AUDIO_END, FINISHED]


def test_error_after_a_failed_run_keeps_the_run_result(run_stream: RunStream) -> None:
    error = ErrorStreamResponse(task_id="task", err=ValueError("boom"))

    responses = run_stream(iter([_finished(WorkflowExecutionStatus.FAILED), error]))

    assert _events(responses) == [AUDIO_END, FINISHED, StreamEvent.ERROR]


def test_audio_failure_does_not_lose_the_run_result(run_stream: RunStream) -> None:
    failure = ValueError("voice unavailable")

    responses = run_stream(iter([_finished(WorkflowExecutionStatus.SUCCEEDED)]), AudioTrunk("error", "", error=failure))

    assert _events(responses) == [AUDIO, AUDIO, AUDIO_END, FINISHED, StreamEvent.ERROR]
