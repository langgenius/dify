#!/usr/bin/env python3
"""dify_server.py: look at a Dify server before signing in. Never logs in, never stores anything.

  where                                  is this a cloud/remote sandbox (cannot reach the user's computer)?
  detect <server-url>                    does the server have the official API (/openapi/v1) that difyctl needs?
  device-url <server-url> <verify-uri>   fix a difyctl device link that points at an internal address

Standard library only. Every command prints one JSON object on stdout.
"""

import argparse
from http import HTTPStatus
import json
import os
import pathlib
import sys
import urllib.error
import urllib.parse
import urllib.request

CLOUD_HOSTS = {"cloud.dify.ai"}
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "0.0.0.0", "::1"}
OPENAPI_PATH = "/openapi/v1/_version"
CONSOLE_PATH = "/console/api/system-features"

# What to tell the user when the server has no official API.
UPGRADE = (
    "This Dify server does not have the official API (/openapi/v1) that the plugin uses. "
    "Dify 1.20 and later have it on by default: upgrade the server. On Dify 1.19, the server's admin "
    "can turn it on instead: add OPENAPI_ENABLED=true to docker/.env and run docker compose up -d."
)


def out(obj, code=0):
    print(json.dumps(obj, ensure_ascii=False, indent=2))
    sys.exit(code)


class Failure(Exception):
    """A command error. main() prints it."""

    def __init__(self, message, **extra):
        super().__init__(message)
        self.detail = {"message": message, **extra}


def fail(message, **extra):
    raise Failure(message, **extra)


def norm_server(url):
    """The server's origin, from whatever the user pasted: a bare host, or any page of the console."""
    url = url.strip()
    if not url:
        return ""
    if "://" not in url:
        host = url.split("/", 1)[0].split(":", 1)[0].strip("[]").lower()
        # A Dify on this computer or the local network is almost always plain http.
        url = ("http://" if host in LOOPBACK_HOSTS or host.endswith(".local") else "https://") + url
    try:
        parts = urllib.parse.urlsplit(url)
        host, port = parts.hostname, parts.port
    except ValueError:
        return ""
    if parts.scheme.lower() not in ("http", "https") or not host or " " in parts.netloc:
        return ""
    if ":" in host:
        host = f"[{host}]"
    return f"{parts.scheme.lower()}://{host}" + (f":{port}" if port else "")


# ---------- http ----------


def probe(url):
    try:
        with urllib.request.urlopen(
            urllib.request.Request(url, headers={"User-Agent": "dify-claude-plugin"}), timeout=20
        ) as r:
            raw = r.read().decode("utf-8", "replace")
            return r.status, (json.loads(raw) if raw.strip().startswith("{") else None)
    except urllib.error.HTTPError as e:
        return e.code, None
    except urllib.error.URLError as e:
        # Cloud sandboxes send traffic through an allow-list proxy; a refused host shows up as a tunnel 403.
        if "Tunnel connection failed: 403" in str(e.reason):
            return "blocked", None
        return None, None
    except (ValueError, OSError):
        return None, None


# ---------- where this runs ----------


def runtime_env():
    """Is Claude Code running on the user's own computer, or in a cloud/remote sandbox?

    In a cloud sandbox (Claude Code on the web, a cloud session from the desktop or phone app,
    a remote container) nothing on the user's computer is reachable: not their difyctl or its
    login, not a Dify on their localhost or home network, not their browser.
    """
    reasons = []
    if os.environ.get("CLAUDE_CODE_REMOTE", "").lower() in ("1", "true", "yes"):
        reasons.append("CLAUDE_CODE_REMOTE is set (Claude Code cloud session)")
    if os.environ.get("CLAUDE_CODE_REMOTE_SESSION_ID") or os.environ.get("CLAUDE_CODE_CONTAINER_ID"):
        reasons.append("cloud session/container id is set")
    if os.environ.get("CODESPACES") or os.environ.get("GITPOD_WORKSPACE_ID"):
        reasons.append("hosted dev environment (Codespaces/Gitpod)")
    if (
        sys.platform.startswith("linux")
        and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
        and (pathlib.Path("/.dockerenv").exists() or os.environ.get("container"))
    ):
        reasons.append("headless Linux container")
    return {
        "remote": bool(reasons),
        "reasons": reasons,
        "note": (
            "This plugin does not work in a cloud session: it runs in a remote sandbox that cannot reach the user's computer, their difyctl or sign-in, or their Dify. Switch the session's environment to Local in the Claude app, or run Claude Code on their own computer, and run the command there."
        )
        if reasons
        else None,
    }


def is_private_host(host):
    import ipaddress

    host = (host or "").strip("[]").lower()
    if host in LOOPBACK_HOSTS or host.endswith(".local") or host.endswith(".internal") or "." not in host:
        return True
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_private or ip.is_loopback or ip.is_link_local
    except ValueError:
        return False


def cmd_where(a):
    out(runtime_env())


# ---------- commands: setup ----------


