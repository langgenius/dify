#!/usr/bin/env python3
"""dify_api.py: call Dify's public Service API and Knowledge API.

Works with Dify Cloud and self-hosted Dify. Standard library only.
Every command prints one JSON object on stdout. API keys never appear in output.

Keys
  An app API key (app-...) belongs to one published app; a Knowledge API key
  (dataset-...) covers the workspace's knowledge bases. Keys are stored under an
  alias in ~/.config/dify-claude-plugin/keys.json (mode 0600), or passed in the
  DIFY_API_KEY environment variable with --alias env.

  key set <alias> [--base-url URL] [--workspace-id ID] [--replace] [--stdin]
                                     prompt for the key without echo and save it for one target
                                     (--stdin: read it from a pipe)
  key list                           aliases, base URLs and key prefixes
  key remove <alias>

Apps (app key)
  app info <alias>                   name, mode, input form
  app run <alias> [--inputs JSON|@file] [--query TEXT] [--conversation-id ID]
  app test <alias> <cases.json>      run every case and apply exact/contains checks
  app run-detail <alias> <run_id>    a workflow run's status, outputs, error, timing
  app logs <alias> [--status failed|succeeded|stopped] [--limit N]

Knowledge (dataset key)
  kb list <alias>
  kb create <alias> --name NAME [--description TEXT] [--embedding-model M --embedding-provider P]
  kb add <alias> <dataset_id> <path> [<path> ...] [--chunk-separator S] [--chunk-size N] [--chunk-overlap N]
                                     .txt/.md as text, others as file upload; Dify's automatic
                                     chunking unless a --chunk-* option is given
  kb delete <alias> <dataset_id> --confirm-name NAME   delete a knowledge base and its documents
  kb status <alias> <dataset_id> <batch>
  kb retrieve <alias> <dataset_id> --query TEXT [--top-k N]

Base URL: Dify Cloud is https://api.dify.ai/v1 (default). Self-hosted is
https://<your-dify-host>/v1.
"""
import argparse
import getpass
import json
import mimetypes
import os
import pathlib
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

CLOUD_BASE = "https://api.dify.ai/v1"
USER = "dify-claude-plugin"
CONF_DIR = pathlib.Path(os.environ.get("XDG_CONFIG_HOME", pathlib.Path.home() / ".config")) / "dify-claude-plugin"
KEYS_FILE = CONF_DIR / "keys.json"
KEY_SHAPE = re.compile(r"^(app|dataset)-[A-Za-z0-9_-]{4,}$")
TEXT_EXT = {".txt", ".md", ".markdown"}


def out(obj, code=0):
    print(json.dumps(obj, ensure_ascii=False, indent=2))
    sys.exit(code)


class Failure(Exception):
    """A command error. main() prints it; `app test` records it on the case and goes on."""

    def __init__(self, message, **extra):
        super().__init__(message)
        self.detail = {"message": message, **extra}


def fail(message, **extra):
    raise Failure(message, **extra)


# ---------- key store ----------

def load_keys():
    try:
        return json.loads(KEYS_FILE.read_text())
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        fail(f"cannot read {KEYS_FILE}: {e}")


def save_keys(keys):
    CONF_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(CONF_DIR, 0o700)
    tmp = KEYS_FILE.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(keys, f, indent=2)
    os.replace(tmp, KEYS_FILE)


def resolve(alias):
    if alias == "env":
        key = os.environ.get("DIFY_API_KEY")
        if not key:
            fail("DIFY_API_KEY is not set")
        return {"key": key, "base_url": os.environ.get("DIFY_API_BASE", CLOUD_BASE).rstrip("/")}
    keys = load_keys()
    if alias not in keys:
        fail(f"no key saved as {alias!r}", hint=f"ask the user to run: python3 {pathlib.Path(__file__).resolve()} key set {alias}")
    return keys[alias]


def norm_base(url):
    """The Service API always lives under /v1; add it when the user gave only the host."""
    url = (url or CLOUD_BASE).strip().rstrip("/")
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    return url if urllib.parse.urlsplit(url).path else url + "/v1"


def checked_key(a):
    cfg = resolve(a.alias)
    if a.expect_base_url and norm_base(cfg["base_url"]) != norm_base(a.expect_base_url):
        fail("API base URL mismatch. Select a different alias for this server.")
    bound = cfg.get("workspace_id")
    expected = a.expect_workspace_id or os.environ.get("DIFY_WORKSPACE_ID")
    if expected and expected != bound:
        fail("Workspace mismatch or unbound alias. Use a key saved for the intended workspace.")
    return cfg


