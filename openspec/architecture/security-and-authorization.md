# Security and authorisation

Use these rules wherever a system grants authority, accepts untrusted data or exposes a result.

See [transport admission](../../docs/BACKEND_ARCHITECTURE.md#transport-layer),
[API identity and authorization](../../api/README.md#api-contracts) and
[outbound HTTP and validated references](../../api/AGENTS.md#additional-backend-rules).
[DIFY-DATA-01](data-access-and-concurrency.md#dify-data-01) covers tenant scoping. For the
browser boundary, see [session isolation](frontend/data-and-navigation.md#dify-fe-data-07),
[policy gating](frontend/data-and-navigation.md#dify-fe-data-09) and
[masked secrets in forms](frontend/state-and-editing.md#dify-fe-state-04).

## Rules

<a name="dify-sec-01"></a>

### DIFY-SEC-01 — Authorise each operation by its effect

**Rule.** Every entry point MUST check the acting principal's permission for the actual effect
on each target before dispatch. Resolve permissions on the server through the same policy
for interactive, bulk and background calls, including requests that bypass the client.
When an operation can create or overwrite, check the effect it will perform. If a required
policy cannot be evaluated, refuse the operation.

**Why.** A broad edit check can grant deletion to an editor while denying a download to someone
who has an explicit download grant.

**Evidence.** [f6561d8cc0d] replaced a shared edit check with separate grants for deletion,
use and download.

**Check.** Enumerate the routes and their required permissions. Give one caller edit permission
and another download permission. Try each action through both direct and bulk entry points.
Disable the policy service and repeat. Refused calls must leave protected records and
downstream queues untouched.

<a name="dify-sec-02"></a>

### DIFY-SEC-02 — Authorise and execute the same validated request

**Rule.** Validation MUST produce one canonical operation, owner and target. Authorise these
values and pass the resulting scope into the operation. Reject conflicting identifiers. For
deferred work, verify the original actor and scope again before applying the change.

**Why.** A validator can recognise a field spelling that a separate permission check overlooks.
Execution then receives a valid target that nobody authorised.

**Evidence.** [d80a16f715c] validated field names and passed the authorised scope to the
handler. [a9cb17eb6c1] rejected pending changes with missing ownership information.

**Check.** Exercise each supported spelling, a conflicting pair and a target under a different
parent. Trace the identity checked through to the stored change. Refused requests must leave
pending work intact.

<a name="dify-sec-03"></a>

### DIFY-SEC-03 — Recheck permissions when protected work begins

**Rule.** Each protected request MUST verify the current grant, account status, membership and
target policy. Recheck when completing a multi-step operation. Reuse a successful decision only
within the same request while all inputs remain unchanged.

**Why.** A previously valid session can outlive the permission it relied on. An outstanding
challenge can complete after an administrator disables the method that issued it.

**Evidence.** [6d09b47bc3b] enforced the same policy at challenge issuance and completion.
[afc63faa9d8] reused successful checks within one configuration and retried failed checks.

**Check.** Change the policy between two requests using the same credential and between the
start and completion of a challenge. Verify both changes take effect before any protected work.

<a name="dify-sec-04"></a>

### DIFY-SEC-04 — Revoke the entire grant and invalidate derived credentials

**Rule.** Every revocation path MUST retire the grant and its access and refresh credentials
together. Invalidate cached entries after commit and check the presented credential against
current state. Bind refresh to the issuing client, rotate on use and revoke the grant on
confirmed reuse.

**Why.** Clearing a local session can leave a remote client able to renew access. A stale
cache can keep accepting an old credential after rotation.

**Evidence.** [59bd33ea326] centralised grant and refresh-token cleanup. [d80a16f715c]
checked the stored token hash in addition to invalidating the cache.

**Check.** Populate the cache, rotate the credential and then revoke the grant from another
session. Verify the old credential fails after rotation and that no descendant can authenticate
or refresh after revocation.

<a name="dify-sec-05"></a>

### DIFY-SEC-05 — Bind each credential to its intended audience and scope

**Rule.** Each endpoint MUST declare which credential types and sources it accepts. Validate
the audience, principal type, scope and expiry together. Resolve multiple credentials by an
explicit policy. Preserve the grant's restrictions across discovery, renewal and delegated calls.

**Why.** An account may own many resources while an issued credential grants access to only
one. Restoring account privileges during a lookup silently widens that grant.

**Evidence.** [b5722ed5572] applied resource restrictions to both collection listings and
individual lookups.

**Check.** Issue a credential for one of two resources owned by the same account. List and fetch
through that credential, then repeat with an unrelated session present. Verify only the granted
resource is reachable and that a different audience refuses the credential.

<a name="dify-sec-06"></a>

### DIFY-SEC-06 — Derive trusted origins from configuration

**Rule.** Browser origin checks and redirect decisions MUST use independently configured origins.
The request host and forwarded headers cannot expand that set. Verify a required origin before
consuming a one-time grant. Prevent shared caching of responses whose links depend on the
request host.

**Why.** Comparing two caller-controlled values cannot establish trust. A shared cache can
also return one caller's host-dependent links to another caller.

**Evidence.** [d80a16f715c] restricted allowed origins to configuration and disabled caching
for discovery responses built from request headers.

**Check.** Change the request host while keeping the configured origins fixed. Confirm the
allowed set stays constant, a refused exchange leaves the grant usable and host-dependent
links never carry over to the next caller.

<a name="dify-sec-07"></a>

### DIFY-SEC-07 — Apply atomic rate limits per caller and across the service

**Rule.** Public operations without authentication MUST enforce both a per-caller budget and a
shared ceiling. Derive caller identity at a trusted ingress. Create each counter with its expiry
atomically. Count every attempt once, keep the intended window and return a retry delay on
refusal.

**Why.** A crash between increment and expiry can block a caller indefinitely. Independent
per-caller limits alone can still exhaust shared capacity.

**Evidence.** [d80a16f715c] paired counter creation with expiry and enforced a global
limit. [8ac58b0e405] centralised address resolution behind explicit proxy configuration.

**Check.** Submit concurrent attempts at the last slot. Verify the admitted count, refusal delay
and recovery after expiry. Repeat with several callers sharing the final global slot.

<a name="dify-sec-08"></a>

### DIFY-SEC-08 — Enforce destination policy and bound reads before buffering

**Rule.** Requests to externally supplied destinations MUST use a common outbound policy,
including on redirects and fallback requests. Reject oversized declarations early. Enforce the
actual byte limit while reading, even without a usable length. Verify response status before
accepting content and close the stream on every exit.

**Why.** A declared length can be absent or wrong. Measuring a completed buffer leaves memory
unbounded, and saving an error page as content corrupts the result.

**Evidence.** [9af60816e16] bounded streamed input while preserving the bytes for parsing.
[dca4024e577] rejected error responses before returning downloaded content.

**Check.** Use a controlled transport to deliver an exact-limit body, one extra byte and an
error response. Verify the first parses intact, the others leave no stored content and each
request passes through the same policy.

<a name="dify-sec-09"></a>

### DIFY-SEC-09 — Scope lists, aggregates and errors to visible records

**Rule.** Queries MUST apply the caller's visibility constraints before listing, counting or
looking up related records. Compute flags and counts from the same visible set. Filter named
items in refusals and confirmation screens with the same policy.

**Why.** An empty result paired with a positive usage count can reveal another tenant's
activity. A detailed refusal can disclose the names of private resources.

**Evidence.** [b90fe73c965] scoped usage counts to the current tenant. [d80a16f715c]
limited the list of blocked items to those the caller could read.

**Check.** Capture a response, create a related record visible only to another caller and
repeat. Check that rows, totals, flags and diagnostic details stay unchanged for the first caller.

<a name="dify-sec-10"></a>

### DIFY-SEC-10 — Limit public errors and diagnostics to approved fields

**Rule.** Responses and streams MUST expose only validated public errors. Build logs, traces and
exports from approved fields. Exclude secrets, raw exception text and private content by default.
Apply the same policy to nested values, encoded copies and failures during parsing.

**Why.** A safe message can still carry the original input through an attached exception.
Truncating a value discloses its prefix.

**Evidence.** [d2fe62a9fd7] replaced exception strings in responses with generic messages.
[def04941957] removed secret environment values from request logs while preserving metadata.

**Check.** Place synthetic markers at both ends of an input and trigger a parsing failure.
Inspect the response and final formatted records, including debug output. Verify the markers
are absent and the operation remains traceable by its identifier.

<a name="dify-sec-11"></a>

### DIFY-SEC-11 — Encode values for the grammar that consumes them

**Rule.** Code MUST bind data separately from executable structure. Validate structural names
against the destination grammar and encode each value at its point of use. Account for nested
interpreters such as a pattern matcher inside a parameterised query. Preserve the stored value
when preparing a display or export.

**Why.** Parameter binding protects the query structure while a wildcard can still change
which records match. A delimiter in an identifier can change a URL's path.

**Evidence.** [0e92c72ad9d] escaped wildcards for literal searches. [f57fca6430e] encoded
each substituted path parameter.

**Check.** Round-trip text containing a wildcard and a delimiter. Verify a literal search
returns only the intended records and a generated URL delivers the identifier as one value.

<a name="dify-sec-12"></a>

### DIFY-SEC-12 — Separate secret edits from masked displays

**Rule.** A secret edit MUST distinguish keeping, replacing and clearing a value. Resolve a
keep instruction only against the same authorised record and field. Reject it if no saved
value exists. Keep presentation masks out of storage, validation and execution.

**Why.** Saving an unrelated setting can replace a working secret with its display mask.
A redacted response alone cannot restore the original value.

**Evidence.** [bdbe078630d] matched unchanged masked fields by key before encrypting updates.
[f7ac1192ae1] removed visible fragments from masked responses.

**Check.** Edit an unrelated field, then replace and clear the secret in separate operations.
Check the actual value received by a test consumer at each step. A keep instruction on a new
record must fail without writing a placeholder.

<a name="dify-sec-13"></a>

### DIFY-SEC-13 — Preserve the selected credential across handoffs

**Rule.** Queued work and cached clients MUST retain the chosen credential's reference, owner
and issuing service. Resolve it under current permissions at execution. If the binding has
disappeared or become ineligible, stop. A default is eligible only for an explicitly supported
request that made no selection.

**Why.** Selecting the first available credential after a handoff can silently run an operation
under a different account.

**Evidence.** [471fc944551] replaced a first-match lookup in a background task with the
credential identifier saved by the original operation.

**Check.** Configure two credentials for one service. Warm the cache with one, queue work with
the other and change the default. Verify the selected account is used. Remove that selection
and confirm a later attempt stops before dispatch.

<a name="dify-sec-14"></a>

### DIFY-SEC-14 — Verify authority before issuing or renewing a file link

**Rule.** A signer MUST verify the file's persisted owner, type and current grant for the
requested action. Keep the actor separate from the resource owner. For a renewal, verify
the original signature under the active key even when policy permits renewing an expired link.

**Why.** Stored content can contain references to files outside the reader's grant. Renewing
every embedded link would convert those references into fresh access.

**Evidence.** [6679e54ceaa] tested each ownership dimension independently. [13ff05db59d]
extended signature checks to links renewed during content rendering.

**Check.** Compare an authorised link with a changed file reference, a different owner and a
signature under a retired key. Only the link satisfying both current authority and signature
policy may receive a replacement.

<a name="dify-sec-15"></a>

### DIFY-SEC-15 — Bind callbacks to the initiating authorisation

**Rule.** Before exchanging credentials, a one-time callback MUST claim its context atomically
and verify the initiating client, provider and any pinned implementation. Resolve the
return destination against the allowed origin. For browser messages, also verify the sending
window and origin.

**Why.** Concurrent callbacks can otherwise complete the same operation twice. A changed
provider could receive a result intended for its predecessor.

**Evidence.** [d7e47538d87] replaced a separate read and delete with one claim.
[4e5424ed43a] rejected a change of provider or package during authorisation.

**Check.** Deliver two simultaneous callbacks for one valid context and count exchanges.
Exactly one may proceed. Start a fresh operation, change the provider before completion and
verify no exchange takes place.

<a name="dify-sec-16"></a>

### DIFY-SEC-16 — Audit delegated operations through their final outcome

**Rule.** After identifying a delegate, the service MUST record the actor, operation, a
non-secret grant identifier and the outcome, including refusals and failures. Record admission
separately from completion for long-running work. Include only approved target fields.

**Why.** A stream can open before the requested change fails. Recording success on admission
misleads an investigation, while capturing the full request can expose reusable credentials.

**Evidence.** [583615e412f] distinguished stream opening from completion. [e95f4b09b07]
attributed transfers by identifier while omitting the credential-bearing query.

**Check.** Run a refused request, a completed request and a stream that fails after opening.
Verify each outcome can be attributed to its delegate and only completed work records success.
Check the resulting audit entries for the absence of credentials.

[f6561d8cc0d]: https://github.com/langgenius/dify/commit/f6561d8cc0dbaa9f867aee90ff3cc7a2ca2fb443 '2026-09-23'
[d80a16f715c]: https://github.com/langgenius/dify/commit/d80a16f715c91d0dbeee21fa2c280fcd2a8c726b '2026-11-27'
[a9cb17eb6c1]: https://github.com/langgenius/dify/commit/a9cb17eb6c11e6706f3387d0901ff94ee5c92762 '2026-09-07'
[6d09b47bc3b]: https://github.com/langgenius/dify/commit/6d09b47bc3b3afe01212f7e0471a844297d41630 '2026-12-10'
[afc63faa9d8]: https://github.com/langgenius/dify/commit/afc63faa9d874699c2eb3fff4e5b03bbb056f295 '2026-11-16'
[59bd33ea326]: https://github.com/langgenius/dify/commit/59bd33ea32687dc52794c7978d78bd38ebe63e5a '2026-12-09'
[b5722ed5572]: https://github.com/langgenius/dify/commit/b5722ed5572c12bdeea217ac1451e171d8ea7fd8 '2026-11-02'
[8ac58b0e405]: https://github.com/langgenius/dify/commit/8ac58b0e405c91cc058881928197e68c78a5fdcc '2026-10-12'
[9af60816e16]: https://github.com/langgenius/dify/commit/9af60816e1679ab34ff291185922815c800fe9ce '2026-12-04'
[dca4024e577]: https://github.com/langgenius/dify/commit/dca4024e5777f44a8cc4937f898483c11ecbd62d '2026-10-30'
[b90fe73c965]: https://github.com/langgenius/dify/commit/b90fe73c9650fdaf6de58539e07557571675f555 '2026-04-10'
[d2fe62a9fd7]: https://github.com/langgenius/dify/commit/d2fe62a9fd7d39b78295a28f090d60b2cfc5fb4a '2026-10-19'
[def04941957]: https://github.com/langgenius/dify/commit/def04941957005d433d07937ee10b4dcab688b6f '2026-12-01'
[0e92c72ad9d]: https://github.com/langgenius/dify/commit/0e92c72ad9da9bfec1ec5fa43a67d28bf5c726a4 '2026-10-28'
[f57fca6430e]: https://github.com/langgenius/dify/commit/f57fca6430e33d5d69b8d75c5b6062ab4a36147d '2026-11-10'
[bdbe078630d]: https://github.com/langgenius/dify/commit/bdbe078630dd1cb914830b9154871c3e833f1d4a '2025-09-15'
[f7ac1192ae1]: https://github.com/langgenius/dify/commit/f7ac1192ae16520b69c15a0a9b74923294ad5dee '2025-09-02'
[471fc944551]: https://github.com/langgenius/dify/commit/471fc944551cec75dc4a47ad182c4b3e106953af '2025-12-21'
[6679e54ceaa]: https://github.com/langgenius/dify/commit/6679e54ceaafb1b5b40d259ebafbe9dd15a3af82 '2026-11-11'
[13ff05db59d]: https://github.com/langgenius/dify/commit/13ff05db59d64ce3a23329e1ff7818c4f13c2cdd '2026-11-16'
[d7e47538d87]: https://github.com/langgenius/dify/commit/d7e47538d870f3127dc7d2a87f1c6d8ea138a044 '2026-11-12'
[4e5424ed43a]: https://github.com/langgenius/dify/commit/4e5424ed43a1bc6359f4676071207ffa7f909373 '2026-10-21'
[583615e412f]: https://github.com/langgenius/dify/commit/583615e412f11ce7b8a84d1fabec1f2b026f8c47 '2026-11-11'
[e95f4b09b07]: https://github.com/langgenius/dify/commit/e95f4b09b076b82d34de6f27b195900b08838940 '2026-12-03'
