"""What every app folder endpoint shares: the upload, the zip answer, and the errors."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from io import BytesIO
from typing import Final

from flask import Response, send_file
from werkzeug.exceptions import NotFound

from configs import dify_config
from controllers.common.errors import ForbiddenError
from controllers.openapi._archive import FolderUpload
from controllers.openapi._errors import (
    AppFolderInvalid,
    AppFolderNotExportable,
    AppFolderTooLarge,
    DraftChanged,
    DraftNotFound,
    ErrorDetail,
    OpenApiErrorCode,
)
from controllers.openapi._models import AppFolderPayload
from services.app.console_service import ConsoleAppNotFoundError
from services.app.package_folder_service import FolderExport, FolderNotExportableError
from services.errors.app import DraftChangedError, WorkflowNotFoundError
from services.errors.base import NoPermissionError

_FOLDER_MEDIA_TYPE: Final = "application/zip"

APP_FOLDER: Final = FolderUpload(
    payload=AppFolderPayload,
    noun="app folder",
    max_entries=lambda: dify_config.AGENT_PACKAGE_MAX_ENTRIES,
    max_bytes=lambda: dify_config.AGENT_PACKAGE_MAX_BYTES,
    invalid=AppFolderInvalid,
    too_large=AppFolderTooLarge,
)


@contextmanager
def app_folder_errors() -> Generator[None]:
    """Answer what a folder's export, check and import raise."""
    try:
        yield
    except ConsoleAppNotFoundError as error:
        raise NotFound(str(error)) from error
    except WorkflowNotFoundError as error:
        raise DraftNotFound() from error
    except NoPermissionError as error:
        raise ForbiddenError(str(error)) from error
    except DraftChangedError as error:
        raise DraftChanged() from error
    except FolderNotExportableError as error:
        raise AppFolderNotExportable(
            details=[
                ErrorDetail(type=OpenApiErrorCode.APP_FOLDER_NOT_EXPORTABLE, loc=[problem.path], msg=problem.message)
                for problem in error.problems
            ]
        ) from error


def send_folder(exported: FolderExport) -> Response:
    return send_file(
        BytesIO(exported.content),
        mimetype=_FOLDER_MEDIA_TYPE,
        as_attachment=True,
        download_name=exported.filename,
    )
