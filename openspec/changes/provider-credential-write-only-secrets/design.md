# Design

## Context

Each in-scope service restored the hidden placeholder on its own, with slightly different fallbacks, and none of them could tell a cleared secret from an unchanged one. The Console form rewrite needs uncontrolled fields, which cannot know whether a masked secret was edited.

## Decisions

- One shared merge function combines stored values, submitted non-secret values, and the secret patch, then checks the result against the provider's credential schema (declared fields only, secrets only in the patch, required fields present, required secrets never cleared). Every in-scope service calls it, and the legacy placeholder branch lives only there, so removing the legacy protocol is a single deletion.
- With a secret patch, submitted non-secret values replace the stored ones as a whole. Without it, the legacy semantics apply unchanged. Each caller keeps its previous fallback for a legacy placeholder with no stored value (the unknown placeholder, or nothing for dynamic option lookups).
- A secret hint is given only for values of at least twelve characters. Responses still carry the legacy mask (first and last two characters), so together they reveal at most half of a secret.
- Trigger subscriptions and drafts accept a secret patch only for API-key credentials. OAuth credentials come from the authorization flow and may hold fields their schema does not declare, which a patch would drop.
- Schema violations in the new protocol surface as the Console business error `invalid_credential_secret_update` (400) on every in-scope write, verification, and lookup operation.
- The form schema response is a separate projection discriminated on field type; plugin manifests keep their lenient parsing.
- Request credential values are narrowed to strings, booleans, numbers, string lists, and the object shapes selector fields use. Response credential values keep their legacy shape until masked values are removed.
- Trigger subscription drafts never restored the legacy placeholder; their legacy behavior stays a plain replacement.

## Compatibility

Existing callers send no patch and keep the old behavior; generated contract types gain required secret state fields on responses and optional patch fields on requests. Responses still include masked values for legacy readers.

## Verification

Unit tests per service cover keep, set, clear of an optional secret, rejection of clearing a required secret, and the legacy placeholder. The trigger OAuth client route tests exercise real encryption, the served error code, and the read-side secret state.
