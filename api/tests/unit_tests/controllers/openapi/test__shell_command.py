"""The shell lines Dify hands out, run by real shells and a real curl against the test app."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from werkzeug.serving import make_server

from controllers.openapi._mcp_tools import CallTool
from controllers.openapi._shell_command import (
    CallAddress,
    SentFile,
    UnusablePathError,
    check_path,
    fingerprint_lines,
    run_lines,
)
from tests.unit_tests.controllers.openapi.test_one_shot_calls import (  # noqa: F401 -- world is a fixture
    CHECK,
    EXPORT,
    EXPORTED,
    FOLDER,
    IMPORT,
    World,
    world,
)

_SHELLS = [shell for shell in ("sh", "dash", "bash", "zsh") if shutil.which(shell)]
pytestmark = pytest.mark.skipif(not (shutil.which("curl") and shutil.which("zip")), reason="needs curl and zip")

HOSTILE_NAMES = [
    "plain",
    "with space",
    "sing'le",
    'dou"ble',
    "$(touch pwned)",
    "`touch pwned`",
    "a;touch pwned;b",
    "a,b;type=x",
    "back\\slash",
    "br[a]c{k}et*?",
    "-rf",
    "@at=eq",
    "%41 & | < >",
    "héllo 文件",
]


@dataclass
class Machine:
    """The agent's own machine: a working folder, its own temp folder, and a shell."""

    shell: str
    home: Path
    temp: Path

    def run(self, line: str) -> subprocess.CompletedProcess[str]:
        env = {
            "PATH": f"{self.tools}:{os.environ['PATH']}",
            "TMPDIR": str(self.temp),
            "LC_ALL": "en_US.UTF-8",
            "no_proxy": "*",
        }
        return subprocess.run([self.shell, "-c", line], cwd=self.home, env=env, capture_output=True, text=True)

    @property
    def tools(self) -> Path:
        """Programs put here are found before the real ones."""
        return self.home.parent / "tools"

    def folder(self, name: str) -> str:
        for path, content in FOLDER.items():
            file = self.home / name / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(content)
        return name


@pytest.fixture(params=_SHELLS)
def machine(request: pytest.FixtureRequest, tmp_path: Path) -> Machine:
    machine = Machine(shell=request.param, home=tmp_path / "home", temp=tmp_path / "temp dir")
    machine.home.mkdir()
    machine.temp.mkdir()
    return machine


