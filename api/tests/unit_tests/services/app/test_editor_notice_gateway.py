from collections.abc import Mapping

from services.app.editor_notice_gateway import EditorNoticeGateway


def test_the_pages_of_the_app_are_told() -> None:
    sent: list[tuple[str, object, str]] = []

    def emit(event: str, data: Mapping[str, object], *, room: str) -> None:
        sent.append((event, data["type"], room))

    EditorNoticeGateway(emit=emit).draft_imported("app-1")

    assert sent == [("collaboration_update", "vars_and_features_update", "app-1")]


def test_a_message_that_cannot_be_sent_does_not_fail_the_import() -> None:
    def emit(event: str, data: Mapping[str, object], *, room: str) -> None:
        raise ConnectionError(event, data, room)

    EditorNoticeGateway(emit=emit).draft_imported("app-1")
