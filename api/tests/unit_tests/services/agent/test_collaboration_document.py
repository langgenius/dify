"""Exercise the shared draft with real independent Loro peers and persisted snapshots."""

import base64
from copy import deepcopy
from typing import cast

from loro import ExportMode, LoroDoc

from services.agent.collaboration_document import decode, encode, materialize, new_document, synchronize


def initial_soul() -> dict[str, object]:
    """Return an independent editable draft containing nested config and a prompt."""
    return {
        "prompt": {"system_prompt": "Hello", "other": "keep"},
        "model": {"provider": "provider-a", "name": "model-a"},
        "description": "original",
        "tools": [],
        "env": {"slash/key~name": "secret-ref"},
    }


def merge_snapshot(target: LoroDoc, source: LoroDoc) -> None:
    """Import a peer snapshot without replacing the target's concurrent operations."""
    target.import_(base64.b64decode(encode(source)))


def test_two_editors_merge_disjoint_configuration_and_simultaneous_prompt_edits() -> None:
    server = new_document(initial_soul())
    alice = server.fork()
    bob = server.fork()
    alice_soul = materialize(alice)
    alice_soul["model"]["name"] = "alice-model"
    synchronize(alice, alice_soul)
    alice.get_text("prompt").insert(0, "Alice ")
    alice.commit()
    bob_soul = materialize(bob)
    bob_soul["description"] = "Bob's description"
    synchronize(bob, bob_soul)
    bob.get_text("prompt").insert(5, " Bob")
    bob.commit()

    merge_snapshot(server, bob)
    merge_snapshot(server, alice)
    merge_snapshot(alice, server)
    merge_snapshot(bob, server)

    expected = initial_soul()
    cast(dict[str, str], expected["prompt"])["system_prompt"] = "Alice Hello Bob"
    cast(dict[str, str], expected["model"])["name"] = "alice-model"
    expected["description"] = "Bob's description"
    assert materialize(server) == expected
    assert materialize(alice) == expected
    assert materialize(bob) == expected


def test_two_editors_converge_when_the_same_configuration_field_conflicts() -> None:
    base = new_document(initial_soul())
    alice = base.fork()
    bob = base.fork()
    alice_soul = materialize(alice)
    alice_soul["description"] = "alice"
    synchronize(alice, alice_soul)
    bob_soul = materialize(bob)
    bob_soul["description"] = "bob"
    synchronize(bob, bob_soul)
    first_server = decode(encode(base))
    second_server = decode(encode(base))

    merge_snapshot(first_server, alice)
    merge_snapshot(first_server, bob)
    merge_snapshot(second_server, bob)
    merge_snapshot(second_server, alice)

    assert materialize(first_server) == materialize(second_server)
    assert materialize(first_server)["description"] in {"alice", "bob"}


def test_duplicate_delivery_is_idempotent_after_restarting_from_persisted_snapshot() -> None:
    server = new_document(initial_soul())
    disconnected = server.fork()
    disconnected.get_text("prompt").insert(5, " offline")
    disconnected.commit()
    merge_snapshot(server, disconnected)
    persisted = encode(server)

    restarted = decode(persisted)
    operations_before_retry = restarted.len_ops
    merge_snapshot(restarted, disconnected)
    merge_snapshot(restarted, disconnected)

    assert materialize(restarted)["prompt"]["system_prompt"] == "Hello offline"
    assert restarted.len_ops == operations_before_retry


def test_reconnected_editor_cannot_replace_newer_server_fields_with_its_old_snapshot() -> None:
    server = new_document(initial_soul())
    disconnected = server.fork()
    current = materialize(server)
    current["model"]["name"] = "new-server-model"
    current["prompt"]["system_prompt"] = "Hello from the server"
    synchronize(server, current)
    disconnected_soul = materialize(disconnected)
    disconnected_soul["description"] = "offline edit"
    synchronize(disconnected, disconnected_soul)

    merge_snapshot(server, disconnected)
    merge_snapshot(disconnected, server)

    assert materialize(server)["model"]["name"] == "new-server-model"
    assert materialize(server)["prompt"]["system_prompt"] == "Hello from the server"
    assert materialize(server)["description"] == "offline edit"
    assert materialize(disconnected) == materialize(server)


def test_out_of_order_dependent_updates_converge_once_the_missing_update_arrives() -> None:
    server = new_document(initial_soul())
    editor = server.fork()
    before_first = editor.oplog_vv
    editor.get_text("prompt").insert(5, " one")
    editor.commit()
    first = editor.export(ExportMode.Updates(before_first))
    before_second = editor.oplog_vv
    editor.get_text("prompt").insert(9, " two")
    editor.commit()
    second = editor.export(ExportMode.Updates(before_second))

    server.import_(second)
    server.import_(first)

    assert materialize(server)["prompt"]["system_prompt"] == "Hello one two"


def test_server_config_replacement_round_trips_deleted_fields_empty_objects_and_arrays() -> None:
    soul = initial_soul()
    server = new_document(soul)
    replacement = deepcopy(soul)
    del replacement["description"]
    replacement["tools"] = [{"id": "tool-a", "parameters": dict[str, object]()}]
    replacement["env"] = dict[str, str]()
    cast(dict[str, str], replacement["prompt"])["system_prompt"] = ""

    synchronize(server, replacement)

    assert materialize(decode(encode(server))) == replacement
    assert soul == initial_soul()
