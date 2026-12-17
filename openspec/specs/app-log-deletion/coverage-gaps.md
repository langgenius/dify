# App log deletion coverage gaps

The tests linked to these scenarios verify part of the outcome. The remaining checks are listed below.

| Scenario                                               | Status  | Note                                                                                                                                          |
| ------------------------------------------------------ | ------- | --------------------------------------------------------------------------------------------------------------------------------------------- |
| A conversation started long ago but has newer messages | partial | Tests verify the skip count and the surviving conversation. They do not check every message in it.                                            |
| A timeout is distinguishable from an empty period      | partial | Tests check null counts on timeout and verify that a successful preview creates no task. They do not check both together through the API.     |
| Delete a chatflow conversation with an exclusive run   | partial | Tests verify deletion of the conversation, feedback and linked run. They do not check all messages and node executions for that conversation. |
| Reuse an upload in two finished runs                   | partial | Tests verify the later run and its inputs survive file reclamation. They do not exercise preview or download from its log.                    |
| Log deletion fails partway through                     | partial | Tests verify committed counts and failure details separately. They do not check both in a single conversation task history response.          |
