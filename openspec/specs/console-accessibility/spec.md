# Keyboard Navigation and Accessible App Access Points

## Purpose

Define keyboard journeys and the scope of automated WCAG Level A and AA checks. Automated checks detect a subset of accessibility issues. Manual review covers reading order, meaningful announcements and the usability of complete journeys.

## Requirements

### Requirement: Use the console with a keyboard

A keyboard user SHALL be able to sign in, bypass repeated navigation and dismiss menus without losing the point of interaction.

#### Scenario: Enter the console by keyboard

- **GIVEN** the sign-in form is ready
- **WHEN** a visitor follows the tab order, enters valid credentials and submits using only the keyboard
- **THEN** the console home opens

#### Scenario: Skip the navigation

- **GIVEN** the console home has loaded
- **WHEN** the member focuses and activates the skip link
- **THEN** the next Tab moves into the main content

#### Scenario: Dismiss the account menu

- **GIVEN** a keyboard user opens the account menu
- **WHEN** the user dismisses it
- **THEN** focus returns to the account menu trigger

#### Scenario: Dismiss the create app menu

- **GIVEN** a keyboard user opens the create app menu
- **WHEN** the user dismisses it
- **THEN** focus returns to the create app trigger

### Requirement: Check entry pages and access points in their active state

The sign-in page, main console pages and app access points SHALL expose no automatically detectable WCAG Level A or AA violations in the specified states. Reviewers SHALL also be able to complete the key interactions with a keyboard and screen reader.

#### Scenario: Sign-in checks

- **GIVEN** the visitor is signed out
- **WHEN** the sign-in form is ready
- **THEN** the page has no automatically detectable Level A or AA violations

#### Scenario: Main page checks

- **GIVEN** a member can access Home, Studio, Agents, Knowledge and Integrations
- **WHEN** each main page is ready
- **THEN** each has no automatically detectable Level A or AA violations

#### Scenario: Unpublished app access points

- **GIVEN** a workflow, chatflow, chatbot or text generation app has yet to be published
- **WHEN** the member opens its access point page
- **THEN** the ready page has no automatically detectable Level A or AA violations

#### Scenario: Published workflow access point

- **GIVEN** a runnable workflow has been published
- **WHEN** the member opens its access point page
- **THEN** the ready page has no automatically detectable Level A or AA violations

#### Scenario: Open access point dialogs

- **GIVEN** the member is viewing a published workflow access point
- **WHEN** the member opens the API Key or MCP configuration dialog
- **THEN** each open dialog has no automatically detectable Level A or AA violations

#### Scenario: Keep key management focus in the active dialog

- **GIVEN** a published workflow has a key and the member opens its key list
- **WHEN** the member creates a key and opens and confirms deletion
- **THEN** focus stays in the active creation or deletion dialog during each operation and returns to the creation control after deletion

#### Scenario: Review access points with assistive technology

- **GIVEN** a reviewer uses a screen reader and keyboard on unpublished and published access points
- **WHEN** the reviewer navigates publication controls and opens and closes available settings
- **THEN** the reviewer can identify the publication state and control names, follow a logical reading order and return to the invoking control
