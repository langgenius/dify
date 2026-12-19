# Spec Delta

## ADDED Requirements

### Requirement: Preserve OAuth registration outcomes for End User WebApp logins

When an End User OAuth login creates a new Account, the validated sign-in continuation SHALL preserve that registration outcome until the browser applies the existing OAuth registration tracking behavior. The continuation to the WebApp SHALL retain the existing login handoff and exclude the registration tracking marker. Returning Accounts SHALL explicitly retain their non-registration outcome without producing a registration event, while other authentication methods SHALL remain unchanged.

#### Scenario: Record a new Account before resuming WebApp login

- **GIVEN** an End User completes OAuth login and the OAuth identity creates a new Account
- **WHEN** the browser resumes the validated WebApp login handoff
- **THEN** the OAuth registration outcome is recorded once under the existing attribution and consent behavior
- **AND** the login handoff proceeds without the registration tracking marker

#### Scenario: Do not register a returning End User

- **GIVEN** an End User completes OAuth login for an existing Account
- **WHEN** the browser resumes the validated WebApp login handoff
- **THEN** no OAuth registration event is recorded
- **AND** the login handoff proceeds unchanged
