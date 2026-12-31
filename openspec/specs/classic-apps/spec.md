# Classic app configuration and execution

## Purpose

Define publication for basic chatbots, text generation apps and legacy Agent Chat apps, and the behavior of their chat runs. [Agent V2 lifecycle](../agent-v2-lifecycle/spec.md) and [workflow authoring](../workflow-authoring/spec.md) govern separate editors.

## Requirements

### Requirement: Apply defaults and validate the selected app mode

Publishing SHALL validate model, prompt and feature settings for the app's own mode. Omitted options SHALL receive the corresponding feature defaults. An invalid configuration SHALL leave the active configuration unchanged.

#### Scenario: Apply feature defaults in each classic editor

- **GIVEN** a member prepares valid configurations for a basic chatbot, a text generation app and a legacy Agent Chat app
- **WHEN** the member publishes them without opening text for chat, More Like This for text generation or Agent mode settings for Agent Chat
- **THEN** the chatbot has an empty opening statement, More Like This is disabled and Agent mode defaults to disabled with no tools

#### Scenario: Reject invalid legacy Agent settings

- **GIVEN** a legacy Agent Chat app already has a working configuration
- **WHEN** an editor enables Agent mode with an unsupported planning strategy
- **THEN** Studio reports a validation error and retains the previous configuration

### Requirement: Publish configuration and knowledge base associations together

Publishing SHALL make the validated configuration and its knowledge base associations effective together. Saving a masked tool parameter unchanged on the same configured legacy Agent tool SHALL preserve its underlying value.

#### Scenario: Change the selected knowledge base

- **GIVEN** a basic chatbot uses knowledge base A
- **WHEN** an editor successfully publishes a new prompt selecting B instead
- **THEN** the active prompt changes and the app is associated with B instead of A
- **AND** if updating the associations fails, both the prior prompt and association with A remain in effect

#### Scenario: Preserve an unchanged secret on a configured tool

- **GIVEN** a legacy Agent uses a tool whose saved secret parameter appears masked in Studio
- **WHEN** a member changes only the prompt and submits the same tool with its displayed mask
- **THEN** the tool retains its original secret and the new prompt takes effect

### Requirement: Isolate chat preview settings and direct replies

Only a debugger run SHALL accept a temporary basic chat model configuration. Input moderation SHALL precede annotation matching. A blocking moderation result or matching annotation SHALL supply the reply directly without invoking the chat model for an answer.

#### Scenario: Use a model override only in preview

- **GIVEN** a chatbot is published with model A and an editor selects valid model B for a debug request
- **WHEN** the editor previews a question and then a normal user asks the same question
- **THEN** preview uses B and ordinary chat still uses A
- **AND** an ordinary chat request that supplies the override is rejected

#### Scenario: Resolve moderation before annotation matching

- **GIVEN** a basic chatbot has an annotation for a question also blocked by an input rule
- **WHEN** the user submits that question
- **THEN** the user gets the moderation reply without a generated answer
- **AND** when the question is permitted and matches the annotation, the user receives the annotated answer directly

### Requirement: Moderate chat inputs before external token counting

Basic chatbots and legacy Agent Chat SHALL apply input moderation before sending the current turn to a model provider for token counting.

#### Scenario: Keep blocked turns out of token counts

- **GIVEN** a conversation with history and provider-based token counting
- **WHEN** input moderation blocks the current turn
- **THEN** the user receives the moderation reply without the provider receiving the turn for token counting

#### Scenario: Count the moderated question

- **GIVEN** a conversation with history and provider-based token counting
- **WHEN** input moderation replaces the question and generation proceeds
- **THEN** the history budget accounts for the replacement and the provider never receives the original question for token counting

### Requirement: Select a supported legacy Agent strategy

Legacy Agent Chat SHALL use function calling when its model advertises single or multiple tool calls. For a chain-of-thought strategy without this capability, it SHALL select the matching chat or completion mode and reject other model modes.

#### Scenario: Prefer the advertised tool calling capability

- **GIVEN** a legacy Agent is configured for chain-of-thought reasoning and its model supports tool calls
- **WHEN** the Agent handles a task requiring a tool
- **THEN** it uses the model's function calling capability

#### Scenario: Reject an unknown reasoning mode

- **GIVEN** a legacy Agent uses chain-of-thought reasoning and its model lacks tool calling
- **WHEN** the model declares a mode other than chat or completion
- **THEN** execution reports an invalid model mode
