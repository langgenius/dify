"""Exercise the process-local contract with real asyncio tasks and explicit race order."""

import asyncio

import pytest

from dify_agent.runtime.call_delivery import (
    ActionableResult,
    CallActionEvent,
    CallDeliveryChannel,
    CallDeliveryConflictError,
    CallNoLongerActive,
    CallTerminalEvent,
    CallTerminalStatus,
    FeedAccepted,
    InactiveReason,
    ParentAlreadyClosedError,
    ParentClosed,
    ParentCloseReason,
    SupplementMessage,
    TerminalResult,
    WaitTimeout,
)


def test_action_unblocks_only_its_call_and_supplement_continues_the_same_call() -> None:
    async def scenario() -> None:
        channel = CallDeliveryChannel()
        await channel.register_call("A")
        await channel.register_call("B")
        waiting = asyncio.create_task(channel.wait("A", timeout=None))
        await asyncio.sleep(0)
        await channel.finish_call("B", event_id="B-done", status="succeeded", output="B result")
        await asyncio.sleep(0)
        assert not waiting.done()

        await channel.publish_action(
            "A", event_id="A-question", question="Which warehouse?", artifacts=({"file": "quote"},)
        )
        result = await asyncio.wait_for(waiting, timeout=1)
        assert isinstance(result, ActionableResult)
        assert result.terminal is False
        assert result.event.question == "Which warehouse?"
        assert result.event.artifacts == ({"file": "quote"},)
        child_wait = asyncio.create_task(channel.wait_for_feed("A", request_event_id="A-question", timeout=None))
        accepted = await channel.feed("A", message_id="A-reply", content="Shanghai", request_event_id="A-question")
        assert isinstance(accepted, FeedAccepted)
        received = await asyncio.wait_for(child_wait, timeout=1)
        assert isinstance(received, FeedAccepted)
        assert received.message.content == "Shanghai"
        assert isinstance(await channel.wait("A", timeout=0), WaitTimeout)

        await channel.finish_call("A", event_id="A-done", status="succeeded", output="Delivery confirmed")
        terminal = await channel.wait("A", timeout=0)
        assert isinstance(terminal, TerminalResult)
        assert terminal.event.output == "Delivery confirmed"
        assert [event.kind for event in await channel.history("A")] == ["action_request", "supplement", "terminal"]

    asyncio.run(scenario())


def test_duplicate_actions_are_delivered_once_and_first_terminal_wins() -> None:
    async def scenario() -> None:
        channel = CallDeliveryChannel()
        assert await channel.register_call("A")
        assert not await channel.register_call("A")
        assert await channel.publish_action("A", event_id="question", question="Need a date")
        assert not await channel.publish_action("A", event_id="question", question="Need a date")
        with pytest.raises(CallDeliveryConflictError):
            await channel.publish_action("A", event_id="question", question="Different content")
        assert isinstance(await channel.wait("A", timeout=0), ActionableResult)
        assert isinstance(await channel.wait("A", timeout=0), WaitTimeout)
        assert await channel.finish_call("A", event_id="done", status="failed", output="Unavailable")
        assert not await channel.finish_call("A", event_id="done", status="failed", output="Unavailable")
        assert not await channel.finish_call("A", event_id="later-done", status="succeeded")
        with pytest.raises(CallDeliveryConflictError):
            await channel.finish_call("A", event_id="done", status="succeeded")
        terminal = await channel.wait("A", timeout=0)
        assert isinstance(terminal, TerminalResult)
        assert terminal.terminal is True
        assert terminal.event.status == CallTerminalStatus.FAILED
        assert await channel.wait("A", timeout=0) == terminal
        history = await channel.history("A")
        assert len(history) == 2
        assert isinstance(history[-1], CallTerminalEvent)

    asyncio.run(scenario())


def test_terminal_before_selection_preserves_action_and_input_without_delivering_them() -> None:
    async def scenario() -> None:
        channel = CallDeliveryChannel()
        await channel.register_call("A")
        await channel.publish_action("A", event_id="question", question="Need a warehouse")
        await channel.feed("A", message_id="input", content="Shanghai", request_event_id="question")
        await channel.finish_call("A", event_id="done", status="succeeded", output="Already complete")
        assert isinstance(await channel.wait("A", timeout=0), TerminalResult)
        child_input = await channel.wait_for_feed("A", timeout=0)
        assert isinstance(child_input, CallNoLongerActive)
        assert child_input.reason == InactiveReason.CALL_FINISHED
        assert await channel.drain_feeds("A") == ()
        after = await channel.feed("A", message_id="too-late", content="New material")
        assert isinstance(after, CallNoLongerActive)
        assert after.reason == InactiveReason.CALL_FINISHED
        assert len(await channel.history("A")) == 3
        await channel.publish_action("A", event_id="late-question", question="A late question")
        assert len(await channel.history("A")) == 4
        assert isinstance(await channel.wait("A", timeout=0), TerminalResult)

    asyncio.run(scenario())


