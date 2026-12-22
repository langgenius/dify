"""Requests the Space overview routes are checked with, including damaged KnowledgeFS replies."""

from __future__ import annotations

from dataclasses import replace

from tests.helpers.unit.knowledge_fs_console import REMOTE_ERRORS
from tests.helpers.unit.knowledge_fs_console_routes import RouteCase, standard_cases
from tests.unit_tests.controllers.console.knowledge_fs.route_samples import (
    COMMON_FAILURES,
    SPACE_PATH,
    replies,
    reply_mutations,
)

_SPACE_RULE = "/knowledge-fs/spaces/<string:control_space_id>"
RESOURCES: tuple[tuple[str, str], ...] = (
    ("KnowledgeFSSpaceOverviewStatsApi", f"{_SPACE_RULE}/overview/stats"),
    ("KnowledgeFSSpaceOverviewQueryOutcomesApi", f"{_SPACE_RULE}/overview/query-outcomes"),
    ("KnowledgeFSSpaceOverviewInventoryApi", f"{_SPACE_RULE}/overview/inventory"),
    ("KnowledgeFSSpaceOverviewAttentionApi", f"{_SPACE_RULE}/overview/attention"),
    ("KnowledgeFSSpaceOverviewActivityApi", f"{_SPACE_RULE}/overview/activity"),
    ("KnowledgeFSSpaceOverviewHealthApi", f"{_SPACE_RULE}/overview/health"),
)

OVERVIEW = f"{SPACE_PATH}/overview"
_STATS = replies("KnowledgeFSOverviewBaseStatsResponse")
_OUTCOMES = replies("KnowledgeFSOverviewQueryOutcomesResponse")
_ACTIVITY_QUERY = {
    "action": "query.completed",
    "actor_id": "account-1",
    "actor_type": "member",
    "cursor": "c-1",
    "from": "2026-01-01T00:00:00Z",
    "to": "2026-01-02T00:00:00Z",
    "limit": "5",
    "resource_type": "document",
    "result": "success",
}

# name, path, query, reply model
_ROUTES: tuple[tuple[str, str, dict[str, str] | None, str], ...] = (
    ("query_outcomes", f"{OVERVIEW}/query-outcomes", {"window": "30d"}, "KnowledgeFSOverviewQueryOutcomesResponse"),
    ("inventory", f"{OVERVIEW}/inventory", None, "KnowledgeFSOverviewInventoryResponse"),
    (
        "attention",
        f"{OVERVIEW}/attention",
        {"include_dismissed": "true", "limit": "5"},
        "KnowledgeFSOverviewAttentionListResponse",
    ),
    ("activity", f"{OVERVIEW}/activity", _ACTIVITY_QUERY, "KnowledgeFSOverviewActivityListResponse"),
    ("health", f"{OVERVIEW}/health", None, "KnowledgeFSOverviewHealthResponse"),
)

CASES: dict[str, RouteCase] = {}
for _name, _path, _query, _model in _ROUTES:
    _samples = replies(_model)
    _base = RouteCase("GET", _path, query=_query, replies=(_samples[0],))
    CASES.update(standard_cases(_name, _base, replies=_samples, reply_count=1))
    CASES[f"{_name}/no_query"] = replace(_base, query=None)
    CASES[f"{_name}/extra_query"] = replace(_base, query={**(_query or {}), "surprise": "1"})
    for _label, _reply in reply_mutations(_samples[0]).items():
        CASES[f"{_name}/damaged/{_label}"] = replace(_base, replies=(_reply,))

# Stats reads the base stats, then the query outcomes, then counts linked apps locally.
_STATS_BASE = RouteCase("GET", f"{OVERVIEW}/stats", query={"window": "7d"}, replies=(_STATS[0], _OUTCOMES[0]))
CASES.update(
    standard_cases(
        "stats",
        _STATS_BASE,
        # Counting authorizes the read first, so only "not found" and "not allowed" can come back.
        engine_failures={
            "bindings.count_active": {label: COMMON_FAILURES[label] for label in ("not_found", "permission")}
        },
        reply_count=1,
    )
)
for _index, _window in enumerate(("24h", "7d", "30d")):
    CASES[f"stats/pair{_index}"] = RouteCase(
        "GET", f"{OVERVIEW}/stats", query={"window": _window}, replies=(_STATS[_index], _OUTCOMES[_index])
    )
CASES["stats/no_window"] = replace(_STATS_BASE, query=None)
CASES["stats/bad_window"] = replace(_STATS_BASE, query={"window": "1y"})
for _label, _reply in reply_mutations(_STATS[0]).items():
    CASES[f"stats/damaged_stats/{_label}"] = replace(_STATS_BASE, replies=(_reply, _OUTCOMES[0]))
for _label, _reply in reply_mutations(_OUTCOMES[0]).items():
    CASES[f"stats/damaged_outcomes/{_label}"] = replace(_STATS_BASE, replies=(_STATS[0], _reply))
for _label, _error in REMOTE_ERRORS.items():
    CASES[f"stats/remote1/{_label}"] = replace(_STATS_BASE, remote_error=_error, remote_error_at=1)

# Attention: the dismissed switch and limit spellings.
for _label, _attention_query in {
    "default": None,
    "false": {"include_dismissed": "false"},
    "zero": {"include_dismissed": "0"},
    "word": {"include_dismissed": "maybe"},
    "cursor": {"cursor": "x"},
    "max": {"limit": "100"},
    "over": {"limit": "101"},
}.items():
    CASES[f"attention/{_label}"] = RouteCase(
        "GET",
        f"{OVERVIEW}/attention",
        query=_attention_query,
        replies=(replies("KnowledgeFSOverviewAttentionListResponse")[0],),
    )

# Activity: each filter alone, and time ranges.
_ACTIVITY_REPLY = replies("KnowledgeFSOverviewActivityListResponse")[0]
for _key, _value in _ACTIVITY_QUERY.items():
    CASES[f"activity/only/{_key}"] = RouteCase(
        "GET", f"{OVERVIEW}/activity", query={_key: _value}, replies=(_ACTIVITY_REPLY,)
    )
for _label, _range in {
    "reversed": {"from": "2026-01-02T00:00:00Z", "to": "2026-01-01T00:00:00Z"},
    "snake": {"from_at": "2026-01-01T00:00:00Z", "to_at": "2026-01-02T00:00:00Z"},
    "naive": {"from": "2026-01-01T00:00:00"},
    "date_only": {"from": "2026-01-01"},
    "garbage": {"to": "soon"},
    "equal": {"from": "2026-01-01T00:00:00Z", "to": "2026-01-01T00:00:00Z"},
}.items():
    CASES[f"activity/range/{_label}"] = RouteCase(
        "GET", f"{OVERVIEW}/activity", query=_range, replies=(_ACTIVITY_REPLY,)
    )
