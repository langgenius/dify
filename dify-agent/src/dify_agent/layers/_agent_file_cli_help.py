"""Shared model-facing guidance for Agent Stub file CLI usage in prompt surfaces."""

AGENT_FILE_UPLOAD_REPLY_HINT = (
    "When you want to provide a generated or sandbox-local file to the user in a "
    "natural-language reply, run the installed CLI command `dify-agent file upload PATH` and include the returned "
    "`public_download_url` so the user can open or download the file. "
    "For files returned by a child Agent in chat, the user receives a file card. "
    "Mention the filename without copying transfer links, references or tickets. "
    "When acting as a child, return files using deliver_agent_call_file instead."
)
