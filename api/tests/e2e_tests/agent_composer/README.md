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
