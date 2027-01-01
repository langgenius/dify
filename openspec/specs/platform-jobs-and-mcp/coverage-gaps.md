# Coverage gaps: platform-jobs-and-mcp

These scenarios have no linked test in this repository. The notes identify the missing assertions.

| Scenario                                       | Status   | Note                                                              |
| ---------------------------------------------- | -------- | ----------------------------------------------------------------- |
| A bounded wait expires                         | untested | Wait twice across an unfinished execution.                        |
| An answerable form pauses a run                | untested | Submit one choice and follow the original job to completion.      |
| A human must respond elsewhere                 | untested | Compare two callers with different form eligibility.              |
| Stop an active job                             | untested | Check the immediate acknowledgement and eventual terminal status. |
| Continue a completed chat                      | untested | Compare chat and one-shot workflow results.                       |
| Change the app or caller                       | untested | Try both operations with each dimension changed independently.    |
| Initialize and list tools                      | untested | Check tool discovery and absence of business operations.          |
| Discover available operations                  | untested | Compare both complete result sets against permitted operations.   |
| A client lacks authority                       | untested | Compare a missing identity with a valid but insufficient one.     |
| Distinguish tool failure from protocol failure | untested | Inspect the protocol error and the operation error independently. |
| Follow a run from MCP                          | untested | Follow a run through pause, response and final output.            |
