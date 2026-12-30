"""Bounded application event log. A run's SQL task ID selects an isolated Redis window."""

import logging
from uuid import UUID

from dify_app_proto.runtime.v1 import runtime_pb2 as rt

from adapters.app_runner.audit import phase
from extensions.ext_redis import redis_client
from services.app_runtime import MissingPublicationError, RunConflictError

# Keep keys in one Redis Cluster slot. Commit the cursor, text deltas and
# terminal state with the events so readers never observe a torn snapshot.
_PUBLISH = """
local meta, ring, answer, reasoning = unpack(KEYS)
local cursor = redis.call('HGET', meta, 'cursor')
local after = tonumber(ARGV[1])
local last = after + #ARGV - 8
if cursor and tonumber(cursor) == last then return 1 end
if cursor and (tonumber(cursor) ~= after or redis.call('HGET', meta, 'done') == '1') then return 0 end
if not cursor and ARGV[8] ~= '1' then return 0 end
if not cursor then redis.call('DEL', ring, answer, reasoning) end
local size = tonumber(redis.call('HGET', meta, 'size') or '0')
if cursor and (redis.call('LLEN', ring) ~= tonumber(redis.call('HGET', meta, 'count'))
    or redis.call('STRLEN', answer) ~= tonumber(redis.call('HGET', meta, 'a'))
    or redis.call('STRLEN', reasoning) ~= tonumber(redis.call('HGET', meta, 'r'))) then return 0 end
for i = 9, #ARGV do
    redis.call('RPUSH', ring, ARGV[i])
    size = size + string.len(ARGV[i])
end
local count = redis.call('LLEN', ring)
while count > 512 or (size > 4194304 and count > 1) do
    size = size - string.len(redis.call('LPOP', ring))
    count = count - 1
end
if ARGV[5] == '1' then redis.call('DEL', answer) end
if ARGV[3] ~= '' then redis.call('APPEND', answer, ARGV[3]) end
if ARGV[4] ~= '' then redis.call('APPEND', reasoning, ARGV[4]) end
redis.call('HSET', meta, 'cursor', last, 'status', ARGV[2], 'size', size, 'done', ARGV[6],
           'count', count, 'a', redis.call('STRLEN', answer), 'r', redis.call('STRLEN', reasoning))
for _, key in ipairs(KEYS) do redis.call('EXPIRE', key, ARGV[7]) end
return 1
"""

_READ = """
local meta, ring, answer, reasoning = unpack(KEYS)
local cursor = redis.call('HGET', meta, 'cursor')
if not cursor then return {} end
local done = redis.call('HGET', meta, 'done')
if ARGV[2] == '1' then
    if redis.call('STRLEN', answer) ~= tonumber(redis.call('HGET', meta, 'a'))
        or redis.call('STRLEN', reasoning) ~= tonumber(redis.call('HGET', meta, 'r')) then return {} end
    return {done, redis.call('HGET', meta, 'status'),
            redis.call('GET', answer) or '', redis.call('GET', reasoning) or ''}
end
local after = tonumber(ARGV[1])
if redis.call('LLEN', ring) ~= tonumber(redis.call('HGET', meta, 'count')) then return {'expired'} end
local start = after - tonumber(cursor) + redis.call('LLEN', ring)
if start < 0 or after > tonumber(cursor) then return {'expired'} end
local events = redis.call('LRANGE', ring, start, start + 63)
if after + #events < tonumber(cursor) then done = '0' end
return {done, events}
"""


def _keys(key: rt.ReplayKey) -> list[str]:
    scope = ":".join(str(UUID(v)) for v in (key.tenant_id, key.app_id, key.run_id, key.task_id))
    return [f"app-runner:replay:v1:{{{scope}}}:{name}" for name in ("meta", "events", "answer", "reasoning")]


def publish(update: rt.ReplayUpdate) -> None:
    """An ambiguous retry at the same sequence must not duplicate chunks."""
    try:
        _publish(update)
    except Exception:
        logging.getLogger(__name__).exception("Replay publication failed run_id=%s", update.key.run_id)
        raise


@phase("redis_ms")
def _publish(update: rt.ReplayUpdate) -> None:
    result = redis_client.register_script(_PUBLISH)(
        keys=_keys(update.key),
        args=[
            update.after_seq,
            update.status,
            update.answer,
            update.reasoning,
            int(update.reset_answer),
            int(update.terminal),
            300 if update.terminal else max(300, update.ttl_seconds),
            int(not update.events),
            *update.events,
        ],
    )
    if result != 1:
        raise RunConflictError("Replay cursor mismatch")


@phase("redis_ms")
def read(query: rt.ReplayQuery) -> rt.ReplayPage:
    """Return a bounded page; terminal is true only on the final page."""
    data = redis_client.register_script(_READ)(keys=_keys(query.key), args=[query.after_seq, int(query.status_only)])
    if not data:
        raise MissingPublicationError("Replay unavailable")
    page = rt.ReplayPage(task_id=query.key.task_id, terminal=data[0] == b"1")
    if data[0] == b"expired":
        page.expired = True
    elif query.status_only:
        page.status = data[1]
        page.answer = data[2].decode()
        page.reasoning = data[3].decode()
    else:
        page.events.extend(data[1])
    return page
