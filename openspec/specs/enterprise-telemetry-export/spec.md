# Enterprise OpenTelemetry Export Settings

## Purpose

Define the Legacy Enterprise administration dashboard settings for exporting metrics, traces and logs. [Tracing delivery](../tracing-delivery/spec.md) governs application trace routing.

## Requirements

### Requirement: Preserve masked values only for their existing fields

The dashboard SHALL mask saved header values and the TLS client private key on read. Returning the mask for an existing value SHALL preserve it. Supplying a replacement SHALL update it. A masked placeholder SHALL NOT become the value of a new header.

#### Scenario: EE - Read and resave an endpoint without changing its secrets

- **GIVEN** an endpoint uses custom headers and a client private key
- **WHEN** an administrator opens its settings and saves unrelated edits with the returned masks
- **THEN** the saved secrets are not disclosed and the endpoint continues to authenticate with the original values

#### Scenario: EE - New masked headers and omitted existing headers are distinct

- **GIVEN** the endpoint has two existing headers
- **WHEN** an administrator omits one header, changes the other to a real replacement and adds a new header using only a masked placeholder
- **THEN** the omitted header is removed, the changed header uses its replacement and the new masked header is absent

### Requirement: Enable endpoints and switch from separate signals to a unified destination

Enabling export SHALL require a nonempty destination address. Switching to unified configuration SHALL resolve unchanged masked fields using the metrics endpoint, then apply the resulting configuration to metrics, traces and logs.

#### Scenario: EE - An empty address prevents enabling export

- **GIVEN** a signal has no endpoint address
- **WHEN** the administrator attempts to enable that signal
- **THEN** the change is rejected and the signal remains disabled
- **AND** a valid configured address permits enabling it

#### Scenario: EE - Unified export uses the metrics credentials for all signals

- **GIVEN** metrics, traces and logs have separate configurations with different credentials
- **WHEN** the administrator switches to unified export and saves the unchanged masked values populated from metrics
- **THEN** all three signals use the unified destination and the metrics credentials, including its client private key
- **AND** previous trace or log credentials no longer apply to their individual signals
