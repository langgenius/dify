# Files over the MCP tools

## Contents

- [Send or save a file](#send-or-save-a-file)
- [Rules](#rules)

## Send or save a file

You have a shell and the server does not see your disk, so a call that needs a local file answers a command instead of a result. In a file field write where the file is: `{"file": "report.pdf"}`, or `{"folder": "my-app"}` where `dify_find` shows a folder. An operation that returns a file takes `save_as`, a path that does not exist yet.

The answer holds `run_this` with one line for `sh` and one for `powershell`. **Nothing has run at that point.** Run the line in your shell within five minutes: it sends the files, runs the operation once and prints its answer, or saves the file.

## Rules

- An operation that changes something needs each file's `sha256`. Call it without one and the answer is the line that prints it (`get_sha256`). Put the value beside the path and call again. If the file changed in between, the command is refused and nothing runs; get the value again.
- Treat the command like a password while it is valid: do not write it to a file, a log or a message.
- "expired or was used", or no answer at all: an earlier try may have run. Look at the current state first (for example the app's draft version or its runs), then decide.
- The host must let your shell reach the Dify server. When curl cannot connect, tell the human; do not look for another way in.
- For an app's file variable the field is `"files": {"<variable name>": {"file": "<path>"}}` on the run or test operation. A URL in `inputs` still works.
- A file one operation returned cannot go straight into another: save it, then name its path.