def mask(key):
    prefix = key.split("-", 1)[0] + "-" if "-" in key[:9] else ""
    return prefix + "…" + key[-4:] if len(key) > 12 else "…"


# ---------- http ----------

def request(cfg, method, path, body=None, query=None, stream=False, multipart=None, timeout=300):
    url = cfg["base_url"] + path
    if query:
        url += "?" + urllib.parse.urlencode({k: v for k, v in query.items() if v is not None})
    headers = {"Authorization": f"Bearer {cfg['key']}", "User-Agent": "dify-claude-plugin"}
    data = None
    if multipart is not None:
        boundary = uuid.uuid4().hex
        data = encode_multipart(multipart, boundary)
        headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
    elif body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        resp = urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            detail = json.loads(raw)
        except ValueError:
            detail = raw[:2000]
        if isinstance(detail, str) and detail.lstrip().lower().startswith(("<!doctype", "<html")):
            fail(f"HTTP {e.code} from {method} {path}: {cfg['base_url']} answered with a web page, not the Dify API",
                 http_status=e.code, hint="check the key's base URL: it is the server address followed by /v1 "
                 "(Dify Cloud: https://api.dify.ai/v1). Save the key again with the right --base-url")
        if e.code == 429 or (e.code == 403 and "rate limit" in json.dumps(detail).lower()):
            # Dify Cloud answers a plan's Knowledge API rate limit with 403 "forbidden", which reads like a bad key.
            fail(f"rate limited: HTTP {e.code} from {method} {path}. The key is fine; the plan allows only so many "
                 "requests a minute", http_status=e.code, rate_limited=True, server=detail,
                 hint="wait about a minute and run it again; space out repeated calls")
        fail(f"HTTP {e.code} from {method} {path}", http_status=e.code, server=detail)
    except urllib.error.URLError as e:
        fail(f"cannot reach {cfg['base_url']}: {e.reason}")
    except (ValueError, OSError) as e:  # a malformed base URL, or the connection dropped
        fail(f"cannot call {cfg['base_url']}: {e}")
    if stream:
        return resp
    raw = resp.read().decode("utf-8", "replace")
    try:
        return json.loads(raw) if raw else {}
    except ValueError:
        fail(f"{method} {path}: {cfg['base_url']} did not answer with JSON",
             hint="check the key's base URL: it is the server address followed by /v1")


def encode_multipart(parts, boundary):
    buf = bytearray()
    for name, value in parts:
        buf += f"--{boundary}\r\n".encode()
        if isinstance(value, pathlib.Path):
            ctype = mimetypes.guess_type(value.name)[0] or "application/octet-stream"
            buf += f'Content-Disposition: form-data; name="{name}"; filename="{value.name}"\r\nContent-Type: {ctype}\r\n\r\n'.encode()
            buf += value.read_bytes()
        else:
            buf += f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode() + str(value).encode()
        buf += b"\r\n"
    buf += f"--{boundary}--\r\n".encode()
    return bytes(buf)


def read_sse(resp):
    for line in resp:
        line = line.decode("utf-8", "replace").strip()
        if line.startswith("data:"):
            payload = line[5:].strip()
            if payload:
                try:
                    yield json.loads(payload)
                except ValueError:
                    continue


# ---------- apps ----------

def parse_json_arg(value):
    if value is None:
        return {}
    if value.startswith("@"):
        try:
            value = pathlib.Path(value[1:]).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as e:
            fail(f"cannot read {value[1:]}: {e}")
    try:
        return json.loads(value)
    except ValueError as e:
        fail(f"not valid JSON: {e}")


def load_cases(path):
    """Read a cases file: a list of case objects, or {"cases": [...]}."""
    cases = parse_json_arg("@" + path)
    if isinstance(cases, dict):
        cases = cases.get("cases")
    if not isinstance(cases, list) or not all(isinstance(c, dict) for c in cases):
        fail(f"{path} is not a list of cases", hint='expected [{"id": "A1", "inputs": {...}, "expect": {...}}, ...]')
    if not cases:
        fail(f"{path} has no cases")
    return cases


def app_mode(cfg):
    return request(cfg, "GET", "/info").get("mode")


