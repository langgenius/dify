# Proposal

## Why

The Console sidebar shows Visited apps even when Web App Account sign-in is disabled. The entry sends Console users to a personal portal that depends on Account sign-in.

## What Changes

- Match Visited apps visibility in the desktop and mobile Console sidebar to the deployment's Web App Account sign-in setting.
- Limit this fix to the Console navigation entry and the configuration it reads.

## Capabilities

### Modified Capabilities

- `webapp-auth-and-passport` covers the personal Web App portal entry in the Console sidebar.

## Impact

Console users retain access to Visited apps from either sidebar when Web App Account sign-in is enabled. Disabling Account sign-in removes the link and its dedicated navigation section.
