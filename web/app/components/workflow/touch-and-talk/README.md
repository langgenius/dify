# Touch and Talk POC

Open an editable Workflow or Chatflow in Studio. Choose the **Voice input** microphone in the left toolbar, then hold on the canvas until the microphone is ready. Speak and release to start generation. Valid operations update the draft as they arrive. The viewport follows new nodes and connections at the current zoom. Escape stops further edits. Use Undo to reverse changes already applied. A short click opens text input at the same point.

The toolbar entry appears only when the workspace has a default speech-to-text model. Use HTTPS or localhost for the microphone. Configure a chat model with tool calling. The chat model also backs newly created LLM nodes. A tool must already be installed, and running it requires its usual workspace authorization.

If the model needs clarification, the panel shows your request and its question. Type a separate reply and press Enter (Shift+Enter for a line break), or select Voice input, speak and stop recording to send. Each reply uses the original touch point and a fresh canvas snapshot. Only the first exchange and five latest follow-ups are sent back. Cancelling or finishing clears this interaction.

If an operation fails, inspect the diagnostic at the touch point. **Stop** keeps earlier edits and discards pending operations. **Send error to agent for repair** includes the displayed diagnostic in a new request with the original instruction, clarification history and a fresh snapshot. Raw exceptions are not replayed.

## Try it

Ask “Which chat models can I use here?” or “Switch this node to the Pro model in my workspace.” The agent can look up active, non-deprecated chat models by provider or name. New nodes use the workspace default unless you ask for another model. Editing a prompt or temperature alone keeps the current model.

With a Start node named `Start` and a text input named `question`, try:

> Add a Tavily search here. Connect Start to it and use Start.question as its query. Pass the search text to an LLM that summarizes the results with structured fields summary (string) and confidence (number).

Hold directly on a node to edit it, for example “Change this prompt to answer in Chinese and lower the temperature to 0.2.” On empty canvas, a single selected node provides the fallback for “this node”. The workspace model receives a limited excerpt of the focused node's settings, which may include prompts or code. Object settings merge by key; lists are replaced as a whole.

Or use separate requests: “Move Search here”, “Move Summary 400 pixels to the right of Search”, or “Connect Search to Summary”. A connection alone adds an edge. To pass data, specify the source output when requesting the destination node.

From a Workflow start placeholder, try: “Add user input query. Refine it with an LLM, search Tavily with the refined query, use Python to rank the returned articles by Shannon entropy of their content and output only the top three.”

Missing tools are placed using their marketplace declarations. After the edit, verify the publisher and version and choose **Install**, or dismiss the dialog and keep editing. Installation requires workspace permission and runs as a separate workspace task. It never replays the instruction. Installation alone is also supported. Undoing a graph edit does not remove the integration. Configure any required credentials separately in Dify.

## Scope and lifetime

Visible candidates are ordered by Euclidean distance from the touch to their bounds in canvas coordinates. A touched child precedes its container. Large canvases include the nearest five summaries in the first model turn. Proximity helps resolve references like “the search near here”; explicit targets take priority. Nearby nodes do not share extra settings.

“Disconnect” keeps the nodes. Deleting a node removes its incident edges. Removing a container includes its children. Start and container entry points cannot be deleted individually. If a surviving node still references a deleted output, deletion waits for the reference to be removed.

To map a list, create an iteration with `iterator_selector` and an `output_selector` referencing a child. Set `parent` on each child, connect `<parent>.start` to its first step and bind `item` or `index` from the parent. Downstream nodes consume `output` on the iteration. Child `dx` and `dy` are local coordinates. Without offsets, touching inside an existing container places the child at that point.

- Each generation starts a synchronous tool-calling loop using the workspace model on the current request greenlet. `/canvas.json` contains the touch location, available types, node summaries, container membership, branch handles and links. `/dsl.md` contains the operation rules based on `skills/difyctl/references/build-workflow/dsl.md`. Only `/scratch/` is writable (8 files, 16 KiB combined). These virtual files never touch disk and are cleared when the run exits. Clarification messages stay in the open panel and are appended after the stable prompt prefix described in the Touch and Talk spec.
- The model calls `emit_operation` once per edit. The editor applies the new operations from each cumulative frame and retains the resulting node IDs for later calls. Bindings that need a pending connection wait for it. `final_result` finishes without replaying changes.
- A generation can propose up to 64 operations across individual calls and batches. On large canvases, the editor keeps up to 150 nodes and 500 links in the model context. It prioritizes the focus and nearest nodes, reserves a third of the node budget for containers, variable sources and direct neighbors, then fills unused slots by distance. Links to omitted nodes are excluded. The full draft remains available for validation and undo.
- Creation follows the current Workflow or Chatflow catalog. Native settings can be supplied on creation or changed on existing nodes. Unspecified settings use editor defaults or retain existing values. Some nodes still need workspace resources, credentials or manual configuration before execution.
- Use named branch handles to connect or disconnect individual paths. Containers get their own entry node. For example, ask to classify the Start query before refinement, fail on malicious input and otherwise preserve the original chain. Explicit failure creates a Python node that raises an error when reached. Model classification is probabilistic.
- Each valid batch uses the normal history, draft and collaboration flows. Placement avoids occupied space and preserves the rest of the canvas. Generation never runs the workflow.
