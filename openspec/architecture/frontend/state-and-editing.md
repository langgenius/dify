# State and editing

Use these rules when persisting client preferences, saving drafts, editing secrets or typed
values and validating actions before submission. See
[component state](../../../.agents/skills/how-to-write-component/references/state.md),
[component data](../../../.agents/skills/how-to-write-component/references/data.md) and
[selection controls](../../../packages/dify-ui-docs/content/guides/selection/index.mdx).
[DIFY-ARCH-06](../backend-layering-and-typing.md#dify-arch-06),
[DIFY-ARCH-08](../backend-layering-and-typing.md#dify-arch-08) and
[DIFY-SEC-12](../security-and-authorization.md#dify-sec-12) cover server-side empty values,
time zones and secret storage. Feature-specific constraints—such as
[workflow publication checks](../../specs/workflow-canvas-validation/spec.md#requirement-separate-live-issues-from-publication-checks)
or snippet reference remapping—belong in their capability specifications.

## Rules

<a name="dify-fe-state-01"></a>

### DIFY-FE-STATE-01 — Keep unset preferences distinct and tolerate corrupt client storage

**Rule.** Reading a default MUST leave the preference unset, and persisting an explicit
choice must store it even when it equals the current default. Readers of persisted browser
state must tolerate outdated schemas, corrupt entries and unavailable storage without
crashing or discarding unrelated valid entries in the same record.

**Why.** Writing a default on mount silently overrides another view's default, while stored
client data outlives the release that wrote it. One invalid entry or a blocked storage area
can otherwise break the whole view.

**Evidence.** [5e57de0e23b] stopped the theme provider from storing its initial default.
[76a8df70e7c] added typed storage items with runtime guards, in-memory fallback when storage
throws and explicit persistence of default values.

**Check.** With empty storage, visit views whose defaults are light and dark; storage must
stay empty. Explicitly choose light in the first view and verify light in the second.
Separately: (1) write unparseable text and verify a safe fallback to the default without
crashing; (2) write valid JSON containing one invalid entry alongside a valid entry in a
keyed record and verify the valid entry survives; (3) block storage writes and verify the
view remains usable.

<a name="dify-fe-state-02"></a>

### DIFY-FE-STATE-02 — Preserve edits made after the last saved revision

**Rule.** A refresh or save response MUST preserve unsaved changes made since the revision
it describes. Mark only the submitted edits as saved. Retry a conflicting edit automatically
only when it still applies to the new revision without overwriting concurrent changes.

**Why.** Replacing the draft on refresh drops local input. Replaying the entire draft after
a conflict can undo a remote edit or restore a reference another editor removed.

**Evidence.** [7cd11ab7ab6] kept annotation drafts through refreshes and failed saves.
[6ed2b124eea] protected pending prompt edits during reconnects. [cbacad7eef6] limited an
automatic conflict retry to revisions where only uploads had changed.

**Check.** Save the text A, replace it with B and then deliver the save response and a
refresh containing A. B should remain editable and unsaved. Advance the remote revision
with an unrelated upload, then with an edit to the same field. A retry must retain the
upload and stop on the competing edit without losing B.

<a name="dify-fe-state-03"></a>

### DIFY-FE-STATE-03 — Preserve exact identity, type and empty-value semantics across round trips

**Rule.** Editing, filtering, display, validation and persistence MUST retain each selected
value's exact path or identity and declared type. Distinguish omitted, `null`, empty string,
`0` and `false` until the final boundary, and treat a value as a specialised type only when
its metadata establishes that type.

**Why.** Sibling objects can share field labels, and truthiness fallbacks (`||`) silently
erase `0`, `false` or intentional clears. A bare parent type can also match a specialised
input and save an invalid expression.

**Evidence.** [38fa9027c34] persisted nested field types and prevented a bare object schema
from matching a file input. [f7b594bf798] kept unset descriptions empty instead of
substituting fallback copy.

**Check.** Offer `customer.id` as text and `order.id` as a number; select the latter, save
and reopen to verify both path and numeric type. Save `0`, `false` and an explicit clear of
an optional text field, then reopen; verify each round-trips without reverting to a default.
Confirm a generic object remains excluded from a file-only input.

<a name="dify-fe-state-04"></a>

### DIFY-FE-STATE-04 — Keep masked secrets out of submissions, copy actions and account autofill

**Rule.** A form displaying a masked secret MUST NOT submit the mask as a new value, offer a
copy action for a masked placeholder or reconstruct secrets from redacted logs. Isolate
third-party API keys and integration secrets from browser account-password autofill while
keeping genuine account sign-in fields autofillable.

**Why.** Editing an unrelated setting can overwrite a working credential with its display
mask. Letting password managers treat third-party keys as account passwords leaks or
overwrites credentials across unrelated forms.

**Evidence.** [9ddd17c03ad] stopped credential forms from submitting masked placeholders
back to the server. [f7390acfd6f] isolated third-party secret fields from account password
autofill. [5a8dd147627] removed the copy action for masked Knowledge API keys.

**Check.** Open a saved credential form showing a masked secret, edit only its name and
submit; verify the request omits or preserves the secret rather than sending the mask.
Verify no copy control is offered for the masked value, third-party secret inputs opt out of
account password autofill and the sign-in form still accepts browser autofill.

<a name="dify-fe-state-05"></a>

### DIFY-FE-STATE-05 — Validate the action against its current revision and dependencies

**Rule.** A blocking check MUST evaluate the action, target, revision and dependencies about
to be submitted. Discard both approvals and failures made obsolete by a relevant change.
Enforce only the checks required for that action, including its policy for incomplete results.

**Why.** A valid draft can acquire an invalid dependency during synchronisation. A stale
failure can also keep a repaired draft blocked or prevent an unrelated action.

**Evidence.** [feb37102397] blocked preview whenever the active checklist contained errors.
[db3578ab2be] validated referenced tools against the current draft before preview and
publication. [514a0f05e8e] rechecked a synchronised draft and cleared obsolete findings when
a referenced agent changed.

**Check.** Pass a required check, replace a dependency with an invalid one and submit.
Verify the action stops. Repair the reference and repeat while the old failure arrives late.
The repaired version should pass. An action that does not require this check should remain
available throughout.

[5e57de0e23b]: https://github.com/langgenius/dify/commit/5e57de0e23b2e00c3e3336f1821c21bc51d553b2 '2026-12-26'
[76a8df70e7c]: https://github.com/langgenius/dify/commit/76a8df70e7c14258dc243846862adfcff4dd22ea '2026-12-28'
[7cd11ab7ab6]: https://github.com/langgenius/dify/commit/7cd11ab7ab602c59a1ae999dc30351655eaaaa5f '2026-10-26'
[6ed2b124eea]: https://github.com/langgenius/dify/commit/6ed2b124eeab3ff6eb317ec17edc893d2498073a '2026-12-15'
[cbacad7eef6]: https://github.com/langgenius/dify/commit/cbacad7eef6caa861dda6292dd8825c17563e0f8 '2026-12-28'
[38fa9027c34]: https://github.com/langgenius/dify/commit/38fa9027c34a91a6ca539005c3ff4f0b2c72a7fb '2026-12-11'
[f7b594bf798]: https://github.com/langgenius/dify/commit/f7b594bf7987fccc69f6c6ece1f9e5e23ca6f47e '2026-09-21'
[9ddd17c03ad]: https://github.com/langgenius/dify/commit/9ddd17c03ad38c6a3c8c6138faa89dcfd0a055ca '2026-12-24'
[f7390acfd6f]: https://github.com/langgenius/dify/commit/f7390acfd6f62923f8d2669cff69a87053537050 '2026-12-06'
[5a8dd147627]: https://github.com/langgenius/dify/commit/5a8dd147627efcd80cfe85696d3771bcebc38ed4 '2026-10-11'
[feb37102397]: https://github.com/langgenius/dify/commit/feb3710239724700ec9b45df4f0a307a9c0f4122 '2026-12-08'
[db3578ab2be]: https://github.com/langgenius/dify/commit/db3578ab2be2834525cba5498815781be9847e81 '2026-12-24'
[514a0f05e8e]: https://github.com/langgenius/dify/commit/514a0f05e8e92bc683c2a0bd689ce1c2a128c448 '2026-12-25'
