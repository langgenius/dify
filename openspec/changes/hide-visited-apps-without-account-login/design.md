# Design

## Context

Web App Account sign-in is governed by `WEBAPP_ACCOUNT_PASSPORT_ENABLED`. Console workflow authoring uses the independent `CONSOLE_END_USER_AUTH_ENABLED` setting.

## Decisions

- Expose `webapp_account_login_enabled` in the authenticated Console features response. The sidebar can use the workspace feature query to read the deployment setting without starting a separate request.
- Gate the shared sidebar footer's Visited apps navigation section on an explicitly enabled response. Desktop and mobile use the same footer, so one check controls visibility across both layouts.
- Use the Console bootstrap's existing Web App frontend address to build the destination and preserve deployment base paths.

## Verification

Use the Console feature response tests to exercise both deployment settings and the sidebar browser tests to verify availability and the configured link destination.
