"""POST /openapi/v1/one-shot-calls/<id>: run one operation that was prepared over MCP, with the files it needs.

Not an operation: it is not in the catalog and takes no login. The secret in its header opens the call, which holds the
login of whoever prepared it. The operation then runs through its own route and guard.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Mapping, Sequence
from functools import partial
from http import HTTPStatus
from io import BytesIO
from posixpath import basename
from typing import Final

from flask import Response, after_this_request, request, url_for
from flask_restx import Resource
from redis.exceptions import RedisError
from werkzeug.datastructures import FileStorage
from werkzeug.exceptions import NotFound, RequestEntityTooLarge
from werkzeug.wrappers import Response as RawResponse

from configs import dify_config
from constants import BYTES_PER_MIB, HEADER_NAME_ONE_SHOT_SECRET
from controllers.openapi import openapi_ns
from controllers.openapi._catalog import current_catalog, op_registry
from controllers.openapi._contract import FileLimits, file_limits_of, multipart_header_allowance
from controllers.openapi._errors import (
    OneShotCallFilesDiffer,
    OneShotCallGone,
    OneShotCallOutdated,
    OneShotCallUnfinished,
    RequestOverRouteLimits,
    TransfersBusy,
    UploadArchiveInvalid,
)
from controllers.openapi._inner_call import ArrivedFile, CallStep, HeldFiles, InnerCall
from controllers.openapi._mcp_call import OpCall, open_op
from controllers.openapi._shell_command import FILE_CONTENT_TYPE
from controllers.openapi.auth.spec import Kind
from extensions.ext_application_services import application_services
from libs.archive_reader import read_archive
from libs.archive_writer import (
    ArchiveEntry,
    ArchiveError,
    ArchiveLimits,
    ArchiveOptions,
    StrictPathPolicy,
    chunks_of,
    is_os_junk,
    read_entries,
)
from services.one_shot_call import (
    BUSY_RETRY_AFTER,
    CallGoneError,
    CallPart,
    CallState,
    CallTakenError,
    KeptAnswer,
    OpenedCall,
    PlannedCall,
)

logger = logging.getLogger(__name__)

ONE_SHOT_CALL_ENDPOINT: Final = "openapi_one_shot_call"
_PASSED_HEADERS: Final = ("Content-Type", "Content-Length", "Retry-After", "WWW-Authenticate")


def one_shot_call_url(call_id: str) -> str:
    """Precondition: inside a request to this blueprint. Postcondition: the call's public address, on the host MCP
    clients sign in to: behind a proxy that ends HTTPS, the request itself looks like plain HTTP."""
    urls = application_services().authorization_server.urls.for_request(request.host_url)
    return urls.resource_url(url_for(f".{ONE_SHOT_CALL_ENDPOINT}", call_id=call_id))


@openapi_ns.route("/one-shot-calls/<string:call_id>", endpoint=ONE_SHOT_CALL_ENDPOINT)
class OneShotCallApi(Resource):
    @openapi_ns.doc(False)
    def post(self, call_id: str):
        """Precondition: the call's secret in ``X-Dify-One-Shot-Secret`` and its files as the form parts it names.

        Postcondition: the operation's own answer. A call that changes something runs at most once, and the same
        request again gets the same answer. Refusals use nothing up: 404 unknown, expired, used or wrong secret, 409
        started but not finished here, 412 made before the server changed, 413 and 400 for the files, 429 when the
        process already moves as many files as it may.
        """
        if not dify_config.OPENAPI_MCP_ENABLED:
            raise NotFound()
        return _answered(call_id, request.headers.get(HEADER_NAME_ONE_SHOT_SECRET, ""))


def _answered(call_id: str, secret: str) -> Response:
    """Postcondition: the answer for the state the call is in now."""
    try:
        opened = application_services().one_shot_calls.open(call_id, secret)
    except CallGoneError as error:
        raise OneShotCallGone() from error
    return _ANSWERS[opened.record.state](opened)


def _run(opened: OpenedCall) -> Response:
    """Precondition: ``opened`` is unused. Postcondition: it ran here, or it was refused and is still unused."""
    call = opened.record.call
    if _is_outdated(call):
        raise OneShotCallOutdated()
    held = _hold_slot()
    held.files = _arrived_files(call)
    calls = application_services().one_shot_calls
    try:
        running = calls.claim(opened)
    except CallTakenError:
        # It expired, or another request moved it on, while the files arrived. A call never becomes unused again.
        return _answered(opened.id, opened.secret)
    answer = open_op(_op_call(call, InnerCall(step=CallStep.RAN, held=held)))
    if not call.changes:
        return _passed_on(answer, call)
    return _kept(running, answer)


def _is_outdated(call: PlannedCall) -> bool:
    _, catalog = current_catalog()
    return call.catalog != catalog


def _unfinished(opened: OpenedCall) -> Response:
    raise OneShotCallUnfinished()


def _answer_again(opened: OpenedCall) -> Response:
    """Postcondition: the kept answer, once the login and its access have been checked again."""
    call = opened.record.call
    if _is_outdated(call):
        raise OneShotCallOutdated(
            "This command ran before, and the server changed since, so its answer cannot be given again. "
            "Look at the current state."
        )
    answer = opened.record.answer
    assert answer is not None, "a finished call always keeps its answer"
    admitted = open_op(_op_call(call, InnerCall(step=CallStep.ANSWERED_AGAIN)))
    if admitted.status_code >= HTTPStatus.BAD_REQUEST:
        return _passed_on(admitted, call)
    admitted.close()
    return _json_response(answer)


_ANSWERS: Final = {
    CallState.UNUSED: _run,
    CallState.RUNNING: _unfinished,
    CallState.FINISHED: _answer_again,
}


def _op_call(call: PlannedCall, inner: InnerCall) -> OpCall:
    return OpCall(op=call.op, input=call.input, authorization=call.authorization, trace_id=call.trace_id, inner=inner)


def _kept(running: OpenedCall, answer: RawResponse) -> Response:
    """Postcondition: the answer, read whole and kept for the same command run again. The operation has run, so a
    store that is down now loses only the kept copy."""
    body = answer.get_json(silent=True) if answer.is_json else None
    response = _passed_on(answer, running.record.call)
    response.get_data()
    try:
        application_services().one_shot_calls.finish(running, KeptAnswer(status=answer.status_code, body=body))
    except RedisError:
        logger.exception("The answer of a one-shot call could not be kept")
    return response


def _json_response(answer: KeptAnswer) -> Response:
    return Response(json.dumps(answer.body), status=answer.status, mimetype="application/json")


def _passed_on(answer: RawResponse, call: PlannedCall) -> Response:
    """Postcondition: ``answer`` sent on in pieces and closed at the end. A file goes out as ``FILE_CONTENT_TYPE``, by
    which the command knows it from anything else."""
    headers = {name: answer.headers[name] for name in _PASSED_HEADERS if name in answer.headers}
    if op_registry()[call.op].entry["kind"] == Kind.FILE and answer.status_code == HTTPStatus.OK:
        headers["Content-Type"] = FILE_CONTENT_TYPE
    response = Response(answer.iter_encoded(), status=answer.status_code, headers=headers)
    response.call_on_close(partial(_close, answer))
    return response


def _close(answer: RawResponse) -> None:
    """Postcondition: ``answer`` is closed. A failure is logged, not raised: it would keep the callbacks after this one,
    which free the slot, from running."""
    try:
        answer.close()
    except Exception:
        logger.exception("The answer behind a one-shot call could not be closed")


def _hold_slot() -> HeldFiles:
    """Postcondition: this request holds a slot until its response closes or the operation lets go of its files."""
    calls = application_services().one_shot_calls
    if not calls.take_slot():
        raise TransfersBusy(retry_after_seconds=int(BUSY_RETRY_AFTER.total_seconds()))
    held = HeldFiles(free_slot=calls.free_slot)

    @after_this_request
    def free_on_close(response: Response) -> Response:
        response.call_on_close(held.let_go)
        return response

    return held


def _arrived_files(call: PlannedCall) -> dict[str, ArrivedFile]:
    """Postcondition: exactly the files the call was made for, by part name, each read from its start. Raises before
    anything is used up."""
    limits = file_limits_of(op_registry()[call.op].spec)
    sent = _sent_parts(call.parts, limits)
    for part in call.parts:
        if part.sha256 is not None and _digest(sent[part.name]) != part.sha256:
            raise OneShotCallFilesDiffer(
                f"{part.field}: this file is not the one the sha256 was made from. Send that one, or call again with "
                "the new sha256."
            )
    return {part.name: _arrived_file(part, sent[part.name], limits.folder) for part in call.parts}


def _sent_parts(parts: Sequence[CallPart], limits: FileLimits) -> Mapping[str, FileStorage]:
    request.max_content_length = limits.max_bytes + multipart_header_allowance(len(parts) + 1)
    request.max_form_parts = len(parts)
    try:
        files, fields = request.files, request.form
    except RequestEntityTooLarge as error:
        raise RequestOverRouteLimits(
            f"Nothing ran: this command sends at most {len(parts)} files and {limits.max_bytes / BYTES_PER_MIB:g} MiB."
        ) from error
    if fields:
        raise OneShotCallFilesDiffer()
    if sorted(name for name, _ in files.items(multi=True)) != sorted(part.name for part in parts):
        raise OneShotCallFilesDiffer()
    return files


def _digest(file: FileStorage) -> str:
    digest = hashlib.sha256()
    for chunk in iter(partial(file.stream.read, BYTES_PER_MIB), b""):
        digest.update(chunk)
    file.stream.seek(0)
    return digest.hexdigest()


def _arrived_file(part: CallPart, sent: FileStorage, folder: ArchiveLimits | None) -> ArrivedFile:
    if not part.folder:
        return FileStorage(stream=sent.stream, filename=part.file_name, content_type=part.mime_type)
    assert folder is not None, "a folder is only planned for an operation that takes one"
    try:
        entries = [
            ArchiveEntry(member.path, chunks_of(BytesIO(member.content)))
            for member in read_archive(sent.stream.read(), folder)
            if not is_os_junk(member.path)
        ]
        files = read_entries(entries, ArchiveOptions(StrictPathPolicy(), folder))
    except ArchiveError as error:
        raise UploadArchiveInvalid(f"{part.field}: the folder's zip cannot be used: {error}.") from error
    return {
        path: FileStorage(stream=BytesIO(content), filename=basename(path), content_type=FILE_CONTENT_TYPE)
        for path, content in files.items()
    }
