#!/usr/bin/env python3
"""model_status.py: does the workspace have an LLM ready to use?

Path A (difyctl) helper. Reads every page of `difyctl get model --model-type llm`
and prints one JSON object: active_count, the active models, and whether every
page was read. Read-only.

usage: model_status.py [--difyctl PATH] [--model-type llm]
"""

import argparse
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from cli_result import query  # noqa: E402
import difyctl_setup  # noqa: E402

# What difyctl reports when a catalog rejects the pagination arguments.
UNKNOWN_FLAG_ERRORS = {"usage_invalid_flag", "usage_unknown_flag", "unknown_flag", "usage", "exit 2"}


def rows(obj):
    if isinstance(obj, list):
        return obj
    if isinstance(obj, dict):
        for k in ("data", "items", "rows", "models", "result"):
            v = obj.get(k)
            if isinstance(v, list):
                return v
            if isinstance(v, dict):
                inner = rows(v)
                if inner is not None:
                    return inner
    return None


def has_more(obj):
    if isinstance(obj, dict):
        if obj.get("has_more") is True:
            return True
        return any(has_more(v) for v in obj.values() if isinstance(v, dict))
    return False


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--difyctl", default=difyctl_setup.find()[0] or "difyctl")
    p.add_argument("--model-type", default="llm")
    a = p.parse_args()
    base = [a.difyctl, "get", "model", "--model-type", a.model_type, "--json"]

    first, error = query(base + ["--limit", "100"], timeout=120)
    paged = True
    # Only retry older catalogs that reject pagination arguments.
    if error in UNKNOWN_FLAG_ERRORS:
        first, error = query(base, timeout=120)
        paged = False
    first_rows = rows(first)
    if first_rows is None or error:
        error = error or "unexpected model response"
        print(json.dumps({"error": error, "active_count": None, "complete": False}))
        sys.exit(1)

    all_rows, page, result = first_rows, 1, first
    while has_more(result):
        if not paged or page >= 50:
            error = "pagination incomplete"
            break
        page += 1
        result, error = query(base + ["--limit", "100", "--page", str(page)], timeout=120)
        batch = rows(result)
        if error or batch is None:
            error = error or "unexpected model response"
            break
        all_rows += batch

    active = [r for r in all_rows if isinstance(r, dict) and r.get("status") == "active"]
    statuses = sorted({str(r.get("status")) for r in all_rows if isinstance(r, dict)})
    print(
        json.dumps(
            {
                "active_count": len(active),
                "total": len(all_rows),
                "complete": error is None,
                **({"error": error} if error else {}),
                "statuses_seen": statuses,
                "active_not_shown": max(0, len(active) - 30),  # the list below stops at 30; the rest: difyctl get model
                "active": [
                    {
                        "provider": r.get("provider"),
                        "model": r.get("model") or r.get("name"),
                        "node_model": r.get("node_model"),
                    }
                    for r in active
                ][:30],
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
