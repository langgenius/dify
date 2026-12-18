# Composer candidate retry acceptance

Use an isolated Dify Console API with PostgreSQL and Redis and run its database
migrations first. Prepare two local accounts in the same test workspace. The
first must be able to connect an External Agent and edit both Composer
resources. The second must be able to edit both resources. Provide two HTTPS
A2A fixture endpoints with valid Agent Cards, reachable by the installation
through its configured trust and outbound access policy.

The runner signs in both accounts, creates the External test assets through
BYOA Verify/Create, and sends requests to the ordinary Agent App and Workflow
node Composer routes. It deliberately discards a successful Add response to
model a lost acknowledgement after commit. The runner uses the original
operation key on replay and sends a new key for an explicit new Add.

Pass test passwords through the environment, and use a dedicated installation
because the runner creates real drafts and assets. From the repository root:

```sh
uv run --project api --frozen python api/tests/e2e_tests/agent_composer/candidate_retry_acceptance.py \
  --base-url "$COMPOSER_TEST_CONSOLE_ORIGIN" \
  --email "$COMPOSER_TEST_OWNER_EMAIL" --editor-email "$COMPOSER_TEST_EDITOR_EMAIL" \
  --fixture-url "$COMPOSER_TEST_A2A_ONE" --fixture-url "$COMPOSER_TEST_A2A_TWO" \
  --output /tmp/composer-candidate-acceptance.json
```

The default password variable names are `COMPOSER_ACCEPTANCE_PASSWORD` and
`COMPOSER_EDITOR_ACCEPTANCE_PASSWORD`. The JSON report contains the run ID,
the tested draft identifiers, request statuses, and the results of the
checks. Keep any independent SQL observations with that report. This exercise
covers the Console backend and persistence, without running the frontend
Alpha UI or dispatching a multi-agent call.

For the full configuration contract, run the extended probe from the API
directory so its shared P1 module is importable:

```sh
cd api
./.venv/bin/python -m tests.e2e_tests.agent_composer.full_config_acceptance \
  --base-url "$COMPOSER_TEST_CONSOLE_ORIGIN" \
  --email "$COMPOSER_TEST_OWNER_EMAIL" --editor-email "$COMPOSER_TEST_EDITOR_EMAIL" \
  --fixture-url "$COMPOSER_TEST_A2A_ONE" --fixture-url "$COMPOSER_TEST_A2A_TWO" \
  --fixture-config /tmp/composer-fixture-public.json \
  --output /tmp/composer-full-config-acceptance.json
```

The public fixture configuration must contain `agent_soul` with an explicitly
configured `model`, and an `expected_marker` emitted by that model. Optional
`source_commit`, `environment` and `model_adapter` strings identify the tested
candidate. The fixture file must contain no model credentials. A deterministic
adapter for one exact fixture model name is allowed for inference and its
model metadata only. The ordinary application, auth, Composer, publication,
Builder checkpoint client, repositories and database must remain in use.

The installation also needs a real Agent backend and dedicated local sandbox.
The full probe publishes a native roster candidate, runs a delegation-free
Agent App and Workflow, and creates an actual personal Build workspace before
calling Builder Apply. It verifies both Composer owners, typed native and
External candidates, duplicate mentions, removal and invalid references,
revision conflicts, temporary permissions, immutable publication snapshots,
Agent version restore, and the entire original two-account P1 retry scenario.
Builder checks use the Agent App's actual checkout/save/apply endpoints; they
do not imply a Workflow Builder UI exists. A blocked mandatory phase fails
the full run and retains only the assertions already completed.

Fresh-database migrations and independent SQL observations must be captured
by the installation wrapper. The old-payload check omits delegation fields
on an unmanaged save; it does not by itself prove compatibility with stored
historical JSON or DSL/template import/export. Neither probe simulates a real
network packet loss: the P1 case discards a successful committed response.

`call_target_acceptance.py` checks candidate discovery, saved reference states
and safe published Cards through both Composer owners. Run it as
`python -m tests.e2e_tests.agent_composer.call_target_acceptance` from `api`.
Use its `--help` for the three account coordinates, two trusted HTTPS peers,
public model fixture configuration and output path. Passwords use the two
variables above plus `COMPOSER_FOREIGN_ACCEPTANCE_PASSWORD`; the third account
must own a separate workspace. No existing test credentials should be reused.

Its required `--disconnect-helper` is an explicit test-owned Python script
invoked with the newly created External asset UUID. The script must guard
the isolated database, tenant and creator before clearing only that asset's
active connection pointer. This represents preexisting disconnected data,
and does not claim that a public disconnect mutation endpoint exists. All
subsequent discovery, Card and saved-reference checks use normal HTTP reads.
Disabled and deleted states use ordinary product mutation routes. Native
fine-grained use/edit ACLs and transient repository failures need separate
policy/controller fixtures when the local deployment has no Enterprise RBAC.
The probe records these limits and does not claim browser UI or runtime
dispatch coverage. API, PostgreSQL, Redis and HTTPS peers suffice; no worker
or Agent backend is required for these reads.

`call_agent_publication_acceptance.py` exercises direct Agent and Workflow
publication plus `GET /apps/{id}/workflows/draft/call-agent-checklist`. It
requires the same two local accounts and public model/TLS fixtures as the P1
probe, plus an explicit `--lock-helper` Python file. The helper must guard
the task-owned database before holding `external_agent_heads` in an exclusive
transaction, print one JSON readiness receipt with its backend PID, table and
actual statement timeout, then release on stdin or terminate within 20 seconds.
The API must have a bounded statement timeout through its ordinary database
configuration (for example `DB_EXTRAS=options=-c%20statement_timeout%3D1500`).
Verify the timeout on the actual API engine; bare `PGOPTIONS` may be overridden
by the configured timezone startup options.

The probe covers saved candidates without mentions, retained Prompt-only
references, inline versus roster-source repair locations, dirty source drafts
versus published snapshots, direct-only indirect cycles, confirmed invalid
HTTP 400, real lock-timeout `incomplete` HTTP 503, release retention, repair and
retry. It never replaces a gate or resolver with a failure stub. The lock is
released on every test path, and no shared database or production role may be
used. Published-version retention is observed through HTTP and independent
SQL; this does not claim child dispatch, a browser Checklist, Agent App
highlighting or native per-resource source ACL coverage on Community edition.
