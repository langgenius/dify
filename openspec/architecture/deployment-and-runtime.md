# Deployment and runtime

These rules cover how a process gets its configuration, becomes ready, accepts work, records
what it consumed and stops. For transaction and task ownership see
[data access and concurrency](data-access-and-concurrency.md). For external calls and retry
safety see [external services and contracts](external-services-and-contracts.md).

## Rules

### DIFY-OPS-01 — Give each setting one default and check its effective value at every consumer

**Rule.** The root deployment template MUST contain only inputs an operator must supply for the
default installation. Put working defaults and optional overrides with their owning services.
Shared settings MUST reach every producer and consumer that needs them, with explicit root
overrides taking precedence. Keep process-specific secrets out of unrelated services. Copying
an optional template unchanged MUST NOT turn on an integration or mask a working default.
Regenerating deployment files MUST preserve an existing installation's effective
settings. Document intentional changes. Before retiring an override file, test old
and new files separately and together. Specify which duplicate wins and how to
migrate keys that occur only in the old file. When changing a default backend,
retain the connections required by data already assigned to another backend.

Apply process settings within the process. Startup MUST NOT change host settings
to compensate for a missing platform API. Check which consumers observe the new
value on each supported platform, including when the refresh operation is absent.

Keep prerequisites consistent across maintained quick starts. For each
language, prepare a clean deployment using only the documented inputs.
Pass the rendered environment and arguments to each service's startup
validator. A test fixture that supplies a missing input can hide a broken
installation. Check upgrades separately with existing settings in place.
Run both checks on the oldest advertised tool version. Include a conflict
between a service file and a root override. A version that accepts the
file format may still apply the wrong value.

An upgrade that adds missing keys MUST preserve local overrides, explicit
empty values and file access restrictions. Report changed key names without
printing secrets (DIFY-SEC-10). If the tool creates a backup, repeating the
upgrade MUST leave the original recoverable even within one clock tick.

When an operator must enter a configured value through the product, check
that every accepted setting can pass the input constraints of that route.
Reject unusable settings before they prevent initialisation.

Check each documented provider value against the registry in the shipped
installation. A settings reader may accept any string, and a recognised
provider can still lack its implementation in that build.

When converting a list of environment assignments to a YAML mapping,
compare the strings delivered to the service. Quotes inside an assignment
can be literal data. Quotes around a YAML scalar usually are not.

Define a key only once per example file. Edit the documented occurrence
and check the effective value. A later duplicate or a service-specific
mapping can silently undo the edit. A commented example supplies no default.
For a setting shared by single and batch requests, inspect the outgoing
value in the single request and in each member of the batch. Include
asynchronous submission. Use an override different from the old constant.
When an SDK takes over tuning, verify which settings still reach it.
Document the migration and retire any override that no longer has an effect.
When a setting controls a deadline or a limit shown to users, derive
the notice from the effective policy. Compare the rendered value and
unit with the enforced value under a non-default configuration.
An accepted ceiling MUST leave a valid range for each enabled mode.
Submit the initial and reset values unchanged through both preview and
save. Each must fit the configured range, including dependent fields.
When legacy names address a section of a shared file, specify which
operations accept those names. Resolve the same logical key for each
supported operation. Removing one section MUST preserve unrelated sections.
Enabling a Compose profile starts its services when the stack is brought up.
Verify separately that each intended client selects that service and uses its
address. A local fallback can succeed without using the new service.
When changing a switch, verify the operation it controls with the minimal
deployment, an unchanged copy of the template and an explicit override.

Vary neighbouring settings independently. Give them distinct valid values and check
that overriding one leaves the others unchanged, even when their defaults coincide.
For numeric settings, try both the built-in default and an override
supplied as environment text. Exercise the comparison or arithmetic
that consumes it. A typed fixture can bypass conversion entirely.
For related limits, check the units at the point of enforcement. Vary an
element's length independently of the number of elements. Verify acceptance
at the limit and rejection just beyond it. Check the effective test settings
after the runner has loaded its own overrides.
For mapped values, verify both roles in the rendered service and pass its environment
through the real settings reader. A misspelled key can survive rendering and be ignored.
Exercise the minimal installation and the documented example separately. Inspect the
arguments of the process that enforces the setting, including its fallback when omitted.
If a template interpolates one setting into another, verify the derived value
after all overrides. An environment override can change the source field after
the template reader has already expanded it. Preserve an explicit target URL.
When composing a connection URL, encode each component for the parser
that consumes it. Round-trip spaces and literal plus signs separately.
Form encoding can make different credentials decode to the same value.
For a service with separate discovery and data connections, inspect each
pool that the client creates. A limit on discovery connections says
nothing about the pool used to execute commands.
Exercise each supported topology through application startup. If a
cache and an event transport have independent selectors, inspect both
sets of endpoints with and without an explicit transport URL. A test
that only enables clustering on the transport misses cache discovery.
When replacing an executor, trace each exposed limit to the new admission
point. Retire or migrate settings that no longer control work. Parsing an
override into application settings cannot establish that it is enforced.
For a connection pool, check reuse order separately from stale connection
recovery. Selecting the most recently returned connection can postpone
the first use of a broken one.
Check the return policy with application listeners installed. Observe the
transaction when the connection returns to the pool and again when another
caller borrows it. A callback can undo work before the configured reset runs.
Check missing, empty and zero values separately. Reject values the consumer cannot use
before starting work. Preserve explicit zero where the consumer supports it.
For a switch, apply the default only to missing input as defined by the
contract. Preserve an explicit false through each fallback. In the browser,
an absent attribute returns `null`. Test this separately from a document
that is unavailable and from a server value serialised as `"false"`.
Trace an absent setting through the factory. Passing `None` explicitly
can suppress a constructor default even when the feature is disabled.

For a lifetime shared across stores, convert to a common precision once.
Validate the converted value before the first write. Check the smallest
positive lifetime each store can represent and a value just below it.
Rounding to microseconds before taking whole seconds can disagree with
truncating the original duration.

Document timeout units and the meaning of zero for each consumer.
Trace connect, read and write separately through a clean start and
a copy of the example environment. Distinguish a default for an
omitted duration, a bound on editor input and a limit enforced at
execution. Check saved workflows after the defaults change.
Exercise an exhausted pool separately from an idle transaction or
a long statement. These timers start at different stages.

Where the UI offers a configurable limit, verify what it saves, what the
executor enforces and what an error reports. Distinguish iterations that
can invoke tools from an extra request reserved for the final answer.
A configurable naming prefix applies when allocating a resource. Reuse
the recorded name when reopening it, even after the prefix changes.

If several processes generate a shared setting on first use, establish
one durable value before any process uses it. Use a single writer or
conditional creation and make competing starters adopt the stored value.
An explicit operator setting takes precedence without writing a default.

If a file setting accepts relative paths, try a bare filename, the same
name with a `./` prefix and a file in a new subdirectory. Resolve each
from the process working directory. Create a parent only when needed.

When services share a list setting, pass the same examples through each
actual entry point. Parsing must be independent of working directory
contents. Preserve intentional differences in what each service enables.

A development proxy that forwards application requests MUST require
an explicit upstream. Missing or blank configuration must fail before
forwarding any request. Check the effective targets after copying the
example file, including routes with their own overrides. Require paired
credentials together and verify that every effective destination is
intended to receive them.

For remote settings, identify which sources can select the remote provider
before it runs. Keep a successful empty response distinct from a failed read.
Only parse configuration from successful responses. Define whether startup
fails or falls back and check the final setting after a login or read failure.

When replacing a settings reader, compare old and new interpretations of raw values
already used in deployments. Document any newly enabled values or startup failures.
When changing units, follow every derived value to its destination, including secondary
indexes. Verify the values written in the destination's units.
For nested time limits, identify which timers apply to each caller and
when each starts. The earliest absolute deadline bounds that path.
Raising an inner limit alone cannot extend the caller's deadline.
For a service account, check the name used to initialise the service, probe it and connect
from each client. Repeat this check for independently maintained deployment templates.
When defaults and caller settings share a compound option, check the final arguments
passed to the driver. Disabling one default MUST preserve unrelated caller options.
Include auxiliary clients such as queue monitors when checking a connection URL.
Compare the decoded user, database and port at client construction. Check escaped
characters and absent defaults without recording secrets.
When a protocol renegotiates a connection, check the identity the peer observes on
both sides of the transition. A later handshake can override the constructor setting.

Supply each value before its first consumer reads it. A startup override cannot change a
value already compiled into an image. Check both stages when they share a setting.
For templates evaluated in stages, explicitly select the names each stage may expand.
Preserve later expressions even when the rendering environment defines a name they use.
Check which services the orchestrator selects and which values reach each process. A file
read only when starting a selected service cannot influence that selection.
An explicit service mapping can also replace a value from a service file
with an empty interpolation default. Check the name the process actually
reads, including aliases whose names differ from the operator's input.
Launch and cleanup commands for the same deployment MUST resolve the same project,
configuration files and service selection, including commands run through wrappers.
On first use, fail setup if a required settings file cannot be created.
On repeat runs, preserve the operator's file. A failed copy alone does
not establish that the file already exists.
Before deleting persistent data, establish that the intended writers have stopped.
A missing settings file or a skipped shutdown cannot establish that.

Distinguish a server's bind address from each client's destination. Resolve the latter from
the caller's network namespace. A host process and a sandbox can need different addresses
for the same service. Changing a published host port MUST NOT change the port used
by clients connecting directly to an unchanged container listener. Verify the
connection from each supported caller.

When a build uses a sibling package, local and release builds MUST agree on the source
root and included inputs. Verify the final artefact with the build workspace absent.
A dependency resolved through a development checkout may disappear between stages.
Check install hooks, compilation and startup separately. A production-only
install can still run a hook that imports a development tool. Provide build
tools in the stage that consumes them and verify the shipped files in a
clean runtime. When switching installers, compare the installed packages
under the actual flags and environment.
For a library with optional server dependencies, exercise the public client
and protocol in a clean installation with only the base dependencies.
Repeat for each consuming lockfile that resolves a different runtime version.
Separate the isolated build environment from the dependency graph installed
for development or deployment. A build requirement controls the builder.
If the same package also arrives through a dependency, check that resolution
independently and identify which environment actually uses it.
If a distribution offers a choice of providers, install each supported
selection without the default bundle in a clean environment. Compare
the installed entry points with the requested set, load every selected
factory and import the application that uses it. Exercise operations that
import an SDK lazily, keeping the real SDK and replacing only remote I/O.
Declare dependencies where they are used. A different provider can supply
a missing library
in the full installation. Failure to import a selected provider MUST
fail the check even if the test runner supports optional skips.

**Why.** A request can accept a file that the background process cannot open. An empty optional
setting can prevent a default installation from starting. A route compiled for a different
path can leave a served page unable to load its assets.

**Evidence.**

