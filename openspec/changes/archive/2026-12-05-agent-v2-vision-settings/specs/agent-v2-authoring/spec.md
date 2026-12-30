## ADDED Requirements

### Requirement: Model-aware image upload settings

When image uploads are enabled in Agent V2 Chat Features, the system SHALL indicate when the configured model is known not to support vision. For a vision-capable model, the system SHALL expose high and low image resolution choices and preserve the selected resolution across reopening and loading the saved configuration. This configuration SHALL retain other attachment settings and SHALL remain read-only while viewing a read-only configuration.

#### Scenario: Configure a vision-capable model

- **GIVEN** image uploads are enabled and the configured model supports vision
- **WHEN** the author changes image resolution and reopens the saved configuration
- **THEN** the selected resolution is restored and other attachment settings are preserved

#### Scenario: Switch away from an incompatible model

- **GIVEN** image uploads are enabled and the configured model is known not to support vision
- **WHEN** the author opens Chat Features
- **THEN** an image-specific compatibility advisory is displayed without disabling generic uploads
- **WHEN** the author switches to a vision-capable model
- **THEN** the advisory is replaced with resolution choices

#### Scenario: Unavailable model metadata

- **WHEN** image uploads are enabled but the configured model's metadata is unavailable
- **THEN** the system does not claim that the model lacks vision support

#### Scenario: Document-only uploads

- **WHEN** only document uploads are enabled
- **THEN** generic file uploads remain available without image compatibility warnings or resolution controls

#### Scenario: Workspace default model

- **GIVEN** the Agent has no explicit model and image uploads are enabled
- **WHEN** a workspace default model is available
- **THEN** image settings reflect that model's vision capability

#### Scenario: Read-only image configuration

- **WHEN** an author views a read-only configuration with a saved image resolution
- **THEN** that resolution is displayed without allowing changes to the editable draft

#### Scenario: Unset image resolution

- **WHEN** image uploads are enabled for a vision-capable model without a saved resolution
- **THEN** the control displays the low resolution used by the preview default
