# App log deletion coverage gaps

The following scenarios still need verification.

| Scenario                                               | Status  | Note                                                                                                                                          |
| ------------------------------------------------------ | ------- | --------------------------------------------------------------------------------------------------------------------------------------------- |
| A conversation started long ago but has newer messages | partial | Tests verify the skip count and the surviving conversation. They do not check every message in it.                                            |
| Delete a chatflow conversation with an exclusive run   | partial | Tests verify deletion of the conversation, feedback and linked run. They do not check all messages and node executions for that conversation. |
| Reuse an upload in two finished runs                   | partial | Tests verify the later run and its inputs survive file reclamation. They do not exercise preview or download from its log.                    |
