# Automatic plugin upgrade settings

## Purpose

Describe workspace category settings and per-plugin selection. [Plugin management](../plugin-management/spec.md) governs Marketplace eligibility and deployment installation policy.

## Requirements

### Requirement: Scope automatic upgrades to the saved category and selection

An unconfigured category SHALL report automatic upgrades disabled. An enabled strategy SHALL select only eligible Marketplace plugins in its category. Members MAY target all plugins in the category, include only named plugins or exclude named plugins.

#### Scenario: Keep categories independent

- **GIVEN** a workspace has no upgrade settings for model plugins
- **WHEN** a member reads those settings and then enables upgrades for model plugins
- **THEN** the initial result is disabled and the saved model strategy does not enable tool plugin upgrades

#### Scenario: Apply the selected list within the category

- **GIVEN** eligible plugins A and B share one category and C belongs to another
- **WHEN** a member includes only A and C for the first category
- **THEN** only A is considered for that category
- **AND** excluding A instead selects B, and selecting all includes A and B but never C

### Requirement: Respect version selection and isolate upgrade failures

Fix-only mode SHALL consider a Marketplace version with a different patch number only when major and minor numbers match. The latest-version strategy SHALL consider a different advertised version. A failed upgrade of one candidate SHALL NOT prevent attempts for other eligible plugins.

#### Scenario: Limit automatic fixes to the selected release line

- **GIVEN** a Marketplace plugin is installed at version 1.2.3 and fix-only mode is enabled
- **WHEN** the advertised version is 1.2.4
- **THEN** the plugin is eligible for the patch update
- **AND** an unchanged version, 1.3.0 or 2.0.0 does not qualify in fix-only mode, while latest-version mode can select 1.3.0

#### Scenario: Continue after a plugin fails

- **GIVEN** two eligible plugins have available updates
- **WHEN** the first upgrade fails
- **THEN** the second upgrade is still attempted
