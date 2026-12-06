"""Input bindings shared by RAG datasource execution and form discovery."""

import re

# RAG also accepts digit-leading input names, beyond the workflow template grammar.
_INPUT_REFERENCE = re.compile(r"\{\{#([a-zA-Z0-9_-]{1,50}(?:\.[a-zA-Z0-9_]{1,30}){1,10})#\}\}")


def get_input_variable_name(value: object) -> str | None:
    """Read the input name bound by a stored datasource parameter value.

    Accept a leading template reference or a nonempty selector list and return
    its final path component. Other values return None. Preserve the existing
    prefix-match behavior and leave the input unchanged; perform no I/O.
    """
    if isinstance(value, str) and (match := _INPUT_REFERENCE.match(value)):
        return match.group(1).rsplit(".", 1)[-1]
    if isinstance(value, list) and value and isinstance(value[-1], str):
        return value[-1]
    return None