def cmd_detect(a):
    server = norm_server(a.server)
    if not server:
        fail(
            f"{a.server!r} is not a server address",
            hint="pass the address the user opens Dify at, for example https://cloud.dify.ai or http://localhost",
        )
    env_server = os.environ.get("DIFY_SERVER")
    has_credentials = bool(env_server and os.environ.get("DIFY_TOKEN"))
    oa_status, oa = probe(server + OPENAPI_PATH)
    fs_status, fs = probe(server + CONSOLE_PATH)
    http_status = {OPENAPI_PATH: oa_status, CONSOLE_PATH: fs_status}
    if oa_status == HTTPStatus.OK and not (isinstance(oa, dict) and oa.get("version")):
        oa_status, oa = None, None  # some other website that answers 200 to every path
    console_json = isinstance(fs, dict)
    fs = fs or {}
    host = urllib.parse.urlsplit(server).hostname or ""
    result = {
        "server": server,
        "cloud": host in CLOUD_HOSTS or fs.get("deployment_edition") == "CLOUD",
        "edition": fs.get("deployment_edition"),
        "openapi": oa_status == HTTPStatus.OK,
        "openapi_version": oa,
        "env_token": has_credentials and norm_server(env_server) == server,
        "env_server_mismatch": has_credentials and norm_server(env_server) != server,
        "console_reachable": fs_status == HTTPStatus.OK and console_json,
        "http_status": http_status,
    }
    env = runtime_env()
    result["runtime"] = env
    if "blocked" in (oa_status, fs_status):
        result["openapi"] = result["console_reachable"] = False
        result["path"] = None
        result["network_blocked"] = True
        result["next"] = (
            "this sandbox's network policy does not allow " + host + ". Nothing is wrong with the server or the "
            "user's account. To use it from a cloud session, they add " + host + " under Allowed domains in the "
            "cloud environment's Network access settings (https://code.claude.com/docs/en/cloud-environments#network-access) "
            "and start a new session."
        )
        out(result)
        return
    if oa_status is None and fs_status is None and os.environ.get("CODEX_SANDBOX_NETWORK_DISABLED") == "1":
        result["path"] = None
        result["network_blocked"] = True
        result["next"] = (
            "the Codex sandbox blocks network access for this command, so " + host + " was not checked. "
            "This says nothing about the server or the sign-in. Run the same command again and ask the "
            "user to approve running it outside the sandbox."
        )
        out(result)
        return
    if env["remote"] and is_private_host(host) and not result["openapi"] and not result["console_reachable"]:
        result["path"] = None
        result["next"] = (
            "this session runs in a cloud sandbox, and " + host + " is a local or private address on the "
            "user's computer or network, which the sandbox cannot reach. Do not ask the user to sign in "
            "again or reinstall anything. Tell them to run Claude Code on their own computer for this "
            "server, or use Dify Cloud / a Dify with a public URL here."
        )
        out(result)
        return
    if result["openapi"]:
        result["path"] = "difyctl"
        result["next"] = "sign in with difyctl: difyctl login --server <server> --no-browser --no-wait --json"
    elif result["console_reachable"] and oa_status == HTTPStatus.NOT_FOUND:
        # A Dify answered, but without the official API: 1.19 or older, or OPENAPI_ENABLED turned off.
        result["path"] = "upgrade"
        result["next"] = UPGRADE
    elif oa_status is None and fs_status is None:
        result["path"] = None
        result["next"] = (
            "no Dify answered at this URL: check the address and that the server is running; if the user has no Dify, offer Dify Cloud (https://cloud.dify.ai) or self-hosting"
        )
    else:
        result["path"] = None
        result["next"] = (
            f"the server did not answer as a Dify the plugin can use: {OPENAPI_PATH} gave HTTP {http_status[OPENAPI_PATH]} "
            f"and {CONSOLE_PATH} gave HTTP {http_status[CONSOLE_PATH]}. A 5xx status is a server error: tell the user "
            "to check that all of the server's services are running and to look at its logs. Otherwise check that "
            "the address is the one they open Dify at. Do not tell them to upgrade."
        )
    out(result)


def cmd_device_url(a):
    """Fix a difyctl device link that points at an address the user cannot open.

    The server builds verification_uri from CONSOLE_WEB_URL, or from the address
    the request came in on. Under Docker that is often an internal one such as
    http://127.0.0.1:3000. When the link is a loopback address with a different
    origin from the server the user entered, rebuild it on that server.
    """
    server = norm_server(a.server) or a.server
    v = urllib.parse.urlsplit(a.verification_uri)
    srv = urllib.parse.urlsplit(server)
    same_origin = (v.scheme, v.netloc) == (srv.scheme, srv.netloc)
    if not same_origin and (v.hostname or "") in LOOPBACK_HOSTS:
        fixed = urllib.parse.urlunsplit((srv.scheme, srv.netloc, v.path or "/device", v.query, ""))
        out(
            {
                "url": fixed,
                "rewritten": True,
                "original": a.verification_uri,
                "note": "the server's CONSOLE_WEB_URL points at an internal address; set it to the URL you open Dify at",
            }
        )
    else:
        out({"url": a.verification_uri, "rewritten": False})


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    s = p.add_subparsers(dest="cmd", required=True)
    x = s.add_parser("detect")
    x.add_argument("server")
    s.add_parser("where")
    x = s.add_parser("device-url")
    x.add_argument("server")
    x.add_argument("verification_uri")
    a = p.parse_args()
    {"detect": cmd_detect, "where": cmd_where, "device-url": cmd_device_url}[a.cmd](a)


if __name__ == "__main__":
    try:
        main()
    except Failure as e:
        out({"error": e.detail}, 1)