@pytest.mark.parametrize("reason", list(ParentCloseReason))
def test_parent_close_wakes_for_cleanup_and_leaves_child_terminal_history_independent(
    reason: ParentCloseReason,
) -> None:
    async def scenario() -> None:
        channel = CallDeliveryChannel()
        await channel.register_call("A")
        await channel.publish_action("A", event_id="question", question="Need a date")
        await channel.feed("A", message_id="reply", content="Friday")
        assert await channel.close_parent(reason)
        assert not await channel.close_parent(ParentCloseReason.STOPPED)
        assert await channel.finish_call("A", event_id="done", status="cancelled")
        await channel.publish_action("A", event_id="late-question", question="Late material request")
        result = await channel.wait("A", timeout=0)
        assert isinstance(result, ParentClosed)
        assert result.reason == reason
        assert result.terminal is False
        inactive = await channel.feed("A", message_id="late-input", content="Monday")
        assert isinstance(inactive, CallNoLongerActive)
        expected = (
            InactiveReason.PARENT_FINISHED if reason == ParentCloseReason.FINISHED else InactiveReason.PARENT_STOPPED
        )
        assert inactive.reason == expected
        assert isinstance(await channel.wait_for_feed("A", timeout=0), CallNoLongerActive)
        assert await channel.drain_feeds("A") == ()
        history = await channel.history("A")
        assert [event.kind for event in history] == ["action_request", "supplement", "terminal", "action_request"]
        with pytest.raises(ParentAlreadyClosedError):
            await channel.register_call("B")

    asyncio.run(scenario())


def test_parent_close_releases_waiters_without_waiting_for_the_child_to_finish() -> None:
    async def scenario() -> None:
        channel = CallDeliveryChannel()
        await channel.register_call("A")
        parent_wait = asyncio.create_task(channel.wait("A", timeout=None))
        child_wait = asyncio.create_task(channel.wait_for_feed("A", timeout=None))
        await asyncio.sleep(0)
        await channel.close_parent("stopped")
        assert isinstance(await asyncio.wait_for(parent_wait, timeout=1), ParentClosed)
        assert isinstance(await asyncio.wait_for(child_wait, timeout=1), CallNoLongerActive)
        assert await channel.history("A") == ()
        assert await channel.finish_call("A", event_id="child-ended-later", status="cancelled")

    asyncio.run(scenario())


def test_timeout_does_not_end_call_and_feed_consumers_share_exact_messages() -> None:
    async def scenario() -> None:
        channel = CallDeliveryChannel()
        await channel.register_call("A")
        timeout = await channel.wait("A", timeout=0)
        assert isinstance(timeout, WaitTimeout)
        assert timeout.timeout == 0
        assert timeout.terminal is False
        assert isinstance(await channel.wait_for_feed("A", timeout=0), WaitTimeout)
        await channel.publish_action("A", event_id="one", question="First request")
        await channel.publish_action("A", event_id="two", question="Second request")
        await channel.feed("A", message_id="second", content="For two", request_event_id="two")
        assert isinstance(await channel.wait_for_feed("A", request_event_id="one", timeout=0), WaitTimeout)
        first = await channel.feed("A", message_id="first", content="For one", request_event_id="one")
        assert isinstance(first, FeedAccepted)
        duplicate = await channel.feed("A", message_id="first", content="For one", request_event_id="one")
        assert isinstance(duplicate, FeedAccepted) and duplicate.duplicate
        with pytest.raises(CallDeliveryConflictError):
            await channel.feed("A", message_id="first", content="Changed", request_event_id="one")
        received = await channel.wait_for_feed("A", request_event_id="one", timeout=0)
        assert isinstance(received, FeedAccepted) and received.message.message_id == "first"
        remaining = await channel.drain_feeds("A")
        assert [message.message_id for message in remaining] == ["second"]
        assert await channel.drain_feeds("A") == ()
        assert isinstance(await channel.wait_for_feed("A", timeout=0), WaitTimeout)
        with pytest.raises(ValueError, match="does not name an action"):
            await channel.feed("A", message_id="unknown-reply", content="Bad target", request_event_id="B-request")

    asyncio.run(scenario())


