# Design

## Context

The Agent composer owns editable configuration. The shared feature panel owns its transient feature state and already synchronizes changes through the Agent panel's conversion callback. Historic and build snapshots are displayed read-only.

## Goals / Non-Goals

Expose known image incompatibility and persist image detail in the existing configuration. Generic documents, audio, video and on-demand media tools keep their current behavior. Model execution and automatic capability-based disabling are outside this change.

## Decisions

### Keep model awareness in Agent V2

Add an optional file-upload extension slot to the shared panel and supply a feature-owned AgentVisionSettings component. Existing legacy/workflow consumers have no extension and keep the same rendering. At the roster owner, use the editable model or the displayed read-only snapshot's model.

### Resolve capabilities without guessing

Use the existing generated model-catalog contract and workspace default-model contract. Their inputs are constant model types; selected identity is used only for lookup. Only a matched catalog model can establish incompatibility. Missing entries, pending requests and failed metadata fetches leave capability unknown.

### Preserve configuration ownership

Resolution changes update only image.detail in the existing Features store, then invoke the existing Agent conversion callback. Preserve image limits and all other upload fields. Read-only controls and the mutation guard protect the editable draft. No migration is required.

### Verify at the configuration boundary

Use Chromium Browser Mode with the real panel, composer, Dify UI and schema-validated fake model API. Cover model switching, resolution saving/reopening/reloading, unknown metadata, document-only uploads, defaults and read-only snapshots. These scenarios need no model execution or backend services. They are expressed as Markdown acceptance cases and exercised in the browser regression, rather than adding unbound Cucumber steps. Run existing panel suites for draft synchronization and compatibility, plus scoped static and OpenSpec validation.

## Risks / Trade-offs

The advisory is intentionally non-blocking because generic attachments and on-demand media tools remain useful independently of the model. Existing translations are reused. Match adjacent cards' spacing, including their bottom margin, as requested on the earlier PR.

When image detail is absent, display Low to match the existing preview file-upload default; explicit saved values take precedence.
