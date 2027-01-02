# Coverage gaps: enterprise-admin-api-keys

These scenarios have no linked tests in this repository. Each row identifies the behavior that still needs verification.

| Scenario                                              | Status   | Note                                                                         |
| ----------------------------------------------------- | -------- | ---------------------------------------------------------------------------- |
| EE - Create a distinct key and reject duplicate names | untested | Verify list membership after successful, duplicate and empty-name requests.  |
| EE - Revocation prevents later calls                  | untested | Check the next authorized operation and the response to a repeated deletion. |
| EE - A successful call advances the last-use time     | untested | Correlate successful use with the refreshed key listing.                     |
| EE - A failure to record use prevents the operation   | untested | Check the target state on tracking failure and after retry.                  |
| EE - Missing and invalid credentials grant no access  | untested | Check each invalid credential form against the same protected operation.     |
