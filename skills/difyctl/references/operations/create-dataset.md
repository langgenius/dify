# create dataset

Make a knowledge base only when the plan says so, at the start of the build. In the plan it counts as confirmed once the human agreed to its text and technique. It belongs to the workspace, not to one app.

## Contents

- [Commands](#commands)
- [Which technique](#which-technique)

## Commands

```bash
difyctl create dataset --name "<name>" --indexing-technique <economy or high_quality> --json
difyctl create dataset_document --dataset-id <id> --name <name>.txt --text "<text>" --json
difyctl get dataset_document --dataset-id <id> --json
```

Indexing goes on in the background: wait until the document's `display_status` is `available`. Then `difyctl get dataset --query <name> --for-workflow` has its `node_data`.

## Which technique

Ask the human.

- `high_quality` finds text by meaning. It needs a default embedding model in the workspace, also when you name a model yourself; without one the server answers `Default model not found`. Only a person sets it, in Dify. `difyctl describe default_model --model-type text-embedding` shows it.
- `economy` finds text by keywords and needs no model. It can miss words that are in the text, and the step still says `succeeded` with an empty `result`: test it with several wordings. A whole message as the search text often finds nothing: search for a few words that stand in the documents instead, or offer the human `high_quality`.