def test_history_and_returned_payloads_cannot_mutate_retained_content() -> None:
    async def scenario() -> None:
        channel = CallDeliveryChannel()
        await channel.register_call("A")
        artifact = {"name": "original.txt"}
        await channel.publish_action("A", event_id="question", question="Need data", artifacts=(artifact,))
        artifact["name"] = "changed outside"
        action = await channel.wait("A", timeout=0)
        assert isinstance(action, ActionableResult)
        returned = action.event.artifacts[0]
        assert isinstance(returned, dict)
        returned["name"] = "changed in returned action"
        content = {"warehouse": "Shanghai"}
        accepted = await channel.feed("A", message_id="input", content=content)
        content["warehouse"] = "changed outside"
        assert isinstance(accepted, FeedAccepted)
        reply = accepted.message.content
        assert isinstance(reply, dict)
        reply["warehouse"] = "changed in returned receipt"
        history = await channel.history("A")
        assert isinstance(history[0], CallActionEvent)
        assert history[0].artifacts == ({"name": "original.txt"},)
        assert isinstance(history[1], SupplementMessage)
        assert history[1].content == {"warehouse": "Shanghai"}

    asyncio.run(scenario())


def test_cancelling_a_wait_does_not_consume_future_input_or_poison_the_channel() -> None:
    async def scenario() -> None:
        channel = CallDeliveryChannel()
        await channel.register_call("A")
        waiting = asyncio.create_task(channel.wait_for_feed("A", timeout=None))
        await asyncio.sleep(0)
        waiting.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiting
        await channel.feed("A", message_id="after-cancel", content="Still active")
        result = await channel.wait_for_feed("A", timeout=0)
        assert isinstance(result, FeedAccepted)
        assert result.message.content == "Still active"

    asyncio.run(scenario())


def test_two_waiters_select_one_action_but_can_both_observe_the_terminal() -> None:
    async def scenario() -> None:
        channel = CallDeliveryChannel()
        await channel.register_call("A")
        waiters = {asyncio.create_task(channel.wait("A", timeout=None)) for _ in range(2)}
        await asyncio.sleep(0)
        await channel.publish_action("A", event_id="question", question="One request")
        done, pending = await asyncio.wait(waiters, timeout=1, return_when=asyncio.FIRST_COMPLETED)
        assert len(done) == len(pending) == 1
        assert isinstance(next(iter(done)).result(), ActionableResult)
        await channel.finish_call("A", event_id="done", status="succeeded")
        assert isinstance(await asyncio.wait_for(next(iter(pending)), timeout=1), TerminalResult)

    asyncio.run(scenario())


@pytest.mark.parametrize("terminal_first", [False, True])
def test_feed_and_terminal_race_has_one_consistent_admission_order(terminal_first: bool) -> None:
    async def scenario() -> None:
        channel = CallDeliveryChannel()
        await channel.register_call("A")
        feed = channel.feed("A", message_id="input", content="New material")
        terminal = channel.finish_call("A", event_id="done", status="succeeded")
        if terminal_first:
            terminal_result, feed_result = await asyncio.gather(terminal, feed)
        else:
            feed_result, terminal_result = await asyncio.gather(feed, terminal)
        assert terminal_result
        history = await channel.history("A")
        if isinstance(feed_result, FeedAccepted):
            assert [event.kind for event in history] == ["supplement", "terminal"]
        else:
            assert isinstance(feed_result, CallNoLongerActive)
            assert [event.kind for event in history] == ["terminal"]
        assert await channel.drain_feeds("A") == ()

    asyncio.run(scenario())


@pytest.mark.parametrize("timeout", [-1.0, float("nan"), float("inf")])
def test_invalid_wait_budgets_fail_before_consuming_an_action(timeout: float) -> None:
    async def scenario() -> None:
        channel = CallDeliveryChannel()
        await channel.register_call("A")
        await channel.publish_action("A", event_id="question", question="Still pending")
        with pytest.raises(ValueError, match="timeout"):
            await channel.wait("A", timeout=timeout)
        with pytest.raises(ValueError, match="timeout"):
            await channel.wait_for_feed("A", timeout=timeout)
        assert isinstance(await channel.wait("A", timeout=0), ActionableResult)

    asyncio.run(scenario())


def test_same_call_id_in_another_parent_is_a_different_channel() -> None:
    async def scenario() -> None:
        first, second = CallDeliveryChannel(), CallDeliveryChannel()
        await first.register_call("A")
        await second.register_call("A")
        await first.publish_action("A", event_id="question", question="Only the first parent")
        assert isinstance(await second.wait("A", timeout=0), WaitTimeout)
        assert await second.history("A") == ()
        assert isinstance(await first.wait("A", timeout=0), ActionableResult)

    asyncio.run(scenario())
