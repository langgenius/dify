# Console Human Input Form

The authenticated session owner within the [Human Input feature].
`/human-input/[formToken]` is the signed-in Console approval page.
It reuses the Console authentication boundary and the existing form
presentation in [form]. Login redirects preserve the form URL. The backend remains the
authority for workspace access and recipient eligibility.

- `approval-form.tsx` owns expiry, submission and completion/error states.
- `form.tsx` supplies the V2 requests for `/human-input/[formToken]`.
- `backstage-form.tsx` supplies the classic V1 requests for
  `/human-input/backstage/[formToken]`, the administrative page that pause details link
  to. The backend limits it to workspace owners and admins, and it is available whether
  or not the V2 release gate is on. `backstage-definition.ts` validates its response.
- `definition.ts` validates the generated Console response, then maps ordered
  `resolved_form.parts`, field defaults, actions and expiration to the shared UI.
- `links.ts` maps backstage links from Console pause details to this page.
  Public V2 and unrelated links are left unchanged.

V2 reads and submissions use the generated GET/POST contract for
`/console/api/form/human-input/v2/{form_token}`. Submission sends `inputs` and
`action`. Errors never fall back to the old form endpoint or another auth surface.

Public `/form/[token]` and `/form-v2/[token]` pages keep their existing behavior.
This Console page retains its current authenticated upload path. Form-scoped
Console upload authorization is a separate pending API contract (WTA-3537);
module consolidation does not implement that authorization or add an endpoint.

[Human Input feature]: ../README.md
[form]: ../form/README.md
