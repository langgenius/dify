# Coverage gaps for Cloud Feature and Education Entitlements

These scenarios have no linked test in this repository. The notes describe what to verify when linking existing checks or adding coverage.

| Scenario                                                    | Status   | Note                                                                                      |
| ----------------------------------------------------------- | -------- | ----------------------------------------------------------------------------------------- |
| An ineligible applicant cannot activate the discount        | untested | Check the eligibility result and absence of an activation credential.                     |
| An active education identity applies to annual Professional | untested | Compare eligibility at checkout for the same verified account across plans and intervals. |
| Opening checkout does not claim a discount                  | untested | Leave checkout incomplete and inspect eligibility from another workspace.                 |
| Completed redemption follows the account                    | untested | Observe identity status and redemption separately across the two workspaces.              |
| Reverification renews eligibility                           | untested | Compare expired and newly verified states after a previous redemption.                    |
| A Sandbox plan excludes both plugin features                | untested | Check both capability flags against the same plan result.                                 |
| Member permissions still apply after a paid upgrade         | untested | Compare workspace capability flags and individual authorization decisions.                |
| Enabled features distinguish Sandbox from paid plans        | untested | Compare availability and upgrade options for both features across the transition.         |
| Turning off a feature removes its upgrade offer             | untested | Disable each feature independently and compare both plan types.                           |
