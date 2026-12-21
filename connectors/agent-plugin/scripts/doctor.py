#!/usr/bin/env python3
"""doctor.py: one health report for the Dify plugin.

Combines the server check (dify_server.py detect), the difyctl install check
(difyctl_setup.py status), sign-in state, current workspace and available LLMs. It never
prints a secret and starts no new sign-in. It runs `difyctl login --resume`, which finishes
a pending sign-in the user already approved and saves its token. Prints one JSON object.

usage: doctor.py [server-url]
"""

import json
import os
import pathlib
import re
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
from cli_result import query  # noqa: E402
import difyctl_setup  # noqa: E402


def run(cmd, timeout=60):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, str(e)
    text = (r.stdout or "").strip()
    try:
        return json.loads(text), None if r.returncode == 0 else (r.stderr or text)[:500]
    except ValueError:
        return None, (r.stderr or text or f"exit {r.returncode}")[:500]


def py(script, *args):
    return run([sys.executable, "-I", str(HERE / script), *args])


def find(obj, key):
    """First value for key anywhere in a JSON tree."""
    if isinstance(obj, dict):
        if key in obj:
            return obj[key]
        for v in obj.values():
            found = find(v, key)
            if found is not None:
                return found
    elif isinstance(obj, list):
        for v in obj:
            found = find(v, key)
            if found is not None:
                return found
    return None


def rows(obj):
    """Rows of a difyctl list result, whatever the envelope."""
    if isinstance(obj, list):
        return obj
    if isinstance(obj, dict):
        for k in ("data", "items", "rows", "models", "result"):
            if isinstance(obj.get(k), list):
                return obj[k]
            if isinstance(obj.get(k), dict):
                inner = rows(obj[k])
                if inner:
                    return inner
    return []


def version_tuple(v):
    """'v1.20.0' or '1.20.0-rc1' -> (1, 20, 0); unknown -> ()."""
    m = re.match(r"v?(\d+)\.(\d+)(?:\.(\d+))?", str(v).strip())
    return tuple(int(x or 0) for x in m.groups()) if m else ()


def check_workspace(report, difyctl, resume, resume_error):
    problems = report["problems"]
    detect = report["detect"]
    env_token = detect.get("env_token")
    if detect.get("env_server_mismatch"):
        problems.append("DIFY_SERVER points to a different server. Select the intended environment before setup.")
        return
    if not env_token:
        if resume_error and ("auth_expired" in resume_error or "HTTP 401" in resume_error):
            problems.append(f"Login expired ({resume_error}). Sign in again with /dify:setup.")
            return
        if resume_error and "not_logged_in" in resume_error:
            problems.append("difyctl is not signed in to this server: run /dify:setup")
            return
        if resume_error or not find(resume, "email"):
            problems.append(f"cannot verify difyctl login ({resume_error or 'no account'}). Check /dify:setup.")
            return
        saved = find(resume, "server") or find(resume, "host")
        if not saved or saved.rstrip("/") != report["server"].rstrip("/"):
            problems.append(
                f"difyctl is signed in to {saved or 'an unknown server'}, not to this server: run "
                "/dify:setup with this server's URL to switch"
            )
            return

    # A token has no selected workspace unless DIFY_WORKSPACE_ID names one, so `describe workspace`
    # cannot answer then; listing the workspaces proves the token instead.
    unselected = bool(env_token) and not os.environ.get("DIFY_WORKSPACE_ID")
    ws, error = query([difyctl, "get" if unselected else "describe", "workspace", "--json"])
    if unselected and not error:
        ws = rows(ws)[0] if len(rows(ws)) == 1 else {}
    if error or not (unselected or find(ws, "id")):
        detail = error or "missing workspace id"
        if "auth_expired" in detail or "HTTP 401" in detail or (env_token and detail.startswith("input_invalid")):
            hint = (
                "DIFY_TOKEN is not accepted by this server: create a new one in Dify."
                if env_token
                else "Sign in again with /dify:setup."
            )
        elif detail in ("config_permission_denied", "EPERM", "EACCES"):
            hint = "Check config folder permissions and sandbox access."
        else:
            hint = "Check connectivity and workspace selection with difyctl get workspace --json."
        problems.append(f"cannot verify workspace ({detail}). {hint}")
        return
    workspace_id = find(ws, "id")
    if os.environ.get("DIFY_WORKSPACE_ID") and os.environ["DIFY_WORKSPACE_ID"] != workspace_id:
        problems.append("Workspace differs from DIFY_WORKSPACE_ID. Check the selected workspace.")
        return
    report["signed_in"] = True
    report["account"] = "DIFY_TOKEN" if env_token else find(resume, "email")
    report["workspace"] = {"id": workspace_id, "name": find(ws, "name")} if workspace_id else None
    models, _ = py("model_status.py", "--difyctl", difyctl)
    if not models or models.get("active_count") is None or not models.get("complete"):
        detail = (models or {}).get("error") or "incomplete response"
        problems.append(f"could not list all models ({detail})")
        report["models"]["complete"] = False
        return
    shown = [f"{m.get('provider')}/{m.get('model')}" for m in models.get("active") or []][:20]
    report["models"] = {
        "active_count": models["active_count"],
        "complete": True,
        "active": shown,
        "active_not_shown": max(0, models["active_count"] - len(shown)),
    }


