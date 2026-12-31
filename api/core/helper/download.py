from typing import Any

import httpx


def download_with_size_limit(url: str, max_download_size: int, **kwargs: Any) -> bytes:
    from core.file import remote_fetcher
    from core.helper.ssrf_proxy import MaxRetriesExceededError

    try:
        # Stream the body so the size limit below bounds memory use. The
        # default buffered request would load the entire response before
        # the limit is ever checked, however large it is.
        kwargs["stream_response"] = True
        response = remote_fetcher.make_request("GET", url, follow_redirects=True, **kwargs)
    except MaxRetriesExceededError as e:
        if e.status_code is None:
            # No response was ever received: keep the transport error as is
            # instead of inventing a status code.
            raise
        # Retries ran out on an explicit error response. Report it through the
        # same message as the non-retried path so the controller mapping shows
        # the upstream status.
        raise ValueError(f"Failed to download file: HTTP {e.status_code}") from e
    try:
        if response.status_code == 404:
            raise ValueError("file not found")
        if response.status_code >= 400:
            # The body of a 4xx/5xx response is an error page, not the requested
            # file. Returning it would hand callers an error document as content.
            raise ValueError(f"Failed to download file: HTTP {response.status_code}")
        total_size = 0
        chunks = []
        try:
            for chunk in response.iter_bytes():
                total_size += len(chunk)
                if total_size > max_download_size:
                    raise ValueError("Max file size reached")
                chunks.append(chunk)
        except httpx.RequestError as e:
            # A transport failure mid-stream (connection reset, read timeout,
            # incomplete body) is a download failure like any other: surface
            # it as ValueError so callers' existing mapping applies instead
            # of leaking a raw httpx exception.
            raise ValueError(f"Failed to download file: {e}") from e
        return b"".join(chunks)
    finally:
        # A streaming response holds its connection until closed, including
        # on the error and size-limit paths above.
        response.close()
