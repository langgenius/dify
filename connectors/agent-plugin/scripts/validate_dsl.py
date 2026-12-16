#!/usr/bin/env python3
"""validate_dsl.py: offline structural check for a Dify app DSL file.

Catches the mistakes that make an import fail or a run break, before the file
reaches a Dify server. It also finds the variable references that the Dify
console marks "Invalid variable" and refuses to publish, which the server's own
checks (difyctl `check console_app dsl` and `check console_app release`) let
through. It does not replace those checks, which also know node schemas,
installed models and plugins.

usage: python3 validate_dsl.py app.yml [--json]
exit:  0 no errors (warnings allowed), 1 errors found, 2 cannot read the file
"""
import json
import re
import shutil
import subprocess
import sys

try:
    import yaml
except ImportError:
    yaml = None  # JSON files and Ruby's YAML reader still work

MODES = {"workflow", "advanced-chat"}
BRANCH_TYPES = {"if-else", "question-classifier"}
SYSTEM_ROOTS = {"sys", "env", "conversation"}
SECRET_PATTERNS = [
    # A key starts a word and has digits or capitals in it: "risk-assessment-and-recommendation" is a name, not a key.
    re.compile(r"(?<![A-Za-z0-9_\-])sk-(?=[A-Za-z0-9_\-]*[0-9A-Z])[A-Za-z0-9_\-]{20,}"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]{20,}"),
    re.compile(r"(?<![A-Za-z0-9_\-])(?:app|dataset)-(?=[A-Za-z0-9]*[0-9])[A-Za-z0-9]{20,}"),
    re.compile(r"(?<![A-Za-z0-9_])dpat_[A-Za-z0-9]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
]
REF_TEXT = re.compile(r"\{\{#([A-Za-z0-9_\-]+)\.([A-Za-z0-9_\-.]+)#\}\}")


# What the console offers as outputs, per node type. None: not known offline, so not checked.
FIXED_OUTPUTS = {
    "llm": {"text", "reasoning_content", "usage"},
    "knowledge-retrieval": {"result"},
    "knowledge-retrieval-v2": {"result"},
    "template-transform": {"output"},
    "question-classifier": {"class_name", "class_label", "usage"},
    "http-request": {"body", "status_code", "headers", "files"},
    "iteration": {"output"},
    "document-extractor": {"text"},
    "list-operator": {"result", "first_record", "last_record"},
}


class CannotRead(Exception):
    pass


def load(raw):
    """Parse the DSL: JSON, then PyYAML, then Ruby (which macOS ships with)."""
    try:
        return json.loads(raw)
    except ValueError:
        pass
    if yaml is not None:
        try:
            return yaml.safe_load(raw)
        except yaml.YAMLError as e:
            raise CannotRead(f"cannot read YAML: {e}")
    if shutil.which("ruby"):
        code = "STDIN.set_encoding('UTF-8'); STDOUT.set_encoding('UTF-8'); puts JSON.generate(YAML.safe_load(STDIN.read, aliases: true))"
        run = subprocess.run(["ruby", "-EUTF-8:UTF-8", "-ryaml", "-rjson", "-e", code], input=raw.encode("utf-8"), capture_output=True)
        if run.returncode == 0:
            return json.loads(run.stdout.decode("utf-8"))
        raise CannotRead("cannot read YAML: " + run.stderr.decode("utf-8", "replace").strip()[:300])
    raise CannotRead("PyYAML is not installed. Run: python3 -m pip install --user pyyaml")


def node_outputs(data):
    """Names other nodes may use from this node, or None when they are not known offline."""
    t = data.get("type")
    if t == "start":
        out = {str(v.get("variable")) for v in data.get("variables") or []}
    elif t == "code":
        out = set(data.get("outputs") or {})
    elif t == "parameter-extractor":
        return None if not data.get("parameters") else {str(p.get("name")) for p in data["parameters"]} | {"__is_success", "__reason", "__usage", "error_message", "error_type"}
    elif t in ("variable-aggregator", "variable-assigner"):
        adv = data.get("advanced_settings") or {}
        out = {str(g.get("group_name")) for g in adv.get("groups") or []} if adv.get("group_enabled") else {"output"}
    elif t == "loop":
        out = {str(v.get("label")) for v in data.get("loop_variables") or []}
    elif t in FIXED_OUTPUTS:
        out = set(FIXED_OUTPUTS[t])
        if t == "llm" and data.get("structured_output_enabled") and (((data.get("structured_output") or {}).get("schema")) or {}).get("properties"):
            out.add("structured_output")
    else:
        return None
    if data.get("error_strategy"):
        out |= {"error_message", "error_type"}
    return out


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    path, as_json = argv[1], "--json" in argv
    errors, warnings = [], []

    def err(loc, msg):
        errors.append({"loc": loc, "message": msg})

    def warn(loc, msg):
        warnings.append({"loc": loc, "message": msg})

    try:
        with open(path, encoding="utf-8") as f:
            raw = f.read()
        doc = load(raw)
    except (OSError, CannotRead) as e:
        print(json.dumps({"valid": False, "errors": [{"loc": "", "message": str(e)}], "warnings": []}, ensure_ascii=False))
        return 2

    if any(pat.search(raw) for pat in SECRET_PATTERNS):
        err("", "looks like a secret (API key or token) is in the file; remove it, set credentials in Dify instead")

    if not isinstance(doc, dict):
        err("", "top level must be a mapping")
        return report(path, errors, warnings, as_json)

    if doc.get("kind") != "app":
        err("kind", "must be 'app'")
    if not isinstance(doc.get("version"), str):
        err("version", "must be a quoted string such as '0.4.0'")
    app = doc.get("app") or {}
    mode = app.get("mode")
    if mode not in MODES:
        err("app.mode", f"must be one of {sorted(MODES)} for a Workflow or Chatflow app, got {mode!r}")
    if not app.get("name"):
        err("app.name", "is required")

    graph = ((doc.get("workflow") or {}).get("graph")) or {}
    raw_nodes, raw_edges = graph.get("nodes") or [], graph.get("edges") or []
    if not isinstance(raw_nodes, list) or not isinstance(raw_edges, list) or not all(isinstance(x, dict) for x in raw_nodes + raw_edges):
        err("workflow.graph", "nodes and edges must be lists of mappings")
        return report(path, errors, warnings, as_json)
    nodes = [n for n in raw_nodes if n.get("type") != "custom-note"]  # sticky notes
    edges = raw_edges
    if not nodes:
        err("workflow.graph.nodes", "no nodes")
        return report(path, errors, warnings, as_json)

    by_id, types = {}, {}
    for i, n in enumerate(nodes):
        loc = f"workflow.graph.nodes[{i}]"
        nid = str(n.get("id", ""))
        data = n.get("data") or {}
        t = data.get("type")
        if not nid:
            err(loc, "node has no id")
            continue
        if nid in by_id:
            err(loc, f"duplicate node id {nid!r}")
        by_id[nid] = n
        types[nid] = t
        if not t:
            err(loc + ".data.type", "missing node type")
        if not data.get("title") and not str(t).endswith("-start"):
            warn(loc + ".data.title", f"node {nid} has no title")
        if "position" not in n:
            warn(loc + ".position", f"node {nid} has no position; the canvas may stack nodes")
        if t == "llm":
            model = data.get("model") or {}
            if not model.get("provider") or not model.get("name"):
                warn(loc + ".data.model", f"LLM node {nid} has no model; pick one in the console after import, or runs fail")
            if not data.get("prompt_template"):
                err(loc + ".data.prompt_template", f"LLM node {nid} has no prompt")
        if t == "code" and not data.get("code"):
            err(loc + ".data.code", f"code node {nid} has no code")
        if t == "answer" and mode == "workflow":
            err(loc, "answer nodes belong to Chatflow (advanced-chat); a Workflow ends with an end node")
        if t == "end" and mode == "advanced-chat":
            err(loc, "end nodes belong to Workflow; a Chatflow replies with an answer node")

    starts = [i for i, t in types.items() if t == "start" or str(t).startswith("trigger-")]
    plain = sum(1 for i in starts if types[i] == "start")
    if plain > 1 or not starts:
        err("workflow.graph.nodes", f"need exactly one start node (or a trigger), found {plain}")
    terminal = "end" if mode == "workflow" else "answer"
    if not any(t == terminal for t in types.values()):
        err("workflow.graph.nodes", f"a {mode} app needs at least one {terminal} node")

    out_handles = {}
    adj = {i: [] for i in by_id}
    for j, e in enumerate(edges):
        loc = f"workflow.graph.edges[{j}]"
        s, t = str(e.get("source", "")), str(e.get("target", ""))
        if s not in by_id:
            err(loc + ".source", f"unknown node {s!r}")
            continue
        if t not in by_id:
            err(loc + ".target", f"unknown node {t!r}")
            continue
        adj[s].append(t)
        out_handles.setdefault(s, set()).add(str(e.get("sourceHandle", "source")))

    # Every branch needs an edge.
    for nid, n in by_id.items():
        data = n.get("data") or {}
        if types[nid] == "if-else":
            want = {str(c.get("case_id")) for c in data.get("cases") or []} | {"false"}
        elif types[nid] == "question-classifier":
            want = {str(c.get("id")) for c in data.get("classes") or []}
        else:
            continue
        missing = want - out_handles.get(nid, set())
        if missing:
            warn(f"node {nid}", f"branch(es) {sorted(missing)} have no edge; a run that takes them stops there")

    # Reachability from start.
    if starts:
        seen, stack = set(), list(starts)
        while stack:
            cur = stack.pop()
            if cur in seen:
                continue
            seen.add(cur)
            stack.extend(adj.get(cur, []))
        for nid in by_id:
            if nid not in seen and not (by_id[nid].get("parentId") or (by_id[nid].get("data") or {}).get("isInIteration") or (by_id[nid].get("data") or {}).get("isInLoop")):
                warn(f"node {nid}", "not reachable from the start node")

    # Variable references, by the console's rule: the node must run before this one
    # and must offer that output. The console refuses to publish otherwise.
    def parent(nid):
        n = by_id[nid]
        data = n.get("data") or {}
        return str(n.get("parentId") or data.get("iteration_id") or data.get("loop_id") or "")

    before = {i: set() for i in by_id}
    for a, targets in adj.items():
        for b in targets:
            before[b].add(a)

    def upstream(nid):
        seen, stack = set(), list(before[nid])
        while stack:
            cur = stack.pop()
            if cur not in seen:
                seen.add(cur)
                stack.extend(before[cur])
        return seen

    available = {}
    for nid in by_id:
        ok, cur, containers = upstream(nid), nid, {nid}
        while parent(cur) in by_id:  # inside an iteration or loop: also what its container can see
            cur = parent(cur)
            if cur in containers:
                err(f"node {nid}", f"its containers (parentId, iteration_id or loop_id) loop back to node {cur!r}; a node cannot be inside itself")
                break
            containers.add(cur)
            ok |= upstream(cur) | {cur}
        ok |= {i for i in by_id if parent(i) == nid}  # a container reads its inner nodes
        available[nid] = ok

    outputs = {i: node_outputs(n.get("data") or {}) for i, n in by_id.items()}
    reported = set()

    def check_ref(nid, root, var, loc):
        if root in SYSTEM_ROOTS or root == "rag" or (nid, root, var) in reported:
            return
        reported.add((nid, root, var))
        if root not in by_id:
            err(loc, f"refers to unknown node {root!r}")
            return
        if types[root] == "loop" and root == nid:
            return
        if root not in available[nid]:
            err(loc, f"uses {root}.{var}, but node {root!r} does not run before this node; the console shows Invalid variable and refuses to publish")
            return
        known = outputs[root]
        if known is None or not var or var.startswith("sys."):
            return
        if types[root] == "iteration" and parent(nid) == root:
            known = {"item", "index"}
        if var in known:
            return
        if types[root] == "llm" and var == "structured_output":
            fix = f"set structured_output_enabled: true (not structured_output_switch_on) and a structured_output.schema with properties on node {root!r}"
        else:
            fix = f"node {root!r} offers: {', '.join(sorted(known)) or 'nothing'}"
        err(loc, f"uses {root}.{var}, which the console shows as Invalid variable and refuses to publish; {fix}")

    def selector(nid, v, loc):
        if isinstance(v, list) and v and all(isinstance(x, str) for x in v):
            check_ref(nid, v[0], v[1] if len(v) > 1 else "", loc)

    def walk(nid, obj, loc):
        if isinstance(obj, dict):
            if obj.get("type") == "variable" and isinstance(obj.get("value"), list):  # tool parameter
                selector(nid, obj["value"], f"{loc}.value")
            for k, v in obj.items():
                if k in ("context", "vision") and isinstance(v, dict) and not v.get("enabled"):
                    continue
                if k.endswith("_selector") and isinstance(v, list):
                    selector(nid, v, f"{loc}.{k}")
                elif k == "variables" and isinstance(v, list) and v and all(isinstance(x, list) for x in v):  # aggregator
                    for idx, x in enumerate(v):
                        selector(nid, x, f"{loc}.{k}[{idx}]")
                else:
                    walk(nid, v, f"{loc}.{k}")
        elif isinstance(obj, list):
            for idx, v in enumerate(obj):
                walk(nid, v, f"{loc}[{idx}]")
        elif isinstance(obj, str):
            for m in REF_TEXT.finditer(obj):
                check_ref(nid, m.group(1), m.group(2).split(".")[0] if not m.group(2).startswith("sys.") else m.group(2), loc)

    for nid, n in by_id.items():
        walk(nid, n.get("data") or {}, f"node {nid}.data")

    return report(path, errors, warnings, as_json)


def report(path, errors, warnings, as_json):
    result = {"file": path, "valid": not errors, "errors": errors, "warnings": warnings}
    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"{path}: {'OK' if not errors else 'FAILED'} ({len(errors)} errors, {len(warnings)} warnings)")
        for e in errors:
            print(f"  error   {e['loc']}: {e['message']}")
        for w in warnings:
            print(f"  warning {w['loc']}: {w['message']}")
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
