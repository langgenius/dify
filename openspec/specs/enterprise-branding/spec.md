# Enterprise Dashboard Branding

## Purpose

Define deployment-wide branding managed in the Legacy Enterprise administration dashboard. Individual workspace Web App branding follows the [workspace lifecycle](../workspace-lifecycle/spec.md) rules.

## Requirements

### Requirement: Save a complete branding configuration

A branding update SHALL include the application title, login page logo, workspace logo and favicon together. A successful update SHALL enable branding and return the saved values. Rejected edits SHALL leave the previous saved configuration intact.

#### Scenario: EE - Save all four branding fields

- **GIVEN** an administrator has prepared a valid title, both logos and a favicon
- **WHEN** the administrator submits all four fields and reopens the settings
- **THEN** branding is enabled and all four values match the saved configuration

#### Scenario: EE - A partial update cannot replace the saved brand

- **GIVEN** the deployment has a saved brand
- **WHEN** an administrator submits an update omitting any one of the four required fields
- **THEN** the update fails as incomplete and the previously saved values remain available

### Requirement: Enforce the size of each submitted value

The dashboard service SHALL limit the UTF-8 application title to 50 bytes and each submitted Base64 image value to 100 KiB. Values exactly at the respective limit SHALL pass the size check.

#### Scenario: EE - Title validation counts encoded bytes

- **GIVEN** all image fields are valid
- **WHEN** an administrator submits a title at the 50-byte boundary and then a multibyte title exceeding that boundary
- **THEN** the first title is accepted and the second is rejected as too long even when it contains fewer than 50 characters

#### Scenario: EE - An oversized image rejects the full edit

- **GIVEN** the title and other images are valid
- **WHEN** the administrator supplies a Base64 image at the allowed size and then one exceeding it in a logo or favicon field
- **THEN** the boundary value passes and any single oversized image rejects the update without saving the other edits
