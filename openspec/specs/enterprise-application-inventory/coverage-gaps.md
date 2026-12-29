# Coverage gaps: enterprise-application-inventory

These scenarios have no linked tests in this repository. Each row identifies the behavior that still needs verification.

| Scenario                                                                   | Status   | Note                                                                                       |
| -------------------------------------------------------------------------- | -------- | ------------------------------------------------------------------------------------------ |
| EE - One matching environment keeps the whole app visible                  | untested | Check that filtering selects the app without trimming its other environments.              |
| EE - A replacement in progress preserves the serving status                | untested | Compare initial deployment and replacement while an earlier version still serves requests. |
| EE - A failed deployment differs from an undeployed app                    | untested | Check the latest operation and serving state together.                                     |
| EE - Call ranking includes each environment and keeps undeployed apps last | untested | Compare the combined call total and both sort directions with a zero-call deployment.      |
| EE - A call-count tie spans pages without changing order                   | untested | Page across a tie and compare creation order and distinct results.                         |
| EE - Unavailable counts leave the inventory usable                         | untested | Exercise count failure independently of app-list availability.                             |
