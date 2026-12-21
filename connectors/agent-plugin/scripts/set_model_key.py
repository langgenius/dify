#!/usr/bin/env python3
"""set_model_key.py: save a model provider's API key in Dify through difyctl.

Run this in your own terminal. It asks for each field without echoing what you
type and passes the values to difyctl on stdin, so the key never appears in the
chat, the shell history, a file, or this script's output.

  python3 set_model_key.py --workspace <id> --provider langgenius/openai/openai --secret openai_api_key

Needs difyctl, signed in (or DIFY_SERVER and DIFY_TOKEN set).
"""

import argparse
import getpass
import json
import os
import pathlib
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import difyctl_setup  # noqa: E402

WORKSPACE_ENV = "DIFY_WORKSPACE_ID"


def workspace_env(workspace):
    """This process's environment, with difyctl pointed at the given workspace."""
    return {**os.environ, WORKSPACE_ENV: workspace}


def active_models(difyctl, provider, workspace):
    """How many of this provider's LLMs are active now, or why that is unknown. Never raises."""
    try:
        r = subprocess.run(
            [difyctl, "get", "model", "--model-type", "llm", "--json", "--limit", "100"],
            capture_output=True,
            text=True,
            timeout=60,
            env=workspace_env(workspace),
        )
        data = json.loads(r.stdout)
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return "could not check; Claude will check for you"
    rows = data.get("data") if isinstance(data, dict) else data
    if not isinstance(rows, list):
        return "could not check; Claude will check for you"
    mine = [
        m
        for m in rows
        if isinstance(m, dict)
        and (
            str(m.get("provider")) == provider
            or str(m.get("provider", "")).startswith(provider.rsplit("/", 1)[0] + "/")
        )
    ]
    return f"{sum(1 for m in mine if m.get('status') == 'active')} of {len(mine)}"


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument(
        "--workspace", required=True, help="id of the workspace to save the key in, from `difyctl get workspace`"
    )
    p.add_argument("--provider", required=True, help="provider id from `difyctl describe model_provider`")
    p.add_argument("--secret", action="append", default=[], help="a secret field (asked without echo); repeatable")
    p.add_argument("--plain", action="append", default=[], help="a non-secret field (asked with echo); repeatable")
    p.add_argument("--difyctl", default=difyctl_setup.find()[0] or "difyctl")
    a = p.parse_args()
    if not a.secret and not a.plain:
        p.error("name at least one --secret or --plain field")
    if not sys.stdin.isatty():
        sys.exit("run this in an interactive terminal, so the key can be typed without echo")

    print(f"Saving a key for {a.provider} in Dify workspace {a.workspace}.", flush=True)
    creds = {}
    for name in a.secret:
        value = getpass.getpass(f"{name} (hidden): ").strip()
        if not value:
            sys.exit(f"{name} is empty; nothing saved")
        creds[name] = value
    for name in a.plain:
        value = input(f"{name}: ").strip()
        if value:
            creds[name] = value

    cmd = [
        a.difyctl,
        "create",
        "model_provider",
        "credential",
        "--provider",
        a.provider,
        "--credentials",
        "@-",
        "--json",
    ]
    try:
        r = subprocess.run(cmd, input=json.dumps(creds), capture_output=True, text=True, env=workspace_env(a.workspace))
    except FileNotFoundError:
        sys.exit("difyctl not found; install it first (see /dify:setup)")
    finally:
        creds.clear()
    text = (r.stdout or r.stderr or "").strip()
    if r.returncode == 0:
        print("Saved in Dify.", flush=True)
        print(f"Active models from {a.provider}: {active_models(a.difyctl, a.provider, a.workspace)}")
        print('Go back to your chat and reply "done".')
    else:
        print("Dify did not accept it; nothing was saved. Server message:")
        print(text[:2000])
        sys.exit(r.returncode or 1)


if __name__ == "__main__":
    main()
