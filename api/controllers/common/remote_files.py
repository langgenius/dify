from controllers.common import errors as http_errors
from services import remote_file_service


def fetch_remote_file_info(
    service: remote_file_service.RemoteFileService, *, url: str, missing_length: int
) -> dict[str, str | int]:
    """Fetch the file type and length for a decoded URL.

    Use the caller's missing_length only when the service returns None for the length.
    Translate known service failures to HTTP errors without exposing upstream details.
    """
    try:
        file_info = service.fetch_info(url=url)
    except remote_file_service.RemoteFileInvalidUrlError as error:
        raise http_errors.RemoteFileInvalidUrlError from error
    except remote_file_service.RemoteFileUrlBlockedError as error:
        raise http_errors.RemoteFileUrlBlockedError from error
    except remote_file_service.RemoteFileNotFoundError as error:
        raise http_errors.RemoteFileNotFoundError from error
    except remote_file_service.RemoteFileAccessDeniedError as error:
        raise http_errors.RemoteFileAccessDeniedError from error
    except remote_file_service.RemoteFileUnavailableError as error:
        raise http_errors.RemoteFileUnavailableError from error
    except remote_file_service.RemoteFileInvalidResponseError as error:
        raise http_errors.RemoteFileInvalidResponseError from error

    return {
        "file_type": file_info.content_type,
        "file_length": file_info.content_length if file_info.content_length is not None else missing_length,
    }
