# CLI Command Discovery

## Purpose

Define how the `difyctl` CLI combines its local commands with the operations a server publishes into one command tree, how typed words resolve to a command, how a command is described without executing it, and how discovery recovers when the server catalog changes. A typical replay of a server interaction follows this order: sign in and pin a workspace ([CLI Session and Built-in Commands](../cli-session-and-builtins/spec.md)), discover the operation and inspect its descriptor here, assemble input ([CLI Operation Input](../cli-operation-input/spec.md)), and read the rendered result ([CLI Operation Output](../cli-operation-output/spec.md)). Operation and field names in this document are synthetic.

## Requirements

### Requirement: Combine local commands and published operations

The CLI SHALL ship a fixed set of local commands and SHALL NOT compile in any business command: catalog operations SHALL become commands at runtime when their command paths are not shadowed by a local command. Local commands SHALL win word collisions with operations.

#### Scenario: Local command inventory

- **WHEN** the user inspects the local command set or runs `difyctl` with no arguments
- **THEN** the local commands are exactly `login`, `logout`, `version`, `use workspace`, `get config`, `set config`, `unset config`, `refresh cache`, `delete cache` and `install skills`, and `difyctl` with no arguments prints a pointer to `difyctl help` without contacting the server

#### Scenario: Operation words from a dotted id

- **GIVEN** a server catalog publishing operation `get.widget_record`
- **WHEN** the user runs `difyctl get widget_record` or `difyctl get widget-record`
- **THEN** both resolve to the same operation command — dot-separated id segments become space-separated command words, a dash is accepted where the id spells an underscore, and the canonical spelling echoed back keeps the underscore

#### Scenario: Local command wins a collision

- **GIVEN** a catalog publishing an operation whose first words are exactly `get config`
- **WHEN** the user runs `difyctl get config`
- **THEN** the local command at that exact path wins, and merging the trees retains non-colliding descendants; there is no generic escape command for the shadowed operation

#### Scenario: Internal operations

- **GIVEN** an operation flagged `internal` in the catalog
- **THEN** it is hidden from listings by default but still resolves and runs when its words are typed exactly

### Requirement: Resolve and discover commands

`difyctl help` SHALL present the command tree as a map, a namespace listing, a plain-word search or one descriptor, with `--all`, `--full` and `--help`/`-h` modifiers. Help SHALL degrade gracefully when logged out or when the catalog cannot load.

#### Scenario: Help modes

- **GIVEN** a signed-in CLI
- **THEN** bare `difyctl help` prints the map of namespaces with counts and groups; `difyctl help <namespace>` — or typing the bare namespace — lists that namespace; `difyctl help <words>` naming nothing searches commands and operations by plain words with at most 20 hits; `difyctl help <id>` prints one descriptor with the id typed dotted or spaced; `--all` adds hidden entries to listings; `--full` on bare help prints every descriptor; `--help` or `-h` after command words prints that command's descriptor instead of running it

#### Scenario: Listing entries

- **GIVEN** a server publishing `get.widget_record` summarized as "Fetch one widget record"
- **WHEN** the user runs `difyctl help widget`
- **THEN** the listing includes an entry for `get widget_record` carrying its summary plus effect, kind and deprecated marker when present

#### Scenario: Help without a server

- **GIVEN** a CLI with no saved login
- **WHEN** the user runs `difyctl help`
- **THEN** the local command content still prints with a notice that the user is not logged in, and the exit code is 0; a catalog that cannot load likewise degrades help to local content with a notice naming the failure rather than failing outright

### Requirement: Describe a command without executing it

A descriptor SHALL describe one command without performing any part of its operation, carrying the command's identity, usage, input schema, positional fields and examples, plus catalog facets for operations.

#### Scenario: Descriptor of a catalog operation

- **GIVEN** operation `get.widget_record` whose input declares required `widget_id` and `workspace_id`, with workspace `ws-1` pinned
- **WHEN** the user runs `difyctl help get widget_record`
- **THEN** the descriptor carries `id`, `usage`, `summary`, `input` (JSON Schema), `positional`, `examples` and `effect`, plus the operation facets `op`, `method`, `path`, `kind`, `bind`, `deprecated` and `options` — and `pins` records `workspace_id` as `ws-1`, meaning the CLI fills that field from local session state when the caller leaves it out; no widget is fetched and the exit code is 0

#### Scenario: Example rendering

- **GIVEN** any command descriptor
- **THEN** each example carries `title`, `input` and a rendered `command` line typed as the user would: booleans as bare flags (`--flag` or `--flag=false`), repeatable list flags once per item, non-scalar values as JSON — and terminal text help for a command shipping no examples can show a synthetic `Required fields` line; that line is not a declared example in the JSON descriptor

#### Scenario: Guidance is not execution

- **GIVEN** operation `delete.widget_record` with effect `destructive`
- **WHEN** the user runs `difyctl delete widget_record --help`
- **THEN** only the descriptor prints; nothing is deleted and no operation request is sent

### Requirement: Refresh discovery after catalog changes

Resolution SHALL walk the cached catalog first and refetch once on a discovery miss — when the typed words name nothing in the cached tree; transport-level recovery is separate. Distinct failure modes — typo, unknown operation, unreachable catalog, missing login — SHALL produce distinct errors.

#### Scenario: Operation added after the cache was written

- **GIVEN** a cached catalog that predates the server adding `get.widget_record`
- **WHEN** the user runs `difyctl get widget_record`
- **THEN** the CLI refetches the catalog once, resolves the new operation and runs it; existing cache is used for help — a cache miss can fetch the catalog, and help does not force a refresh, so the map, namespace listings, searches and descriptors are answered from the cache without any refetch

#### Scenario: Typo of a local command

- **GIVEN** any catalog state
- **WHEN** the user mistypes a local command such as `difyctl logn`
- **THEN** the error is a usage error with exit code 2 and a `did you mean` suggestion when one reading is plausible

#### Scenario: Unknown words with a healthy catalog

- **GIVEN** a fresh catalog with no operation matching `get wodget`
- **WHEN** the user runs `difyctl get wodget`
- **THEN** the error is `no command or server operation named get wodget` with a close-match suggestion when one exists, and the exit code is 6

#### Scenario: Catalog unreachable or logged out

- **GIVEN** a server that refuses the catalog fetch, or no saved login
- **WHEN** the user runs words no local command claims
- **THEN** an unreachable catalog reports that server operations could not be listed and why, with exit code 6 — never misreported as an unknown operation — while a missing login reports that login is required, with exit code 4
