"""Every shell line Dify hands to an agent, for a POSIX shell and for PowerShell.

A path comes from a model, so it is treated as hostile: control characters and line breaks are refused, everything
else is quoted for the shell. curl reads its ``-F`` value by rules of its own, so in the POSIX lines the path is quoted
for curl first and for the shell after. The PowerShell lines copy each file to a fresh folder under the part's name
instead, because Windows PowerShell drops the quotes curl would need.

A line prints the operation's own answer, also when Dify refuses. A folder is zipped completely or not sent at all: a
missing file would mean "delete it" on import.
"""

from __future__ import annotations

import re
import shlex
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from pydantic import BaseModel, Field

from constants import HEADER_NAME_ONE_SHOT_SECRET

# What the one-shot route answers for a file, so the command saves nothing a proxy put in its place.
FILE_CONTENT_TYPE: Final = "application/octet-stream"
_UNSAFE_CATEGORIES: Final = frozenset({"Cc", "Cs", "Zl", "Zp"})
_HOME: Final = "~"
_WINDOWS_ABSOLUTE: Final = re.compile(r"^([A-Za-z]:|\\\\)")
# PowerShell ends a single-quoted text at any of these.
_POWERSHELL_QUOTES: Final = re.compile("['\u2018\u2019\u201a\u201b]")
_NOT_SAVED: Final = "Nothing ran: this path exists already, or its folder does not:"
_ZIP_NAME: Final = "folder.zip"
_ANSWER_NAME: Final = "out"
_EMPTY_NAME: Final = "empty"


class UnusablePathError(ValueError):
    """A path no shell line may carry."""


class ShellLines(BaseModel):
    sh: str = Field(description="For a POSIX shell")
    powershell: str = Field(description="For PowerShell on Windows")


@dataclass(frozen=True, slots=True, kw_only=True)
class SentFile:
    """One form part: its server-made name, the local path, and whether the path is a folder still to be zipped."""

    part: str
    path: str
    zip_first: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class CallAddress:
    url: str
    secret: str

    @property
    def header(self) -> str:
        return f"{HEADER_NAME_ONE_SHOT_SECRET}: {self.secret}"


def check_path(path: str) -> None:
    """Raises ``UnusablePathError`` for a path that cannot be quoted safely, or that only a shell would expand."""
    if not path:
        raise UnusablePathError("the path is empty")
    if any(unicodedata.category(char) in _UNSAFE_CATEGORIES for char in path):
        raise UnusablePathError("a path may not hold line breaks or control characters")
    if path.startswith(_HOME):
        raise UnusablePathError(f"write the whole path instead of {_HOME}")


def run_lines(address: CallAddress, files: Sequence[SentFile], *, save_as: str | None) -> ShellLines:
    """Precondition: every path passed ``check_path``.

    Postcondition: lines that send ``files`` once and print the answer, or save it as ``save_as`` when that is given:
    only a complete file, and never over an existing one. What they make on the way they remove again.
    """
    return ShellLines(sh=_sh_run(address, files, save_as), powershell=_powershell_run(address, files, save_as))


def fingerprint_lines(path: str, *, folder: bool) -> ShellLines:
    """Precondition: ``path`` passed ``check_path``.

    Postcondition: lines that print a file's path and sha256. For a folder they first zip it, and that zip stays, since
    the call sends exactly it.
    """
    if folder:
        return ShellLines(sh=_sh_zip_and_hash(path), powershell=_powershell_zip_and_hash(path))
    quoted = _sh_path(path)
    source = _powershell_quote(path)
    return ShellLines(
        sh=f"({_sh_hash(quoted)})",
        powershell=f"{source}; (Get-FileHash -LiteralPath {source} -Algorithm SHA256).Hash.ToLower()",
    )


def _sh_path(path: str) -> str:
    return shlex.quote(_anchored(path))


def _anchored(path: str) -> str:
    """Postcondition: a relative path starts with ``./``, so nothing reads it as an option or looks it up elsewhere."""
    if path.startswith("/"):
        return path
    if _WINDOWS_ABSOLUTE.match(path):
        return path
    return f"./{path}"


