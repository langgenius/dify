#!/usr/bin/env python3
"""add_mcp_server.py: add a Dify app's MCP Server URL to Claude Code or Codex without showing it.

Run this in your own terminal window, not in Claude Code's `!` prompt or any
other place without a keyboard: it asks for the URL with hidden input. The URL
never appears on screen, in the shell history or in this script's output, and
the agent's own output is filtered before it is shown, because `claude mcp add`
prints the whole URL when it succeeds.

  python3 add_mcp_server.py dify-feedback-bot --scope user           # Claude Code
  python3 add_mcp_server.py dify-feedback-bot --agent codex          # Codex
"""

import argparse
import getpass
import re
import shutil
import subprocess
import sys

URL_SHAPE = re.compile(r"^https?://[^\s/]+(/[^\s]*)?/mcp/server/[A-Za-z0-9_-]+/mcp/?$")
SECRET = re.compile(r"/mcp/server/[A-Za-z0-9_-]+")


def hide(text, url):
    """The agent's output with the URL, and any other server code, replaced."""
    if url:
        text = text.replace(url, "<Dify MCP Server URL>")
    return SECRET.sub("/mcp/server/<hidden>", text)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("name", help="server name, for example dify-feedback-bot")
    p.add_argument("--agent", choices=["claude", "codex"], default="claude")
    p.add_argument("--scope", choices=["user", "local", "project"], default="user", help="Claude Code only")
    p.add_argument("--bin", help="path to the claude or codex command, if it is not on PATH")
    a = p.parse_args()

    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", a.name):
        sys.exit("The server name must be lowercase letters, digits and hyphens, for example dify-feedback-bot.")
    if not sys.stdin.isatty():
        sys.exit(
            "STOPPED: this needs a terminal window where you can type. Claude Code's `!` prompt cannot read "
            "hidden input, so nothing was added. Open your own terminal (Terminal, iTerm, PowerShell) and run "
            "the same command there."
        )
    # Check the command before asking for the URL, so a wrong path never wastes the secret's entry.
    if a.bin:
        agent = shutil.which(a.bin)
        if not agent:
            sys.exit(
                f"--bin {a.bin}: no such program, or it cannot be run. Check the path. Nothing was asked or added."
            )
    else:
        agent = shutil.which(a.agent)
        if not agent:
            sys.exit(f"`{a.agent}` was not found on PATH. Pass its full path with --bin. Nothing was asked or added.")

    url = getpass.getpass("Dify MCP Server URL (hidden): ").strip()
    if not URL_SHAPE.match(url):
        sys.exit(
            "That does not look like a Dify MCP Server URL (https://<host>/mcp/server/<code>/mcp). Nothing was added."
        )

    if a.agent == "claude":
        cmd = [agent, "mcp", "add", "--transport", "http", "--scope", a.scope, a.name, url]
    else:
        cmd = [agent, "mcp", "add", a.name, "--url", url]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        sys.exit(f"Could not run {a.agent}: {type(e).__name__}. Nothing was added.")
    if r.returncode:
        detail = hide((r.stderr or r.stdout or "").strip(), url)[:500]
        sys.exit(f"{a.agent} mcp add failed (exit {r.returncode}): {detail}")
    where = f" ({a.scope} scope)" if a.agent == "claude" else ""
    print(f"Added MCP server {a.name}{where}. The URL was not shown.")


if __name__ == "__main__":
    main()
