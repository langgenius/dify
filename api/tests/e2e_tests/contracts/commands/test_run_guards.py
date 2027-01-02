from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT = Path(__file__).resolve().parents[5]
RUNNER = REPO_ROOT / "scripts" / "run_guards.py"
STYLE = REPO_ROOT / ".github/workflows/style.yml"
MAKEFILE = REPO_ROOT / "Makefile"
FAKE_GUARD = """import os
import sys
from pathlib import Path

name = Path(__file__).name
args = " ".join(sys.argv[1:])
with Path("invocations.log").open("a", encoding="utf-8") as log:
    log.write(f"{name} {args}\\n" if args else f"{name}\\n")
sys.exit(int(os.environ.get(f"GUARD_EXIT_{name.removesuffix('.py')}", "0")))
"""


def _load_runner() -> ModuleType:
    spec = importlib.util.spec_from_file_location("run_guards_under_test", RUNNER)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


runner = _load_runner()


def git(repo: Path, *args: str) -> str:
    """Precondition: repo supports the command. Postcondition: return stdout or raise on failure."""
    return subprocess.run(["git", *args], cwd=repo, text=True, capture_output=True, check=True).stdout.strip()


def write_files(repo: Path, files: dict[str, str]) -> None:
    """Precondition: repo is writable. Postcondition: each file exists with the given content."""
    for name, content in files.items():
        target = repo / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")


def commit(repo: Path, message: str) -> str:
    """Precondition: repo contains changes. Postcondition: commit all changes and return HEAD."""
    git(repo, "add", ".")
    git(repo, "commit", "-m", message)
    return git(repo, "rev-parse", "HEAD")


def make_repo(tmp_path: Path) -> tuple[Path, str, str]:
    """Precondition: tmp_path is writable. Postcondition: return repo, base and feature commits."""
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-b", "main")
    git(repo, "config", "user.name", "Guard Tests")
    git(repo, "config", "user.email", "guard@example.com")

    files = {"scripts/run_guards.py": RUNNER.read_text(encoding="utf-8")}
    for guard in runner.GUARDS:
        files[f"scripts/{guard.script}"] = FAKE_GUARD
    files["README.md"] = "baseline\n"
    write_files(repo, files)
    base = commit(repo, "baseline")

    git(repo, "switch", "-c", "feature")
    write_files(repo, {"README.md": "feature\n"})
    head = commit(repo, "feature")
    return repo, base, head


@pytest.fixture(scope="module")
def template_repo(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, str, str]:
    """Precondition: the module can create temp dirs. Postcondition: return a reusable repo."""
    return make_repo(tmp_path_factory.mktemp("template"))


@pytest.fixture
def repo_state(
    template_repo: tuple[Path, str, str],
    tmp_path: Path,
) -> tuple[Path, str, str]:
    """Precondition: a template exists. Postcondition: return an isolated repo copy."""
    source, base, head = template_repo
    repo = tmp_path / "repo"
    shutil.copytree(source, repo)
    return repo, base, head


