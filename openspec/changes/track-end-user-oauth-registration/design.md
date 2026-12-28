# Design

## Context

The OAuth service already reports whether authorization created an Account, but only Console callback targets receive that result. End User OAuth callbacks return through the Console sign-in page to preserve PKCE. That page currently performs only the Account login probe and validated WebApp redirect, while the existing OAuth registration analytics component handles attribution, consent, deduplication, and URL cleanup.

## Goals / Non-Goals

**Goals:**

- Preserve the registration result through the End User OAuth continuation.
- Reuse existing OAuth registration tracking without duplicating its rules.
- Keep the marker out of the final WebApp destination.

**Non-Goals:**

- Track email, password, or Enterprise external SSO registrations.
- Change OAuth state, Account sessions, PKCE grants, or WebApp destinations.

## Decisions

### 1. Add the result only to Console sign-in continuations

After successful End User OAuth authorization, append the result to a validated Console sign-in continuation before the browser performs the login probe. Direct personal portal responses remain unchanged because they do not pass through that shared tracking surface.

**Alternatives considered:**

- Add the marker to every End User target: rejected because the existing analytics owner is not present on direct WebApp portal returns.
- Add analytics to the WebApp destination: rejected because it would expand the scope to a separate runtime and repeat existing cleanup ownership.

### 2. Reuse the existing registration analytics component during sign-in continuation

Mount the existing analytics component in the End User sign-in continuation when it carries a registration outcome. The marker must keep that continuation in the normal rendering path rather than an early loading-only return; otherwise a successful session probe would skip the analytics component entirely. React effects execute in child-before-parent order, allowing the analytics effect to record and clean the marker before the validated WebApp redirect. Failed marker persistence retains the marker until cleanup, so authentication remains non-blocking and no registration event is fabricated on retry.

**Alternatives considered:**

- Call the lower-level analytics helper in the redirect effect: rejected because it would bypass consent handling and duplicate GA/Amplitude cleanup logic.

## Risks / Trade-offs

Registration tracking remains best-effort and never delays login. A redirect in the same commit can limit GA delivery, matching the existing best-effort behavior of immediate Console redirects. Unit tests cover the marker construction and analytics consumption; the focused browser login suite verifies that the validated handoff remains unchanged.

No executable Gherkin is added for this analytics transport detail. The added Markdown scenarios are verified with focused backend and frontend tests.
