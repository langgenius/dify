from collections.abc import Mapping, Sequence

from graphon.entities.pause_reason import HitlRequired  # pyrefly: ignore[deprecated] - Legacy HITL remains supported.


class SessionBinding:
    """Translate between graphon session ids and Dify form ids.

    Existing v1 session ids remain unchanged. V2 ids carry their form version
    so consumers do not have to infer ownership from node state or database lookups.
    """

    _V2_PREFIX = "hitlv2:"

    def issue_session_id_for_form(self, node_version: str, form_id: str) -> str:
        match node_version:
            case "1":
                return form_id
            case "2":
                return f"{self._V2_PREFIX}{form_id}"
            case _:
                raise ValueError(f"Unsupported Human Input node version: {node_version}")

    def resolve_form_id_from_session_id(self, session_id: str) -> tuple[str, str]:
        """Return the Human Input node version and the unprefixed form id."""
        if session_id.startswith(self._V2_PREFIX):
            return "2", session_id.removeprefix(self._V2_PREFIX)
        return "1", session_id


default_session_binding = SessionBinding()


def paused_v1_form_ids_by_node(pause_reasons: Sequence[object]) -> Mapping[str, str]:
    """Map each paused v1 node to the form it is waiting on.

    A v1 pause records its form id only in the session id, and Dify 1.15 allocated
    that id separately from the node execution id. Reading it back here keeps the
    resumed execution on the form the user already submitted. Nodes with more than
    one pending v1 form (Loop or Iteration) stay out of the map so the caller keeps
    its execution-scoped lookup instead of guessing which form belongs to the run.
    """
    form_ids: dict[str, str] = {}
    ambiguous: set[str] = set()
    for reason in pause_reasons:
        if not isinstance(reason, HitlRequired):  # pyrefly: ignore[deprecated] - Legacy HITL remains supported.
            continue
        node_version, form_id = default_session_binding.resolve_form_id_from_session_id(reason.session_id)
        if node_version != "1":
            continue
        if reason.node_id in form_ids and form_ids[reason.node_id] != form_id:
            ambiguous.add(reason.node_id)
        form_ids[reason.node_id] = form_id
    for node_id in ambiguous:
        form_ids.pop(node_id, None)
    return form_ids