def run_runner(
    repo: Path,
    *args: str,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Precondition: repo has the runner. Postcondition: return the runner's exit code and output."""
    process_env = os.environ.copy()
    process_env.pop("GUARD_BASE_REV", None)
    if env is not None:
        process_env.update(env)
    runner_path = repo / "scripts" / "run_guards.py"
    return subprocess.run(
        [sys.executable, str(runner_path), *args],
        cwd=repo,
        text=True,
        capture_output=True,
        check=False,
        env=process_env,
    )


def invocations(repo: Path) -> list[str]:
    """Precondition: the fake guards may have run. Postcondition: return recorded command lines."""
    log = repo / "invocations.log"
    return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


def clear_invocations(repo: Path) -> None:
    """Precondition: repo may contain a guard log. Postcondition: the next run starts a fresh log."""
    (repo / "invocations.log").unlink(missing_ok=True)


def expected_invocations(base: str | None, *, staged: bool) -> list[str]:
    """Precondition: exactly one mode is selected. Postcondition: return the expected command lines."""
    lines = []
    for guard in runner.GUARDS:
        if not guard.uses_diff:
            lines.append(guard.script)
        elif staged:
            lines.append(f"{guard.script} --staged")
        else:
            assert base is not None
            lines.append(f"{guard.script} --base-rev {base}")
    return lines


def test_guard_list_matches_python_style_job() -> None:
    """Precondition: the workflow is checked in. Postcondition: the runner lists its guards in order."""
    workflow_guards = re.findall(r"scripts/(check_no_[a-z0-9_]+\.py)", STYLE.read_text(encoding="utf-8"))
    assert [guard.script for guard in runner.GUARDS] == workflow_guards


def test_make_target_runs_the_runner() -> None:
    """Precondition: the Makefile is checked in. Postcondition: guards runs the runner with both modes."""
    makefile = MAKEFILE.read_text(encoding="utf-8")
    assert "guards:" in makefile
    assert "scripts/run_guards.py" in makefile
    assert "--staged" in makefile
    assert "GUARD_BASE_REV" in makefile
    assert "guards" in makefile.split(".PHONY:", maxsplit=1)[1]


def test_default_base_prefers_upstream_then_origin_then_local_main(
    repo_state: tuple[Path, str, str],
) -> None:
    """Precondition: the refs name different commits. Postcondition: the documented order is used."""
    repo, base, head = repo_state
    git(repo, "update-ref", "refs/remotes/upstream/main", base)
    git(repo, "update-ref", "refs/remotes/origin/main", base)
    git(repo, "update-ref", "refs/heads/main", head)

    result = run_runner(repo)
    assert result.returncode == 0, result.stderr
    assert invocations(repo) == expected_invocations(base, staged=False)

    git(repo, "update-ref", "-d", "refs/remotes/upstream/main")
    clear_invocations(repo)
    result = run_runner(repo)
    assert result.returncode == 0, result.stderr
    assert invocations(repo) == expected_invocations(base, staged=False)

    git(repo, "update-ref", "-d", "refs/remotes/origin/main")
    clear_invocations(repo)
    result = run_runner(repo)
    assert result.returncode == 0, result.stderr
    assert invocations(repo) == expected_invocations(head, staged=False)


def test_missing_base_fails_without_running_guards(
    repo_state: tuple[Path, str, str],
) -> None:
    """Precondition: no upstream/origin/main ref exists. Postcondition: exit 2 asks for a base."""
    repo, _, _ = repo_state
    git(repo, "branch", "-D", "main")

    result = run_runner(repo)
    assert result.returncode == 2
    assert "could not resolve a merge base" in result.stderr
    assert invocations(repo) == []


def test_explicit_base_wins_over_environment_and_must_resolve(
    repo_state: tuple[Path, str, str],
) -> None:
    """Precondition: both CLI and environment name a base. Postcondition: CLI wins and bad refs fail."""
    repo, base, head = repo_state

    result = run_runner(repo, "--base-rev", base, env={"GUARD_BASE_REV": head})
    assert result.returncode == 0, result.stderr
    assert invocations(repo) == expected_invocations(base, staged=False)

    clear_invocations(repo)
    result = run_runner(repo, "--base-rev", "not-a-real-revision")
    assert result.returncode == 2
    assert "base revision does not resolve" in result.stderr
    assert invocations(repo) == []


def test_environment_base_is_used_when_cli_is_absent(
    repo_state: tuple[Path, str, str],
) -> None:
    """Precondition: only GUARD_BASE_REV names a base. Postcondition: it is passed to every diff guard."""
    repo, _, head = repo_state
    result = run_runner(repo, env={"GUARD_BASE_REV": head})
    assert result.returncode == 0, result.stderr
    assert invocations(repo) == expected_invocations(head, staged=False)


def test_staged_mode_passes_staged_and_skips_spec_mock_options(
    repo_state: tuple[Path, str, str],
) -> None:
    """Precondition: the runner is invoked with --staged. Postcondition: only diff guards get the flag."""
    repo, _, _ = repo_state
    result = run_runner(repo, "--staged")
    assert result.returncode == 0, result.stderr
    assert invocations(repo) == expected_invocations(None, staged=True)


def test_staged_mode_rejects_an_environment_base(
    repo_state: tuple[Path, str, str],
) -> None:
    """Precondition: staged mode and GUARD_BASE_REV are both set. Postcondition: no guard starts."""
    repo, base, _ = repo_state
    result = run_runner(repo, "--staged", env={"GUARD_BASE_REV": base})
    assert result.returncode == 2
    assert "cannot be combined" in result.stderr
    assert invocations(repo) == []


def test_all_guards_run_and_error_priority_wins(
    repo_state: tuple[Path, str, str],
) -> None:
    """Precondition: one guard fails and another errors. Postcondition: all run and the exit code is 2."""
    repo, base, _ = repo_state
    env = {
        "GUARD_EXIT_check_no_new_getattr": "1",
        "GUARD_EXIT_check_no_new_cast": "2",
    }
    result = run_runner(repo, "--base-rev", base, env=env)
    assert result.returncode == 2
    assert [line.split(" ", maxsplit=1)[0] for line in invocations(repo)] == [guard.script for guard in runner.GUARDS]
    assert "FAIL check_no_new_getattr.py (exit 1)" in result.stdout
    assert "ERROR check_no_new_cast.py (exit 2)" in result.stdout
    assert "PASS check_no_new_test_doubles.py (exit 0)" in result.stdout


def test_missing_guard_script_is_an_error_and_other_guards_still_run(
    repo_state: tuple[Path, str, str],
) -> None:
    """Precondition: a guard script is missing. Postcondition: exit 2 and the rest still run."""
    repo, base, _ = repo_state
    missing = runner.GUARDS[0].script
    (repo / "scripts" / missing).unlink()

    result = run_runner(repo, "--base-rev", base)

    assert result.returncode == 2
    assert f"guard script not found: {repo / 'scripts' / missing}" in result.stderr
    assert [line.split(" ", maxsplit=1)[0] for line in invocations(repo)] == [
        guard.script for guard in runner.GUARDS[1:]
    ]


def test_violation_returns_one_without_errors(
    repo_state: tuple[Path, str, str],
) -> None:
    """Precondition: exactly one guard fails. Postcondition: exit code is 1."""
    repo, base, _ = repo_state
    result = run_runner(repo, "--base-rev", base, env={"GUARD_EXIT_check_no_new_getattr": "1"})
    assert result.returncode == 1
    assert "FAIL check_no_new_getattr.py (exit 1)" in result.stdout