def _sh_zip(folder: str, target: str) -> str:
    return (
        f"(cd {_sh_path(folder)} && other=$(find . ! -type f ! -type d) && "
        """{ [ -z "$other" ] || { printf 'Nothing was sent. Not a plain file or folder:\\n%s\\n' "$other" >&2; """
        f"false; }}; }} && zip -q -r -X {target} .)"
    )


def _sh_hash(quoted_path: str) -> str:
    """Postcondition: a step that prints the path and its sha256, or fails and prints neither."""
    return (
        f"h=$(sha256sum < {quoted_path} 2>/dev/null || shasum -a 256 < {quoted_path}) && "
        f"""printf '%s\\n%s\\n' {quoted_path} "${{h%% *}}\""""
    )


def _sh_zip_and_hash(folder: str) -> str:
    target = f'"$d/{_ZIP_NAME}"'
    return (
        f"(d=$(mktemp -d) && {{ {{ {_sh_zip(folder, target)} && {_sh_hash(target)}; }} || "
        f"{{ {_sh_remove_temp_dir([_ZIP_NAME])}; false; }}; }})"
    )


def _sh_run(address: CallAddress, files: Sequence[SentFile], save_as: str | None) -> str:
    zips = [f"{file.part}.zip" for file in files if file.zip_first]
    steps = [_sh_zip(file.path, f'"$d/{file.part}.zip"') for file in files if file.zip_first]
    forms = "".join(f" -F {_sh_form(file)}" for file in files) or " -d ''"
    curl = f"curl -sS -H {shlex.quote(address.header)}{forms} {shlex.quote(address.url)}"
    if save_as is None:
        if not steps:
            return curl
        return _sh_in_temp_dir([*steps, curl], made=zips)
    target = _sh_path(save_as)
    free = f'[ ! -e {target} ] && [ ! -L {target} ] && [ -d "$(dirname {target})" ]'
    return _sh_in_temp_dir(
        [
            f"{{ {free} || {{ printf '%s\\n' {shlex.quote(_NOT_SAVED)} {target} >&2; false; }}; }}",
            *steps,
            f"""got=$({curl} -o "$d/out" -w '%{{http_code}} %{{content_type}}')""",
            f"""{{ [ "$got" = '200 {FILE_CONTENT_TYPE}' ] || {{ cat "$d/out" >&2; false; }}; }}""",
            f"(set -C; : > {target})",
            f"""{{ cat "$d/out" > {target} || {{ rm -f {target}; false; }}; }}""",
            f"printf 'Saved %s\\n' {target}",
        ],
        made=[*zips, _ANSWER_NAME],
    )


def _sh_in_temp_dir(steps: Sequence[str], *, made: Sequence[str]) -> str:
    """Precondition: ``made`` names every file the steps leave in ``$d``.

    Postcondition: the steps joined so the first failure stops them, with a fresh ``$d`` that is removed after."""
    return " && ".join(["(d=$(mktemp -d)", f"trap '{_sh_remove_temp_dir(made)}' EXIT", *steps]) + ")"


def _sh_remove_temp_dir(made: Sequence[str]) -> str:
    """Precondition: ``$d`` was made; when it is empty the names would point into the root folder.

    Postcondition: a step that removes the named files and then ``$d`` if nothing else is in it, and never fails. Never
    a recursive delete: agents refuse those, and a wrong path would cost the user's files."""
    files = " ".join(f'"$d/{name}"' for name in made)
    return f'rm -f {files} && rmdir "$d" || :'


def _sh_form(file: SentFile) -> str:
    """Postcondition: curl's form value for the file, quoted for the shell."""
    end = f";type={FILE_CONTENT_TYPE};filename={file.part}"
    if file.zip_first:
        # zip adds the ending itself when a name has none.
        return f'"{file.part}=@\\"$d/{file.part}.zip\\"{end}"'
    escaped = _anchored(file.path).replace("\\", "\\\\").replace('"', '\\"')
    return shlex.quote(f'{file.part}=@"{escaped}"{end}')


def _powershell_quote(text: str) -> str:
    return "'" + _POWERSHELL_QUOTES.sub(r"\g<0>\g<0>", text) + "'"


