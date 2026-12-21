#!/usr/bin/env python3
"""Smoke test of a built plugin: what a user's first /dify:setup does on this computer, without an account.

Installs the plugin's difyctl with scripts/difyctl_setup.py (real download, real
SHA-256 check), checks that the status check finds it, even when its folder is not
on PATH, and that doctor.py runs and reports it. Exits 1 with a reason on failure.

usage: smoke.py --plugin-root DIR [--skip-install]
"""

import argparse
import json
import pathlib
import subprocess
import sys


def run(scripts, script, *args, timeout=600):
    r = subprocess.run(
        [sys.executable, "-I", str(scripts / script), *args], capture_output=True, text=True, timeout=timeout
    )
    sys.stderr.write(r.stderr)
    try:
        return r.returncode, json.loads(r.stdout)
    except ValueError:
        sys.exit(f"{script} {' '.join(args)}: not JSON (exit {r.returncode}):\n{r.stdout}")


def check(ok, message, data):
    if not ok:
        sys.exit(f"FAIL: {message}\n{json.dumps(data, indent=2)}")
    print(f"ok: {message}")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--plugin-root", required=True, help="a built connectors/agent-plugin folder")
    p.add_argument("--skip-install", action="store_true")
    a = p.parse_args()
    scripts = pathlib.Path(a.plugin_root).resolve() / "scripts"
    print(f"Python {sys.version.split()[0]} at {sys.executable}")
    sys.path.insert(0, str(scripts))
    import difyctl_setup

    check(
        difyctl_setup.RELEASE is not None,
        "the plugin is built (difyctl_release.json is valid)",
        {"error": difyctl_setup.RELEASE_ERROR},
    )
    pinned = difyctl_setup.RELEASE.version

    if not a.skip_install:
        code, report = run(scripts, "difyctl_setup.py", "install")
        check(code == 0 and report.get("installed"), "difyctl_setup.py install succeeds", report)

    code, status = run(scripts, "difyctl_setup.py", "status")
    check(status.get("installed"), "status finds difyctl (on PATH or in the installers' folder)", status)
    check(status.get("version") == pinned, f"installed difyctl is the pinned {pinned}", status)
    check(status.get("skill_install_supported"), "difyctl runs and has the current commands", status)
    check(not status.get("error"), "difyctl runs without an error", status)

    code, report = run(scripts, "doctor.py", timeout=180)
    check(report.get("plugin_version"), "doctor.py reports the plugin version", report)
    check((report.get("difyctl") or {}).get("installed"), "doctor.py sees difyctl", report)
    check(not report.get("signed_in"), "doctor.py does not claim a sign-in on a fresh machine", report)
    check(
        (pathlib.Path(a.plugin_root) / "skills" / "difyctl" / "SKILL.md").is_file(),
        "the difyctl skill is in skills/difyctl",
        {},
    )
    check(report.get("problems"), "doctor.py says what to do next", report)


if __name__ == "__main__":
    main()
