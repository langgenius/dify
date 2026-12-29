# Build over the MCP tools

## Contents

- [Read a command as an operation](#read-a-command-as-an-operation)
- [Check and import a folder](#check-and-import-a-folder)

## Read a command as an operation

The build pages write difyctl commands. Here each command is one operation:

- A command's words are the operation's id and its flags are the input: `difyctl get console_app version --app-id <app_id>` is operation `get.console_app.version` with input `{"app_id": "<app_id>"}`. Call it with the tool `dify_find` names for it.
- Pass `workspace_id` wherever an operation takes it. difyctl fills it in for you; these tools do not.
- A local path goes into the file field as [files.md](files.md) says. An app's file variable goes under `files`, not `inputs`.
- `--into <folder>` is `save_as` with a zip path that does not exist yet. Put the zip in `tmp/` and unpack it into the new folder yourself.
- Runs and tests have the same names on both sides: `difyctl test console_app workflow` is `test.console_app.workflow`. Each answers a job (see Runs in `mcp.md`), except a test of one node, which answers its result.

## Check and import a folder

- To check a folder, pass `{"folder": "<path>"}` and run the answer's command.
- To import a folder, start the same way with `{"folder": "<path>"}`. The first answer has a line under `get_sha256` that zips it and prints two lines: the path of the zip (`folder_zip`) and its `sha256`. Call again with `{"folder_zip": "<path>", "sha256": "<value>"}`; this time run the command in `run_this`. Do both again after every edit, and at the end delete each zip with the temporary folder it was made in.
