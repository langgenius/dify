"""Probe a published x → out echo workflow, or summarize its sampled RPC records."""

import argparse
import json
import math
import os
import sys
import time
import uuid
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from urllib.request import HTTPRedirectHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def probe(url, mode, input_name="x"):
    """Require a successful echo; emit identifiers and timings only."""
    marker = uuid.uuid4().hex
    body = {
        "inputs": {input_name: marker},
        "response_mode": mode,
        "user": "runner-benchmark",
    }
    request = Request(
        url,
        data=json.dumps(body).encode(),
        headers={
            "Authorization": "Bearer " + os.environ["DIFY_BENCH_KEY"],
            "Content-Type": "application/json",
        },
    )
    opener = build_opener(NoRedirect)
    result = {"role": "http_client", "method": mode}
    start = time.monotonic()
    with opener.open(request, timeout=180) as response:
        if mode == "blocking":
            event = json.load(response)
        else:
            for line in response:
                if line.startswith(b"data:"):
                    event = json.loads(line[5:])
                    result.setdefault("first_ms", (time.monotonic() - start) * 1000)
                    if event["event"] == "error":
                        raise RuntimeError("workflow stream error")
                    if event["event"] == "workflow_finished":
                        break
            else:
                raise RuntimeError("stream closed before workflow_finished")
        result["duration_ms"] = (time.monotonic() - start) * 1000
        if (
            event["data"]["status"] != "succeeded"
            or event["data"]["outputs"]["out"] != marker
        ):
            raise RuntimeError("echo validation failed")
        result["run_id"] = str(uuid.UUID(event["workflow_run_id"]))
    return result


def summarize(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[row["role"], row["method"]].append(row)
    for (role, method), group in sorted(groups.items()):
        counts = Counter(row["run_id"] for row in group)
        summary = {
            "role": role,
            "method": method,
            "runs": len(counts),
            "calls": len(group),
        }
        metrics = {"calls_per_run": list(counts.values())}
        for key in (
            "duration_ms",
            "first_ms",
            "terminal_ms",
            "startup_ms",
            "queue_wait_ms",
            "sql_ms",
            "redis_ms",
            "poll_wait_ms",
            "reads",
            "empty_pages",
            "batch_size",
        ):
            if (
                method == "AttachEventStream"
                and role == "runner_server"
                and key in ("poll_wait_ms", "reads", "empty_pages")
            ) or (method == "PublishReplay" and key == "batch_size"):
                metrics[key] = [row.get(key, 0) for row in group]
            else:
                metrics[key] = [row[key] for row in group if key in row]
        for key, values in metrics.items():
            if values:
                values.sort()
                summary[key] = {
                    f"p{p}": round(values[math.ceil(len(values) * p / 100) - 1], 3)
                    for p in (50, 95)
                }
        print(json.dumps(summary))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", help="Full /v1/workflows/run URL")
    parser.add_argument(
        "--input-name", default="x", help="Text input echoed by the workflow as out"
    )
    parser.add_argument(
        "--mode", choices=["blocking", "streaming"], default="streaming"
    )
    parser.add_argument("--concurrency", type=int, choices=[4, 8, 16], default=4)
    parser.add_argument("--runs", type=int, default=64)
    parser.add_argument("--warmups", type=int, default=8)
    parser.add_argument(
        "--report",
        help="Measured HTTP JSONL file; read combined service logs from stdin",
    )
    args = parser.parse_args()
    if args.report:
        with open(args.report) as source:
            rows = [json.loads(line) for line in source]
        measured = {row["run_id"] for row in rows}
        for line in sys.stdin:
            start = line.find('{"audit":')
            if start >= 0:
                try:
                    row, _ = json.JSONDecoder().raw_decode(line[start:])
                except ValueError:
                    continue
                if row.get("audit") == "runner_rpc" and row.get("run_id") in measured:
                    rows.append(row)
        summarize(rows)
        return
    if not args.url or args.runs < 1 or args.warmups < 0:
        parser.error("provide --url, positive --runs and nonnegative --warmups")
    with ThreadPoolExecutor(args.concurrency) as pool:

        def one(_):
            return probe(args.url, args.mode, args.input_name)

        list(pool.map(one, range(args.warmups)))
        start = time.monotonic()
        rows = list(pool.map(one, range(args.runs)))
        elapsed = time.monotonic() - start
    if len({row["run_id"] for row in rows}) != args.runs:
        raise RuntimeError("duplicate workflow run")
    for row in rows:
        print(json.dumps(row))
    print(f"{args.runs} measured, {args.runs / elapsed:.2f} QPS", file=sys.stderr)


if __name__ == "__main__":
    main()
