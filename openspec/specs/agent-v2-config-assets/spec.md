# Agent V2 Configuration Assets

## Purpose

Define how the Dify API associates configured files and Skill packages with an Agent configuration. These assets are distinct from sandbox working-directory files. See [Skills](../agent-v2-skills/spec.md) for package validation and runtime selection, and [Agent Stub](../agent-v2-agent-stub/spec.md) for sandbox-initiated access.

## Requirements

### Requirement: Resolve Assets Within the Requested Configuration

The system SHALL resolve asset access against the requested Agent and configuration in the caller's workspace. A personal Build Draft SHALL only resolve for its owner. Authorized Console mutations MAY update an editable draft but SHALL NOT change a published snapshot. A draft attachment SHALL NOT accept a file source from another workspace.

#### Scenario: Attach a file to a historical snapshot

- **WHEN** an editor attempts to attach a file to a published historical configuration
- **THEN** the write is rejected and the snapshot remains unchanged

### Requirement: Preserve File Attachments When Composer Omits Them

An applicable Composer draft save that omits its file list SHALL preserve the latest saved file attachments. An explicit file list SHALL replace the list, including clearing it when explicitly empty.

#### Scenario: Save a prompt after another operation attaches a file

- **GIVEN** a file was attached after the editor loaded the draft
- **WHEN** the editor saves the prompt without supplying the file list
- **THEN** the newly attached file remains in the saved configuration

### Requirement: Apply a File Upload Batch Atomically

A Console batch of file attachments SHALL merge by name with the current draft attachments. The last item with a given name in the batch SHALL win. If any item fails validation, none of the batch's attachment changes SHALL be committed.

#### Scenario: One file in a batch cannot be attached

- **GIVEN** a batch contains both a valid upload and an unavailable upload reference
- **WHEN** the editor submits the batch
- **THEN** neither file changes the draft's attachments

### Requirement: Expose Missing References Without Serving Missing Content

The asset manifest SHALL retain references marked missing so editors can identify assets that need repair. The system SHALL reject downloads of those missing assets rather than serve substitute content.

#### Scenario: Inspect a draft imported without its file payload

- **GIVEN** an Agent draft has a configured file marked missing
- **WHEN** its manifest is read and a download is requested for that file
- **THEN** the manifest identifies the missing reference and the download fails

## Verification References

- [Agent configuration tests](../../../api/tests/unit_tests/services/agent/test_config_service.py) cover scope, missing assets, and atomic batches.
- [Composer file tests](../../../api/tests/unit_tests/services/agent/test_composer_config_files.py) cover omitted versus explicit file lists and concurrent attachment changes.