def run_app(cfg, mode, inputs, query=None, conversation_id=None):
    started = time.time()
    if mode == "workflow":
        r = request(cfg, "POST", "/workflows/run", {"inputs": inputs, "response_mode": "blocking", "user": USER})
        d = r.get("data") or {}
        return {"mode": mode, "status": d.get("status"), "outputs": d.get("outputs"), "error": d.get("error"),
                "workflow_run_id": r.get("workflow_run_id") or d.get("id"), "elapsed_time": d.get("elapsed_time"),
                "total_tokens": d.get("total_tokens")}
    if mode == "completion":
        r = request(cfg, "POST", "/completion-messages", {"inputs": inputs, "response_mode": "blocking", "user": USER})
        return {"mode": mode, "status": "succeeded", "answer": r.get("answer"), "message_id": r.get("message_id")}
    # chat, advanced-chat, agent-chat: stream and fold (agent apps only stream).
    if not query:
        fail("this is a chat app: pass --query")
    body = {"inputs": inputs, "query": query, "response_mode": "streaming", "user": USER}
    if conversation_id:
        body["conversation_id"] = conversation_id
    resp = request(cfg, "POST", "/chat-messages", body, stream=True)
    answer, result = [], {"mode": mode, "status": "succeeded"}
    for ev in read_sse(resp):
        kind = ev.get("event")
        if kind in ("message", "agent_message"):
            answer.append(ev.get("answer", ""))
        elif kind == "message_replace":
            answer = [ev.get("answer", "")]
        elif kind == "workflow_finished":
            d = ev.get("data") or {}
            result.update(status=d.get("status"), outputs=d.get("outputs"), error=d.get("error"),
                          workflow_run_id=ev.get("workflow_run_id") or d.get("id"))
        elif kind == "message_end":
            meta = ev.get("metadata") or {}
            result["usage"] = meta.get("usage")
            result["retriever_resources"] = [
                {k: r.get(k) for k in ("dataset_name", "document_name", "score")} for r in meta.get("retriever_resources") or []
            ]
        elif kind == "error":
            result.update(status="failed", error=ev.get("message"), code=ev.get("code"))
        if ev.get("conversation_id"):
            result["conversation_id"] = ev["conversation_id"]
        if ev.get("message_id"):
            result["message_id"] = ev["message_id"]
    result["answer"] = "".join(answer)
    result["elapsed_time"] = round(time.time() - started, 2)
    return result


def check_case(case, result):
    """Apply exact/contains checks. 'judged' cases are left for the agent to grade."""
    expect = case.get("expect") or {}
    text = result.get("answer")
    if text is None:
        outputs = result.get("outputs") or {}
        field = expect.get("output")
        if field and result.get("status") in ("succeeded", None) and field not in outputs:
            return "fail", f"the app has no output named {field!r}; it returned: {', '.join(sorted(outputs)) or 'nothing'}"
        text = outputs.get(field) if field else json.dumps(outputs, ensure_ascii=False)
    text = "" if text is None else str(text)
    if result.get("status") not in ("succeeded", None):
        return "fail", f"run status {result.get('status')}: {result.get('error')}"
    kind = expect.get("check", "judged")
    if kind not in ("exact", "contains", "judged"):
        return "fail", f"unknown check {kind!r}: use exact, contains or judged"
    if kind == "exact":
        ok = text.strip() == str(expect.get("value", "")).strip()
        return ("pass" if ok else "fail"), None if ok else f"expected exactly {expect.get('value')!r}"
    if kind == "contains":
        values = expect.get("value")
        values = values if isinstance(values, list) else [values]
        missing = [v for v in values if str(v) not in text]
        return ("pass" if not missing else "fail"), None if not missing else f"missing {missing}"
    return "needs_judgement", expect.get("rubric")


