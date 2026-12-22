"""Agent draft CRDT encoding shared by the durable server and editor.

The config map contains JSON-pointer leaf registers (arrays are atomic); the
prompt is a Loro text so concurrent typing merges character operations. Presence
and publication metadata never enter this document.
"""

import base64
import json
from collections.abc import Iterator
from typing import Any

from loro import ExportMode, LoroDoc

PROMPT_PATH = "/prompt/system_prompt"


def _leaves(value: Any, path: str = "") -> Iterator[tuple[str, str]]:
    """Yield JSON-encoded leaf registers, excluding the separately owned prompt."""
    if path == PROMPT_PATH:
        return
    atomic = path == "/model" or (path.count("/") == 2 and path.split("/")[1] in {"app_features", "misc_legacy"})
    if isinstance(value, dict) and value and not atomic:
        for key, child in value.items():
            escaped = key.replace("~", "~0").replace("/", "~1")
            yield from _leaves(child, f"{path}/{escaped}")
    else:
        yield path, json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def synchronize(doc: LoroDoc, current_soul: dict[str, Any]) -> None:
    """Patch server-origin changes into an existing document without replacing history.

    Accepts a validated Agent Soul. Only changed registers and prompt characters
    are edited; pending client operations can subsequently merge with this state.
    """
    config = doc.get_map("config")
    actual = config.get_deep_value()
    if not isinstance(actual, dict):
        raise ValueError("Agent configuration must be a map")
    expected = dict(_leaves(current_soul))
    for key in list(config.keys()):
        if key not in expected:
            config.delete(key)
    for key, value in expected.items():
        if actual.get(key) != value:
            config.insert(key, value)
    prompt = doc.get_text("prompt")
    text = current_soul.get("prompt", {}).get("system_prompt", "")
    if prompt.to_string() != text:
        prompt.update(text)
    doc.commit()


def new_document(soul: dict[str, Any]) -> LoroDoc:
    """Create a persisted starting history from a validated Agent Soul."""
    doc = LoroDoc()
    synchronize(doc, soul)
    return doc


def materialize(doc: LoroDoc) -> dict[str, Any]:
    """Decode a CRDT into a Soul-shaped mapping; malformed paths fail closed."""
    result: dict[str, Any] = {}
    registers = doc.get_map("config").get_deep_value()
    if not isinstance(registers, dict):
        raise ValueError("Agent configuration must be a map")
    if len(registers) > 4096:
        raise ValueError("Too many Agent configuration fields")
    for path, raw in sorted(registers.items()):
        if not isinstance(path, str) or not path.startswith("/") or path == PROMPT_PATH:
            raise ValueError("Invalid Agent configuration path")
        if not isinstance(raw, str):
            raise ValueError("Agent configuration values must be JSON strings")
        parts = [part.replace("~1", "/").replace("~0", "~") for part in path[1:].split("/")]
        if len(parts) > 16 or any(part in {"__proto__", "prototype", "constructor"} for part in parts):
            raise ValueError("Invalid Agent configuration path")
        target = result
        for part in parts[:-1]:
            target = target.setdefault(part, {})
            if not isinstance(target, dict):
                raise ValueError("Conflicting Agent configuration paths")
        target[parts[-1]] = json.loads(raw)
    result.setdefault("prompt", {})["system_prompt"] = doc.get_text("prompt").to_string()
    return result


def encode(doc: LoroDoc) -> str:
    """Encode a complete, dependency-resolved document for durable storage or join."""
    return base64.b64encode(doc.export(ExportMode.Snapshot())).decode("ascii")


def decode(snapshot: str) -> LoroDoc:
    """Restore trusted persisted state; corrupt snapshots raise without mutation."""
    doc = LoroDoc()
    doc.import_(base64.b64decode(snapshot, validate=True))
    return doc