def main():
    server_arg = sys.argv[1] if len(sys.argv) > 1 else None
    report = {
        "plugin_version": None,
        "difyctl": None,
        "server": None,
        "path": None,
        "signed_in": False,
        "account": None,
        "workspace": None,
        "models": {"active_count": None, "active": []},
        "problems": [],
        "runtime": None,
        "old_keys_file": None,
    }
    problems = report["problems"]

    # First: is this the user's own computer? In a cloud sandbox nothing on their computer is reachable,
    # so "not installed / not signed in" would be misleading.
    where, _ = py("dify_server.py", "where")
    report["runtime"] = where
    remote = bool((where or {}).get("remote"))
    if remote:
        # The plugin is not meant for cloud sessions: say so and stop.
        problems.append(where["note"])
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return

    try:
        report["plugin_version"] = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text()).get("version")
    except (OSError, ValueError):
        pass
    if difyctl_setup.RELEASE_ERROR:
        problems.append(difyctl_setup.RELEASE_ERROR)

    status = difyctl_setup.status()
    report["difyctl"] = status
    if (status or {}).get("error"):
        hint = (
            ": a sandbox is blocking its config folder; run this again outside the sandbox, with the user's approval"
            if "EPERM" in status["error"] or os.environ.get("CODEX_SANDBOX")
            else ""
        )
        problems.append(f"difyctl is installed but could not run{hint}. Its error: {status['error']}")
    difyctl = (status or {}).get("path") if (status or {}).get("installed") else None
    # An old difyctl (0.x) has no `install skills` and signs in with `auth login`, so every sign-in
    # check below would fail and point at the wrong cause. Ask for the upgrade first, as setup does.
    outdated = bool(difyctl) and not status.get("error") and not status.get("skill_install_supported")
    number = re.search(r"\d+\.\d+(?:\.\d+)?(?:-[0-9A-Za-z.]+)?", str((status or {}).get("version") or ""))
    upgrade_first = (
        f"difyctl {number.group(0) + ' ' if number else ''}is too old for this plugin: upgrade it first "
        "(run /dify:setup, which upgrades it and then signs you in; or run scripts/difyctl_setup.py install). "
        "Sign-in was not checked, because this version signs in differently"
    )

    # Which server: argument, else DIFY_SERVER, else the one difyctl is signed in to (below), else ask.
    server = server_arg or os.environ.get("DIFY_SERVER")

    resume, resume_error = None, None
    if difyctl and not outdated and not (os.environ.get("DIFY_SERVER") and os.environ.get("DIFY_TOKEN")):
        resume, resume_error = query([difyctl, "login", "--resume", "--json"])
        if not server and resume:
            server = find(resume, "server") or find(resume, "host")

    if not server:
        if outdated:
            problems.append(upgrade_first)
        if remote:
            problems.append(
                "no Dify is set up in this cloud session. That is expected: the user's own setup "
                "lives on their computer. Only connect here if they want to use Dify Cloud or a Dify "
                "with a public URL (/dify:setup)"
            )
        else:
            problems.append("no server known: run /dify:setup, or pass the server URL")
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return

    detect, err = py("dify_server.py", "detect", server)
    if not detect:
        problems.append(f"server check failed: {err}")
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return
    report["server"] = detect.get("server")
    report["path"] = detect.get("path")
    report["detect"] = {
        k: detect.get(k)
        for k in (
            "cloud",
            "edition",
            "openapi",
            "openapi_version",
            "env_token",
            "env_server_mismatch",
            "console_reachable",
        )
    }

    if detect.get("network_blocked"):
        problems.append(detect.get("next"))
    elif detect.get("path") is None:
        if remote:
            problems.append(
                f"{report['server']} cannot be reached from this cloud sandbox. If it is on the user's "
                "computer or network, that is expected; use Claude Code on their computer for it"
            )
        elif any((detect.get("http_status") or {}).values()):
            problems.append(detect.get("next"))  # the server answered, but not as a usable Dify
        else:
            problems.append("No response. Check network and sandbox access, the server address and availability.")
    elif detect.get("path") == "difyctl":
        if not difyctl:
            problems.append(
                "difyctl is not installed in this cloud sandbox (the one on the user's computer is not "
                "visible here): /dify:setup can install a separate copy here if they want to use this server "
                "from this session"
                if remote
                else "difyctl is not installed: run /dify:setup to install it"
            )
        elif outdated:
            problems.append(upgrade_first)
        else:
            if not status.get("error"):  # if it cannot run at all, that is the problem to fix, not the sign-in
                check_workspace(report, difyctl, resume, resume_error)
    else:  # "upgrade": a Dify answered, without the official API
        problems.append(detect.get("next"))

    # Setup can only install the difyctl this plugin was built with, so that is the only version to ask for.
    cver = (report["difyctl"] or {}).get("version")
    pinned = difyctl_setup.RELEASE.version if difyctl_setup.RELEASE else None
    if (
        difyctl
        and not outdated
        and pinned
        and version_tuple(cver or "")
        and version_tuple(cver) < version_tuple(pinned)
    ):
        problems.append(
            f"difyctl {cver} is older than the version this plugin is tested with ({pinned}): "
            "run /dify:setup, or scripts/difyctl_setup.py install, to upgrade"
        )

    if report["signed_in"] and report["models"].get("active_count") == 0:
        problems.append(
            "the workspace has no active LLM, so apps cannot run: add a model provider now. Claude installs the "
            "provider's official plugin (for OpenAI: langgenius/openai) and you type its API key in your own terminal; "
            "follow skills/setup/references/models.md"
        )

    # Versions before 0.8.0 saved app and Knowledge API keys here. The plugin no longer reads it.
    old = (
        pathlib.Path(os.environ.get("XDG_CONFIG_HOME", pathlib.Path.home() / ".config"))
        / "dify-claude-plugin"
        / "keys.json"
    )
    if old.is_file():
        report["old_keys_file"] = str(old)

    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
