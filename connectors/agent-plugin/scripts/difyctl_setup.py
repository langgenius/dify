#!/usr/bin/env python3
"""difyctl_setup.py: find, check and install difyctl, Dify's official CLI, on macOS, Linux and Windows.

  status            is difyctl installed, where, which version, is it the pinned one. Changes nothing.
  install           download the pinned difyctl for this computer, check its SHA-256, install it.
                    --dir D installs into D.

The plugin installs the difyctl of the Dify release it was built with. The release
build writes that version and the SHA-256 of every build into difyctl_release.json,
next to this script. Installing never follows "latest" and never runs a downloaded script.

Standard library only. Every command prints one JSON object on stdout; progress
goes to stderr.
"""

import argparse
import hashlib
import json
import os
import pathlib
import platform
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import typing
import urllib.error
import urllib.request

RELEASES = "https://github.com/langgenius/dify/releases/download"
RELEASE_FILE = pathlib.Path(__file__).resolve().parent / "difyctl_release.json"
TARGETS = ("darwin-arm64", "darwin-x64", "linux-arm64", "linux-x64", "windows-x64")
STABLE_VERSION = re.compile(r"\d+\.\d+\.\d+")
SHA256 = re.compile(r"[0-9a-f]{64}")
UNBUILT = (
    "this is an unbuilt copy of the plugin (no difyctl_release.json): install the released plugin, "
    "or build a local copy with release/build.py"
)
WINDOWS = os.name == "nt"
EXE = "difyctl.exe" if WINDOWS else "difyctl"


class Release(typing.NamedTuple):
    version: str
    sha256: typing.Dict[str, str]


def parse_release(data):
    """Release from the decoded difyctl_release.json, or raise ValueError saying what is wrong."""
    if not isinstance(data, dict):
        raise ValueError("not a JSON object")
    version, hashes = data.get("version"), data.get("sha256")
    if not isinstance(version, str) or not STABLE_VERSION.fullmatch(version):
        raise ValueError(f"version {version!r} is not X.Y.Z")
    if not isinstance(hashes, dict) or set(hashes) != set(TARGETS):
        raise ValueError(f"sha256 must name exactly {', '.join(TARGETS)}")
    for target, digest in hashes.items():
        if not isinstance(digest, str) or not SHA256.fullmatch(digest):
            raise ValueError(f"sha256 of {target} is not a SHA-256")
    return Release(version, dict(hashes))


def load_release(path=RELEASE_FILE):
    """(Release, None), or (None, why) when the file is missing or broken."""
    try:
        return parse_release(json.loads(path.read_text(encoding="utf-8"))), None
    except FileNotFoundError:
        return None, UNBUILT
    except (OSError, ValueError) as e:
        return None, f"{path.name} is broken ({e}): reinstall the plugin"


RELEASE, RELEASE_ERROR = load_release()


def out(obj, code=0):
    print(json.dumps(obj, ensure_ascii=False, indent=2))
    sys.exit(code)


def log(msg):
    print(msg, file=sys.stderr, flush=True)


# ---------- where difyctl lives ----------


def default_dir():
    """The folder the official installers use, so a difyctl from either is found."""
    if os.environ.get("DIFYCTL_INSTALL_DIR"):
        return pathlib.Path(os.environ["DIFYCTL_INSTALL_DIR"])
    if os.environ.get("DIFYCTL_PREFIX"):
        return pathlib.Path(os.environ["DIFYCTL_PREFIX"]) / "bin"
    if WINDOWS:
        base = os.environ.get("LOCALAPPDATA") or str(pathlib.Path.home() / "AppData" / "Local")
        return pathlib.Path(base) / "difyctl" / "bin"
    return pathlib.Path.home() / ".local" / "bin"


def candidates():
    dirs = [default_dir()]
    if WINDOWS:
        base = os.environ.get("LOCALAPPDATA") or str(pathlib.Path.home() / "AppData" / "Local")
        dirs.append(pathlib.Path(base) / "difyctl" / "bin")
    dirs.append(pathlib.Path.home() / ".local" / "bin")
    seen = []
    for d in dirs:
        if d not in seen:
            seen.append(d)
    return [d / EXE for d in seen]


def on_path(folder):
    want = os.path.normcase(os.path.abspath(str(folder)))
    return any(os.path.normcase(os.path.abspath(p)) == want for p in os.environ.get("PATH", "").split(os.pathsep) if p)


def find():
    """(path, found_on_PATH) of the difyctl the plugin should call, or (None, False)."""
    hit = shutil.which("difyctl")
    if hit:
        return hit, True
    for c in candidates():
        if c.is_file() and (WINDOWS or os.access(c, os.X_OK)):
            return str(c), False
    return None, False


def run(cmd, timeout=30):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return None, "timeout"
    except OSError as e:
        return None, f"{type(e).__name__}: {e}"
    return r, None


def version_of(path):
    """(version, error). Newer difyctl prints JSON; older prints a line."""
    r, error = run([path, "version"])
    if error:
        return None, error
    text = (r.stdout or "").strip()
    try:
        data = json.loads(text)
        if isinstance(data, dict) and isinstance(data.get("client"), dict):
            data = data["client"]  # {"client": {"version": ...}} since 1.20
        v = data.get("version") if isinstance(data, dict) else None
        if v:
            return str(v).lstrip("v"), None
    except ValueError:
        pass
    if r.returncode == 0 and text:
        return text.splitlines()[0][:80], None
    # No version means difyctl could not run; pass its error on (a sandbox can block its config folder).
    return None, " ".join(((r.stderr or "") + " " + text).split())[:300] or f"exit {r.returncode}"


