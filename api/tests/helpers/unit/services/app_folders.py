"""The app folder functions on a folder's files, which is how tests write a folder and look at one."""

from collections.abc import Mapping

from domain.app_folder import agents, comparison
from domain.app_folder.agent_job import with_settings_in_job
from domain.app_folder.document import FolderProblem, JsonMapping
from domain.app_folder.graph import prepare_graph
from services.agent.editing_view import unconnected_settings
from services.app import package_folder
from services.app.package_folder import Folder, PackedFolder, folder_files, read_folder
from services.app.package_folder_issues import edit_issues
from services.workflow.step_schema import NodeStepSchema


def app_document(files: Folder) -> JsonMapping:
    return read_folder(files).app


def package_of_folder(files: Folder) -> PackedFolder:
    return package_folder.package_of_folder(read_folder(files))


def folder_of_package(package: bytes, *, like: Folder | None = None) -> dict[str, bytes]:
    sent = None if like is None else read_folder(like)
    return folder_files(package_folder.folder_of_package(package, like=sent))


def unpacked_folder(package: bytes) -> dict[str, bytes]:
    return folder_files(package_folder.unpacked_folder(package))


def complete_folder(sent: Folder, current: Folder) -> dict[str, bytes]:
    folder, shown = read_folder(sent), read_folder(current)
    prepared = prepare_graph(folder.graph, shown=shown.graph, schema=NodeStepSchema(), saved_keys={})
    return folder_files(folder.with_graph(prepared.completed({})))


def with_complete_jobs(files: Folder) -> dict[str, bytes]:
    outputs_read = NodeStepSchema().outputs_read
    return folder_files(read_folder(files).with_step_data(lambda _id, data: with_settings_in_job(data, outputs_read)))


def with_hidden_agent_settings(sent: Folder, saved: Folder) -> dict[str, bytes]:
    return folder_files(package_folder.with_hidden_agent_settings(read_folder(sent), read_folder(saved)))


def unconnected_agent_settings(files: Folder, saved: Folder) -> Mapping[str, list[str]]:
    return agents.unconnected_agent_settings(read_folder(files), read_folder(saved), unconnected_settings)


def folder_changes(before: Folder, after: Folder) -> list[comparison.FolderChange]:
    return comparison.folder_changes(read_folder(before), read_folder(after))


def edit_problems(current: Folder, sent: Folder) -> list[FolderProblem]:
    issues = edit_issues(read_folder(current), read_folder(sent))
    return [FolderProblem(issue.path or "", issue.message) for issue in issues]


def with_kept_settings(sent: Folder, current: Folder) -> dict[str, bytes]:
    return folder_files(read_folder(sent).with_kept_settings(read_folder(current)))
