from collections.abc import Callable
from urllib.parse import parse_qs, urlsplit

import pytest

from core.app.file_access import DatabaseFileAccessController
from core.app.workflow.file_runtime import DifyWorkflowFileRuntime
from services.files.signature import sign_upload_file_uri, sign_upload_file_url


@pytest.mark.parametrize("as_attachment", [True, False])
def test_upload_reference_is_accepted_by_the_preview_runtime(
    config_overrides: Callable[..., None], as_attachment: bool
) -> None:
    config_overrides(SECRET_KEY="preview-secret", FILES_URL="https://files.example")
    uri = urlsplit(sign_upload_file_uri(upload_file_id="file-1", as_attachment=as_attachment))
    url = urlsplit(sign_upload_file_url(upload_file_id="file-1"))
    runtime = DifyWorkflowFileRuntime(file_access_controller=DatabaseFileAccessController())

    assert uri.netloc == ""
    assert url.netloc == "files.example"
    assert uri.path == url.path == "/files/file-1/file-preview"
    for target in (uri, url):
        query = parse_qs(target.query)
        assert runtime.verify_preview_signature(
            preview_kind="file",
            file_id="file-1",
            timestamp=query["timestamp"][0],
            nonce=query["nonce"][0],
            sign=query["sign"][0],
        )
    assert parse_qs(uri.query).get("as_attachment") == (["true"] if as_attachment else None)
    assert "as_attachment" not in parse_qs(url.query)
