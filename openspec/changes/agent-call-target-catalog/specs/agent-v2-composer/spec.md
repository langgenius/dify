## ADDED Requirements

### Requirement: Discover callable targets within the admitted Composer

The Composer SHALL list current workspace targets that its editor can use, excluding the parent Agent. Native candidates SHALL have a callable published release even when their shared draft has newer edits. External candidates SHALL have an enabled saved connection. Connection creation capability SHALL be reported separately from target visibility or edit access.

#### Scenario: A published Agent has newer unsubmitted draft changes

- **GIVEN** a caller may use a Native Agent whose published release is still active
- **WHEN** the caller opens the target picker after that Agent's draft is edited
- **THEN** the candidate remains available at its published release

### Requirement: Inspect saved references independently of discovery

Composer SHALL resolve saved identities directly and preserve their configuration. It SHALL distinguish confirmed deletion, disabled assets, missing connections, insufficient access, and unavailable reads. Search, pagination, and transient lookup failures SHALL NOT mark a saved reference deleted.

#### Scenario: A saved target does not appear on the current candidate page

- **WHEN** a candidate filter excludes one saved target
- **THEN** a separate reference lookup reports the actual scoped asset status

### Requirement: Return safe Cards bound to concrete releases

An eligible caller SHALL see only safe target metadata for the current published Native release or saved External connection revision. The edit capability SHALL reflect current permission for that target. A caller without target access SHALL receive no Card, private configuration, or credentials.

#### Scenario: An editor can use a target whose configuration they cannot edit

- **WHEN** the editor opens its details
- **THEN** the published Card is available and the edit capability is absent

### Requirement: Reauthorize runtime target resolution

Resolution SHALL check the configured target identity and the actual execution principal before selecting target facts. When a prior version is pinned, a different version SHALL NOT be substituted. Runtime errors and access denial SHALL preserve explicit unavailable or forbidden outcomes.

#### Scenario: A pinned version becomes unavailable

- **WHEN** the execution principal attempts to resolve a pinned release that can no longer be used
- **THEN** resolution reports that the pinned version is unavailable
