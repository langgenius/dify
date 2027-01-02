# Coverage gaps: human-input-classic-forms

These scenarios have no linked tests in this repository. Each row identifies the behavior that still needs verification.

| Scenario                                                               | Status   | Note                                                                                                        |
| ---------------------------------------------------------------------- | -------- | ----------------------------------------------------------------------------------------------------------- |
| A mixed-recipient pause offers different links by surface              | untested | Compare selected links and excluded email recipients on all four surfaces.                                  |
| An email-only pause exposes the channel without a public response link | untested | Compare a pause notice with the link sent separately to the email recipient.                                |
| Console reveals only the owning workspace’s form definition            | untested | Compare definition visibility by active workspace and recipient kind.                                       |
| A public page shows the rendered task and site                         | untested | Read each supported public link and compare the content with a Console-only link.                           |
| A missing site or archived workspace prevents public viewing           | untested | Exercise both unavailable-site and archived-workspace reads.                                                |
| Runtime choices are shown as resolved options                          | untested | Compare both views with the paused variable’s values and check that the selector is absent.                 |
| An unsubmitted but expired form differs between views                  | untested | Compare late definition reads and submission outcomes on both surfaces.                                     |
| An active form accepts local and remote attachments                    | untested | Check expiry and file association for both permitted upload methods.                                        |
| A grant does not outlive the form                                      | untested | Exercise existing and new grants after both submission and expiry.                                          |
| Invalid upload authorization blocks both file sources                  | untested | Verify that neither upload path processes a source before authorization.                                    |
| Invalid actions and field values leave the task open                   | untested | Check each invalid action or input and a corrected retry.                                                   |
| One foreign attachment invalidates the submission                      | untested | Check single-file ownership, mixed lists and excessive file counts.                                         |
| The first accepted response wins across recipients                     | untested | Race two recipients and repeat the winning action, then inspect the recorded answer and continuation count. |
| The earlier applicable deadline closes submissions                     | untested | Check both deadline orders, equality and the disabled global limit.                                         |
| A delivery test never advances a live workflow                         | untested | Compare an accepted test response with an accepted runtime response.                                        |