def cmd_app(a):
    cfg = checked_key(a)
    if a.action == "info":
        info = request(cfg, "GET", "/info")
        params = request(cfg, "GET", "/parameters")
        form = []
        for item in params.get("user_input_form") or []:
            for ftype, spec in item.items():
                form.append({"variable": spec.get("variable"), "type": ftype, "label": spec.get("label"),
                             "required": spec.get("required"), "options": spec.get("options") or None})
        out({"name": info.get("name"), "mode": info.get("mode"), "description": info.get("description"),
             "inputs": form, "opening_statement": params.get("opening_statement") or None})
    if a.action == "run":
        mode = app_mode(cfg)
        out(run_app(cfg, mode, parse_json_arg(a.inputs), a.query, a.conversation_id))
    if a.action == "test":
        cases = load_cases(a.cases)
        mode = app_mode(cfg)
        results = []
        for c in cases:
            try:
                r = run_app(cfg, mode, c.get("inputs") or {}, c.get("query"))
            except Failure as e:  # one refused case must not lose the others
                server = e.detail.get("server")
                message = server.get("message") if isinstance(server, dict) else None
                r = {"mode": mode, "status": "error", "error": message or e.detail["message"], "detail": e.detail}
            verdict, note = check_case(c, r)
            results.append({"id": c.get("id"), "verdict": verdict, "note": note, "result": r})
        summary = {v: sum(1 for r in results if r["verdict"] == v) for v in ("pass", "fail", "needs_judgement")}
        out({"mode": mode, "summary": summary, "results": results}, 0 if summary["fail"] == 0 else 1)
    if a.action == "run-detail":
        out(request(cfg, "GET", f"/workflows/run/{a.run_id}"))
    if a.action == "logs":
        r = request(cfg, "GET", "/workflows/logs", query={"status": a.status, "limit": a.limit, "page": 1})
        rows = []
        for row in r.get("data") or []:
            run = row.get("workflow_run") or {}
            rows.append({"workflow_run_id": run.get("id"), "status": run.get("status"), "error": run.get("error"),
                         "elapsed_time": run.get("elapsed_time"), "total_tokens": run.get("total_tokens"),
                         "created_at": row.get("created_at"), "created_from": row.get("created_from")})
        out({"total": r.get("total"), "logs": rows})


# ---------- knowledge ----------

def read_text_file(path):
    """Text and the encoding it was read in. Chinese Windows files are often GBK, not UTF-8."""
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else None, "gb18030"):
        if encoding:
            try:
                return raw.decode(encoding), "utf-8" if encoding == "utf-8-sig" else encoding
            except UnicodeDecodeError:
                continue
    fail("cannot tell the text encoding; save the file as UTF-8 and try again")


def process_rule(a):
    """Dify's automatic chunking, or a custom one when any --chunk-* option is given. Checked before any upload."""
    if a.chunk_separator is None and a.chunk_size is None and a.chunk_overlap is None:
        return {"mode": "automatic"}
    # Dify accepts 50-4000 tokens; a value outside that can leave a document in an error state.
    if a.chunk_size is not None and not 50 <= a.chunk_size <= 4000:
        fail(f"--chunk-size {a.chunk_size} is out of range: Dify accepts 50 to 4000 tokens. Nothing was uploaded")
    size = a.chunk_size or 500
    if a.chunk_overlap is not None and not 0 <= a.chunk_overlap < size:
        fail(f"--chunk-overlap {a.chunk_overlap} must be at least 0 and smaller than the chunk size ({size}). "
             "Nothing was uploaded")
    if a.chunk_separator is not None and not a.chunk_separator:
        fail("--chunk-separator is empty. Nothing was uploaded")
    return {"mode": "custom", "rules": {
        "pre_processing_rules": [{"id": "remove_extra_spaces", "enabled": True},
                                 {"id": "remove_urls_emails", "enabled": False}],
        # Dify turns a typed "\n" into a newline, so "\n## " splits Markdown at each level-2 heading.
        "segmentation": {"separator": a.chunk_separator if a.chunk_separator is not None else "\n\n",
                         "max_tokens": a.chunk_size or 500, "chunk_overlap": a.chunk_overlap or 0}}}


