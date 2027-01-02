# Coverage gaps for Cloud Network Access Groups

These scenarios have no linked test in this repository. The notes describe what to verify when linking existing checks or adding coverage.

| Scenario                                             | Status   | Note                                                                   |
| ---------------------------------------------------- | -------- | ---------------------------------------------------------------------- |
| A regular member sees protection status only         | untested | Compare the status view and the result of an attempted policy change.  |
| A dataset operator cannot read app protection status | untested | Check that the denied response contains no app protection information. |
| Pausing protection preserves a reference             | untested | Compare referenced and enforcing counts after a pause.                 |
| Losing eligibility suspends active protection        | untested | Check saved and effective states across downgrade and upgrade.         |
| An upgrade does not override a manual pause          | untested | Repeat the plan transition with a paused binding.                      |
| Unselected channels are unaffected by this binding   | untested | Compare the same source on selected and unselected channels.           |
| Published triggers share network protection          | untested | Exercise both trigger types against the same network group.            |
