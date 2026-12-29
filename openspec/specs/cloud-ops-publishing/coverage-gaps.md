# Coverage gaps for Cloud Notices and Explore Publishing

These scenarios have no linked test in this repository. The notes describe what to verify when linking existing checks or adding coverage.

| Scenario                                                   | Status   | Note                                                                        |
| ---------------------------------------------------------- | -------- | --------------------------------------------------------------------------- |
| Global and targeted notices reach different audiences      | untested | Compare two recipients with overlapping eligibility.                        |
| Only active notices within the delivery window appear      | untested | Check each endpoint and the instants just outside the window.               |
| Reading a one-time notice leaves it available              | untested | Repeat the read without a dismissal.                                        |
| Closing a one-time notice affects only that account        | untested | Read again as both accounts after dismissal.                                |
| A recurring notice returns on reload                       | untested | Compare reloading the recurring and one-time variants.                      |
| A missing translation falls back consistently              | untested | Check the returned language, title and body for both notices.               |
| Editing and discarding preserve the live catalog           | untested | Read live content and drafts after each edit and deletion.                  |
| A draft cannot be published under a conflicting language   | untested | Try each draft type with a conflicting language declaration.                |
| A valid recommendation draft replaces the selected set     | untested | Compare the published membership and ordering of two languages.             |
| A bad recommendation prevents a partial replacement        | untested | Try each invalid entry after a valid edit.                                  |
| A missing recommendation language uses the default catalog | untested | Read a managed catalog in a language with no entries.                       |
| Only enabled published banners are shown                   | untested | Inspect both the live order and draft after publication.                    |
| Invalid banner references cannot overwrite live content    | untested | Check that each invalid entry leaves the full previous set visible.         |
| An unconfigured banner language uses the English set       | untested | Compare a missing localized set and a set containing only disabled banners. |
