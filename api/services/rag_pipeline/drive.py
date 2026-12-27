"""Expand selected folders with the credentials of that selection."""

import json
from collections.abc import Mapping
from typing import Any

from core.datasource.datasource_manager import DatasourceManager
from core.datasource.entities.datasource_entities import DatasourceProviderType, OnlineDriveBrowseFilesRequest
from core.datasource.online_drive.online_drive_plugin import OnlineDriveDatasourcePlugin
from services.data_source.credential_gateway import ActorAwareDatasourceCredentialGateway


def open_drive_runtime(
    *,
    workspace_id: str,
    actor_id: str | None,
    provider: str,
    plugin_id: str,
    datasource_name: str,
    credential_id: str | None,
    credentials: ActorAwareDatasourceCredentialGateway,
) -> OnlineDriveDatasourcePlugin:
    """Open a drive runtime for one authorized selection. A missing credential denotes an anonymous selection."""
    runtime = DatasourceManager.get_datasource_runtime(
        provider_id=f"{plugin_id}/{provider}",
        datasource_name=datasource_name,
        tenant_id=workspace_id,
        datasource_type=DatasourceProviderType.ONLINE_DRIVE,
    )
    if not isinstance(runtime, OnlineDriveDatasourcePlugin):
        raise ValueError("Expected an online drive datasource")
    runtime.runtime.credentials = (
        credentials.resolve(
            workspace_id=workspace_id,
            actor_id=actor_id,
            credential_id=credential_id,
            provider=provider,
            plugin_id=plugin_id,
        )
        if credential_id
        else {}
    )
    return runtime


def get_files_in_folder(
    datasource_runtime: OnlineDriveDatasourcePlugin,
    prefix: str,
    bucket: str | None,
    user_id: str,
    all_files: list,
    datasource_info: Mapping[str, Any],
    next_page_parameters: dict[str, Any] | None = None,
    _visited_folder_ids: set[str] | None = None,
):
    """
    Get files in a folder.

    Recursively lists all files inside the given folder prefix.
    ``_visited_folder_ids`` tracks folders already expanded so that a
    self-referencing folder (where the API returns the folder as its own
    child) cannot cause infinite recursion.
    """
    if _visited_folder_ids is None:
        _visited_folder_ids = set()

    # Guard: skip folders we have already expanded to prevent infinite
    # recursion from self-referencing folder entries in the API response.
    if prefix in _visited_folder_ids:
        return
    _visited_folder_ids.add(prefix)

    seen_cursors: set[str] = set()
    while True:
        result_generator = datasource_runtime.online_drive_browse_files(
            user_id=user_id,
            request=OnlineDriveBrowseFilesRequest(
                bucket=bucket,
                prefix=prefix,
                max_keys=20,
                next_page_parameters=next_page_parameters,
            ),
            provider_type=datasource_runtime.datasource_provider_type(),
        )
        is_truncated = False
        page_has_files = False
        for result in result_generator:
            for files in result.result:
                page_has_files = page_has_files or bool(files.files)
                for file in files.files:
                    if file.type == "folder":
                        if file.id in _visited_folder_ids:
                            continue
                        get_files_in_folder(
                            datasource_runtime,
                            file.id,
                            bucket,
                            user_id,
                            all_files,
                            datasource_info,
                            None,
                            _visited_folder_ids,
                        )
                    else:
                        all_files.append(
                            {
                                "id": file.id,
                                "name": file.name,
                                "bucket": bucket,
                                "credential_id": datasource_info.get("credential_id"),
                            }
                        )
                is_truncated = files.is_truncated
                next_page_parameters = files.next_page_parameters
        # An empty page can still carry a continuation cursor (Microsoft
        # Graph allows zero-result pages), so only the truncation flag and
        # the cursor checks below decide whether to fetch another page.
        if not is_truncated:
            return
        cursor = json.dumps(next_page_parameters, sort_keys=True)
        if not next_page_parameters or cursor in seen_cursors:
            # Keep the pre-existing quiet finish for an empty page that
            # cannot advance; a page with files and a broken cursor would
            # silently drop the rest of the folder, so that still raises.
            if not page_has_files:
                return
            raise ValueError("Drive provider returned a repeated or missing page cursor")
        seen_cursors.add(cursor)
