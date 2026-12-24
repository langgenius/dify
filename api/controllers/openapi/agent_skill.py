"""GET /openapi/v1/mcp/difyctl.tar.gz: Dify's own skill for agents, the folder skills/difyctl/ as one file.

Not an operation: it is not in the catalog and takes no login, since the skill is public. The MCP tool ``dify_skill``
names its address, and the agent puts the folder in place itself.
"""

from __future__ import annotations

import functools
import tarfile
from http import HTTPStatus
from io import BytesIO
from pathlib import Path
from typing import Final

from flask import Response, url_for
from flask_restx import Resource
from werkzeug.exceptions import NotFound

from configs import dify_config
from controllers.openapi import openapi_ns
from controllers.openapi._public_url import public_url

SKILL_NAME: Final = "difyctl"
_SKILL_ENDPOINT: Final = "openapi_agent_skill"
# The repository's skills/difyctl/; the API image copies it to the same place beside api/.
_SKILL_DIR: Final = Path(__file__).resolve().parents[3] / "skills" / SKILL_NAME
_SKILL_FILE: Final = "SKILL.md"
_HIDDEN_PREFIX: Final = "."
# difyctl marks an embedded file executable by its shebang; the archive follows the same rule.
_SHEBANG: Final = b"#!"
_EXECUTABLE_MODE: Final = 0o755
_FILE_MODE: Final = 0o644


def _is_hidden(relative: Path) -> bool:
    """Postcondition: True for a dotfile or a file in a dot folder, such as an editor's or Finder's leftovers."""
    return any(part.startswith(_HIDDEN_PREFIX) for part in relative.parts)


@functools.cache
def skill_archive() -> bytes | None:
    """Postcondition: a tar.gz of one folder, ``difyctl``, with every visible file of the skill, made on the first call
    and kept for the process. A link is left out: it could publish a file from elsewhere. None when this server has no
    skill."""
    if not (_SKILL_DIR / _SKILL_FILE).is_file(follow_symlinks=False):
        return None
    packed = BytesIO()
    with tarfile.open(fileobj=packed, mode="w:gz") as archive:
        for path in sorted(_SKILL_DIR.rglob("*")):
            relative = path.relative_to(_SKILL_DIR)
            if path.is_file(follow_symlinks=False) and not _is_hidden(relative):
                content = path.read_bytes()
                member = tarfile.TarInfo(f"{SKILL_NAME}/{relative.as_posix()}")
                member.size = len(content)
                member.mode = _EXECUTABLE_MODE if content.startswith(_SHEBANG) else _FILE_MODE
                archive.addfile(member, BytesIO(content))
    return packed.getvalue()


def skill_url() -> str:
    return public_url(url_for(f".{_SKILL_ENDPOINT}"))


@openapi_ns.route(f"/mcp/{SKILL_NAME}.tar.gz", endpoint=_SKILL_ENDPOINT)
class AgentSkillApi(Resource):
    @openapi_ns.doc(False)
    def get(self):
        """Postcondition: the skill's archive; 404 when MCP is off or this server has no skill folder."""
        if not dify_config.OPENAPI_MCP_ENABLED:
            raise NotFound()
        archive = skill_archive()
        if archive is None:
            raise NotFound()
        # An update must not be hidden by a copy a proxy kept.
        return Response(archive, HTTPStatus.OK, {"Cache-Control": "no-cache"}, mimetype="application/gzip")
