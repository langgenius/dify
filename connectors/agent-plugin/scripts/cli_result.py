"""Decode difyctl responses without forwarding raw stderr or credentials."""

import json
import re
import subprocess


def failure(result):
    for stream in (result.stderr, result.stdout):
        try:
            body = json.loads(stream)
        except ValueError:
            continue
        err = body.get("error") if isinstance(body, dict) else None
        if not isinstance(err, dict):
            continue
        code = str(err.get("code", "unknown"))
        status = err.get("http_status")
        if not re.fullmatch(r"[a-zA-Z0-9_]{1,64}", code):
            code = "unknown"
        message = str(err.get("message", ""))
        if "EPERM" in message or "EACCES" in message:
            code = "config_permission_denied"
        return code + (f" (HTTP {status})" if isinstance(status, int) else "")
    for marker in ("EPERM", "EACCES", "ENOTFOUND", "ECONNREFUSED", "ETIMEDOUT"):
        if marker in result.stderr:
            return marker
    return f"exit {result.returncode}"


def query(cmd, timeout=60):
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return None, "timeout"
    except OSError as exc:
        return None, type(exc).__name__
    if result.returncode:
        return None, failure(result)
    try:
        data = json.loads(result.stdout)
    except ValueError:
        return None, "invalid JSON"
    if isinstance(data, dict) and data.get("error"):
        return None, failure(result)
    if not isinstance(data, (list, dict)):
        return None, "unexpected response"
    return data, None