_POWERSHELL_START: Final = (
    "& { $ErrorActionPreference = 'Stop'; "
    "$d = Join-Path ([IO.Path]::GetTempPath()) ([Guid]::NewGuid().ToString()); "
    "$null = New-Item -ItemType Directory -Path $d; "
)


# PowerShell does not stop when a program fails.
_POWERSHELL_CURL_CHECK: Final = (
    'if ($LASTEXITCODE -ne 0) { throw "curl.exe failed with exit code $LASTEXITCODE. Look before you try again." }'
)


def _powershell_remove_temp_dir(made: Sequence[str]) -> str:
    """Postcondition: as ``_sh_remove_temp_dir``. ``Delete`` refuses a folder that still holds something."""
    names = ", ".join(_powershell_quote(name) for name in made)
    return (
        f"foreach ($name in {names}) "
        "{ Remove-Item -LiteralPath (Join-Path $d $name) -Force -ErrorAction Ignore }; "
        "try { [IO.Directory]::Delete($d) } catch { }"
    )


def _powershell_zip(folder: str, name: str) -> str:
    return (
        f"$from = (Resolve-Path -LiteralPath {_powershell_quote(folder)}).ProviderPath; "
        "$links = @(Get-ChildItem -LiteralPath $from -Recurse -Force | "
        "Where-Object { $_.LinkType -in 'SymbolicLink', 'Junction' }); "
        "if ($links) { throw \"Nothing was sent. Not a plain file or folder: $($links.FullName -join ', ')\" }; "
        "Add-Type -AssemblyName System.IO.Compression.FileSystem; "
        f"[IO.Compression.ZipFile]::CreateFromDirectory($from, (Join-Path $d '{name}')); "
    )


def _powershell_zip_and_hash(folder: str) -> str:
    return (
        f"{_POWERSHELL_START}try {{ {_powershell_zip(folder, _ZIP_NAME)}$zip = Join-Path $d '{_ZIP_NAME}'; $zip; "
        "(Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLower() } "
        f"catch {{ {_powershell_remove_temp_dir([_ZIP_NAME])}; throw }} }}"
    )


def _powershell_file(file: SentFile) -> str:
    if file.zip_first:
        return _powershell_zip(file.path, file.part)
    return f"Copy-Item -LiteralPath {_powershell_quote(file.path)} -Destination (Join-Path $d '{file.part}'); "


def _powershell_run(address: CallAddress, files: Sequence[SentFile], save_as: str | None) -> str:
    forms = "".join(f" -F '{file.part}=@{file.part};type={FILE_CONTENT_TYPE}'" for file in files) or " -d '@empty'"
    curl = f"curl.exe -sS -H {_powershell_quote(address.header)}{forms} {_powershell_quote(address.url)}"
    gather = "".join(_powershell_file(file) for file in files)
    if not files:
        gather = "$null = New-Item -ItemType File -Path (Join-Path $d 'empty'); "
    check = ""
    finish = ""
    if save_as is not None:
        check = (
            "$to = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath("
            f"{_powershell_quote(save_as)}); "
            "if ((Test-Path -LiteralPath $to) -or -not [IO.Directory]::Exists([IO.Path]::GetDirectoryName($to))) "
            f'{{ throw "{_NOT_SAVED} $to" }}; '
        )
        curl = f"$got = {curl} -o out -w '%{{http_code}} %{{content_type}}'"
        finish = (
            f"if ($got -ne '200 {FILE_CONTENT_TYPE}') "
            "{ throw (Get-Content -Raw -Encoding UTF8 -LiteralPath (Join-Path $d 'out')) }; "
            "[IO.File]::Move((Join-Path $d 'out'), $to); \"Saved $to\" "
        )
    return (
        f"{_POWERSHELL_START}try {{ {check}{gather}Push-Location -LiteralPath $d; "
        f"try {{ {curl}; {_POWERSHELL_CURL_CHECK} }} finally {{ Pop-Location }}; {finish}}} "
        f"finally {{ {_powershell_remove_temp_dir([*(file.part for file in files), _EMPTY_NAME, _ANSWER_NAME])} }} }}"
    )
