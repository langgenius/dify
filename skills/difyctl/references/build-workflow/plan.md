# Plan phase

Start only when the human has approved `spec.md`. The plan phase ends when the human approves `difyctl/<app-slug>/plan.md` and chooses how to build.

## Contents

- [How to plan](#how-to-plan)
- [Template](#template)

## How to plan

1. Turn each spec step into nodes. Use only node types `difyctl get node_type` lists. [`steps.md`](steps.md) has an example, and leads to the page of each type. Keep the app small: reshape text in one step, and add no step without need.
2. Settle every config in full:
   - LLM: model, prompt text and outputs. One decision per step.
   - If-else: conditions, and where each branch goes.
   - Tool: the `step` from `difyctl describe tool --provider <provider> --name <tool>`, and a value for every required input. Never guess one.
   - Agent: its prompt, model, tools, knowledge bases, skills and files. Read [agent.md](agent.md).
   - [Human input](steps/human-input.md): who gets it, the form, the timeout, and where each action and `__timeout` goes.
   - Code: first look for a step that does the job in [`steps/logic.md`](steps/logic.md). If none does, write the code itself, and why no other step can do it. The human approves that reason with the plan.
   - Variable references, written as `{{#node_id.var#}}`.
     A standalone Agent has no nodes: settle its settings in place of the node table, and skip step 3.
3. Draw the node-level Mermaid graph with real node ids, every edge, and a label on every branch.
4. Cut the build into slices. Each is small, connected, and runs on its own. Slice 1 is the skeleton: start → end (Chatflow: start → answer; set the starter `llm` node's model or remove it and rewrite `answer`) with the final inputs and outputs. When an output comes from a branch, include that branching and one of its branches.
5. Map the tests: a `difyctl test node <mode>` call for each tricky node, and a full draft run (`difyctl test console_app <mode>`) at the end of each slice.
6. Check coverage. Every requirement maps to a node and a test. Every resource is confirmed, and each chosen plugin is installed and configured. `configured: true` does not prove the key works: test its exact action in the first slice that has it. An open resource blocks approval.
7. Ask the human to review the plan, and to choose how to build:
   - you build it alone; or
   - one fresh subagent per slice, one after another, given the slice text, the file paths and the `app_id`. A reviewer subagent checks each slice. Never run two on one app at once: each import replaces the whole draft.

## Template

Copy this into `plan.md` and fill it in.

````markdown
# <App name>: plan

App: <name>. Kind: <Workflow, Chatflow or Agent>. `app_id`: <filled in at build>. Spec: spec.md.

## Node graph

```mermaid
flowchart LR
  start --> classify
  classify -- order --> order_llm --> answer
  classify -- other --> answer
```

## Node table

| Id        | Type | Version | Title       | Config                                               | Inputs used       | Outputs | Covers |
| --------- | ---- | ------- | ----------- | ---------------------------------------------------- | ----------------- | ------- | ------ |
| order_llm | llm  | 1       | Order reply | model: <provider>/<model>; system prompt: "<prompt>" | `{{#sys.query#}}` | text    | R1     |

## Slices

- [ ] Slice 2: add `classify`, `order_llm`. Covers R1. Node tests: `order_llm` with query "Où est ma commande ?". Full run: A1. Runs: <run ids>

## Test map

- A1: `test console_app advanced_chat`, query "Où est ma commande ?", judged.

## Changes during build

- <what changed>: <why>. Cost if wrong: <cost>. Approved: <when>.
````
