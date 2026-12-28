# Agent V2 Skills

## Purpose

Define how an Agent accepts Skill archives, selects directly attached and workspace-bound Skills, and makes their content available during a run. This does not define the workspace Skill editor, version history, or import and export. See [Lifecycle](../agent-v2-lifecycle/spec.md) for applying or discarding a personal Build Draft.

## Requirements

### Requirement: Validate Skill Archives Before Attaching Them

An attached `.zip` or `.skill` archive SHALL contain a valid `SKILL.md` with a nonempty description and a name formed from lowercase letters and digits with optional hyphen separators. The system SHALL reject corrupt archives, unsafe paths, and archives exceeding the applicable package limits. A rejected package SHALL NOT replace an existing draft Skill.

#### Scenario: Replace a Skill with an invalid archive

- **GIVEN** an editable Agent draft already contains a valid Skill
- **WHEN** a replacement package fails validation
- **THEN** the draft still contains its previous Skill

### Requirement: Normalize a Wrapped Skill Package

The system SHALL select the shallowest `SKILL.md` as the Skill entry point and store the retained files relative to that entry's directory. When exactly one `SKILL.md` exists one directory below the archive root and is the selected entry, files outside its directory SHALL be omitted.

#### Scenario: Upload a single Skill folder with a separate archive note

- **GIVEN** the only `SKILL.md` is inside a top-level Skill folder and a separate note is at the archive root
- **WHEN** the valid package is attached to an Agent draft
- **THEN** the normalized package contains root-level `SKILL.md` and the folder's bundled files, but not the separate note

### Requirement: Publish Workspace Skill Membership Separately From Skill Content

Runs, configuration manifests, Skill inspection and downloads SHALL use the workspace Skill bindings of the selected Agent configuration. A published snapshot SHALL use its own bindings, including when a newer snapshot is active. Shared Draft and personal Build Draft runs SHALL use the Agent's draft bindings. Each bound Skill SHALL resolve to its latest published version. Unpublished edits to a Skill SHALL NOT replace its published content at runtime.

#### Scenario: Use an earlier snapshot after publishing different bindings

- **GIVEN** snapshot A binds a workspace Skill and the active snapshot B replaces it with a different Skill
- **WHEN** an Agent conversation or Workflow node runs with A
- **THEN** its configuration offers the Skill bound to A
- **AND** the manifest, inspection and downloads for A exclude the Skill bound only to B

#### Scenario: Use draft bindings before publishing

- **GIVEN** the Agent's draft bindings differ from its published bindings
- **WHEN** an editor runs the Shared Draft or their personal Build Draft
- **THEN** the run and its configuration assets use the draft bindings
- **AND** the published Agent keeps its published bindings

#### Scenario: Publish a new version of an already bound Skill

- **GIVEN** the active Agent publication includes a workspace Skill binding
- **WHEN** a newer version of that Skill is published without republishing the Agent
- **THEN** a fresh resolution of that published binding selects the new published Skill version

### Requirement: Prefer Directly Attached Skills by Name

When assembling the run's Skill list, the system SHALL exclude unavailable directly attached entries and prefer an available directly attached Skill over a workspace Skill with the same name. The model SHALL NOT be offered two configured entries under that name.

#### Scenario: A workspace Skill collides with an attached Skill

- **GIVEN** an available attached Skill and a workspace-bound Skill both have the same name
- **WHEN** the run's Skill list is assembled
- **THEN** the name appears once and resolves to the attached Skill

### Requirement: Eagerly Load Mentioned Skills During Configuration Initialization

On first initialization of the runtime configuration, the backend SHALL pull the configured Skills referenced by the prompt and make their instructions available before model execution. A failed eager pull SHALL fail initialization and SHALL NOT mark it complete. Restoring already initialized configuration state SHALL NOT repeat the eager pulls solely because a new run starts.

#### Scenario: A mentioned Skill cannot be pulled

- **WHEN** the eager pull fails during configuration initialization
- **THEN** the run fails before invoking the model and a later run restoring that incomplete state can attempt initialization again

### Requirement: Read Configured Skills on Demand

When the runtime configuration includes Skills, the backend SHALL offer a way for the model to read one by name. A successful read SHALL return the full `SKILL.md` and extract the bundled files beside it in the sandbox. Unknown names SHALL return an observation without pulling an archive; handled pull failures SHALL be returned to the model as observations, not as Skill content.

#### Scenario: Read a configured Skill not mentioned in the prompt

- **GIVEN** a Skill with bundled files is configured but was not mentioned in the prompt
- **WHEN** the model requests the Skill by name
- **THEN** the model receives the full instructions and the bundled files are available in the sandbox

## Verification References

- [Skill package tests](../../../api/tests/unit_tests/services/agent/test_skill_package_service.py) and [Agent configuration tests](../../../api/tests/unit_tests/services/agent/test_config_service.py) cover package normalization and rejection without replacing the draft.
- [Workspace Skill service tests](../../../api/tests/unit_tests/services/test_skill_management_service.py) cover runtime selection and publication of Agent bindings.
- [Runtime configuration tests](../../../dify-agent/tests/local/dify_agent/layers/config/test_layer.py) cover eager pulls and on-demand reads.