- `d2aea76dec8` chore: bump setuptools from 82.0.1 to 83.0.0 in /dify-agent
  (#39387) raised the build minimum from 61 to 83.0.0. The separate
  lock entry used by `grpcio-tools` stayed at 82.0.1 until #42717
  resolved it to 84.0.0.
- `700d5f2673c` update llms (#835) raised the documented minimum to two
  CPU cores in three guides. The Japanese guide still specified one.
- `eef50ad2595` docs(readme): update docker quick start requirements
  (#45394) separated installation from upgrade and added token setup.
  `6d30fdc9281` docs(zh-CN): update Docker quick start token setup
  (#45845) and `db45eb4ca33` docs(zh-TW): update Docker quick start
  token setup (#46570) brought those steps to two more guides.
- `0940f016342` enhancement:support Qdrant gRPC mode (#3929) gave the
  client a default port. Without an environment value the factory still
  passed `None`. #3976 supplied the default at the configuration source.
- `ae898652b2e` refactor: move vdb implementations to workspaces
  (#34900) exposed 32 backend names through 30 packages. In a current
  Qdrant-only vector installation, the factory loads but `app_factory`
  imports a file repository that needs PyMySQL. OceanBase and MatrixOne
  bring it in transitively.
- `6aa02f8c639` dep: bump pgvecto-rs client from 0.1.x to 0.2.x (#6891)
  changed Relyt and pgvecto-rs to use the same SQLAlchemy `VECTOR` type.
  After #34900 only the pgvecto-rs package declares the dependency.
- `cf4d7afb9cc` chore(api): prune redundant direct dependency declarations
  (#35272) removed Jieba from the API requirements. The Oracle provider
  imports it directly. The Tencent provider still supplies it indirectly
  in the default installation. The same change removed PyCryptodome
  from the base export while `api/libs/rsa.py` still imported `Crypto`.
  Adding the Lark SDK in #44864 brought it back indirectly.
- `c2fcd2895bb` Feat/email register refactor (#25369) added a registration
  flow whose token lifetime can change independently of the email text.
- `1fa66405c5e` feat: support configuration of refresh token expiration by
  environment variable (#12335) allowed fractional days for both Redis keys.
  The cookie added in #24365 converts the same setting separately.
- `56cfdce4539` chore: update docker env close #11703 (#11706) exposed
  a workflow submission limit. The old pool was removed in #25360.
  `MAX_SUBMIT_COUNT` is still parsed and documented. No current workflow
  caller in this tree reads it. See DIFY-DATA-19 for the old pool.
- `da53bf511f4` chore: add SQLALCHEMY_POOL_USE_LIFO option and missing
  SQLALCHEMY_POOL_PRE_PING env default value. (#22371) added both options
  to Compose. The settings test checked only the default dictionary.
- `5580bcf8704` add tidb spend limit config (#9999) applied the setting
  to bulk creation. Single creation still sent 100, also the new default.
  `74330952404` chore: use dify_config.TIDB_SPEND_LIMIT instead of constant
  value (#10038) updated the other request.
- `8b1ea3a8f53` refactor: deduplicate legacy section mapping in ConfigHelper
  (#32715) shared the translation for reads and writes. The file existence
  and deletion methods still address individual files.
- `95330162a4e` feat(docker): add environment variables synchronization
  tool (#29845) and `e5e8c0711c2` refactor: rewrite docker/dify-env-sync.sh
  in Python for better maintainability (#33466) rebuilt the file from the
  template. This dropped local keys and could widen file permissions.
  The append logic in #44673 preserves both. Both tools still print
  differing values and reuse a backup name within the same second.
- `49e88322de8` doc: add clarification for length limit of init password
  (#10824) documented the request limit. The setting accepts a longer
  password than the initialisation endpoint permits.
- `9f973bb703a` chore:remove .env.example duplicate key (#5853) removed
  the second definition of the Qdrant key. Editing only the first definition
  had left both the application and the service on the original value.
- `493834d45dd` ci: add config ci more disscuss check #11706 (#11752)
  compared key sets. It caught two omissions from the shared mapping.
  Once both were present, an empty or incorrect Console URL still passed.
- `b5c2785e108` ci: fix config ci and it works (#11807) added a shared
  reporting destination. The API and worker still took their value from
  the service-specific mapping, which defaulted to empty.
- `e5cf0d0bf61` chore: Disable Swagger UI by default in docker samples
  (#29723) set both the sample and the Compose fallback to false. A later
  split left only a comment. The application default enables the UI.
- `b2ab4012793` chore: remove agent turn limits (#19930) raised the default
  to ten and capped tool iterations at 99. A higher UI maximum still allows
  saving a value above that cap.
- `19c09d61115` enabling vector index prefix name via configuration files
  (#22661) moved the dataset name prefix into configuration. Milvus reuses
  the name stored with an existing dataset.
- `cbedcd2882a` fix(security): harden self-hosted SECRET_KEY bootstrap (#36049)
  moved generation after storage setup and before login. The read and save
  are separate operations. Sequential reuse does not establish that two
  initial writers agree.
- `7bfcf9185c7` fix(docker): harden default SSRF proxy egress (#36332) and
  `c7423ffb2d0` fix(ssrf): apply private allowlist to agent_ssrf_proxy (#41870)
  passed the same optional lists to two proxies. One script expands unquoted
  words while the other iterates over a quoted array.
- `658e832a6aa` fix(web): require an explicit dev proxy target (#46255)
  removed the implicit cloud destination from the proxy and the public
  API destination from the example environment. `3ec3e61bcbd` fix: authenticate
  dev proxy with Cloudflare service tokens (#45892) added per-route headers.
  The web configuration shares one optional pair across all three route groups.
- `9ccbfbaf9d5` fix(api): add bounded timeouts to Nacos remote settings HTTP
  requests (#37444) bounded login and reads. The outer request handler still
  returns a timeout message to the properties parser, where the text before
  the colon becomes a key.
- `c255a20d7ce` allow to config max segmentation tokens length for RAG document
  using environment variable (#4375) made the upper bound configurable
  while retaining a minimum of 50 tokens.
- `45cb385d778` fix(docker): harden agent compose configuration (#41065)
  aligned the outer app and workflow defaults with the Agent run limit.
  The app watchdog, workflow limits, model loop and runtime lease remain
  independently configurable.
- `5a0bf8e0289` feat: make SQLALCHEMY_POOL_TIMEOUT configurable (#25468)
  exposed checkout wait in seconds. With no available connection or overflow,
  zero leaves no time to wait. `dc7ce125ad0` chore: disable postgres timeouts
  for docker workflows (#27397) used zero to turn off two server timers
  expressed in milliseconds.
- `ce3e2e5eb85` Set a default value for the PLUGIN_S3_USE_AWS environment
  variable in the dify-plugin-daemon. (#21152) supplied a shared default.
  The main service still received an empty S3_USE_AWS until
  `daab648c78a` fix: plugin deamon start fail (#21841) fixed its own mapping.
- `8ff65abbc66` ext_redis.py support redis clusters --- Fixes #9538
  (#9789) added cluster startup but tested a load balancer with a
  standalone client. A valid node list failed before client creation
  until #11270 corrected the port parser.
- `b584434e286` feat: redis connection support max connections (#32935)
  applied a limit to Sentinel discovery. The client returned by
  `master_for` still uses the library default for data connections.
- `54b72bdd0ad` chore: keep dify compose file consistent format (#8102)
  converted service environments to mappings. Kibana's
  `ELASTICSEARCH_HOSTS` lost two literal quote characters in the process.
- `0b4c26578ee` Enhance database URI security and add URL encoding (#6668)
  escaped the username and password with `quote_plus`. SQLAlchemy treats
  a plus in these fields literally, so a space comes back as a plus.
- `8132c444dc8` feat: support SQLALCHEMY_POOL_RESET_ON_RETURN config (#31156)
  passed the reset option to the engine. The existing pool listener in
  `api/extensions/ext_database.py` still requests a rollback independently
  of that option.
- `bbdeb15501b` fix: Support URL-encoded passwords with special characters in
  CELERY_BROKER_URL (#23163) switched the queue monitor to the broker's parser.
  Its tests check the decoded username, but the Redis client never receives it.
- `885dff82e3f` feat: update HTTP timeout configurations and enhance
  timeout input handling in UI (#26685) aligned read and write defaults
  at 600 seconds. The HTTP node's connection default is 10 seconds,
  while `api/.env.example` actively sets 300. The editor can also
  retain older bounds on a saved node. The runtime selects durations
  independently of those saved bounds.
- `8c2ca60c8bf` feat: Add WORKFLOW_MAX_EXECUTION_TIME env var (#4632)
  read the step limit under a misspelled key and left a time override
  as text. #4642 fixed the key and converted both limits to integers.
- `73e9f35ab1d` feat: add file log (#3612) created the directory part
  of the configured filename unconditionally. For `run.log` that part
  is empty. The same call remains in `api/extensions/ext_logging.py`.
- `079583eaa47` fix: Correct environment variable name (#6184) — a request limit
  inherited a file timeout. `cb35e84f512` fix: docker env typo (#9119) — the depth
  setting read the execution time limit. Both errors could pass numeric validation.
- `d468f8b75c9` Fix/docker env namings (#5857) reversed the published and target ports
  for HTTP and HTTPS. The defaults on both sides matched. `bc0dad6c1c9` fix: add missing
  vikingdb param in docker .env.example (#9334) exposed `VIKINGDB_SCHEMA` while the
  reader expected `VIKINGDB_SCHEME`. The example now uses the reader's spelling.
- `c479fcf251b` feat: add missing switches (#18619) read three crawler
  flags from the page but appended `|| true` to each comparison. All
  three stayed on even for `"false"`. #21310 removed that fallback but
  also disabled every missing flag. #21291 passed distinct defaults,
  yet the reader treated a missing attribute as a supplied value.
- `502418f7070` test: centralize typed runtime config overrides (#40857) also changed
  production LogStore flags. Both readers agreed on the defaults, but the new one
  accepts `1`, `on` and `yes` as true and rejects an empty assignment. Previously all
  four values evaluated to false.
- `90dd91c6cd4` fix: TOKEN_EXPIRY_MINUTES (#9557) changed the token lifetime to minutes.
  A seven-minute setting wrote 420 seconds for the token and 25,200 for the account
  pointer. `bb718acadf1` Fix token expiry miscalculation (#24639) corrected the pointer.
- `dfdd6dfa20c` fix: change the config name and fix typo in description of the number of
  retrieval executors (#13856) passed the configured count to the thread pool.
  The settings model accepts zero while the executor requires at least one worker.
- `4448a54cc1e` use REDIS_PORT to replace 6379 in celery config (#16182) read
  the port before the broker URL in the API example. A process override of
  just the port still leaves the URL with the value from the file.
- `0fed5c1193c` fix(config): Allow DB_EXTRAS to set search_path via options (#19560) —
  a fixed startup option discarded the caller's search path. The driver now receives both.
  `2333d75c56b` chore: allow disabling app-level PostgreSQL timezone injection (#35129)
  let an operator suppress the time zone while retaining that search path.
- `3ace01cfb35` chore: cleanup and rearrange unclassified configs into
  feature config groups (#7586) checked a string against the array count.
  `a15080a1d7` bug: (#7586 followup) fix config of CODE_MAX_STRING_LENGTH
  (#7683) restored the character limit. The same reorganisation raised the
  default minimum number by one. The follow-up left that change in place.
- `13f5867a165` add unstructured profiles (#6846) added an optional
  extraction service. The API and worker still need a parser selection and
  an endpoint. KnowledgeFS has a separate service and configuration.
- `9ca2e2c9689` chore: remove windows platform timezone set (#8712) replaced a
  machine-wide time zone change with process-local `TZ` and a guarded `tzset()`.
- `28495273b4` feat: Add storage type and Google Storage settings to worker (#4266) — the
  background reader lacked the storage options available to the writer.
- `0b8faade6f` fix: env SMTP_PORT is empty caused err when launching (#5742) — a blank assignment
  displaced the numeric default.
- `0ec2b12e65a` feat: allow pass hostname in docker env (#30975) — the SMTP constructor
  received the local hostname, but both greetings around STARTTLS named the remote server.
  `af37c00fb31` fix(smtp): honor the local hostname during STARTTLS (#45909) let the
  library use the configured identity or its default on both greetings.
- `79118f51c2` fix: dify-web docker MAX_TOOLS_NUM environment value not work (#16241) —
  the entrypoint had to forward a runtime setting. `c158dfa198` fix: support to
  change NEXT_PUBLIC_BASE_PATH env using `--build-arg` in docker build (#29836) supplied
  the path to the builder that compiles routes.
- `cee8731393` fix:Nginx template not replace env correctly (#15651) supplied an empty
  HTTPS fragment when disabled and limited the last substitution to exported names.
  `f785af3cec` fix(docker): use dynamic DNS resolution for all nginx upstreams (#39155)
  relies on request-time variables surviving that step. An exported name can still collide.
- `61d79a1502` feat: Unify environment variables for database connection and
  authentication (#29092) aligned database credentials in the main deployment. The
  middleware probe began using `DB_USERNAME`, but the sample lost its mapping to
  `POSTGRES_USER` and the middleware service did not supply that mapping.
- `da00de66888` fix: increase maximum PostgreSQL connections to 200 (#35439) changed
  the example and application environment. Without the example, the database command
  still requested 100. `43d8c3715a` refactor(tracing): one trace pipeline behind a minimal
  provider interface (#44673) also changed that fallback to 200.
- `a1171877a46` fix: Fix docker-compose.yaml's ENV variables (#31101) commented out an
  optional CloudBox ID. `48d27e250bc` refactor: split docker-compose env config into
  separate files (#31586) reintroduced the placeholder when the generator copied every
  optional example. `53ea596fc7` fix(docker): honor categorized service environment
  overrides (#45359) created only the root file and checked the rendered services.
- `97489d5a441` docs: note minimum Docker Compose version (#39374) specified
  2.24.0 for the deployment at the time. `2480e5a2740` docs: add Indonesian
  translation of README (docs/id-ID/README.md) (#42768) carried that limit
  into the translated guide. It stayed there after #45359 raised the
  minimum to 2.35.0 for override precedence.
- `1c8aac74b8f` refactor(docker): name API and worker configuration explicitly (#45376)
  accepted both override files. `158dc1f82f4` fix(docker): centralize URL defaults and
  retire shared.env (#46497) ended that compatibility and documented the merge order.
- `c457e2b67a6` clean docker compose env. (#19301) changed the example to
  `tidb`. `8081aec7300` Fix TiDB vector configuration comment to correctly use
  'tidb_vector' (#19767) restored the name the factory recognises.
- `b7c7b295170` fix(docker): load bundled vector store connection defaults (#45407)
  supplied the selected backend's defaults while retaining access to existing Weaviate
  datasets.
- `cd136fb2933` feat: add WEAVIATE_BATCH_SIZE (#349) exposed the SDK setting
  in `api/.env.example`. The move to `batch.dynamic()` kept the setting in
  the factory configuration but stopped passing it to the SDK.
- `c89697c49cc` fix(elasticsearch): docker env (#7270) fixed the container port at 9200. The published port can still reach internal clients through the root file.
- `b14119b5318` feat: add development environment setup commands to Makefile
  (#24976) treated every failed copy as an existing file. The middleware
  target now checks for a file first but still reports creation after a
  failed copy.
- `b108ea42f64` fix(docker): update middleware env setup (#35946) skipped shutdown
  when the environment file was absent. The deletion steps remained unconditional.
- `20df6e9c008` Add docker environment variable PIP_MIRROR_URL for sandbox
  (#18371) gave the sandbox the same interpolation as the plugin daemon.
  With only a service file, the explicit mapping left both values empty.
- `eb0e51d44d9` optimize: docker-compose.middleware.yaml update env_file dependence (#17646)
  supplied settings to more services. `b12057b7e5c` fix: add `COMPOSE_PROFILES` param to
  middleware.env.example file (#28541) also supplied the file to Compose for selection.
  `fbf5deda215` fix(env): docker compose variable interpolation issue for COMPOSE_PRO…
  (#12093) excluded the selector from a generated block. The current generator copies the
  template directly. The root file can still supply that key to running services.
- `33c8cb7b3b` fix: update docker-compose commands $17355 (#17356) passed the same
  environment file to both development container aliases. `01c857a67a` fix(dev): load
  middleware env in start-docker-compose (#33927) removed hard-coded profiles from
  the separate startup script so the file could select the database.
- `f17621ba7d` feat: allow set QDRANT_NOFILE_SOFT and QDRANT_NOFILE_HARD (#32423)
  applied both limits to the container specification. The test checks distinct overrides
  and verifies that the keys stay out of the process environment.
- `8f197c5a0ae` build: fix api docker build (#36423) moved CI to the repository root so the
  builder could see the sibling package. `3fc9f525b7f` fix(api): fix incorrect docker build
  context (#37438) aligned the local target and exclusions.
- `b1b9e3ff53e` refactor: move dev packages to devDependencies (#719)
  left `prepare` calling Husky after a production-only npm install
  omitted it. #731 restored Husky and Tailwind but still omitted Autoprefixer.
  #732 guarded the hook and restored the missing build tools.
- `05bfa119152` build: update devDependencies (#1125) moved three build
  tools back to development dependencies. In the separate builder,
  Yarn Classic 1.22.19 installed them with `--only=prod` but omitted
  them with `install --production`.
- `55f95dbc368` feat(agent): init agent server (#36087) separated the client
  from the server extra. The API and Agent locked different versions of
  the shared model library. The original import tests used the source tree
  and the package test expected a Pydantic version outside its declared range.
- `332d1ea5334` chore: install dify-agent as editable (#36735) made development imports point
  at the checkout. `b94ff65e9fb` fix(docker): copy dify-agent source into production stage
  (#36757) used `--no-editable` in the builder, so the installed environment carried the
  package into production without its source checkout.
- `143bc121da` fix(e2e): configure sandbox-reachable API URL (#40005) separated the host
  loopback URL from the address used by a sandbox to fetch files.
- `AGENTS.md` and [Docker configuration](../../docker/README.md#configure-dify) define the file
  layout and precedence. Regenerate the deployment file under DIFY-EXT-05.

**Test case.** `e2e/tests/managed-runtime-environment.test.ts` › “uses separate host and
Sandbox API addresses” and “preserves an explicit Sandbox-reachable API address” check
configuration. Gap: fetch the same disposable file from both network namespaces.
`dify-agent/tests/local/test_packaging.py` ›
`test_project_dependencies_split_client_and_server_requirements` compares
declared groups. Gap: build a wheel in isolation, record the backend version,
then inspect the versions and dependency paths in frozen development and
server installs separately. Check for absence as well as version.
`docker/tests/test_compose_environment.py` ›
`test_minimal_setup_has_working_connection_defaults` supplies a token.
`dify-agent/tests/local/dify_agent/runtime_backend/test_profile.py` ›
`test_local_backend_requires_nonblank_auth_token` checks the consumer.
Gap: follow each linked guide from a clean checkout without a preset
token. Compose renders all 18 configurations. In 15, both the agent
and the local sandbox reject the missing token.
`docker/tests/test_compose_environment.py` ›
`test_selected_vector_defaults_preserve_credentials_and_existing_overrides`,
`test_service_overrides_and_root_precedence`.
Gap: run the latter and the minimal setup on the minimum listed in each
guide. With Nginx set to 200M locally and 300M at the root, Compose
2.24.0 and 2.34.0 both pass minimal setup and render 200M. Version
2.35.0 renders 300M. A Web-only check of `TOP_K_MAX_VALUE` passes
on all three versions.
`api/providers/vdb/vdb-qdrant/tests/unit_tests/src/dify_vdb_qdrant/test_qdrant_vector.py`
› `test_qdrant_factory_paths`.
Gap: omit the port with gRPC off. Then enable it with a nondefault port.
Compare the actual client arguments in the dataset factory, index command
and KnowledgeFS bridge. The fixture supplies the port in both factory cases.
`api/tests/unit_tests/configs/test_app_config.py` ›
`test_init_password_defaults_to_empty_and_preserves_explicit_value` and
`api/tests/unit_tests/controllers/console/test_init_validate.py` ›
`test_validate_init_password_rejects_an_invalid_payload` exercise the two
sides separately. Gap: use the same 30- and 31-character values at both
boundaries. The service accepts a matching 31-character value directly,
but the route rejects it before calling the service.
`api/tests/e2e_tests/contracts/configs/test_env_consistency.py` ›
`test_docker_config_set_includes_documented_keys_only`. Gap: keep the
documentation intact and change only the value passed to one consumer.
Check the value read on startup even if every documented key is present.
Gap: edit the first occurrence of each key and compare each service's effective
destination. Feed the rendered API settings into
`api/libs/external_api.py` and check registration of the UI and schema together.
An unchanged copy of the current API template registers both.
`api/tests/unit_tests/core/agent/test_cot_agent_runner.py` ›
`test_run_respects_max_iteration_boundary`.
Gap: set the editor maximum to 105 and submit that value. With a model
that requests one tool per turn, both legacy runners make 100 model
requests, invoke 99 tools and report a limit of 105.
`api/providers/vdb/vdb-milvus/tests/unit_tests/src/dify_vdb_milvus/test_milvus_vector.py`
› `test_factory_initializes_milvus_vector`. Gap: use the real name generator.
Change the prefix and reopen a saved index before creating a fresh one.
`api/tests/unit_tests/extensions/test_ext_set_secretkey.py` ›
`test_init_app_reuses_persisted_secret_key_when_missing`.
Gap: make two starters observe absent storage before either writes.
Both returned values and a third read must agree. A failed write must not
activate a transient value.
`docker/ssrf_proxy/test_agent_ssrf_allowlist_unit.sh` checks a copy of the
parser. Gap: run both production renderers in empty and populated directories.
Check empty, comma-separated and pattern-like inputs against the same
expected tokens before evaluating any service-specific policy.
`api/tests/unit_tests/core/workflow/test_workflow_entry.py` ›
`test_hidden_workflow_tool_nodes_count_toward_execution_limit` and
`test_single_step_run_injects_code_limits` exercise injected limits.
Gap: load the workflow settings with both limits unset, then with
`WORKFLOW_MAX_EXECUTION_STEPS=17` and `WORKFLOW_MAX_EXECUTION_TIME=43`
separately and together. Check which limit stops execution at 18
steps or 44 seconds, keeping the other measurement below its limit.
Gap: set a five-character limit and a two-element limit on the test configuration.
Check a five-character item, a six-character item and three one-character items
on the resulting node. A process override alone can leave the character
limit at 400000 because `api/pytest.ini` sets it during test startup.
`docker/tests/test_compose_environment.py` ›
`test_copying_api_worker_defaults_does_not_activate_optional_settings`.
Gap: render with the `unstructured` profile alone, then add `ETL_TYPE`
and `UNSTRUCTURED_API_URL` to the API and worker settings. Verify the
effective values in both and the selected extractor for the same file.
Gap: load `web/dev-proxy.config.ts` with a missing, blank and padded
`DEV_PROXY_TARGET`. Only the last should load. Check the base, public
and enterprise destinations with and without explicit overrides. Each
half-configured pair raises an error. With three distinct origins, an
absent pair configures no service headers and a complete pair sets both
on all three routes. Compare `packages/dev-proxy/src/server.spec.ts` ›
"should merge configured request headers only into the matching route".
`api/tests/unit_tests/configs/remote_settings_sources/nacos/test_http_request.py`
› `test_http_request_returns_graceful_message_on_timeout`.
Gap: set a distinct local fallback and exercise the settings constructor. A login
or read timeout currently yields the fallback, as does an empty success. An HTTP
503 raises. Check that failure text never becomes a property. Select the provider
through the process environment and through the dotenv file separately. Only the
first currently runs the remote reader.
`api/tests/unit_tests/configs/test_app_config.py` ›
`test_celery_broker_url_with_special_chars_password`.
Gap: load the Redis port and broker URL from the API example with a file port of
6379 and a process port of 7734. The settings reader currently reports 7734 for
Redis and 6379 for the broker. Repeat with an explicit independent broker URL.
Gap: pass a named user and database zero through the monitor's actual client
construction. Check the pool options as well as the parser output. Omit the port
in a second case and check the effective default.
`api/tests/unit_tests/libs/test_smtp.py` › `test_real_smtp_preserves_local_hostname`
checks the commands received for plain SMTP, implicit TLS and STARTTLS.
`docker/tests/test_compose_environment.py` ›
`test_minimal_setup_has_working_connection_defaults`,
`test_database_redis_overrides_reach_clients_and_commands`,
`test_consolidated_settings_reach_consumers_and_respect_root_precedence`,
`test_bundled_vector_defaults_and_isolated_overrides`,
`test_copying_api_worker_defaults_does_not_activate_optional_settings`,
`test_generator_creates_only_root_env_and_preserves_edits`,
`test_shared_env_is_ignored_until_migrated_to_api_worker_env`,
`test_shared_urls_preserve_service_overrides_until_explicitly_changed`,
`test_weaviate_connections_survive_selecting_another_vector_store`,
`test_runtime_secrets_stay_in_their_service`,
`test_qdrant_nofile_limits_use_defaults_and_root_overrides`.
Gap: run each `docker/dify-env-sync` script twice with the clock fixed.
Start with a private file, an override absent from the template, an empty
value and a synthetic password differing from the sample. Verify one new
key, unchanged overrides and permissions, a recoverable original and
no password in either output stream.
Gap: without a root override, compare the mapped S3 flag in both daemon
launchers. Override it without changing the managed identity switch.
`test_middleware_template_is_loaded_from_docker_directory` checks ports and client settings.
Gap: change only the mirror in `middleware.env`. Render the stack with
and without the documented `--env-file` and compare the value in both services.
Gap: pass `tidb`, `tidb_vector` and `tidb_on_qdrant` through the settings
reader and `get_vector_factory_class` with both providers installed. Only
the last two names resolve, to different classes.
Gap: render equivalent list and mapping fixtures with Compose. Assert
the exact URL, a boolean-looking string and a value containing an equals
sign in the resulting environment. Compare the strings before parsing them.
Gap: pass the generated MySQL and PostgreSQL URLs to SQLAlchemy's
`make_url`. Check that a space, a plus and an escaped delimiter each survive
in both fields. Use synthetic inputs and keep credentials out of logs.
Gap: on a single raw connection, return an uncommitted insert under each
reset policy. Under SQLite with the synchronous listener path, even
`commit` loses the insert. Repeat with the deployed driver and verify
that deferred cleanup cannot run on a later borrower's transaction.
Gap: in `api/tests/unit_tests/configs/test_app_config.py` › `test_flask_configs`,
also try a pool timeout of zero with the only slot busy and overflow disabled.
Check the two PostgreSQL command options independently.
`api/tests/unit_tests/extensions/test_ext_logging.py` ›
`test_apply_timezone_uses_validated_logging_config`.
Gap: initialise file logging in a temporary working directory. Write
and flush one record for each relative path above and check the
actual file. A bare filename currently fails before the first write.
`api/tests/unit_tests/configs/test_app_config.py` › `test_dify_config`,
`test_http_timeout_defaults`.
`web/app/components/workflow/nodes/http/components/timeout/index.spec.tsx` ›
"stores integer values and maps an empty field to the backend default".
`api/tests/unit_tests/services/dify_builder/test_native_http_output_contract.py` ›
`test_native_http_timeout_parser_and_selector_preserve_canonical_duration_semantics`.
Gap: compare the advertised and selected timeouts with the three
example assignments present and absent. Set distinct server defaults
of 31, 41 and 59 seconds. Check that a saved connect duration of 401
survives selection, a zero read inherits 41 and a write of 23 stays 23. Verify the editor's handling of stale bounds separately.
`dify-agent/tests/local/dify_agent/server/test_settings.py` ›
`test_server_settings_run_and_e2b_timeouts_default_align_and_override_independently`.
Gap: stagger the timer starts and vary the limits independently. For each
entry point, assert which deadline stops the work and which layer cleans up.
`api/tests/unit_tests/core/rag/index_processor/test_index_processor_base.py` ›
`test_get_splitter_validates_custom_length`,
`api/tests/unit_tests/services/knowledge/test_document_creation_policy.py` ›
`test_default_process_rules_return_a_fresh_limit_projection` and
`web/app/components/datasets/create/step-two/__tests__/index.spec.tsx` ›
"rejects $name and submits after correction".
Gap: set the API limit to 800 and keep the Web limit at 4,000. The API
returns 1,024 for a new custom rule. The form displays and resets to
1,024. Preview sends it but save blocks it and the splitter rejects it.
Editing to 800 passes both checks. A configured 49 passes settings
validation but leaves no valid custom length.
`api/tests/unit_tests/extensions/test_ext_redis.py` ›
`test_init_app_selects_pubsub_client_from_redis_mode_and_explicit_url`.
Gap: enable `REDIS_USE_CLUSTERS` with two seed nodes. Test the
independent event transport override and its default. Fail event
setup, change the seed nodes and retry in the same process. The
wrapper currently retains the cache from the failed attempt.
Gap: set a small nondefault limit. Inspect the constructed standalone,
Sentinel discovery, primary and separate Pub/Sub pools without connecting.
Gap: set a nondefault submission limit in both API and worker. Check
which executor rejects the next task while the pool is full. If the limit
is retired, verify that the documented settings reflect that change.
Gap: return two distinct connections in a known order. Check the next
checkout with FIFO and LIFO. Invalidate the connection due out next and
repeat with pre-ping off and on. Check the first statement in each case.
Gap: select the bundled OceanBase service and publish it on 12881.
The container and its probe use 2881. Both internal clients currently
resolve the service name with the published port.
Gap: publish Elasticsearch on port 19200. Check the service probe and the endpoint
built by `api/services/knowledge_fs/vector_store_elasticsearch.py` for the internal
service name. The probe uses 9200 while the client currently selects 19200.
Gap: start with all three environment files absent. Make the copy command
fail for each target in turn. Verify a nonzero exit and no dependent
startup or migration. Repeat with existing files and compare their bytes.
Gap: exercise `Makefile` target `dev-clean` in a disposable directory with recording
substitutes for Docker and file removal. Require no removal when shutdown fails or
cannot be attempted. Verify the intended paths after successful shutdown.
Gap: set a nondefault database user in each deployment. Compare the initialisation
environment, the probe arguments and the credentials used for a real query.
Render distinct published and target ports for both nginx listeners. Pass a nondefault
scheme and two different timeouts through the service environment into `VikingDBConfig`.
`api/tests/unit_tests/configs/test_app_config.py` › `test_db_extras_options_merging`,
`test_db_session_timezone_override_can_disable_app_level_timezone_injection`.
Gap: start `api/extensions/ext_timezone.py` in a child process outside UTC.
Compare local time conversion and `time.timezone` before and after startup.
On macOS, hiding `tzset` from the extension left the offset constant unchanged
even though conversion used UTC. Check platforms without native support separately.
`api/tests/unit_tests/configs/extra/test_logstore_config.py` ›
`test_logstore_migration_flags_parse_boolean_values` checks true and false.
Gap: replay numeric, blank and alternate boolean spellings through the environment,
including a case where only the dual-write flag changes.
Gap: in `api/providers/vdb/vdb-tidb-on-qdrant/tests/unit_tests/src/dify_vdb_tidb_on_qdrant/test_tidb_service.py`,
set the monthly limit to 37. Capture both single submission paths and a
two-member batch. Expect 37 on all four cluster descriptions before sending.
`api/providers/vdb/vdb-weaviate/tests/unit_tests/src/dify_vdb_weaviate/test_weaviate_vector.py` ›
`test_init_vector_uses_existing_dataset_index_struct` checks the configured size.
Gap: carry 1 and 88 through `add_texts` with three objects. The SDK double
sees the same single argument-free `dynamic()` call in both cases. This
checks the handoff only. The SDK chooses the actual wire batches.
Gap: in `scripts/stress-test/common/config_helper.py`, write two legacy keys
in a temporary directory. Deleting one by its old name currently returns
success while the value is still readable. Exercise the documented logical
deletion or explicitly distinguish the file-only API.
Gap: pass zero and one through the retrieval settings and construct the executor.
Check that zero is rejected before retrieval starts and one creates a working pool.
`api/tests/unit_tests/libs/test_helper.py` ›
`test_token_manager_roundtrip_uses_explicit_account_id` checks the account identity.
Gap: capture both expiry arguments for seven minutes and assert 420 seconds for each.
`api/tests/unit_tests/services/account/test_email_registration_adapters.py` ›
`test_token_gateway_issues_verified_registration_state` and
`api/tests/unit_tests/libs/test_email_i18n.py` › `test_all_builtin_emails_render`.
Gap: configure a 12-minute registration code. The store receives 720
seconds but both English and Simplified Chinese emails still say five minutes.
`api/tests/unit_tests/services/account/test_login_adapters.py` ›
`test_session_gateway_owns_refresh_token_storage` checks both writes.
Gap: compare the actual SETEX durations with cookie Max-Age. At 1.25 days
all three are 108,000 seconds. At 0.00001157407 days the two commands
specify one second and the cookie specifies zero.
`web/__tests__/env.spec.ts` › “preserves runtime configuration when modules load before the
streamed body” covers the browser read. Gap: build the image with a non-root path and check
that the served page and its compiled assets agree after a runtime setting changes.
`web/app/components/datasets/create/website/__tests__/index.spec.tsx` ›
"offers only providers enabled in deployment configuration" supplies
parsed flags. Gap: render the choices with actual server values passed
through the page. Disable one provider at a time, then omit all three.
WaterCrawl defaults to off in `web/env.ts` and on in both the container
entrypoint and Compose. Verify which launch modes should differ.
Render the proxy configuration with HTTPS on and off and an unrelated environment
variable named `api_upstream`. The fragment must follow the switch while both the
assignment and use of `$api_upstream` survive for Nginx.
Render both database selections without forcing all profiles on, checking inclusion and
exclusion. Capture the arguments of each launch and cleanup wrapper from a non-default
workspace and compare the projects and services they target. Import the sibling package
inside the final image without a checkout mount.
Gap: in `web/Dockerfile`, build without host modules. Check the install
lifecycle, compile a page using the CSS pipeline, then serve that page
and its generated stylesheet from the final stage. Check that a change
to the build tools invalidates the layer that installs them.
`dify-agent/tests/local/dify_agent/test_import_boundaries.py` ›
`test_dify_agent_root_import_is_client_safe` checks imports with selected
modules blocked. Gap: install the client outside the checkout without
development dependencies or server extras. Import `Client` and round-trip
a request using the installed protocol. Verify that the server framework,
storage driver and example packages are absent.
`api/tests/unit_tests/core/rag/datasource/vdb/test_vector_factory.py` ›
`test_get_vector_factory_supported` skips an unimportable module.
Gap: disable `vdb-all`, select `vdb-oracle` alone and resolve the installed
factory from a fresh process. Repeat with `vdb-qdrant` and import the API
composition root. Check both outcomes before starting any database.
`api/providers/vdb/vdb-relyt/tests/unit_tests/src/dify_vdb_relyt/test_relyt_vector.py` ›
`test_add_texts_and_metadata_queries` and `test_delete_by_uuids_success_and_connect_error`
substitute the vector type. Gap: keep the other default groups and replace
`vdb-all` with `vdb-relyt`. The factory loads, but both methods fail to
import `pgvecto_rs` before opening a connection. Adding `vdb-pgvecto-rs`
lets both reach the database client.

### DIFY-OPS-02 — Gate startup on a successful operation against the dependency

**Rule.** A dependent startup step MUST wait for the prerequisite it needs. Probe through the
configured connection and check the expected response, including authentication where required.
Derive probes from the selected services and their prerequisites. Document
which responses establish reachability and which establish readiness for
the next operation. An HTTP error can prove that a server answered even
when the required endpoint is missing.
For each launch mode, vary the internal port and compare the listener
configuration, probe target and client endpoint. A passing loopback probe
alone cannot establish that the worker can reach that listener.
A process lifecycle hook can run before its runtime is ready. Initialise
runtime-specific adapters only after the prerequisite has taken effect
and before their first use. Defer imports that capture the old behaviour.
Verify that a worker using the native runtime skips those adapters.
For a structured probe, check the returned state before handing off the resource.
A decoder can supply a healthy default when the sender omits the field.
A probe for one instance or role MUST establish that instance or role is responsive.
A peer answering a broadcast only establishes that a member of the group is reachable.
For a required offline resource, install it when building the image and
exercise the consuming operation as the runtime user without a network.
A directory lookup can pass even when the language files are missing.
Do not rely on the first request to download a replacement.
For a lazily started background service, distinguish startup in progress
from ready. If an initial dependency call or task launch fails, the next
caller must be able to retry without starting duplicate workers.
Bound the wait and surface failure. A listening socket, a started process or a probe command
that exits successfully on an error reply is insufficient.
If a prerequisite such as a schema migration fails, each launcher MUST return a failure
without starting the dependent process. A later command can mask the original exit status.
Check every launcher and I/O mode that can start the work. Where a prerequisite is
optional, distinguish an explicit opt-out from failure to apply an enabled setting.

A one-shot mode MUST terminate after its task. Define its behaviour when a
shared startup switch disables that task. It must never fall through to a
long-running service.

A one-shot setup command MUST exit unsuccessfully when it exhausts its
attempts. Verify both the exit status seen by automation and the absence
of partial writes. A printed error alone cannot signal failure to a caller.

**Why.** First boot can pass a superficial check and then fail partway through a schema change.
Restarting the same deployment later can hide the race.

**Evidence.**

- `1e3df09fc64` chore(api): adjust monkey patching in gunicorn.conf.py
  (#26056) moved gRPC and psycopg setup from `post_fork` to the event
  that follows gevent's standard library patches. Gunicorn calls the
  fork hook before the worker applies them. Celery still ran the setup
  unconditionally until #44165 checked the socket module.
- `83702762c8b` use no-root user in docker image by default (#26419)
  moved stopword installation into the API image and reported missing data
  during search. `b97abe53282` chore: bump nltk from 3.9.4 to 3.10.0 in /api
  (#39503) aligned the resource names in the image and the Oracle adapter
  and added a build check for all three directories.
- `50d92f0fd4a` add dify-sandbox health check in docker-compose.yaml
  (#8121) (#8124) probed port 8194 in both stacks. The main probe now
  reads the container port. The middleware probe still uses the literal.
- `d02666d632f` ci: reduce API test middleware readiness and shutdown
  waits (#42578) removed a fixed delay while retaining the HTTP check.
  The middleware helper probes the sandbox even for a Redis-only run
  and stops waiting on a 404.
- `73ecdd5494c` fix: ensure generated password satisfies the password policy
  (#35672) retries validation up to 100 times. Exhaustion prevents registration
  but returns normally from the command.
- `e13271ba294` fix: support multi-worker workflow collaboration (#38242)
  checks remote membership against the owning worker's heartbeat. The
  startup flag is set before the first write and the background task launch.
- `e64e7563f6b` feat(k8s): Add pure migration option for `api` component
  (#22750) made success terminal inside the migration switch. With that
  switch off, the same mode reaches the server launcher.
- `1369a2cdfc1` fix(dify-agent): wait for E2B shellctl readiness (#39996)
  waited for the control service before returning a lease. The wait loop accepts
  any successfully decoded health response.
- `26e2ab90fcc` fix(agent): fail closed on Landlock errors and require local tokens
  (#44152) checked the token before initialisation and verified that a failed setup
  left the script's marker absent in both terminal and stream modes.
- `d9866489f0` feat: add health check and depend condition in docker compose (#1113) — made
  the API and worker wait for healthy dependencies.
- `b42b333a72` fix: handle redis authentication for healthcheck command (#10907) supplied
  the password. `d937cc491d` chore[docker]: Fix Redis health check error but display healthy
  (#24778) then checked for the actual `PONG` reply.
- `b8dea56198` fix(ci): wait for mysql to accept queries before db migration (#35631) —
  replaced a ping that could pass during initialisation with a real query and bounded retries.
- `d2baacdd4b7` feat(docker): add healthcheck for api, worker, and worker_beat
  services (#34345) used the same broadcast for two different roles.
- `e83a4090ac` fix: lighten the health checks for the Worker and Worker Beat services,
  and disable them by default (#34572) shared connection settings without starting the
  application. When enabled, the undirected ping still accepts another worker's reply.
- `be7c19844e` fix: migration failed, directly exit the script (#36993) — stopped
  `dev/start-api` before launching the server on a failed upgrade.

**Test case.** `.github/workflows/db-migration-test.yml` › “Wait for MySQL to accept queries”.
`dify-agent-runtime/cmd/shellctl/main_test.go` › `TestServeAuthTokenValidationBeforeInitialization`,
`dify-agent-runtime/cmd/runner/main_test.go` › `TestRunnerLandlockFailureDoesNotExecuteScript`.
Run a permitted control with the same script to prove it can write the marker.
`api/tests/unit_tests/services/test_workflow_collaboration_service.py` ›
`test_is_session_active_accepts_remote_session_with_live_server`,
`test_is_session_active_rejects_remote_session_with_dead_server`.
`api/tests/e2e_tests/contracts/test_pytest_dify.py` ›
`test_healthy_middleware_still_checks_http_readiness_without_fixed_sleep`.
Gap: load `api/gunicorn.conf.py` in fresh processes. Record whether
`socket` is patched at each adapter call. Expect no calls at fork, one
per adapter after gevent patches the library and none in a native worker.
Check `api/celery_entrypoint.py` separately with both pool types before
importing the application.
Gap: start Redis alone with the sandbox unreachable and assert no sandbox
request. Select both and return a 503 followed by a 200. Verify a retry,
then immediate handoff. A missing health route must not prove readiness.
Gap: fail the initial heartbeat write and, separately, the task launch.
Retry on the same service. The startup flag currently suppresses both
retries. Verify one running loop after recovery and concurrent first joins.
`dify-agent/tests/local/dify_agent/runtime_backend/test_e2b.py` ›
`test_e2b_acquire_retries_transient_shellctl_failures_until_ready`.
Gap: a 200 response containing an empty object or a status of `starting` currently
releases the lease to the caller. Check both against the server's explicit `ok`.
Gap: in `api/commands/account.py`, make validation fail twice and then
succeed. Check one registration and one workspace creation. Reject every
attempt and check for zero writes and a nonzero exit. Click currently
reports success after exhaustion.
Gap: set `SANDBOX_PORT=8811` in a temporary middleware environment
and render with the documented `--env-file`. The service receives 8811
but its probe still addresses 8194. In the full stack, check the effective
`CODE_EXECUTION_ENDPOINT` for API and worker independently. Changing
only the sandbox port leaves both clients on 8194.
Gap: run the cache probe against an authentication failure and a successful reply and assert
that only the latter releases the dependent service. Substitute a failing migration
command in both local and container launchers. Assert nonzero exit and zero server
invocations, then repeat with a successful migration and expect one invocation.
For migration-only mode, check success, failure and disabled migration
with a substitute server executable. Expect zero server invocations in all three.
Leave a peer running while stopping the target worker or scheduler. Its own check
must fail even if the peer answers. Check the database probe in both deployment
variants. Only the middleware stack currently runs a query for MySQL readiness.

`api/providers/vdb/vdb-oracle/tests/unit_tests/src/dify_vdb_oracle/test_oraclevector.py`
› `test_search_by_full_text_chinese_and_english_paths` substitutes the tokenizer.
Gap: run the English search with real local language data and capture the query
before database execution. Remove the English stopword file while preserving
the directories. The image lookup still succeeds but the operation fails.

### DIFY-OPS-03 — Initialise each persistent mount before its first writer starts

**Rule.** All processes sharing files MUST mount the intended storage at the path each process
actually uses. When initialisation is required, make it repeatable per volume, mark it complete
only after success and gate dependent writers on that success in every supported deployment.
Keep the completion marker on the volume whose data it describes. Confirm that the
service writes its data there. A surviving marker alone cannot establish persistence.
Propagate errors from the initialisation client before writing the
marker. A successful final file operation can mask a failed command.
When splitting a process, check the mount source and startup dependency for each new
reader as well as each writer. Inheriting an image or a configuration does not share files.
When creating a runtime, distinguish a private directory from a shared workspace.
When reusing a runtime, verify every required directory before handing it to the
caller. Recreating an empty directory can conceal the loss of persistent state.
On failure or release, remove only resources owned by that allocation.
If a missing snapshot permits an empty start, verify that the destination
is fresh. A missing source says nothing about files already at the destination.
A failed copy from an existing source must still report failure.
Treat operator-supplied input files as read-only. If startup needs to change their
contents or permissions, prepare a private writable copy.

**Why.** Files written to a container's private layer disappear on replacement. A completion
marker on an older volume can leave a newly added mount unwritable after an upgrade.

**Evidence.**

- `06fc1bce9ec` Add search by full text when using Oracle23ai as vector DB
  (#6559) introduced a startup script that writes `dbinit` after the SQL
  client exits, even on failure. The next start skips setup.
- `e421dcc1f53` fix(dify-agent): verify E2B binding Home as well as Workspace on
  acquire (#44014) reported a lost binding even if one directory still existed.
- `d8a716d857` fix: api and worker service volumes mount error (#21) — both mounts were
  pointed at a directory outside the application's actual storage path.
- `f33ef92f0c` Chore/set entrypoint scripts permissions (#5726) tried to change the
  mounted scripts. `36610b6acf` fix: can’t change exec permissions after mounting
  `docker-entrypoint.sh` for nginx and ssrf-proxy services causing startup failures
  (#5776) normalised line endings and permissions on copies inside each container.
- `57d244de69` feat: introduce init container to automatically fix storage permissions
  (#29297) — moved the first permission change into a separate startup step. A trailing
  success message initially hid a failed ownership change from dependent services.
- `05f2764d7c` fix(docker): persist IRIS data across container recreation using Durable
  %SYS (#31899) reran setup on each start without changing the data directory.
  `8bd8dee767` fix(docker): improve IRIS data persistence with proper Durable %SYS
  (#31901) set the database directory inside the mounted volume, kept the marker on
  that volume and waited for startup before the initial session.
- `b034368b3ba` fix(dify-agent): adjust local sandbox home paths (#41021)
  changed the roots and removed the case that released one binding while a
  second still used the workspace.
- `97a3039a2da` refactor(dify-agent): use Workspace as shell temp space (#41023)
  kept the workspace root while clearing its contents on dedicated backends.
  `d82a365cb0c` fix(agent): skip missing local home snapshots (#47259) allowed
  a new local binding to start without its snapshot. A broken link or a failed
  copy still failed creation.
- `20b9278ca3f` fix(docker): mount shared storage volume in api_websocket (#39424) —
  a separate service needed both the existing file mount and the permission gate.
- `18ff0c9ef1` fix(docker): initialize plugin daemon storage permissions (#45615) — checked
  a separate marker on each mount and required successful completion before startup.
- `2fa75e27ed` fix(docker): initialize middleware plugin daemon storage permissions (#48320)
  — applied the same ordering to the development stack.

**Test case.** Gap: start both stacks with a previously initialised volume and a new volume.
Write as the service user, recreate the containers and read the same file. For a database,
insert a row and query it after recreation without rerunning the initialisation session. Inject a failed
initialisation and verify a nonzero exit, no marker on the failed volume and no dependent
writer starting. Mount a non-executable script with CRLF line endings read-only and
check that startup leaves the original bytes and mode unchanged.
Gap: run `docker/startupscripts/init.sh` twice on the same empty volume
with a client that fails once. Verify that the second start invokes it
again and that a third start after success skips it.

`dify-agent/tests/local/dify_agent/runtime_backend/test_local.py` ›
`test_local_binding_create_restores_only_existing_snapshot`.
`dify-agent/tests/local/dify_agent/runtime_backend/test_e2b.py` ›
`test_e2b_acquire_treats_missing_home_or_workspace_as_binding_lost`.
Gap: give two local bindings a shared workspace and separate homes. Release one
and fail restoration for a third. Reacquire the survivor and read both its private
file and the shared file. Separately, prepopulate the destination for a missing
snapshot. The local driver currently logs an empty start but retains the file.
The API normally supplies a fresh binding ID.

### DIFY-OPS-04 — Match queue subscriptions and resources to the work being dispatched

**Rule.** A specialised worker MUST subscribe only to queues whose tasks it registers. Resolve
queue names from the same configuration as the publishers. Validate overrides at startup and
keep dedicated pool, prefetch and recycling settings local to that worker. If control work
can be routed separately, support both the shared default and a dedicated consumer.
A distinct queue separates routing. To guarantee capacity for other work under load,
reserve execution slots or run a separate pool that does not consume the saturated queue.
For every supported launch mode, trace each enabled job from its initial dispatch through
every subsequent queue. Each hop MUST have a consumer in that deployment. When a wrapper
starts using a shared launcher, verify the subscriptions the new command actually selects.
Publish with the caller’s arguments and delivery options. Check which queue receives the
message, since an explicit destination can override the task default.
To test an explicit destination, configure a different broker default
and verify that no copy arrives there.

Verify that the chosen pool enforces each promised resource limit. For
example, a worker that runs tasks in greenlets has no child process to
recycle after a given number of tasks.

Check the scheduler switch and the task's own permission to perform work
separately. A replenishment loop MUST bound attempts when inventory does
not change. Size the request against the remaining deficit or document
the provider's minimum batch. A failed count cannot establish success.

For recurring dispatch, specify whether the cadence follows elapsed time
or calendar dates in a named time zone. Staggering start times MUST preserve
the intended cadence. A step in the day-of-month field restarts each month.

For independent tasks with no result consumer, a batch publisher MUST NOT register result
subscriptions. Reuse a producer within the batch and propagate publication failures to the
delivery owner (DIFY-DATA-04). Pace delayed batches by scheduling delivery against target
times, accounting for time already spent publishing. Define the start of the
interval. If it includes preparation, capture the start before querying the
database or fetching a shared manifest. A shared worker MUST NOT sleep between
batches just to space them out. Pacing alone does not limit concurrent execution (DIFY-DATA-19).

**Why.** An unrelated worker can discard an unknown task. A backlog of long operations can
also prevent cancellation or recovery commands from running when they are most needed.
A batch helper can start a persistent listener even when individual tasks ignore results.
A healthy execution worker can remain idle if no worker consumes the earlier dispatch job.

**Evidence.**

- `42385f3ffa9` Sync celery queue name list (#27554) aligned two launchers
  and two debugger examples. The launchers now differ again. In particular,
  the development defaults omit the queue used by evaluation recovery.
- `ecade13455d` add MAX_TASK_PRE_CHILD for celery (#18985) passed a recycle
  threshold to the CLI even for the default gevent pool.
- `445dcfe4d09` add create tidb serverless job control (#10467) guarded
  provisioning inside the task. The scheduler now has a separate switch.
  Once enabled, the loop requests batches of twenty even for one missing
  cluster. The helper can return after an error without adding any rows.
- `7c397f5722a` update celery beat scheduler time to env (#6352) used a duration.
  `9c5b1e70125` fix: Update the scheduling method for timed tasks, (#22779)
  staggered three cleanup jobs by hour and changed the interval to a calendar step.
- `e74cda6535` feat(tasks): isolate summary generation to dedicated dataset_summary queue
  (#32972) — gave generation and regeneration tasks their own routing destination.
  The default workers still subscribe to both summary generation and indexing.
  `a992b426991` test(api): replace change-detector assertions with behavior
  contracts (#45298) exercised the Celery router with the task defaults.
  `5fe7b65c800` test(api): bring ssrf, provider manager and agent runner tests
  under strict pyrefly (#46460) read the published pipeline messages.
  The test app also used the priority destination as its default.
- `8baa864c35` fix: add miss celery queue (#35282) added the refresh publisher queue
  to Docker and the development container. `43d8c3715a` refactor(tracing): one trace
  pipeline behind a minimal provider interface (#44673) delegated the latter to
  `dev/start-worker`, whose defaults subscribe only to the execution step of that pair.
- `043ec46c33` perf: distribute concurrent plugin auto upgrade tasks (#26282) spread checks
  over an interval but slept in the producer. `3b2c3c259f` fix(worker): pace plugin upgrade
  checks without holding a worker slot (#47169) moved the remaining delay to each message
  so a single worker can still serve unrelated queues.
- `1d8c2b6c37` fix(api): stop schedule poller leaking Redis pubsub connections via group
  dispatch (#46980) — replaced the result-tracking group with independent messages sharing
  one producer. The empty batch checks out nothing.
- `6370002fa4` perf(api): isolate External Agent worker runtime and bound memory (#48365) —
  separated the worker bootstrap and child recycling settings from the ordinary pool.
- `f8087aee46` fix(api): harden External Agent command scheduling and control queue isolation
  (#48400) — resolved both queues from the container environment and rejected unknown
  subscriptions. See DIFY-DATA-12 for registration and delivery semantics.

**Test case.** `api/tests/unit_tests/test_worker_entrypoint.py` ›
`test_default_worker_queue_sets_consume_human_input_tasks`,
`test_external_worker_resolves_control_and_execution_queues`,
`test_external_worker_rejects_queues_outside_its_task_catalog`,
`test_external_worker_recycling_policy`, `test_ordinary_worker_recycling_remains_unchanged`.
`api/tests/unit_tests/services/trigger/test_schedule_runtime.py` ›
`test_publish_schedules_reuses_producer_without_result_backend_subscriptions`.
`api/tests/unit_tests/schedule/test_check_upgradable_plugin_task.py` ›
`test_absolute_pacing_accounts_for_manifest_and_broker_latency`,
`test_single_worker_runs_ready_task_before_delayed_plugin_batch`.
Compare absolute delivery targets with a slow manifest and slow publication.
For a 450-second target, 30 seconds of preparation and 40 seconds of
publication leave 380 seconds. Starting the clock after preparation would
delay the second batch by another 30 seconds.
`api/tests/unit_tests/tasks/test_generate_summary_index_task.py` ›
`test_summary_task_routes_to_dedicated_queue` asks the router with empty arguments.
Gap: publish generation and regeneration to a memory broker and read each task
name on `dataset_summary`. Repeat with an explicit `dataset` destination.
The messages move to the indexing queue while the router test still passes.
`api/tests/unit_tests/services/rag_pipeline/test_rag_pipeline_task_proxy.py` ›
`test_delay_publishes_priority_direct_task_created_by_proxy`.
Gap: remove only the priority queue option when building the signature.
The case passes with the fixture default. Set the default to a third
queue and it detects the omission.
`api/tests/unit_tests/extensions/test_ext_celery.py` ›
`test_celery_init_registers_required_agent_and_conversation_tasks` checks task
registration. Gap: for archive-enabled cloud deployments, publish a download
and a deletion. Both go to `workflow_archive`. Neither default launcher selects
it, so verify the dedicated subscription. For enabled evaluation recovery,
check the queue of the scheduled reconciliation against both launchers.
Gap: exercise `api/schedule/create_tidb_serverless_task.py` with the
schedule enabled and provisioning disabled. Expect zero provider calls.
Then enable both and return an empty batch or a provider error repeatedly.
Bound the test at three attempts. Today both paths request another count
and a failed count still produces a success message.
Gap: with a one-task recycle limit and one process slot, check the identity
of the process running successive tasks in each pool that promises recycling.
For cleanup, set the interval to seven days and check the next run after
29 January 2026 in UTC. Seven elapsed days give 5 February. The calendar
schedule currently gives 1 February. A daily test cannot detect the change.
Gap: in a deployment promising isolation, occupy the summary pool and verify that an
indexing task starts before those jobs finish. Publish the scheduled refresh and the execution task to an in-memory broker. For each
edition with refresh enabled, check that the default workers selected by both the Docker
and development launchers cover `trigger_refresh_publisher` and `trigger_refresh_executor`.

### DIFY-OPS-05 — Stop observers independently and drain owned work before teardown

**Rule.** When a caller only observes an independently owned operation, cancelling its wait
MUST stop its polls and interrupt any backoff without cancelling the operation or consuming
unread output. Bound the rate of expensive probes even when the first check must be fast.
When an observer owns a read-ahead task, closing the observer MUST settle that read
even if it finished while the consumer was suspended. Cancel and await pending work.
Retrieve failures from completed work without delivering another item after close.
A request to cancel the operation itself MUST reach its owner even when another instance
accepts it. Distinguish acceptance from completed cleanup. The owner must notice a request
that arrived before its listener started and retire the listener when execution ends.
Check for cancellation even when no progress events arrive. A queued request
must not depend on the next node completing or the test runner timing out.
For cancellation during a pause or resume see DIFY-DATA-20.

Keep the outcome of an attempt separate from the checkpoint available
to its next caller. If a protocol allows saving state on failure or
cancellation, use the state produced after cleanup. An absent checkpoint
MUST leave the previous one intact. A failure to store the checkpoint must
be observable without masking the original failure. Keep instructions
specific to this attempt out of the next one.

For resumable work, persist whether an unanswered call was interrupted or
deliberately deferred. On the next turn, close interrupted calls by ID once
and keep completed results. A supported deferred call must remain answerable.
A missing result alone cannot establish that the tool never started or
that retrying it would be safe.

When completion promises a complete output file, drain every captured stream
concurrently and close its destination before publishing success. A descendant
can keep either pipe open after the direct child exits. Report capture failures
even if the child succeeded. Keep diagnostics out of machine-readable output.

Make sure the shutdown signal reaches that owner. A shell launching one
long-running service SHOULD replace itself with the service after setup.
If a supervisor stays in front, it MUST forward termination, wait for the
child and report the child's exit status.

For shutdown, the owner MUST close admission before taking a snapshot of work to drain. Each
request racing with shutdown is either refused before persistence or registered for draining.
Give admitted work a bounded chance to finish or signal cancellation, settle outstanding tasks
and release their clients and stores last. Preserve any terminal result that already won.
Rejecting new submissions and cancelling queued work do not stop a
running callback. If the drain deadline expires, keep its dependencies
alive until it exits or isolate it from the closed session. Report any
unfinished work separately from successful shutdown.
When a pool can retire individual workers, stop only those workers. Verify
that they exit and their peers stay available. A timed join can return
while a worker is still alive, even after the pool drops its reference.
Give each resource one owner for shutdown. If a provider closes its
registered readers, callers MUST leave that step to the provider.
A failed flush must still allow independent resources to close. Check
the release counts of the underlying resources as well as the owner.
For a closing pool, account for both idle and borrowed resources. A late return
must close the resource without putting it back into circulation. If the owner
can restart, check that a return from the previous pool cannot enter the new one.
Measure simultaneous loans separately from the number of idle resources retained.
When a coordinator and its workers can run in different processes, verify delivery in
the process that owns each task. A local flag or an empty local registry cannot establish
that all workers have observed the request.

**Why.** A disconnected observer can keep spawning probes. Cancelling the underlying job
can discard work other callers still need. During shutdown, a request admitted after the
drain snapshot can be lost, as can its final outcome if the store closes too soon.

**Evidence.**

- `5ab572e0a7d` test: use real MCP auth and session fixtures (#43159)
  checked that the executor refused new work after a timeout. The test
  cancelled an unsubmitted future. A running receiver can still deliver
  a request after session exit returns.
- `55600c0eb1d` feat: add metrics logging and improve MeterProvider
  lifecycle for tencent APM (#27733) scoped the meter provider to the
  client. Shutdown also closed its reader directly. A failed span flush
  skipped both calls. The trace provider was replaced in #44673.
- `5236cb1888a` fix: kill signal is not passed to the main process (#6159)
  used `exec` in all four service branches of `api/docker/entrypoint.sh`.
  Previously, sending TERM to the entrypoint could stop the shell while
  its child kept running.
- `14e1c16cf29` Fix ClickZetta stability and reduce logging noise (#23632)
  introduced a shared pool. Its limit applies on return. Shutdown closes the
  idle list, but a borrower can still return a live connection to that list.
- `005edb7d475` fix(dify-agent): add reliable shellctl stdio mode (#39997)
  gave control commands separate stdout and stderr files. The runner waits
  for both copies and closes both files before recording its exit. Interactive
  jobs retain a separate terminal drain check.
- `61682d589b6` fix(agent): retrieve failed prefetch when closing an event stream (#46513)
  — the next read could fail before the consumer closed the stream. Cleanup previously
  handled only a read still in progress, leaving the failure unobserved.
- `679514d40a` perf(agent): exponential backoff in polling to prevent forking storm (#41222)
  capped the probe rate for long waits. `c92bce7843` fix(agent): stop polling when a shellctl
  wait request is canceled (#48411) made that wait interruptible and left the job readable
  from the original offset.
- `061d552928a` feat: unified management stop event (#30479) made an individual
  worker's stop request a no-op. Scaling down two idle workers to one left
  both threads alive. `ffe77fecdfe` revert(graph-engine): rollback stop-event
  unification (#32789) restored per-worker signalling.
- `24612adf2c1` Fix dispatcher idle hang and add pytest timeouts (#26998)
  checked commands on an empty event queue. The new test counted polls after
  processing one event and did not deliver an abort.
- `dc5192ba11` fix(dify-agent): make run cancellation route-independent (#39942)
  moved acceptance out of the process-local task registry. `c649b84bf6` fix(dify-agent):
  isolate cancellation intent observer (#40896) let the owner read an existing request
  directly without consuming public progress events.
- `55f95dbc36` feat(agent): init agent server (#36087) — serialised admission with the
  stopping flag and the snapshot of tasks to drain before closing storage.
- `5622e8f7ea` feat(api): abort active workflow runs during Celery warm shutdown (#38220)
  — made shutdown visible to active work in the signalling process, including command
  channels created late. Both the event and the task registry are process-local.
- `a679ee56444` fix(dify-agent): preserve snapshots for failed and cancelled
  runs (#40876) made the public cancellation event wait for cleanup. Callers
  preserve prior state when the event has no snapshot.
  `930f4e6c265` fix(dify-agent): persist interrupted run history (#40972)
  saved captured messages on exit and left restored history untouched on
  failure before capture.
- `04dd4d11ece` fix(agent): allow a conversation to continue after a cancelled
  tool call (#41846) recorded interruption separately from normal completion.
  The test cancelled a tool after entry but before its return, then resumed
  from the saved snapshot and counted the return for that call.
- `612ad161bc` fix(dify-agent): atomically finalize run terminals (#39929) — protected the
  winning result from a competing finaliser during cancellation or shutdown.

**Test case.** `dify-agent-runtime/internal/server/api_test.go` ›
`TestWaitJobCancellationLeavesJobRunning`.
`dify-agent-runtime/cmd/runner/main_test.go` ›
`TestRunStdioWaitsForBothDescendantStreamsBeforePublishingExit` releases
stdout first. Repeat with stderr first. Check that neither exit marker appears
while one stream is open and verify both tails once the job completes.
`api/tests/unit_tests/core/mcp/session/test_base_session.py` ›
`test_session_exit_timeout` covers a pending future. Gap: block a real
receiver inside the request callback. Let the drain deadline expire,
check admission and callback completion independently, then release it.
Verify that it cannot dispatch into a closed session.
`api/tests/unit_tests/test_worker_entrypoint.py` ›
`test_external_worker_exec_exports_api_import_root_for_spawn` checks the
launch environment. Gap: start each branch with a stand-in that signals
readiness and exits with a distinct code on TERM. Signal only the entrypoint
PID. Check receipt by the service and the observed exit code.
`api/tests/unit_tests/core/app/apps/workflow/test_app_queue_manager.py`
› `test_execution_timeout_aborts_graph_before_stop_event`.
Gap: send an abort after dispatch starts with no node events. Verify that the
engine observes the reason and closes the stream. Repeat while the engine
waits for workers to pause. An abort must prevent a resumable workflow pause.
Gap: retain references to two workers in Graphon's fixed pool. Block one task.
On pause the idle worker exits. On stop the pool can clear its list while the
blocked worker is still alive. Release the task and verify both threads exit.
`api/providers/vdb/vdb-clickzetta/tests/unit_tests/src/dify_vdb_clickzetta/test_clickzetta_vector.py`
› `test_connection_pool_get_return_cleanup_and_shutdown` checks the shutdown flag.
Gap: register a counting metric reader with a real provider and close
the enclosing owner. Check one reader shutdown on the normal path and
after a separate exporter fails to flush. Keep any externally supplied
provider usable.
Gap: hold one connection through shutdown and return it afterwards. Check its close
count and attempt another acquisition. The pool currently lends the same object again.
`dify-agent/tests/local/dify_agent/runtime/test_event_coalescer.py` ›
`test_closing_stream_retrieves_a_failed_prefetch`.
`api/tests/unit_tests/core/app/apps/agent_app/test_app_runner.py` ›
`test_terminal_without_snapshot_preserves_prior_app_session_without_write`,
`test_snapshot_save_failure_preserves_original_app_outcome`.
`api/tests/unit_tests/core/workflow/nodes/agent_v2/test_agent_node.py` ›
`test_agent_node_snapshot_save_failure_preserves_original_failure`.
`dify-agent/tests/local/dify_agent/runtime/test_runner.py` ›
`test_legacy_ask_human_pause_accepts_first_new_user_turn` exercises migration
of a retired tool and preservation of an adjacent completed result.
Gap: restore a nonempty conversation. Fail before message capture and
after a partial response, then cancel at the same point. Check the history
supplied to the next model call as well as the failed or cancelled outcome.
Gap: cancel a live tool after entry, reload the saved history twice and count
one interrupted return per reconstruction. Check an open call from a finished
run with the same history shape separately.
`dify-agent/tests/local/dify_agent/runtime/test_run_scheduler.py` ›
`test_shutdown_waits_for_in_flight_create_to_register_before_cancelling`,
`test_shutdown_does_not_append_failed_after_success_wins`,
`test_non_owner_cancel_run_stops_owner_task_and_persists_cancelled_terminal`,
`test_cancellation_observer_failure_stops_runner_and_finalizes_failed`.
`dify-agent/tests/local/dify_agent/storage/test_redis_run_store.py` ›
`test_wait_for_cancellation_reads_existing_intent_from_stream_start`,
`test_wait_for_cancellation_ignores_public_events`.
Gap: inject a runner construction failure after admission. Check the record, event
stream and a retry with the same key after the local task is discarded (DIFY-DATA-13).
`api/tests/unit_tests/extensions/test_workflow_warm_shutdown.py` ›
`test_warm_shutdown_command_stays_available_for_late_channels`.
Gap: start a worker using a process pool, register work in a child, request warm shutdown
at the coordinator and observe the child's terminal result and cleanup. Compare with a
same-process worker. A test that signals each child directly bypasses delivery.

### DIFY-OPS-06 — Distinguish a capacity check from a reservation across attempts

**Rule.** Before metered work starts, match the caller and operation to an offered allowance.
An absent allowance MUST NOT grant unlimited use. Check the actual increase in usage at the
shared operation boundary, including alternate entry points. When staging only checks capacity,
confirmation MUST check it again before consuming the pending request or creating resources.
Authorise cancellation independently of new work. After the last permitted start,
an authorised caller MUST still be able to request a stop without consuming another
unit. Keep the account, feature and resource checks in force.
When one endpoint handles both adding and removing resources, check
each direction at the limit. A shared capacity guard can also block
the action that would free capacity.
Select the eligible pool by plan and offer before checking its balance. Use the
same selection for display, admission and charging. Exhausting that pool MUST
NOT switch the caller to a different one. Distinguish an unavailable balance
from a known zero.
Resolve a configured rate by the exact metered identifier. Two models can share a
prefix and have different prices. Preserve an explicit zero separately from the
fallback for an unknown model.
Reject negative rates when loading the table. Reservation and settlement
can interpret the same invalid amount differently.
Resolve a fallback before applying an independent ceiling. An explicit
limit may exceed the default but MUST respect the ceiling. Specify at
each layer whether zero selects the default or removes that layer's limit.
For grouped input, sum the metered units across every group. Check the batch size
and the remaining allowance independently. An explicitly unlimited allowance does
not remove a separate per-request limit.
An advertised operation may already be exhausted when the caller uses it.
Reserve at dispatch. Identify each refused call. Never dispatch or charge
on the refused route, even across turns or aliases. A different route
needs independent authorisation (DIFY-EXT-09).
An explicit zero price waives the charge only. Check the selected offer,
exact model, capability type and workspace settings before using credentials,
including cached ones.
A retry backed by a reservation MUST carry forward the reservation and original limit for that
operation. Restoring history alone MUST NOT transfer them to an independent run.
Bind a reservation to the workload it covers. A resource ID alone cannot establish
that a new estimate is a replay. If the work grows, account for the increase
atomically or require fresh admission. Keep an upload precheck, a projected
write threshold and the plan limit shown to users distinct. A precheck may
defer an unknown balance only when the later decision has its own policy.

A lost reserve response may leave the caller without a reservation ID.
Reuse the original request ID for retries. Keep an explicit policy for
unconfirmed admission even if local execution may continue.
Distinguish a reservation never submitted for settlement from one whose
commit response was lost or unreadable. In the latter case, retry or
reconcile by the original reservation ID. Issue a compensating release
only if the service guarantees that commit and release cannot both take
effect, or after confirming the reservation remains open. Do not repeat
the metered work to recover its receipt.

**Why.** Capacity can disappear between preview and confirmation. Charging a retry as a fresh
operation can grant a second allocation, while treating an overwrite as growth can block it
at the limit.

**Evidence.**

- `7dabc03a083` fix: When the user is a non-sandbox user and has a paid balance,
  the … (#32173) still displayed trial credits when paid credits ran out.
  `a75c498f09d` fix: isolate trial and paid credit pools (#46051) selected by
  plan in both the workspace summary and provider configuration.
- `04d13a81168` feat(credits): Allow to configure model-credit mapping
  (#13274) shared a rate lookup between workflow and message charging.
  Its integer conversion accepts negative rates.
- `be46f32056b` fix(credits): require model name equals (#13314) stopped a
  shorter model name matching a longer one before its own price was read.
- `79ab8b205f3` fix: improve max active requests calculation logic (#22847)
  took the minimum of positive limits. `2551f6f2796` feat: add
  APP_DEFAULT_ACTIVE_REQUESTS as the default value for APP_AC… (#26930)
  made a missing or zero app limit select the default before that comparison.
- `16199e968e7` fix notion import limit check (#1042) counted the pages in every
  workspace group at both document creation entry points.
- `bda06df668` fix: add app quota check to import API (#17295) guarded one entry point.
  `01b54496b2` fix(api): enforce cloud app quotas on DSL imports (#44525) moved the check to
  the shared service, exempted overwrites and rechecked pending creations at confirmation.
- `8170a2a5f3c` chore: more upload file size for paid user (#39967)
  distinguished unknown usage at upload and reserved projected TiDB storage
  under a workspace lock. The estimate counts a document ID only once.
  Since #44165, the TiDB check rejects unknown usage before probing dimensions.
  The check applies to first-time indexing. Pipeline replacement follows
  a separate path.
- `005f019a802` feat: support New Agent templates and trials (#42837) —
  separated trial chat cancellation from generation quota admission. The last
  start can exhaust the allowance before the stream finishes.
- `b1b977e284c` refactor: quota v3 integration (#35436) introduced request
  IDs for reservation and reservation IDs for settlement. The workflow
  quota client can return local success without an ID after a timeout.
- `12e6838403f` fix: meter hosted LLM invocations (#40589) grouped
  reservation, execution and settlement. The current client sends a
  release for the same reservation after a commit times out or returns
  an unreadable success response. The remote outcome is unknown.
- `e9dc4a3bad` fix(api): require a matching quota for hosted model calls (#47207) — split a
  missing or disabled bucket from an explicitly unlimited one before reservation.
- `edb5d973320` fix(api): keep zero-credit hosted models available when
  credits run out (#47342) checked that the selected pool actually offers
  the enabled model for the requested operation before skipping a charge.
- `3a6394851f3` fix(agent): keep exhausted tools visible across model turns
  (#47476) kept the same tool definitions and returned a structured refusal
  for both excess calls in a batch and later attempts.
- `53304bf6e8` fix(agent): preserve tool quotas and context on output retries (#48107) —
  restored previously used call identities separately from conversation history and rejected
  a changed limit before any new model call. For concurrent admission see DIFY-DATA-05.

**Test case.** `api/tests/unit_tests/services/test_app_dsl_service.py` ›
`test_import_rejects_cloud_app_quota_before_side_effects`,
`test_import_app_quota_allows_other_editions_available_capacity_and_overwrites`,
`test_confirm_import_rechecks_cloud_app_quota_and_preserves_pending_on_rejection`.
`api/tests/unit_tests/controllers/console/explore/test_trial.py` ›
`test_last_trial_can_be_stopped_without_allowing_another_generation` covers chat.
Gap: `test_stop_retains_trial_quota_admission_without_recording_usage` expects a
403 for Workflow at the limit, contrary to [trial execution](../specs/explore-recommendations-and-trials/spec.md).
Start the last run, stop it, then try another start. Include first use at limit zero.
In both modes the stop should succeed without changing usage and the new run should fail.
`api/tests/unit_tests/services/workspace/test_gateways.py` ›
`test_effective_credit_pool`, `test_credit_display_preserves_known_facts_during_billing_outage`.
`api/tests/unit_tests/core/test_provider_manager.py` ›
`test_to_system_configuration_keeps_an_exhausted_plan_bucket_over_free_quota`.
`api/tests/unit_tests/configs/feature/hosted_service/test___init__.py` ›
`test_credit_rates_follow_the_current_price_table_without_changing_legacy_matches`.
Gap: put a paid model before a zero-priced model with the same prefix, then
reverse the order. Check both rates and a third unlisted name with that prefix.
`api/tests/unit_tests/services/test_app_generate_service.py` ›
`test_both_non_zero_returns_min`,
`test_default_active_requests_used_when_app_has_none`.
Gap: the latter supplies zero. With a default of 15 and a ceiling of 20,
check absent, zero, 8, 17 and 30 separately. Expect 15, 15, 8, 17 and 20.
`api/tests/unit_tests/services/knowledge/test_document_creation_policy.py` ›
`test_document_count_matches_each_source_boundary`,
`test_zero_upload_quota_is_unlimited_but_batch_limit_still_applies`.
`api/tests/unit_tests/services/knowledge/admission/test_limits.py` ›
`test_unknown_vector_space_is_allowed_for_paid_plans` and
`api/tests/unit_tests/services/test_vector_space_admission_service.py` ›
`test_unavailable_billing_quota_fails_before_embedding_or_reservation`,
`test_same_document_is_not_added_to_watermark_twice`.
Gap: run the paid precheck and TiDB write check with unknown usage. Only
the former passes. With 40 MiB used and a 60 MiB threshold, reserve 10 MiB,
repeat it and then estimate 21 MiB under the same document ID. The recorded
projection stays at 50 MiB. A new ID or an empty cache rejects the larger work.
Gap: in `api/tests/unit_tests/controllers/console/datasets/test_datasets_document_http.py`,
disable a completed document with room available, then repeat on a fresh
copy at capacity. The cloud route returns 200 and requests index removal
in the first case, but returns 403 before the status update in the second.
Test the intended policy separately for enabling and disabling.
`api/tests/unit_tests/core/app/llm/test_quota.py` ›
`test_llm_quota_requires_an_enabled_selected_bucket`.
`api/tests/unit_tests/configs/feature/hosted_service/test___init__.py` ›
`test_credit_rates_follow_the_current_price_table_without_changing_legacy_matches`.
Gap: feed the resolved price for `gpt-4o:-2` to both credit operations.
Reservation rejects it, while capped deduction returns zero.
`api/tests/unit_tests/core/test_model_manager.py` ›
`test_hosted_credit_fallback_does_not_retry_after_model_invocation` and
`api/tests/unit_tests/services/test_billing_service.py` ›
`test_quota_settlement_treats_unknown_success_response_as_retryable`.
`api/tests/unit_tests/services/billing_client/test_billing.py` ›
`test_request_body_is_serialized_from_the_model`.
Gap: simulate accepting a workflow reservation before losing its reply.
Losing only the first reply retries the same request ID and allows one
commit. Losing every reply leaves no ID to commit. Neither simulated
outcome establishes the remote charge.
Gap: let the service apply commit and lose its response. Check one
terminal outcome for that reservation and a single model invocation
for both streaming and non-streaming calls. Compare a timeout before
reservation, which must leave the model uncalled.
`api/tests/unit_tests/core/test_model_manager.py` ›
`test_zero_credit_fallback_requires_the_requested_hosted_model_type`,
`test_disabled_zero_credit_offer_cannot_use_cached_credentials`.
`api/tests/unit_tests/core/app/llm/test_quota.py` ›
`test_zero_price_cannot_admit_an_unoffered_system_model`.
`dify-agent/tests/integration/dify_agent/layers/test_tool_call_limits.py` ›
`test_call_limit_denies_batch_overflow_and_later_calls_without_hiding_tools`.
`dify-agent/tests/local/dify_agent/runtime/test_run_tool_limits.py` ›
`test_structured_output_retry_restores_history_and_explicit_tool_reservations`,
`test_inherited_limit_conflict_fails_before_model_execution`,
`test_new_native_runs_with_shared_services_and_restored_history_have_fresh_counters`.

### DIFY-OPS-07 — Account for each reported unit of work once, even on early exit

**Rule.** Attribute each metered call to its originating operation. Capture the authoritative
usage once when available, before cancellable cleanup can discard it. Totals MUST include
completed rounds and usage already reported by an interrupted round. Missing usage MUST NOT
erase an earlier total or cause the previous round to be counted again. Aggregate each
reported component and total independently. Never assign a total to an empty component or
infer a breakdown the source did not report.
Determine whether the provider sends deltas or cumulative snapshots for
each field. Text may arrive in fragments while usage covers the whole
response so far. For cumulative reports, keep the last explicit value per
invocation, including zero. A frame without a report leaves that value intact.
A zero token count alone cannot establish that the report has no cost
or elapsed time. Add amounts only in compatible units. If reports may
use different currencies, keep separate totals or reject the combination.
Do not label a sum with the currency of whichever request finished last.
An adapter can receive usage while preparing a stream, before the caller reads it.
Keep that report if the caller exits immediately. If the same report is then delivered
through iteration, count it once.

Read usage from the fields defined by the execution contract. An application can return
a business object named `usage` at any depth. A recursive search for that key MUST NOT
decide which values to charge or override the execution totals.

Give each metered invocation its own identity within the run and preserve
it when redelivering the same request. A billing service can deduplicate a
charge while the provider still executes twice. Verify both counts. When
accounting moves to a gateway, keep the legacy charge only on paths that
still own it and preserve unrelated bookkeeping.

When a container rolls up child usage, designate one path to update the parent. A summary
event and a child completion can describe the same work. During a migration, remove any
parallel counter that adds that work again. A container can still expose its own subtotal
without charging it as another call.

**Why.** The caller can stop reading after the provider has done the work. Accounting tied to
normal return or the next read silently loses that cost. Copying a reported total into an
empty component can bill the same work twice at different rates.

**Evidence.**

- `20d3e1d297` Fix increase_usage of total_price in agent_runner (#6688) — summing component
  prices left the total unchanged. `2e47558f4b` fix: correct agent node token counting to
  properly separate prompt and completion tokens (#24368) — a positive total had been
  copied into a zero completion count.
- `1765fe2a29` fix: iteration node in parallel mode token count error (#11539) — included
  each parallel child's local total in the parent.
- `4a6398fc1f` Fix: surface workflow container LLM usage (#27021) introduced container
  usage aggregation. The workflow tool also searched nested mappings for usage before
  reading execution totals, including mappings from the application output.
- `eed38c8b2a` Fix(workflow): Prevent token overcount caused by loop/iteration (#28406)
  — after usage roll-up was introduced, sequential and parallel iterations and loops had
  to drop the manual increments. The earlier fix describes what to count, not an extra
  write to retain.
- `c9c7fb9962d` fix(agent): meter internal LLM calls through API (#40613)
  carried the run and call index into the request ID used to reserve
  credits. Message creation still updated last use but skipped the legacy
  deduction for gateway calls.
- `b47669b80b` fix: deduct LLM quota after processing invoke result (#13075) — moved deduction
  to the completion event because a consumer could stop before the generator's trailing code.
- `d0e0111f88d` fix:Spark's large language model token calculation error #7911
  (#8755) kept the latest usage report while assembling text fragments.
  The first report covered only the start of the response.
- `11016563b1c` fix(agent): preserve complete model usage pricing (#39201)
  kept the latest usage report per request and combined requests across
  a run. Both reports in the aggregation test have tokens and use USD.
- `c38fb16efa` fix(agent): retain usage for incomplete runs (#40937) — carried usage through
  failure and cancellation events.
- `682819150e` fix(dify-agent): record the in-flight request usage when a run is cancelled
  (#45300) — recorded the received usage in the exit path before awaiting cleanup.
  `a2b34dea723` feat(agent): add on-demand read_media multimodal tool (#46499)
  kept the first chunk's usage as a fallback when the caller never started iterating.
- `0a1d652b19` fix(evaluation): attribute hosted AI credit usage (#47154) — carried the
  originating workload into calls made by background evaluators.

**Test case.** `api/tests/unit_tests/core/workflow/nodes/agent_v2/test_output_adapter.py` ›
`test_success_output_adapter_maps_backend_usage_to_llm_usage_and_metadata` checks the breakdown
and total. Gap: pass a positive total with an explicit zero output count through this adapter
and verify both values survive. Nest two children with distinct costs inside an iteration
and then a loop. Reverse the children's completion order. The parent total must equal the
leaf sum both times, even with all container summaries enabled.
`api/tests/unit_tests/core/tools/workflow_as_tool/test_tool.py` ›
`test_derive_usage_from_totals` and `test_extract_usage_from_nested` exercise separate sources.
Gap: report 12 tokens on the run and 3 in an output called `usage`. Moving that output
under a second key or changing its value must leave the measured run unchanged.
`dify-agent/tests/local/dify_agent/adapters/llm/test_model.py` ›
`test_request_accumulates_complete_dify_usage_across_model_rounds`,
`test_request_accumulates_inflight_usage_on_cancellation_after_a_completed_round`,
`test_request_cancellation_before_usage_leaves_accumulated_usage_unchanged`,
`test_request_stream_records_usage_when_the_consumer_fails_after_stream_eof`,
`test_prefetched_media_usage_is_retained_when_stream_is_closed_before_iteration`.

`api/tests/unit_tests/core/test_model_manager.py` ›
`test_quota_managed_usage_stream_commits_before_delivering_buffered_chunks`
uses one report. Gap: emit three text fragments with cumulative usage 2, 5
and no report. Check for all three fragments and a single settlement of 5.
Repeat with a final report of 5, then 0. Settlement and the final event
must agree in both runs.

`api/tests/unit_tests/services/agent/test_llm_inner_service.py` ›
`test_retried_gateway_delivery_uses_one_effective_billing_charge` replays
one request. Gap: allocate a distinct reservation for each new request ID.
Replay the first call, then send the second call of the same run. Check for
two effective charges and count provider calls independently.

Gap: reverse two synthetic gateway reports with costs of 0.01 and 0.02 USD.
If the first has zero tokens, the installed `LLMUsage.plus` drops its cost
and latency. In reverse order it retains both. With positive token counts
and different currencies the same sum takes the last currency. Verify the
gateway's guarantees or handle these cases at aggregation.

### DIFY-OPS-08 — Scope instrumentation to one invocation and honour its recording policy

**Rule.** Instrumentation MUST tolerate valid parents that record nothing. Keep context
tokens on the invocation and restore them in reverse attachment order on every exit.
When forwarding an existing `traceparent` unchanged in identity, preserve
its sampling decision. A valid parent can be unsampled.
Apply content controls to derived fields and failures as well as primary payloads.
Check whether recording is enabled before constructing a diagnostic payload.
Evaluate consent at the event, including when it changed during a run.
Check the cost of preparing the event separately from whether it was sent.
A limit on characters per chunk bounds neither encoded bytes nor total size.
Even a discarded log line can fail during serialisation or consume an iterator.
A disabled recorder MUST leave the underlying operation usable.
Tracing decorators MUST accept the same calls with recording on or off.
Keep internal arguments out of the caller's keyword namespace, for
example with positional-only parameters on forwarding helpers.
Log enrichment MUST read only values already captured for the invocation.
Never resolve a lazy identity, load a row
or call back into authentication from a log filter.

A metric described as a total MUST count events even when the trace
sampler drops their spans. Label sampled metrics as such. When changing
attribute names, verify the exported series and the dimensions used by
the dashboard or alert. Verify protocol fields used for aggregation separately
from descriptive attributes. Check each signal's destination with only the
base endpoint set and again with one signal's endpoint overridden.

Define whether an event covers one step or the entire operation. Its
duration, usage and outcome MUST share that scope or identify their
individual scopes. Test the first failing step as well as later failures.
An event carrying one step's usage cannot establish the bill for a run.
Preserve failure independently of the diagnostic text. Adding telemetry
must not turn an exception with an empty message into a successful return.
Keep failed attempts in their history. A successful execution MUST NOT
inherit the last attempt's error. Count each retry index once per
execution across summaries and detail views, even after replay.

A shared logging helper MUST preserve the source of the operation it
reports. For a cleanup failure, capture the failing step, its exception
and the stage on the same record. State which layer counts attempts.
One adapter call may contain several SDK requests.

Each log destination MUST handle a fresh record with no request context.
A formatter cannot depend on another handler running first and adding fields
to the same record.
Only application startup configures the root logger. Importing or constructing
a provider MUST preserve existing handlers and levels, including on an empty
root logger before startup.
Make handler registration safe to repeat. Count emitted events for one
exception after two initialisations. Capture the originating request ID
while its context is active if formatting can be deferred.
Verify error suppression at the reporting client. Check the concrete class
raised by each layer, its subclasses and logs sent without exception metadata.

When encoding a structured record, isolate unsupported attributes.
A fallback for one field MUST preserve the wire format of the rest
and produce a record the receiving parser accepts.

Record the source workspace and application on queued work. Resolve the permitted
destination in that scope, even when another consumer drains the queue. Before a
retry, confirm the job still targets the intended destination. A shared public key
alone cannot identify the service endpoint or its credentials.

When several destinations receive the same event, distinguish the stored event
from the objects built to deliver it. A retry MUST preserve a decodable payload
and the progress of each destination. Replaying a failed export must not repeat
a completed export. Specify whether a change of endpoint under the same
provider redirects pending work or cancels it.

Treat selection and activation separately. Validate a supplied provider even while
recording is off. Enabling recording requires a usable configuration owned by the
application. An application with no provider must still be able to turn recording off.

Resetting fields at entry protects the next invocation. When invocations can nest, restore
the caller's identity, request ID and trace context on return, including after a failure.
Test concurrent use and re-entry separately. A single thread-local slot can
isolate two workers yet overwrite the outer cleanup handle on the same worker.
Pair every successful entry with its own exit, even on a shared context object.
Capture a fresh context per thread-pool submission. Do not cache a
callable bound to one mutable context across independent submissions.
Check that the parent context is restored and inspect the SDK's error log.
An SDK can catch its own cleanup failures. Filtering the report at an
exporter cannot establish that cleanup succeeded.
When several trace formats are enabled, define which parent wins if they
disagree. Exercise each format alone and both together through the configured
propagator. Check the trace ID, parent span ID and sampling decision together.
A valid parent can propagate a trace without proving it belongs to an application run.
Require the matching run, invocation and trace before reusing an ambient application span.
Otherwise use the parent supplied for this invocation.

When reconstructing a trace, attach a child only to an unambiguous execution in
the same invocation. A log record is optional metadata. Changing its identifier
MUST NOT reparent execution spans or rename the trace. A message can own the
workflow span while the workflow execution still owns its node spans.
If the receiver requires the trace ID to equal the root run ID, derive both
from that run. Keep a caller's grouping key in metadata. Replaying a run
must preserve its root ID even when another run shares the grouping key.
Test correlation and deduplication separately. Where the receiver must
distinguish independent runs, their identities must survive conversion
to its timestamp precision, even for starts in the same millisecond.
Scope each loop round to its container execution, including round zero.
Derive its time bounds from all its children. Preserve a handled error
on the affected node without changing a successful run into a failure.
Check both exceptions and terminal result events. A generator can report
failure and then return normally.

**Why.** Concurrent work can inherit another caller's trace. Sampling can turn an ordinary
request into an exception, and an error field can export content that the operator disabled.
A warning emitted under a library lock can deadlock if its filter re-enters the library.

**Evidence.**

- `01cc6d95e19` refactor(dify-agent): consolidate E2B test helpers
  (#41638) on the E2B transport branch used `stacklevel=2` in the
  cleanup logger. Main retained it in #41623. After #43930 the
  recorded attempt counts adapter calls only.
- `373f33fd3b4` fix: add missing metrics back and enhance typing (#40935)
  restored prompt generation events. In the multi-step path, a timer
  spans three calls but the reported result comes from the first call.
- `853c97a910e` minor bug fix: wrong default metrics endpoint (#22535)
  corrected the OTLP HTTP path for metrics. An explicit URL hid the defect.
- `450578d4c0d` feat(ops): set root span kind for AliyunTrace to enable service-level
  metrics aggregation (#30728) set the OTLP kind on entry spans to `SERVER`.
  The shared encoder introduced in #44673 sends `INTERNAL` even for those roots.
- `7613d9dc33c` [Observability] Convert exception logging into span in
  OpenTelemetry (#18821) added a root handler. The current handler records
  two events on the active span. Registering it twice doubles both events.
- `ab78e120899` enhancing logging (#23332) read the request ID in the
  exception's string conversion. The same exception formatted under
  a different request picks up that request's ID.
- `523efbfea55` Fix: ValueError: Formatting field not found in record: 'req_id'
  (#18327) applied the request ID filter to every handler. `9dce0e40b52`
  fix:fix log formatting field not found in record: 'req_id' (#19575) also
  supplied a default when the formatter received a record directly.
- `d96f5ba1cad` add storage error log (#8556) also excluded the model
  runtime's `InvokeRateLimitError` from Sentry. The service has a separate
  exception with the same name. The current `ValueError` filter also covers
  Graphon's connection and authorisation errors.
- `e8b8f6c6ddc` Feat/fix ops trace (#5672) shared a queue across apps.
  A single drain by A labelled events from both A and B as A.
  `bcd7c8e921` fix: sending app trace data to other app trace provider (#6931)
  carried the originating app on each task.
- `458c96d5baf` fix(api): preserve tracing configuration boundaries (#41403)
  stopped the draining manager from overwriting the source app and separated
  clients that shared a public key but had different hosts and secrets.
- `74be2087b55` fix: ensure Performance Tracing button visible when no tracing provid…
  (#25351) allowed disabling with no provider while validating any explicit selection.
- `e565ecdaef6` fix: change workflow trace id (#11585) kept the application log
  ID in metadata and used the workflow run ID for the execution and its child
  links in Langfuse and LangSmith.
- `bf117dd0c8b` fix(trace): LangSmith trace_id mismatch in chatflow workflow traces
  (#35979) used the message or workflow run for the LangSmith root and preserved
  the caller's ID separately.
- `322d3cd5554` fix: nested spans and traces; (#33049) gave standalone
  Opik workflow runs a root span distinct from the trace. Nodes refer to
  that span even when an application log ID is present.
- `7dc3126ff4e` fix: preserve and display workflow retry details (#38854)
  kept attempts on a single execution and expanded them by retry index
  before the terminal result in the Console.
- `7fc40e6c9ef` feat: improve phoenix workflow tracing (#35605) saved a completed
  delivery flag before retrying another destination. The same dictionary now held
  a workflow ORM object. Encoding it failed and cleanup deleted the input before
  a retry could be published. `43d8c3715a9` refactor(tracing): one trace pipeline
  behind a minimal provider interface (#44673) gives export retries their own
  serialisable job.
- `bdccbb6e867` feat: add GraphEngine layer node execution hooks (#28583)
  passed escaping exceptions to the end hook. Today the hook also receives
  the result event, but the default OpenTelemetry parser still sets status
  from the exception alone.
- `d1417bbe4b6` fix(api): add Phoenix wrapper spans and error tracing (#36388)
  grouped children by container execution and round. An exception handled by a node
  could be visible on that node while the enclosing workflow remained successful.
- `2f996522030` fix: chunk workflow failure tracking data (#38598) split
  the serialised trace at 900 code points. The caller still serialises and
  splits the entire trace before the analytics client checks consent.
- `03d59dba47b` fix(workflow): guard on_tool_execution stdout traces behind
  DEBUG (#38200) moved JSON serialisation inside the debug check. Slicing a
  formatted value for display still requires serialising the entire message.
- `d06bc2f2e10` refactor(api): type _build_log_dict return with LogDict
  TypedDict (#34983) declared the structured log fields. An unsupported
  attribute still selects a different encoder for the whole record.
- `452dff5c37` fix(api): prevent identity logging deadlock (#39449) — captured immutable
  identity fields at login so even a warning from an ended span cannot trigger a user lookup.
- `3c672703bc5` chore: remove log level reset (#33914) removed `basicConfig`
  and a process-wide switch to DEBUG from the Arize/Phoenix constructor.
- `65e5e61a8a` fix(dify-agent): handle non-recording tracing parents (#44701) — a wrapper could
  carry a valid context without the recording span's resource.
- `d3e897cfb7` fix(dify-agent): handle non-recording application tracing parents (#44803)
  — the analogous application path required matching attributes to prove ownership.
- `349d2d8e4e8` fix: replace deprecated SpanAttributes and ResourceAttributes with new
  semconv imports (#32661) used `http.route` and `http.request.method`. The
  `http.server.response.count` increment still depends on a recording span.
- `a112caf5ec9` fix: use thread local isolation the context (#31410)
  kept the entered manager on the worker thread. Two threads could now
  exit independently. Nesting the same object twice still lost the outer
  manager. The current execution contexts keep a stack per thread.
- `84490179b01` feat: trace document retrieval (#37283) captured the
  parent separately at each submission. The shared helper later added
  `copy_context()` in #41181, with one copy per wrapper.
- `af55665ff24` refactor(otel): replace Any with Tracer and [T] generics
  (#34883) forwarded keywords through the span handler. A caller's
  `tracer` or `wrapped` now binds an internal parameter a second time.
- `a141540ea8` fix(tracing): isolate Celery contexts and guard unsampled tool spans (#45049)
  — moved the detach token off the shared task and nested teardown inside the parent context.
- `a0f0c971337` chore(deps): bump opentelemetry-propagator-b3 from
  1.28.0 to 1.40.0 in /api in the opentelemetry group (#33308)
  selected `B3MultiFormat` after W3C Trace Context. The current composite
  writes both formats and takes the B3 parent when both are valid and differ.
- `a129e684cce` feat: inject traceparent in enterprise api (#30895)
  propagated the active IDs using a helper that always set the sampled flag.
- `f2d00014245` fix(api): bump OpenTelemetry to stop duplicate Flask context detach (#39921)
  — exercised Flask teardown twice and checked the SDK log even on HTTP 200.
- `113bff7e17` fix(telemetry): honour ENTERPRISE_INCLUDE_CONTENT in OTel node parsers and
  error text (#47992) — extended the content policy to parsed attributes and errors. Secret
  handling under DIFY-SEC-10 still applies when content is enabled.

**Test case.** `api/tests/unit_tests/core/logging/test_filters.py` ›
`test_sets_empty_trace_id_without_context` and
`test_ended_otel_span_warning_does_not_trigger_request_loader`.
`dify-agent/tests/local/dify_agent/runtime_backend/test_e2b.py` ›
`test_e2b_binding_create_preserves_primary_error_when_compensation_kill_fails`
checks the caller. Gap: make close and pause fail together in
`test_e2b_release_warns_without_raising_for_cleanup_failures`. Match each
operation to its own exception and require both records to name `release`.
Gap: import each provider in fresh processes at ERROR with zero and one
handler. Constructing the Arize and Phoenix providers preserves both states.
Importing `dify_vdb_lindorm.lindorm_vector` currently installs a handler
and changes the level to INFO only in the empty case. The later forced
configuration in `api/extensions/ext_logging.py` can hide this change.
Gap: serve two successful requests to different IDs on the same route
with trace sampling first enabled and then disabled. A total should report
two responses under the same route template in each run. With sampling
disabled the custom counter currently produces no series.
`api/providers/trace/trace-aliyun/tests/unit_tests/src/dify_trace_aliyun/test_provider.py` ›
`test_workflow_trace_keeps_hierarchy_kinds_and_errors` checks `gen_ai.span.kind`.
Gap: decode the separate OTLP `Span.kind` for an entry, a nested workflow
and a fragment. Confirm which spans the destination counts as entries.
Gap: capture exporter arguments in `api/extensions/ext_otel.py`. For HTTP,
expect `/v1/traces` and `/v1/metrics` respectively. Overriding the latter
should leave the former intact. The gRPC exporters share the base endpoint.
Gap: write a fresh record to the file and console separately, then exercise both
orders with a shared record. Verify the message at each destination. Also call
the formatter directly with the optional request field absent.
`api/tests/unit_tests/extensions/otel/test_redaction.py` ›
`test_logged_exception_keeps_log_location`.
Gap: call the registration helper twice on an empty root logger.
Expect one log event and one exception event for a single logged error.
`api/tests/unit_tests/core/plugin/impl/test_exc.py` ›
`test_plugin_daemon_error_str_contains_request_id`.
Gap: capture an error under request A. Format it after teardown and
during request B. It must never identify B as the source.
Gap: use the ignore list from `api/extensions/ext_sentry.py` with an in-memory
Sentry transport. Only the service exception produces an event among the two
rate limits. Logging the runtime failure at error level without `exc_info`
still produces an event. Check both paths against the intended policy.
`web/app/components/workflow-app/hooks/__tests__/use-workflow-run.spec.tsx` ›
“marks the active node failed and reports the current trace in bounded analytics chunks”.
Gap: keep the consent check real. Change consent in both directions before
failure. Observe serialisation, chunking and delivery independently. A chunk
of 900 four-byte characters occupies 3,600 bytes before framing.
`api/tests/unit_tests/core/callback_handler/test_workflow_tool_callback_handler.py`
› `test_on_tool_execution_skips_print_when_debug_disabled`,
`test_on_tool_execution_model_dump_json_exception`. With debug enabled, a
serialisation error still interrupts delivery before the item is yielded.
`api/tests/unit_tests/context/test_execution_context.py` ›
`test_thread_safe_context_manager`, `test_nested_context_restores_each_scope`.
`api/tests/unit_tests/extensions/otel/test_context.py` ›
`test_propagate_context_captures_context_when_wrapped`. Submit two
independently wrapped calls with different markers. As a control,
reusing one wrapper concurrently raises `RuntimeError` and serial
reuse can see the previous call's `ContextVar` writes.
`api/tests/unit_tests/context/test_flask_app_context.py` ›
`test_nested_context_restores_each_scope`. Retain both managers while
checking restoration so garbage collection cannot perform the missing exit.
`api/tests/unit_tests/extensions/test_ext_otel.py` ›
`test_duplicate_teardown_does_not_log_detach_failure`. Confirm the handler
ran. As a control, detaching the same token twice in OpenTelemetry 1.44.0
returns `None` twice and leaves the parent active, but logs an error on the
second call.
`api/tests/unit_tests/core/logging/test_structured_formatter.py` ›
`test_fallback_for_non_serializable_attributes` parses the fallback with
the standard library. Gap: add a set beside a timestamp and a non-finite
score. The timestamp separator changes and the score changes from
`null` to the invalid JSON token `NaN`. Decode both with a strict parser.
`api/tests/unit_tests/core/logging/test_context.py` › `test_init_clears_existing_identity_context`.
`api/tests/unit_tests/extensions/otel/decorators/test_base.py` ›
`test_decorator_with_args_and_kwargs`. Gap: decorate a function accepting
`tracer` and `wrapped`. Call each by keyword and assert one invocation
and the same result in both modes. The enabled path raises before entry.
`dify-agent/tests/local/dify_agent/runtime/test_agent_observability.py` ›
`test_isolated_tracer_handles_logfire_wrapped_nonrecording_parent`.
`api/tests/unit_tests/extensions/otel/test_celery_sqlcommenter.py` ›
`test_overlapping_task_invocations_restore_otel_parent`.
`api/tests/unit_tests/services/enterprise/test_base.py` ›
`test_traceparent_header_included_when_generated` stubs the header.
Gap: after `setup_context_propagation`, round-trip a sampled and an
unsampled span. Supply a second valid parent with distinct IDs and
opposite sampling in the other format. Reverse header insertion order.
Verify that the selected parent and sampling flag stay together.
Gap: send both sampled and unsampled parents through the real helper.
Without automatic client instrumentation the same IDs leave with `01` in both cases.
`api/tests/unit_tests/enterprise/telemetry/test_enterprise_trace.py` ›
`test_error_text_follows_include_content`.
`dify-agent/tests/local/dify_agent/runtime/test_application_tracing.py` ›
`test_actual_agent_tree_uses_api_parent_and_per_run_content_policy` checks the exported tree.
`api/tests/unit_tests/services/tracing/test_delivery.py` ›
`test_export_job_round_trips_through_storage_format`,
`test_retry_reads_the_destination_through_the_jobs_workspace`,
`test_retry_is_dropped_when_the_app_now_traces_elsewhere`.
Interleave jobs from two apps in one worker. Check the destination of
each exported payload before and after reversing the enqueue order.
Gap: deliver a populated workflow to two destinations. Let the first succeed and
the second request a retry. Reload the stored job and check both payloads and
delivery counts. Repeat after changing only the endpoint. The current retry
uses the new address when the provider ID still matches.
`api/tests/unit_tests/services/test_app_tracing_config_service.py` ›
`test_enable_requires_usable_owned_config`. Cross both activation states with an
absent, registered or unknown provider. Check the stored selection after each attempt.
`api/tests/unit_tests/services/tracing/test_canonical.py` ›
`test_caller_trace_id_names_the_trace_and_is_kept_verbatim`,
`test_chatflow_run_hangs_under_its_message_and_orders_nodes_parent_first`,
`test_workflow_tool_container_rounds_stay_with_their_own_invocation`.
Reverse the children and repeat with two possible parents in one invocation.
Check the parent links, earliest start, latest finish and separate error statuses.
`api/tests/unit_tests/core/app/workflow/layers/test_observability.py` ›
`test_node_error_recorded_in_span` passes the exception directly. Gap: run
`test_instrument_flag_enables_workflow_node_spans` with a missing required
JSON input. The node and graph emit failure events, but the exported Start
span still reports `OK` as it does for an optional input.
`api/tests/unit_tests/services/test_workflow_persistence.py` ›
`test_retry_starts_preserve_original_execution_and_attempt_history`.
Gap: export the SQLite row after two retries and success. For both the
root and tool cases the successful node retains `attempt-2`, so its span
reports an error. Clearing only the terminal error keeps both attempts.
`api/tests/unit_tests/services/test_workflow_node_execution_trace_service.py` ›
`test_assemble_skips_malformed_and_duplicate_retry_attempts`.
Gap: export the same history. The Console shows two retries while
the Opik payload counts the duplicate as a third.
`api/providers/trace/trace-langsmith/tests/unit_tests/src/dify_trace_langsmith/test_provider.py` ›
`test_runs_that_share_a_caller_trace_id_keep_their_own_root_runs`,
`test_external_trace_id_is_kept_in_metadata`.
Gap: build two runs with the same caller and canonical trace IDs, one with a message
and one without. Export A, B, A. Check each child against the transmitted root and
verify that only the two exports of A share a root.
`api/providers/trace/trace-opik/tests/unit_tests/src/dify_trace_opik/test_provider.py` ›
`test_workflow_trace_keeps_hierarchy_errors_and_usage`,
`test_redelivery_sends_identical_requests`. Gap: replay A, B, A with
distinct workflow runs and a shared caller ID. At offsets of 0 and 500 µs
from a whole second the Opik requests currently share a trace ID but
have distinct root spans. At 0 and 1,500 µs both differ. Check which ID
the destination uses to recognise a replay.
`api/tests/unit_tests/core/llm_generator/test_llm_generator.py` ›
`test_generate_rule_config_with_variable_success`,
`test_generate_rule_config_no_variable_emits_on_failure`.
Gap: return 11, 22 and 33 tokens from the three calls. The event reports 11. Fail each call in turn. An invocation error in the first currently
bypasses emission, while a later failure produces an error event.
`test_generate_code_emits_on_failure`, `test_generate_structured_output_exception`.
Gap: repeat with `TimeoutError()`. The generation event carries an empty
string instead of the success value `None`, but both operations return
an empty error string. The code result matches a successful empty answer.
Gap: run a nested eager task through the actual `FlaskTask` wrapper. Check the outer identity
and both IDs after success and failure. The SQL commenter test restores OTel tokens but does
not exercise the logging context in `api/extensions/ext_celery.py`. Also put distinct markers
on a span, an event and a status. Event redaction alone does not cover a span attribute with
the same name. Check dropped-attribute counts with small SDK limits.

### DIFY-OPS-09 — Bound the working set of large transfers and transformations

**Rule.** A probe that only needs a sample MUST cap its read at the input boundary, even
after a library change. Test the bytes actually read and separately check that the consumer
still receives the full input beyond the sample. Check for blocking work on both sides
of the read. Opening the input and waiting for a background reader to exit can each
outlast a timeout on the read itself.
For a preview, count the items built, the items returned and the total
reported to the caller separately. State whether each limit applies to
the whole request, a parent or a child list. A slice applied after
splitting cannot bound the work of the splitter. If processing stops at
a sample, keep the sample count distinct from a full count or estimate.
For a memory reduction based on deferred loading, measure a fresh process before
first use, after the first operation and after a repeat. Check which dependencies
were actually loaded and compare the output. Report startup savings separately
from the peak during processing.
When processing a large input in full,
use bounded batches or temporary storage and release intermediate data as it is
consumed. Apply a shared expansion budget to nested inputs. Size checks on compressed bytes
alone do not bound the expanded data.
Separate a flush threshold from a hard size limit. A producer may append
an entire chunk before checking the threshold. For a hard limit, account
for the next chunk in the required unit before appending and handle an
oversized chunk on its own. For replayable streams, specify what remains
available after trimming and where a reader can recover authoritative state.
A limit on the number of events does not limit the bytes in each event.
Check declared sizes before allocating buffers. Independently count bytes
as they arrive. For interleaved files, bound the sum of live allocations.
Even a short first chunk may reserve the entire declared size.
Apply the same per-file limit to a complete payload and to a sequence
of chunks. Check the decoded bytes before handing either representation
to storage. A merger can forward a complete payload unchanged.
Keep temporary files scoped to the attempt. If a reader reopens a path, close the writer
before handing it over. Register cleanup as soon as each resource is acquired, including
during setup. Release only owned resources on success and failure. A repeated close MUST
leave a replacement at the same path intact.
When publishing a completed file over an existing one, use the platform's
replacement operation without deleting the destination first. A failed
replacement MUST leave the existing file intact.
For lazy readers, a yield suspends cleanup. Release resources the yielded value no
longer needs where possible. Make the caller responsible for closing the iterator on
early exit, and unwind nested resources in reverse acquisition order on failure.
For a streamed download, retain the file until the consumer finishes or cancels.
Attach cleanup to the object the server actually closes. A response callback can
be bypassed when the server receives the underlying file iterator directly.
A read-only path SHOULD avoid building a second, mutable
representation of the entire input. Before dropping a conversion, check which invariants
it enforced, including uniqueness, ordering and subsequent writes. A cheaper reader MUST
preserve every required kind of content, including records with no text.
Discover embedded objects independently of the range of text cells.
Check the anchors against the rows actually emitted. Persist an extracted
asset only for an emitted reference or release it if its row is skipped.

**Why.** A worker can hold a source file, its expanded representation and the entire result
at the same time. Several ordinary concurrent requests can then exhaust memory.

**Evidence.**

- `667e2f8e2ff` fix(cli): preserve Windows files when replacement fails
  (#43974) removed the unlink before rename. A missing source could
  otherwise destroy a valid destination.
- `b873e6349cb` add child chunk preview number limit (#12309) sliced
  the completed child list in full-document mode.
  `d4a09805a31` improve preview document tokenizer (#13328) checked
  for ten parents before the next source document in paragraph mode.
  One source can produce more parents than the display limit.
- `fe39211aac1` fix(agent): bound Redis run event streams (#41566)
  combined compatible text deltas and applied approximate trimming to
  public events, including the terminal write. The text threshold triggers
  a flush after merging. The retained stream can omit earlier events.
- `7b03a0316d9` fix: better memory usage from 800+ to 500+ (#11796) deferred
  several imports. Loading the keyword handler no longer loaded Jieba. Constructing
  the handler still loaded it, and the first extraction had a similar peak.
- `1c7404099d` fix: prevent timeout in file encoding detection for large files (#21453) —
  replaced a full file read with a bounded sample. `45911ab0af2` feat: using charset_normalizer
  instead of chardet (#29022) kept the limit parameter but passed a path to the detector.
  `66f1e6568e6` fix: fix sample_size not work (#42131) read the sample before calling it.
- `fe7901e35f6` fix(agent): reject FIFO file previews without blocking (#46787) —
  a byte cap did not prevent waiting for a writer during open. The script opens in
  nonblocking mode and checks that the resulting descriptor is a regular file.
- `62ac02a5680` feat: Download the uploaded files (#31068) moved temporary
  archive cleanup to a response callback. Its ZIP content test disabled
  direct passthrough and closed the response itself.
  `0ab4e163359` feat: add batch download for dataset documents as ZIP and signed URL
  for single document download. (#33100) used the same pattern in the Service API.
  Closing the direct file iterator alone ran neither handler's callback.
- `db530adfa9d` fix(rag): close downloaded temp file before reopening it in WordExtractor
  (#39894) — closed the download writer before parsing, removed partial downloads on
  setup errors and left caller-supplied files alone.
- `5d50d5fe8d9` refactor(api): isolate knowledge retrieval application boundaries
  (#44483) — the PDF reader now closes each text page even if text extraction fails.
  Its parent page remains open across a yield until iteration resumes or closes.
- `12e39365fa` perf(core/rag): optimize Excel extractor performance and memory usage (#29551)
  — opened the workbook read-only, iterated rows and closed the workbook on exit.
  `813bfea730a` feat(api): support embedded Excel images in knowledge import (#37104)
  retained iteration and cleanup but dropped read-only mode because it hid drawings.
  A row containing only an image can still produce a document.
  `a6e6ed44c28` test(api): bring workflow tool callback and excel extractor tests
  under strict pyrefly (#46416) formatted an empty cell at the image anchor.
  That can extend the row range visible to the reader.
- `c0ffb6db2a1` feat: support config max size of plugin generated files
  (#30887) passed the size setting into the tool chunk merger.
  Only the chunk branch compares the size against it.
- `4b23482dd30` fix(dify-agent): validate plugin-declared blob size before
  allocating chunk buffer (#45209) rejected an oversized declaration before
  allocating the first buffer. The existing write check ran after allocation.
- `2fc0a67125` feat(api): bundle called workflow tools in app packages (#44592) — checked the
  combined expanded size of the parent and its children.
- `da347d4e0a` perf(api): avoid converting all keyword postings to sets for search (#46887)
  — search iterates stored lists and probes keys directly. Writers still use sets to keep
  postings unique. The change avoids a second representation, but still decodes the table.
- `601b23413e` fix(retention): bound archive download memory and recover interrupted jobs
  (#46662) — processed one batch at a time and built the output on temporary disk.

**Test case.** `api/tests/unit_tests/core/rag/datasource/keyword/jieba/test_jieba.py` ›
`test_read_only_postings_remain_lists_and_support_subsequent_mutation`,
`test_search_preserves_ranking_and_document_filters`.
`cli/src/sys/index.test.ts` › “preserves the existing file when the replacement
source is missing”. Exercise both platform implementations.
`api/tests/unit_tests/core/rag/datasource/keyword/jieba/test_jieba_keyword_table_handler.py`
› `test_extract_keywords_asks_for_top_k_and_returns_expanded_keywords`.
`dify-agent/tests/local/dify_agent/runtime/test_event_coalescer.py` ›
`test_flushes_when_character_limit_is_reached`,
`test_high_volume_text_deltas_are_reduced_to_size_bounded_batches`.
`api/tests/unit_tests/core/rag/index_processor/processor/test_parent_child_index_processor.py`
› `test_transform_full_doc_mode_trims_children_for_preview` checks the slice.
`test_transform_preview_returns_after_ten_parent_chunks` uses a first
source that yields exactly ten parents.
`api/tests/unit_tests/services/knowledge/indexing/adapters/test_estimate.py`
› `test_estimates_segments_and_limits_previews` uses a fixed transform result.
Gap: pass the real processor to the estimate adapter. Compare one source
with twelve groups against twelve separate sources. Check both parent
modes against a full split. With a child limit of two, full-document mode
can build sixty children before returning two. In paragraph mode a total
derived from the preview can omit later sources.
Gap: with a threshold of four, two three-character chunks currently produce
one six-character event. Check an oversized first chunk and multibyte text.
Reconnect with a cursor older than the retained window and check the
terminal state independently of the missing deltas.
Gap: run import, construction and two extractions in a fresh process with the
real segmenter. Check module presence at each step and compare the keywords.
`api/tests/unit_tests/core/rag/extractor/test_helpers.py` ›
`test_detect_file_encodings_bounds_read`. Gap: hold the real executor's detector pending
past the wait limit and observe when the caller receives the timeout. The current
timeout test substitutes an executor whose exit does not wait for its worker.
`dify-agent/tests/local/dify_agent/server/test_binding_files.py` ›
`test_read_script_rejects_fifo_without_waiting_for_a_writer`.
`api/tests/unit_tests/core/rag/extractor/test_text_extractor.py` ›
`test_extract_autodetect_preserves_full_file_beyond_sample`.
`api/tests/unit_tests/core/rag/extractor/test_word_extractor.py` ›
`test_init_downloads_via_remote_fetcher`, `test_init_removes_temp_file_on_failure`,
`test_init_closes_response_when_temp_creation_fails`, `test_close_is_idempotent`,
`test_close_preserves_local_file`.
`api/tests/unit_tests/controllers/service_api/dataset/test_document.py` ›
`test_download_stream_retains_archive_until_response_closes` closes the response.
Gap: keep a reference to the response and close only the WSGI iterable, first after
a full read and then after an early disconnect. Check immediate removal in both cases.
`api/tests/unit_tests/core/rag/extractor/test_pdf_extractor.py` ›
`test_extract_calls_extract_images_and_closes_pdf_resources`. Gap: stop after the
first page and close the iterator, then inject a text read failure. Check that each
acquired handle closes once, in order, in both paths.
`api/tests/unit_tests/core/rag/extractor/test_excel_extractor.py` ›
`test_extract_xlsx_keeps_rows_with_only_embedded_images`,
`test_excel_text_only_extraction_skips_embedded_image_persistence`.
Gap: end the sheet with an unformatted image at C10 and then C11.
The header scan creates cells through row ten. Both extractions store
the image, but only the first links it in a document. Formatting C11 or
adding text in the following row restores the link.
`api/tests/unit_tests/core/plugin/impl/test_tool.py` ›
`test_invoke_merges_chunks` replaces the merger.
Gap: use a four-byte limit. Send the same five decoded bytes as a whole
blob, one chunk and two chunks. Only the whole blob reaches storage and
gets a file record. At four bytes all three should be stored intact.
`dify-agent/tests/local/dify_agent/layers/dify_plugin/test_tool_client.py` ›
`test_merge_blob_chunks_rejects_declared_length_above_limit`,
`test_merge_blob_chunks_accepts_declared_length_at_the_limit`.
Gap: record allocations for several interleaved IDs. Check the peak before
the first file finishes. The current merge limit applies to each ID separately.
`api/tests/unit_tests/services/test_app_package_service.py` ›
`test_the_app_and_its_workflow_tools_share_one_size_limit`.
`api/tests/unit_tests/services/retention/workflow_run/test_archive_download_preparation.py` ›
`test_multiple_batches_preserve_csv_escaping`.
