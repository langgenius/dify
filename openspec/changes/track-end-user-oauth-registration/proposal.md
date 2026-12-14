# Proposal

## Why

OAuth registration currently records new users only for Console destinations. A new Account created through an End User WebApp login follows the WebApp handoff instead, so its registration signal is absent and the OAuth registration event is lost.

## What Changes

- Preserve the OAuth registration outcome on the validated End User sign-in continuation.
- Record the outcome before continuing the WebApp login, using the existing consent, attribution, duplicate-prevention, and cleanup behavior.
- Keep all existing WebApp login, PKCE, and session behavior unchanged.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `webapp-auth-and-passport`: Preserve the OAuth registration outcome across an End User sign-in continuation without changing the login handoff.

## Impact

This is backward compatible and introduces no breaking changes. OAuth registration analytics are added for End User logins; other authentication methods remain out of scope.
