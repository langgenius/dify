# Backend layering and typing

Use these rules when a change crosses a layer, introduces a type or changes how a value is
interpreted.

See [backend architecture](../../docs/BACKEND_ARCHITECTURE.md),
[repository boundaries](../../docs/BACKEND_REPOSITORIES.md),
[model rules](../../docs/BACKEND_DATABASE_SCHEMA.md) and
[API typing and validation](../../api/AGENTS.md#typing-best-practises).

## Rules

<a name="dify-arch-01"></a>

### DIFY-ARCH-01 — Point dependencies towards the application core

**Rule.** Handlers MUST validate requests and invoke a use case through its public contract. The
use case defines the interfaces it needs for storage and external calls. Supply concrete
adapters at startup. Keep transport types, framework globals and concrete adapters out of the
core, including type-only imports.

**Why.** A dependency on a handler's request type ties background jobs to the transport. A
handler that goes straight to storage can bypass policies shared by other callers.

**Evidence.** [a67cd87eb02] wired storage adapters into use cases at startup and added import
checks across the transport, application and persistence layers.

**Check.** Inspect import edges in both directions. Invoke the same use case through a request
and a job with substitute adapters. Both paths should enforce the same prerequisites.

<a name="dify-arch-02"></a>

### DIFY-ARCH-02 — Translate failures once at the protocol boundary

**Rule.** Services MUST report typed failures independent of the transport. Give each protocol
one mapping to documented outcomes. Check how clients handle a temporary refusal and a
permanent one. For streams, validate prerequisites before committing a success status and
define how to signal a later failure.

**Why.** Treating a transient failure as permanent can stop future deliveries. Classifying a
permanent refusal as temporary can cause a retry loop.

**Evidence.** [42344795cd0] restored error mapping for subclasses that an exact type lookup
missed. [94702efbc2d] used a retryable response for a sender that disables delivery after a
permanent refusal.

**Check.** Raise a known error, a subclass and an unrelated error through two entry points.
Compare the actual responses with the contract. Fail a stream during iteration and verify the
consumer can distinguish failure from normal completion.

<a name="dify-arch-03"></a>

### DIFY-ARCH-03 — Split modules along independent responsibilities

**Rule.** A module MUST own one coherent set of decisions. When adding an independently changing
policy to a reusable mechanism, separate them behind a narrow interface in the same change. Keep
coordination in a thin caller.

**Why.** Mixing shared protocol steps with one caller's policy makes the next caller inherit
assumptions that it cannot safely change.

**Evidence.** [59bd33ea326] extracted common authorisation protocol handling while leaving
resource-specific decisions with each caller.

**Check.** Give two callers different eligibility criteria. Verify that both reuse the same
protocol implementation and that changing one policy leaves the other caller's behaviour intact.

<a name="dify-arch-04"></a>

### DIFY-ARCH-04 — Model closed choices with enums and alternative shapes with tagged unions

**Rule.** A closed set of values MUST have one named definition with stable encoded values. When
the choice determines which fields are legal, give each variant a unique tag and its own
required fields. Decode through the union and carry the producer's tag through storage.

**Why.** A record with every field optional can represent success without a result. Independent
copies of a tag can drift while the compiler still accepts both.

**Evidence.** [a1158cc946c] fixed payload selection by assigning each alternative a distinct
literal tag and parsing the alternatives as a union.

**Check.** Decode a historical fixture written independently of the current constants. Reject an
unknown tag and a valid tag paired with the wrong payload. Verify the selected variant after
reload.

<a name="dify-arch-05"></a>

### DIFY-ARCH-05 — Make runtime values satisfy their declared types

**Rule.** Code and tests MUST initialise objects through their supported constructors and narrow
uncertain values before use. Dispatch through an explicit table of typed handlers. Avoid
unchecked casts, dynamic method lookup and fallback values that conceal a missing member.

**Why.** A cast changes what the checker believes. It cannot supply a missing field.
Constructing method names from input can expose unintended operations and hides broken
registrations until runtime.

**Evidence.** [d80a16f715c] used a typed handler table for dispatch and checked a result's
type before reading its affected-row count.

**Check.** Compare the registered operations with the handler keys. Exercise an unknown
operation and read a fresh instance before a fixture can overwrite its initial state.

<a name="dify-arch-06"></a>

### DIFY-ARCH-06 — Distinguish omission, null and explicit empty values

**Rule.** An input contract MUST define what omission and explicit null mean for each optional
field. Apply defaults only to the declared cases. Preserve valid zero, false and empty values.
For partial writes, determine which fields were supplied before applying defaults or deriving
dependent values.

**Why.** A truthiness check can replace a deliberate zero. A creation default reused during an
update can erase a stored collection that the caller never addressed.

**Evidence.** [c67ecff3fe3] filtered zero and false out of a formatted row. [7828508b307]
applied an empty list default to omitted fields during updates.

**Check.** Start each update from a populated record. Compare omission, null, zero, false and
empty collections. Verify stored values and related rows, including after a rejected update.

<a name="dify-arch-07"></a>

### DIFY-ARCH-07 — Validate boundary data before coercion or side effects

**Rule.** Consumers MUST validate external, queued, cached and persisted input against the
applicable schema. Check original types before lossy conversion. Enforce bounds, nested shapes,
allowed fields and cross-field constraints. Pass only the validated result downstream. Treat a
corrupt cache entry as a miss when an authoritative source is available.

**Why.** Once a boolean becomes an integer, a later validator cannot tell whether the caller
supplied a valid number. Dropping invalid members can make an incomplete result look
authoritative.

**Evidence.** [fd2db631842] checked for booleans after numeric conversion could already have
erased their type.

**Check.** Send a wrong type that converts cleanly, a value just outside the limit and a
collection with one invalid member. Verify rejection before any write or external call.

<a name="dify-arch-08"></a>

### DIFY-ARCH-08 — Represent instants in UTC and keep the zone of a local schedule

**Rule.** Code MUST record each instant when the event occurs and convert through a shared UTC
convention at the precision required by comparisons. Store a recurring local schedule with its
named time zone. Define what happens when a local time is skipped or repeated.

**Why.** Interpreting an unzoned timestamp in the host's time zone shifts the result across
deployments. A fixed offset drifts when daylight saving changes.

**Evidence.** [741699a03de] corrected a response timestamp by interpreting the stored value as
UTC before computing epoch seconds.

**Check.** Round-trip a fractional instant under two host zones and compare with an independent
UTC value. Exercise both daylight saving transitions for the same local schedule.

<a name="dify-arch-09"></a>

### DIFY-ARCH-09 — Apply one availability policy and preserve authorised recovery

**Rule.** A capability MUST have one availability policy across deployments and entry points.
Enforce it on the server, including retries. Clients read availability from the features
payload without probing endpoints. Suppress hints for hidden operations. Disabled routes,
including discovery and registration, return 404. A global restriction must leave a minimal,
independently authorised path to diagnose and lift it.

**Why.** Hiding a control still allows direct requests. A global restriction can also block
the only action that restores service.

**Evidence.** [8a69aa2884a] suppressed suggestions for hidden routes. [94702efbc2d] kept
recovery and health checks reachable while restricting ordinary operations.

**Check.** Disable a capability after a successful request. Try direct access and retry. Check
that an authorised operator can restore service, an ordinary caller cannot lift the
restriction and an unaffected deployment keeps its previous behaviour.

<a name="dify-arch-10"></a>

### DIFY-ARCH-10 — Keep managed rows and sessions inside the persistence boundary

**Rule.** Persistence adapters MUST materialise the agreed result before releasing the session.
Return detached values without lazy reads. Pass identifiers to workers that need fresh state and
snapshots to workers that must observe an earlier version. Apply display transformations to
copies.

**Why.** A lazy property can issue an extra query for every record or fail after the session
closes. Formatting a managed row in place can persist the display value during an unrelated
commit.

**Evidence.** [4afc3cbd4f3] removed a serializer that could repeatedly query a related count
while rendering one record.

**Check.** Close the session and render the full response with queries monitored. Expect no
further reads. Repeat alongside an unrelated write and verify the original rows remain
unchanged.

<a name="dify-arch-11"></a>

### DIFY-ARCH-11 — Give each invariant one owner and pass it explicit facts

**Rule.** Each state transition MUST have one decision function on the governing entity or in a
pure policy. Its caller supplies trusted facts, including actor scope and time, and performs
I/O. Recheck volatile facts where the transition becomes binding. Return intended effects
separately from the decision.

**Why.** Duplicate checks can disagree about who may act. A decision that sends its own
notification can announce a change that later rolls back.

**Evidence.** [aa11e7a73a5] centralised edit rights and one-way state changes in an aggregate
and left recipient lookups and delivery to the service.

**Check.** Exercise the transition without I/O using two actors and a repeated command. Revoke
eligibility between preparation and persistence. Verify the refused attempt changes nothing and
emits no effect.

<a name="dify-arch-12"></a>

### DIFY-ARCH-12 — Preserve the meaning of saved values across format changes

**Rule.** Readers MUST select the interpretation associated with the stored version, including
the historical meaning of omitted fields. Apply new defaults at creation. Use the same
discriminator for validation and execution. Reject malformed versioned input without falling
back to a different format.

**Why.** An older record may parse successfully yet select a different implementation or
silently skip a write. Rewriting an unrelated field can make that change permanent.

**Evidence.** [02fdc5e2a47] restored execution of older records by consulting their saved
version before choosing an implementation.

**Check.** Open a fixture produced by the previous writer. Change an unrelated field, save and
reload it. Compare the resulting action and stored side effects with the original, then check
new records separately.

[a67cd87eb02]: https://github.com/langgenius/dify/commit/a67cd87eb02b8e21eb34d15f4cd3267e2feed3c1 '2026-09-29'
[42344795cd0]: https://github.com/langgenius/dify/commit/42344795cd002731b728a1fac5fcd43003f99091 '2024-02-06'
[94702efbc2d]: https://github.com/langgenius/dify/commit/94702efbc2d86be4238e0a99a1683b6c7351ed7f '2026-07-27'
[59bd33ea326]: https://github.com/langgenius/dify/commit/59bd33ea32687dc52794c7978d78bd38ebe63e5a '2026-12-09'
[a1158cc946c]: https://github.com/langgenius/dify/commit/a1158cc946c92ca83700411e2d995173eabcefc1 '2025-04-22'
[d80a16f715c]: https://github.com/langgenius/dify/commit/d80a16f715c91d0dbeee21fa2c280fcd2a8c726b '2026-11-27'
[c67ecff3fe3]: https://github.com/langgenius/dify/commit/c67ecff3fe389d370e2b35d0f2106c28f0bc04a9 '2023-06-27'
[7828508b307]: https://github.com/langgenius/dify/commit/7828508b3075bd4adcb6b272d43bd799bf96c8f9 '2026-02-01'
[fd2db631842]: https://github.com/langgenius/dify/commit/fd2db6318425a8c63a7e5c7252c97b4e3fc8ea75 '2026-10-23'
[741699a03de]: https://github.com/langgenius/dify/commit/741699a03deb398e473926f687803d415c5bc5f8 '2026-11-04'
[8a69aa2884a]: https://github.com/langgenius/dify/commit/8a69aa2884ad167e9c38294131e278478ddd0b2c '2026-09-09'
[4afc3cbd4f3]: https://github.com/langgenius/dify/commit/4afc3cbd4f3d521c1972cb807c43afbd3f925a7e '2026-09-17'
[aa11e7a73a5]: https://github.com/langgenius/dify/commit/aa11e7a73a59232fa5d4e8ca424c64d36bf3a991 '2026-11-16'
[02fdc5e2a47]: https://github.com/langgenius/dify/commit/02fdc5e2a47c176f68863229166ffe36fd263080 '2025-12-05'
