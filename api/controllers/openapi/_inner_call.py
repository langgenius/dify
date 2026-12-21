"""What a one-shot call tells the inner request it runs an operation with.

The mark travels in the inner request's WSGI environ. An outside request fills only ``HTTP_`` keys and the ones the
server sets itself, so it can never carry one.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from flask import has_request_context, request
from werkzeug.datastructures import FileStorage

from constants import INNER_CALL_KEY

type ArrivedFile = FileStorage | dict[str, FileStorage]


class CallStep(StrEnum):
    """What a request does with its operation, as the audit line says it. Only ``RAN`` runs it; the others stop after
    the checks that decide access."""

    CHECKED = "checked"
    RAN = "ran"
    ANSWERED_AGAIN = "answered_again"


@dataclass
class HeldFiles:
    """The files one command sent, by part name, and the slot held for them."""

    free_slot: Callable[[], None]
    files: Mapping[str, ArrivedFile] = field(default_factory=dict)
    _freed: bool = False

    def let_go(self) -> None:
        """Postcondition: the files are closed and the slot is free; a second call does nothing."""
        if self._freed:
            return
        self._freed = True
        try:
            for arrived in self.files.values():
                for part in arrived.values() if isinstance(arrived, dict) else (arrived,):
                    part.close()
        finally:
            self.free_slot()


@dataclass(frozen=True, slots=True, kw_only=True)
class InnerCall:
    step: CallStep
    held: HeldFiles | None = None


def current_inner_call() -> InnerCall | None:
    """Postcondition: the mark of the current request, None for a request that is not a one-shot call's."""
    if not has_request_context():
        return None
    return request.environ.get(INNER_CALL_KEY)


def current_step() -> CallStep:
    inner = current_inner_call()
    return CallStep.RAN if inner is None else inner.step


def let_go_of_call_files() -> None:
    """Close the files this one-shot call brought and free its slot, before its answer is read.

    Precondition: the operation's handler has used its file inputs.
    """
    inner = current_inner_call()
    if inner is None:
        return
    if inner.held is None:
        return
    inner.held.let_go()
