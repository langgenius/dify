# OpenAPI Operation Catalog

## Purpose

Define the machine-readable catalog document the server publishes for the `/openapi/v1` surface: the flat input contract and per-field HTTP binding derived for each operation, the canonical byte form and fingerprint that guard catalog-built requests, and the compatibility rules for evolving operation contracts. The catalog describes protocol, not business inventory; operations and fields in this document are synthetic. Transport behavior every operation shares is owned by [OpenAPI Endpoint Design](../openapi-endpoint-design/spec.md).

## Requirements

### Requirement: Publish the deployment operation document

The system SHALL serve `GET /openapi/v1/_catalog` without authentication as one `application/json` document with a single key `ops` describing every catalog operation of the deployment. The document SHALL be identical for every caller: it is not permission-filtered and is not itself a grant of access.

#### Scenario: Operation entry shape

- **GIVEN** any operation in the catalog
- **THEN** its entry carries exactly `summary` (string), `method` (HTTP verb), `path` (the `/openapi/v1` path with parameters written as `{field}`), `kind` (one of `object`, `list`, `sse`, `text`, `file`), `effect` (one of `read`, `write`, `destructive`), `input` (the flat input JSON Schema), `bind` (per-field binding), `internal` (boolean), `deprecated` (boolean) and `examples` (a list of `{title, input}` complete inputs, each validating against the operation's own schema)

```json
{
  "ops": {
    "get.widget_record": {
      "summary": "Fetch one widget record",
      "method": "GET",
      "path": "/openapi/v1/widgets/{widget_id}",
      "kind": "object",
      "effect": "read",
      "input": {
        "type": "object",
        "properties": {
          "widget_id": { "type": "string" },
          "workspace_id": { "type": "string" }
        },
        "required": ["widget_id", "workspace_id"]
      },
      "bind": { "widget_id": "path", "workspace_id": "query" },
      "internal": false,
      "deprecated": false,
      "examples": [
        { "title": "Fetch a widget", "input": { "widget_id": "<id>", "workspace_id": "<id>" } }
      ]
    }
  }
}
```

#### Scenario: Effect defaults from the method

- **GIVEN** synthetic operations `create.widget_record` (POST, no declared effect) and `reset.widget_record` (POST, declared effect `destructive`)
- **WHEN** the catalog is built
- **THEN** `create.widget_record` carries `effect` `write` and `reset.widget_record` carries the override `destructive` — the defaults are `read` for GET, `write` for POST/PUT/PATCH and `destructive` for DELETE

#### Scenario: Inclusion and exclusion

- **WHEN** a caller fetches `/openapi/v1/_catalog` without any token
- **THEN** the response is 200 JSON whose `ops` includes operations flagged `internal` or `deprecated` even though clients may hide them, and excludes routes that are not declared catalog operations (including health, version, the catalog itself, device-code exchange and browser approval/denial, and API documentation) plus every operation the deployment edition does not expose

### Requirement: Derive a flat input contract and field bindings

The system SHALL derive each operation's `input` as one flat JSON Schema object merging path, query and body properties with nested references inlined, and SHALL derive each property's `bind` value by a fixed precedence. A name collision across path, query and body SHALL prevent construction of the catalog.

#### Scenario: Flat input schema

- **GIVEN** an operation with path parameters and query/body models
- **THEN** the input schema is an object where every path parameter is a required string property, every model property is merged in with its `$ref` schemas inlined, and `required` is the union of path parameters and the models' required fields

#### Scenario: Binding precedence

- **GIVEN** a POST operation whose input has path parameter `workspace_id`, file-upload body field `bundle` (a binary leaf: `type` `string` with `format` `binary` at any depth) and plain body field `label`
- **WHEN** the catalog is built
- **THEN** `bind` is `{"workspace_id": "path", "bundle": "file", "label": "body"}` — the precedence is `path` for path parameters first, then `file` for binary leaves, then `query` when the method is GET or DELETE, otherwise `body`

#### Scenario: Colliding property names are rejected

- **GIVEN** an operation whose query model and body model both declare a property `mode`
- **WHEN** the server builds its catalog
- **THEN** the declaration fails as a parameter name clash rather than serving an ambiguous contract

### Requirement: Guard requests with the served catalog fingerprint

The system SHALL fingerprint the canonical catalog bytes and carry that fingerprint in `X-Dify-Catalog` on every `/openapi/v1` response. A guarded request naming a different fingerprint SHALL be refused with 412 `catalog_stale` before dispatch, without side effects; a request naming none SHALL NOT be checked.

#### Scenario: Canonical bytes and fingerprint

- **GIVEN** the built catalog document
- **THEN** the canonical bytes are the JSON serialization with sorted keys, compact separators and unescaped non-ASCII UTF-8, the fingerprint is the lowercase hex SHA-256 of exactly those bytes, consumers fingerprint the raw bytes they hold without re-serializing, and every `/openapi/v1` response — including errors and unknown paths — carries the fingerprint in `X-Dify-Catalog`

#### Scenario: Stale fingerprint refuses before dispatch

- **GIVEN** a client holding a catalog whose fingerprint is not the server's current one
- **WHEN** the client calls a guarded operation sending its stale fingerprint after passing authentication
- **THEN** the response is 412 with code `catalog_stale` and the current fingerprint in `X-Dify-Catalog`, and the operation's handler never runs — the guard sits after bearer authentication and before dispatch, and requests without the header pass unchecked so non-catalog clients are unaffected

```text
GET /openapi/v1/widgets/w-1 HTTP/1.1
Authorization: Bearer <token>
X-Dify-Catalog: <stale SHA-256>

HTTP/1.1 412 Precondition Failed
X-Dify-Catalog: <current SHA-256>

{"code": "catalog_stale", "message": "The request was built from a catalog that is not this server's current catalog.", "status": 412, "hint": "GET /openapi/v1/_catalog, rebuild the request from it, and send its sha256 in X-Dify-Catalog."}
```

#### Scenario: Recovery stays reachable

- **GIVEN** any state of any client cache
- **THEN** the catalog and version routes stay reachable without authentication and without the fingerprint guard, so a client can always refetch and recover

### Requirement: Evolve the operation contract compatibly

Wire names clients consume SHALL be stable across additive change, and consumers SHALL tolerate document entries they do not know. A breaking input change SHALL be published as a new operation id with the previous operation kept as deprecated.

#### Scenario: Frozen wire names

- **WHEN** the catalog evolves across versions
- **THEN** these names do not change meaning once published: operation ids, the kind names (`object`, `list`, `sse`, `text`, `file`), the bind values (`path`, `query`, `body`, `file`), the pagination envelope fields (`page`, `limit`, `total`, `has_more`, `data`, `hints`) and every SSE event field a client's folding logic reads

#### Scenario: Breaking input change

- **GIVEN** operation `create.widget_record` whose input must change incompatibly
- **WHEN** the server publishes the change
- **THEN** the catalog contains a new operation id for the new input contract, and `create.widget_record` remains in the catalog with `deprecated` true until removal is safe

#### Scenario: Tolerant reader

- **GIVEN** a client built against a catalog lacking operation `delete.widget_record`
- **WHEN** the server adds that operation and a new optional input field to an existing operation
- **THEN** the client continues to parse the document and call the operations it knows without modification