def status(path=None):
    """Report on the difyctl the plugin would call, or on the one at path."""
    found_on_path = False
    if path:
        found_on_path = on_path(pathlib.Path(path).parent)
    else:
        path, found_on_path = find()
    report = {
        "installed": bool(path),
        "path": path,
        "on_path": found_on_path,
        "version": None,
        "pinned": RELEASE.version if RELEASE else None,
        "release_error": RELEASE_ERROR,
        "is_pinned": False,
        "skill_install_supported": False,
        "error": None,
        "install_dir": str(default_dir()),
    }
    if not path:
        report["next"] = "not installed: run difyctl_setup.py install"
        return report
    version, error = version_of(path)
    report["version"], report["error"] = version, error
    report["is_pinned"] = bool(RELEASE) and version == RELEASE.version
    if not error:
        r, _ = run([path, "install", "skills", "--help"])
        # An old difyctl (0.x) has no `install skills` and signs in with `auth login`.
        report["skill_install_supported"] = bool(r and r.returncode == 0)
    if not found_on_path:
        report["next"] = f"call it by its full path, {path}, or add {pathlib.Path(path).parent} to PATH"
    return report


# ---------- install ----------


def target():
    system = platform.system()
    machine = platform.machine().lower()
    arch = {"x86_64": "x64", "amd64": "x64", "arm64": "arm64", "aarch64": "arm64"}.get(machine)
    osname = {"Darwin": "darwin", "Linux": "linux", "Windows": "windows"}.get(system)
    if not osname or not arch or (osname == "windows" and arch != "x64"):
        out(
            {
                "installed": False,
                "error": f"no difyctl build for {system} {machine}",
                "hint": "difyctl is published for macOS (Intel, Apple Silicon), Linux (x64, ARM64) and Windows x64",
            },
            1,
        )
    return f"{osname}-{arch}"


def fetch(url, dest, progress=True):
    """Download url to dest. Falls back to curl when Python has no CA certificates (python.org builds on macOS)."""
    try:
        with (
            urllib.request.urlopen(
                urllib.request.Request(url, headers={"User-Agent": "dify-claude-plugin"}), timeout=60
            ) as r,
            open(dest, "wb") as f,
        ):
            total = int(r.headers.get("Content-Length") or 0)
            done, step = 0, 0
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                if progress and total and done * 10 // total > step:
                    step = done * 10 // total
                    log(f"  {done * 100 // total}%")
        return
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"download failed: HTTP {e.code} for {url}")
    except urllib.error.URLError as e:
        if not isinstance(e.reason, ssl.SSLError) or not shutil.which("curl"):
            raise RuntimeError(f"download failed: {e.reason} ({url})")
    log("  Python has no CA certificates here; downloading with curl instead")
    r = subprocess.run(["curl", "-fsSL", "--retry", "2", "-o", str(dest), url], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f"download failed: {(r.stderr or '').strip()[:300]} ({url})")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def asset_name(version, tgt):
    return f"difyctl-v{version}-{tgt}" + (".exe" if tgt.startswith("windows") else "")


def install(folder):
    if not RELEASE:
        out({"installed": False, "error": RELEASE_ERROR}, 1)
    version = RELEASE.version
    tgt = target()
    asset = asset_name(version, tgt)
    folder = pathlib.Path(folder) if folder else default_dir()
    dest = folder / EXE
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        out({"installed": False, "error": f"cannot create {folder}: {e}"}, 1)
    # Stage next to the destination, so the final step is one rename and a failed or
    # cancelled download never leaves a half-written difyctl.
    fd, stage = tempfile.mkstemp(prefix=".difyctl-", dir=folder)
    os.close(fd)
    stage = pathlib.Path(stage)
    try:
        want = RELEASE.sha256[tgt]
        log(f"downloading {asset} (Dify {version})...")
        fetch(f"{RELEASES}/{version}/{asset}", stage)
        got = sha256(stage)
        if got != want:
            raise RuntimeError(f"checksum mismatch for {asset}: expected {want}, got {got}. Nothing was installed.")
        if not WINDOWS:
            os.chmod(stage, 0o755)
        try:
            os.replace(stage, dest)
        except PermissionError:
            raise RuntimeError(f"cannot replace {dest}: it is in use. Close any running difyctl and run this again.")
    except (RuntimeError, OSError) as e:
        out({"installed": False, "error": str(e)}, 1)
    finally:
        if stage.exists():
            stage.unlink()
    report = status(str(dest))
    first = shutil.which("difyctl")
    if first and os.path.normcase(os.path.abspath(first)) != os.path.normcase(os.path.abspath(dest)):
        report["shadowed_by"] = first
        report["next"] = (
            f"installed {dest}, but another difyctl at {first} comes first on PATH. "
            f"Remove that one, or call {dest} by its full path."
        )
    if not on_path(folder):
        report["path_hint"] = (
            f'add {folder} to PATH: [Environment]::SetEnvironmentVariable("Path", $env:Path + ";{folder}", "User") in PowerShell, then open a new terminal'
            if WINDOWS
            else f"add {folder} to PATH: echo 'export PATH=\"{folder}:$PATH\"' >> ~/.zshrc (or ~/.bashrc), then open a new terminal"
        )
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    s = p.add_subparsers(dest="cmd", required=True)
    s.add_parser("status")
    x = s.add_parser("install")
    x.add_argument("--dir", help="install folder (default: the official installers' folder)")
    a = p.parse_args()
    if a.cmd == "status":
        out(status())
    out(install(a.dir))


if __name__ == "__main__":
    main()