def cmd_kb(a):
    cfg = checked_key(a)
    if a.action == "list":
        r = request(cfg, "GET", "/datasets", query={"page": 1, "limit": 100})
        out({"datasets": [{k: d.get(k) for k in ("id", "name", "description", "document_count", "indexing_technique")}
                          for d in r.get("data") or []]})
    if a.action == "create":
        body = {"name": a.name, "description": a.description or "",
                "indexing_technique": "high_quality", "permission": "only_me"}
        if a.embedding_model:
            # Without these Dify uses the workspace default embedding model and refuses when none is set.
            body["embedding_model"] = a.embedding_model
            body["embedding_model_provider"] = a.embedding_provider
        r = request(cfg, "POST", "/datasets", body)
        out({"id": r.get("id"), "name": r.get("name"), "indexing_technique": r.get("indexing_technique")})
    if a.action == "add":
        rule = process_rule(a)
        added, failed = [], []
        for p in a.paths:  # one bad file must not lose the batch ids of the files already uploaded
            path = pathlib.Path(p)
            settings = {"indexing_technique": "high_quality", "process_rule": rule}
            try:
                if not path.is_file():
                    fail("not a file")
                if path.suffix.lower() in TEXT_EXT:
                    text, encoding = read_text_file(path)
                    if not text.strip():
                        fail("the file is empty")
                    r = request(cfg, "POST", f"/datasets/{a.dataset_id}/document/create-by-text",
                                {"name": path.name, "text": text, **settings})
                else:
                    encoding = None
                    r = request(cfg, "POST", f"/datasets/{a.dataset_id}/document/create-by-file",
                                multipart=[("data", json.dumps(settings)), ("file", path)])
            except Failure as e:
                failed.append({"file": p, **e.detail})
                continue
            except OSError as e:
                failed.append({"file": p, "message": str(e)})
                continue
            doc = r.get("document") or {}
            row = {"file": p, "document_id": doc.get("id"), "batch": r.get("batch"),
                   "indexing_status": doc.get("indexing_status")}
            if encoding and encoding != "utf-8":
                row["read_as"] = encoding
            added.append(row)
        out({"added": added, "failed": failed}, 1 if failed else 0)
    if a.action == "delete":
        # Deleting is permanent, so the caller names the knowledge base twice: by id and by its current name.
        d = request(cfg, "GET", f"/datasets/{a.dataset_id}")
        if d.get("name") != a.confirm_name:
            fail(f"not deleted: knowledge base {a.dataset_id} is named {d.get('name')!r}, not {a.confirm_name!r}",
                 hint="pass its exact current name with --confirm-name")
        request(cfg, "DELETE", f"/datasets/{a.dataset_id}")
        out({"deleted": a.dataset_id, "name": d.get("name"), "documents": d.get("document_count")})
    if a.action == "status":
        r = request(cfg, "GET", f"/datasets/{a.dataset_id}/documents/{a.batch}/indexing-status")
        out({"documents": [{k: d.get(k) for k in ("id", "indexing_status", "completed_segments", "total_segments", "error")}
                           for d in r.get("data") or []]})
    if a.action == "retrieve":
        body = {"query": a.query}
        if a.top_k:
            body["retrieval_model"] = {"search_method": "semantic_search", "reranking_enable": False,
                                       "top_k": a.top_k, "score_threshold_enabled": False}
        r = request(cfg, "POST", f"/datasets/{a.dataset_id}/retrieve", body)
        out({"query": a.query, "records": [
            {"score": rec.get("score"), "document": ((rec.get("segment") or {}).get("document") or {}).get("name"),
             "content": ((rec.get("segment") or {}).get("content") or "")[:500]}
            for rec in r.get("records") or []]})


# ---------- keys ----------

def try_key(cfg):
    """(verdict, text): one read-only call the key's kind allows. verdict is "ok", "refused" or "unknown"."""
    key = cfg.get("key") or ""
    path, query = ("/datasets", {"page": 1, "limit": 1}) if key.startswith("dataset-") else ("/info", None)
    try:
        request(cfg, "GET", path, query=query, timeout=20)
        return "ok", "the server accepts this key"
    except Failure as e:
        status = e.detail.get("http_status")
        if status in (401, 403) and not e.detail.get("rate_limited"):
            return "refused", f"the server refused this key (HTTP {status}): check that you copied all of it"
        if status == 404 or "web page" in str(e.detail.get("message")):
            return "refused", f"{cfg['base_url']} is not this key's API address (HTTP {status}): check --base-url"
        return "unknown", f"not verified, the server could not be asked ({e.detail.get('message')})"


