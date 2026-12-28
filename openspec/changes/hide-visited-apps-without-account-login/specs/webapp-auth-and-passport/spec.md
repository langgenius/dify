# Spec Delta

## ADDED Requirements

### Requirement: Offer Visited apps in the Console sidebar when Web App Account sign-in is enabled

The desktop and mobile Console sidebars SHALL offer Visited apps only when the deployment enables Web App Account sign-in. When available, the link SHALL open the personal Web App portal in a new tab using the deployment's configured Web App frontend address.

#### Scenario: Web App Account sign-in is disabled

- **GIVEN** a deployment with Web App Account sign-in disabled
- **WHEN** an authenticated Console user views the desktop sidebar or opens the mobile sidebar
- **THEN** the sidebar omits Visited apps and its dedicated navigation section

#### Scenario: Web App Account sign-in is enabled

- **GIVEN** a deployment with Web App Account sign-in enabled and a Web App frontend address with a base path
- **WHEN** an authenticated Console user activates Visited apps from the desktop or mobile sidebar
- **THEN** the personal Web App portal opens in a new tab at the configured address, preserving the base path
