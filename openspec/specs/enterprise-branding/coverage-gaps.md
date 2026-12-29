# Coverage gaps: enterprise-branding

These scenarios have no linked tests in this repository. Each row identifies the behavior that still needs verification.

| Scenario                                             | Status   | Note                                                                                    |
| ---------------------------------------------------- | -------- | --------------------------------------------------------------------------------------- |
| EE - Save all four branding fields                   | untested | Verify the enabled state and independent readback of every field.                       |
| EE - A partial update cannot replace the saved brand | untested | Omit each field separately and reload the deployment settings.                          |
| EE - Title validation counts encoded bytes           | untested | Compare an exact byte-length title with a shorter multibyte string exceeding the limit. |
| EE - An oversized image rejects the full edit        | untested | Check the encoded size boundary independently for both logos and the favicon.           |