def cmd_key(a):
    keys = load_keys()
    if a.action == "set":
        if a.alias == "env":
            fail("env is reserved for DIFY_API_KEY")
        base = norm_base(a.base_url)
        prev = keys.get(a.alias)
        if prev and (prev.get("base_url") != base or prev.get("workspace_id") != a.workspace_id
                     or not a.replace):
            fail("Alias already in use. Pick a new alias or use --replace for the same target.")
        if a.stdin and not sys.stdin.isatty():
            key = sys.stdin.readline().strip()  # `<command that prints the key> | ... key set <alias> --stdin`
        elif not sys.stdin.isatty():
            fail("run this in your own terminal so the key is typed, not pasted into the chat",
                 hint="a terminal window of the user's own; Claude Code's `!` prompt does not work for this")
        else:
            key = getpass.getpass(f"Dify API key for {a.alias} (input hidden): ").strip()
        if not key:
            fail("no key entered")
        if not KEY_SHAPE.match(key):
            fail("that is not a Dify API key: an app key starts with app- and a Knowledge API key with dataset-. "
                 "Nothing was saved; run the command again and paste the whole key")
        verdict, check = try_key({"key": key, "base_url": base})
        if verdict == "refused":
            # Never keep a key the server turned down: every later command would fail with it.
            print(f"Not saved: {check}. Run the command again.", file=sys.stderr)
            fail(f"not saved: {check}", hint="run key set again with the right key and --base-url")
        keys[a.alias] = {"key": key, "base_url": base}
        if a.workspace_id:
            keys[a.alias]["workspace_id"] = a.workspace_id
        save_keys(keys)
        # The JSON goes to stdout for the agent; this line is for the person at the terminal.
        print(f"Saved as {a.alias!r} ({mask(key)}) in {KEYS_FILE}. Check: {check}. "
              "Go back to the chat and reply \"done\".", file=sys.stderr)
        out({"saved": a.alias, "base_url": keys[a.alias]["base_url"], "key": mask(key), "file": str(KEYS_FILE),
             "check": check})
    if a.action == "list":
        out({"keys": [{"alias": k, "base_url": v.get("base_url"), "workspace_id": v.get("workspace_id"),
                       "key": mask(v.get("key") or "")} for k, v in sorted(keys.items()) if isinstance(v, dict)]})
    if a.action == "remove":
        existed = keys.pop(a.alias, None) is not None
        save_keys(keys)
        out({"removed": a.alias if existed else None})


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="group", required=True)

    k = sub.add_parser("key").add_subparsers(dest="action", required=True)
    s = k.add_parser("set"); s.add_argument("alias"); s.add_argument("--base-url")
    s.add_argument("--workspace-id", help="workspace this credential belongs to (user supplied)")
    s.add_argument("--replace", action="store_true", help="rotate an alias for the same target")
    s.add_argument("--stdin", action="store_true", help="read the key from a pipe instead of asking (your own terminal only)")
    k.add_parser("list")
    r = k.add_parser("remove"); r.add_argument("alias")

    ap = sub.add_parser("app").add_subparsers(dest="action", required=True)
    x = ap.add_parser("info"); x.add_argument("alias")
    x = ap.add_parser("run"); x.add_argument("alias"); x.add_argument("--inputs"); x.add_argument("--query"); x.add_argument("--conversation-id")
    x = ap.add_parser("test"); x.add_argument("alias"); x.add_argument("cases")
    x = ap.add_parser("run-detail"); x.add_argument("alias"); x.add_argument("run_id")
    x = ap.add_parser("logs"); x.add_argument("alias"); x.add_argument("--status", choices=["failed", "succeeded", "stopped"]); x.add_argument("--limit", type=int, default=20)

    kb = sub.add_parser("kb").add_subparsers(dest="action", required=True)
    x = kb.add_parser("list"); x.add_argument("alias")
    x = kb.add_parser("create"); x.add_argument("alias"); x.add_argument("--name", required=True); x.add_argument("--description")
    x.add_argument("--embedding-model", help="embedding model name; default: the workspace default")
    x.add_argument("--embedding-provider", help="its provider, e.g. langgenius/openai/openai")
    x = kb.add_parser("add"); x.add_argument("alias"); x.add_argument("dataset_id"); x.add_argument("paths", nargs="+")
    x.add_argument("--chunk-separator", help='split chunks at this text, e.g. "\\n## " for Markdown headings (default: Dify\'s automatic rules)')
    x.add_argument("--chunk-size", type=int, help="largest chunk, in tokens (custom chunking; default 500)")
    x.add_argument("--chunk-overlap", type=int, help="tokens shared by neighbouring chunks (custom chunking; default 0)")
    x = kb.add_parser("delete"); x.add_argument("alias"); x.add_argument("dataset_id")
    x.add_argument("--confirm-name", required=True, help="the knowledge base's exact current name; nothing is deleted if it differs")
    x = kb.add_parser("status"); x.add_argument("alias"); x.add_argument("dataset_id"); x.add_argument("batch")
    x = kb.add_parser("retrieve"); x.add_argument("alias"); x.add_argument("dataset_id"); x.add_argument("--query", required=True); x.add_argument("--top-k", type=int)

    for commands in (ap, kb):
        for parser in commands.choices.values():
            parser.add_argument("--expect-base-url", help="require this API base URL before making requests")
            parser.add_argument("--expect-workspace-id", help="require a matching saved workspace binding")

    a = p.parse_args()
    {"key": cmd_key, "app": cmd_app, "kb": cmd_kb}[a.group](a)


if __name__ == "__main__":
    try:
        main()
    except Failure as e:
        out({"error": e.detail}, 1)