@pytest.fixture
def on_a_port(world: World) -> Iterator[None]:  # noqa: F811
    server = make_server("127.0.0.1", 0, world.caller.client.application, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    world.host = f"http://127.0.0.1:{server.server_port}"
    yield
    server.shutdown()
    thread.join()


def _line(world: World, tool: CallTool, op: str, key: str = "run_this", **input: object) -> str:  # noqa: F811
    result = world.ask(tool, op, **input).get_json()["result"]
    assert not result["isError"], result
    answer = json.loads(result["content"][0]["text"])[key]
    return answer["sh"] if isinstance(answer, dict) else answer[0]["sh"]


@pytest.mark.usefixtures("on_a_port")
def test_every_hostile_name_is_sent_as_the_folder_it_is(world: World, machine: Machine) -> None:  # noqa: F811
    for name in HOSTILE_NAMES:
        line = _line(world, CallTool.READ, CHECK, files={"folder": machine.folder(name)})

        done = machine.run(line)

        assert '"valid":true' in done.stdout, (name, done)
        assert world.folders.checked.pop() == FOLDER
    assert sorted(path.name for path in machine.home.iterdir()) == sorted(HOSTILE_NAMES)
    assert list(machine.temp.iterdir()) == []


@pytest.mark.usefixtures("on_a_port")
def test_every_hostile_name_is_sent_as_the_single_file_it_is(world: World, machine: Machine) -> None:  # noqa: F811
    for name in HOSTILE_NAMES:
        (machine.home / name).write_bytes(FOLDER["app.yaml"])
        line = _line(world, CallTool.READ, CHECK, files={"app.yaml": {"file": name}})

        done = machine.run(line)

        assert '"valid":true' in done.stdout, (name, done)
        assert world.folders.checked.pop() == {"app.yaml": FOLDER["app.yaml"]}
    assert sorted(path.name for path in machine.home.iterdir()) == sorted(HOSTILE_NAMES)


@pytest.mark.usefixtures("on_a_port")
def test_a_change_goes_from_the_printed_sha256_to_the_saved_folder(
    world: World,  # noqa: F811
    machine: Machine,
) -> None:
    name = machine.folder("it's my app")
    printed = machine.run(_line(world, CallTool.WRITE, IMPORT, key="get_sha256", files={"folder": name}))
    zip_path, sha256 = printed.stdout.splitlines()
    assert sha256 == hashlib.sha256(Path(zip_path).read_bytes()).hexdigest()

    line = _line(world, CallTool.WRITE, IMPORT, files={"folder_zip": zip_path, "sha256": sha256})
    first, second = machine.run(line), machine.run(line)

    assert json.loads(first.stdout)["saved"] is True
    assert "one_shot_call_gone" in second.stdout + second.stderr
    assert world.folders.imported == [FOLDER]


def test_the_sha256_line_of_one_file_prints_its_path_and_hash(machine: Machine) -> None:
    (machine.home / "a 'b'.pdf").write_bytes(b"%PDF")

    done = machine.run(fingerprint_lines("a 'b'.pdf", folder=False).sh)

    assert done.stdout.splitlines() == ["./a 'b'.pdf", hashlib.sha256(b"%PDF").hexdigest()]


def test_the_sha256_line_of_a_file_that_is_not_there_fails_and_prints_nothing(machine: Machine) -> None:
    done = machine.run(fingerprint_lines("absent.pdf", folder=False).sh)

    assert (done.returncode != 0, done.stdout) == (True, "")


@pytest.mark.usefixtures("on_a_port")
def test_a_folder_that_cannot_be_zipped_whole_is_not_sent(world: World, machine: Machine) -> None:  # noqa: F811
    linked, unreadable = machine.folder("linked"), machine.folder("unreadable")
    (machine.home / linked / "link.md").symlink_to("app.yaml")
    (machine.home / unreadable / "app.yaml").chmod(0)

    for name in (linked, unreadable, "absent"):
        for tool, op, key in ((CallTool.READ, CHECK, "run_this"), (CallTool.WRITE, IMPORT, "get_sha256")):
            done = machine.run(_line(world, tool, op, key=key, files={"folder": name}))
            assert done.returncode != 0, (name, done)
            assert done.stdout == ""

    assert world.folders.checked == []
    assert list(machine.temp.iterdir()) == []


@pytest.mark.usefixtures("on_a_port")
def test_a_download_is_saved_whole_and_never_over_an_existing_file(
    world: World,  # noqa: F811
    machine: Machine,
) -> None:
    for name in HOSTILE_NAMES:
        done = machine.run(_line(world, CallTool.READ, EXPORT, save_as=name))
        assert (machine.home / name).read_bytes() == EXPORTED, (name, done)
    exports = world.folders.exports
    (machine.home / "mine").write_text("mine")
    (machine.home / "dangling").symlink_to("nowhere")

    for name in ("mine", "dangling", "no/such/folder.zip"):
        done = machine.run(_line(world, CallTool.READ, EXPORT, save_as=name))
        assert done.returncode != 0
        assert "Nothing ran" in done.stderr

    assert (machine.home / "mine").read_text() == "mine"
    assert world.folders.exports == exports
    assert list(machine.temp.iterdir()) == []


@pytest.mark.usefixtures("on_a_port")
def test_a_download_the_disk_cannot_take_leaves_nothing_behind(world: World, machine: Machine) -> None:  # noqa: F811
    machine.tools.mkdir()
    full_disk = machine.tools / "cat"
    full_disk.write_text("#!/bin/sh\nprintf PK\nexit 1\n")
    full_disk.chmod(0o755)

    done = machine.run(_line(world, CallTool.READ, EXPORT, save_as="app.zip"))

    assert (done.returncode != 0, done.stdout) == (True, "")
    assert list(machine.home.iterdir()) == []


@pytest.mark.usefixtures("on_a_port")
def test_a_refused_download_prints_the_error_and_saves_nothing(world: World, machine: Machine) -> None:  # noqa: F811
    line = _line(world, CallTool.READ, EXPORT, save_as="app.zip")
    world.store.records.clear()

    done = machine.run(line)

    assert done.returncode != 0
    assert "one_shot_call_gone" in done.stderr
    assert list(machine.home.iterdir()) == []


@pytest.mark.parametrize("path", ["", "a\nb", "a\rb", "a\x00b", "a\x1bb", "a\u2028b", "\ud800", "~/app"])
def test_a_path_no_line_may_carry_is_refused(path: str) -> None:
    with pytest.raises(UnusablePathError):
        check_path(path)


def test_powershell_doubles_every_quote_it_knows() -> None:
    lines = run_lines(
        CallAddress(url="https://dify.example/x", secret="s"),
        [SentFile(part="p0", path="it's \u2018odd\u2019; rm", zip_first=False)],
        save_as=None,
    )

    assert "'it''s \u2018\u2018odd\u2019\u2019; rm'" in lines.powershell


def test_without_a_temporary_folder_nothing_is_deleted(machine: Machine) -> None:
    machine.folder("app")
    machine.tools.mkdir()
    deleted = machine.home / "deleted"
    for name, script in (("mktemp", "exit 1"), ("rm", f'echo "$@" >> {deleted}'), ("rmdir", f'echo "$@" >> {deleted}')):
        (machine.tools / name).write_text(f"#!/bin/sh\n{script}\n")
        (machine.tools / name).chmod(0o755)
    address = CallAddress(url="http://127.0.0.1:9/x", secret="s")
    files = [SentFile(part="p0", path="app", zip_first=True)]

    for lines in (fingerprint_lines("app", folder=True), run_lines(address, files, save_as="out.zip")):
        assert machine.run(lines.sh).returncode != 0

    assert not deleted.exists()


@pytest.mark.usefixtures("on_a_port")
def test_a_failed_cleanup_does_not_hide_that_the_call_worked(world: World, machine: Machine) -> None:  # noqa: F811
    machine.tools.mkdir()
    (machine.tools / "rmdir").write_text("#!/bin/sh\nexit 1\n")
    (machine.tools / "rmdir").chmod(0o755)
    line = _line(world, CallTool.READ, CHECK, files={"folder": machine.folder("app")})

    assert machine.run(f"set -e; {line}").returncode == 0


def test_no_line_deletes_a_folder_with_what_is_in_it() -> None:
    address = CallAddress(url="https://dify.example/x", secret="s")
    files = [SentFile(part="p0", path="app", zip_first=True)]

    for lines in (
        run_lines(address, files, save_as=None),
        run_lines(address, files, save_as="out.zip"),
        fingerprint_lines("app", folder=True),
    ):
        assert not re.search(r"rm -\w*[rR]", lines.sh)
        assert not re.search(r"Remove-Item[^;}]*-Recurse", lines.powershell)


@pytest.mark.skipif(shutil.which("pwsh") is None, reason="needs PowerShell")
def test_every_powershell_line_parses(tmp_path: Path) -> None:
    address = CallAddress(url="https://dify.example/x", secret="s")
    files = [SentFile(part="p0", path="a'b", zip_first=True), SentFile(part="p1", path="c", zip_first=False)]
    lines = [
        run_lines(address, files, save_as=None),
        run_lines(address, files, save_as="out.zip"),
        run_lines(address, [], save_as="out.zip"),
        fingerprint_lines("a'b", folder=True),
        fingerprint_lines("a'b", folder=False),
    ]
    for index, line in enumerate(lines):
        script = tmp_path / f"{index}.ps1"
        script.write_text(line.powershell, encoding="utf-8")
        check = (
            "$errors = $null; $null = [Management.Automation.Language.Parser]::ParseFile("
            f"'{script}', [ref]$null, [ref]$errors); exit $errors.Count"
        )
        assert subprocess.run(["pwsh", "-NoProfile", "-Command", check]).returncode == 0, line.powershell
