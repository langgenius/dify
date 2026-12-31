# Coverage gaps: enterprise-license

These scenarios have no linked tests in this repository. Each row identifies the behavior that still needs verification.

| Scenario                                                  | Status   | Note                                                                                           |
| --------------------------------------------------------- | -------- | ---------------------------------------------------------------------------------------------- |
| EE - Activate or renew by the configured method           | untested | Check first activation and renewal in both modes against the displayed term and limits.        |
| EE - Reject an update through the wrong activation method | untested | Exercise each mode with the other method and compare the license before and after.             |
| EE - Reject a license issued for another cluster          | untested | Check cluster mismatch handling and preservation of the current license.                       |
| EE - Filling the last slot preserves ordinary navigation  | untested | Compare admission of the last slot and the next request with dashboard navigation at equality. |
| EE - Exceeding either limit restricts the dashboard       | untested | Verify the restricted menu for each quota independently.                                       |
| EE - Recover after all excess usage is resolved           | untested | Check partial relief and restoration after the second limit is satisfied.                      |
| EE - Unbounded resources do not cause an excess           | untested | Check zero and unlimited quotas with nonzero usage.                                            |
