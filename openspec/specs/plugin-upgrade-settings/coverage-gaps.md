# Automatic plugin upgrade settings coverage gaps

These scenarios have no linked tests yet. Each note identifies what the corresponding test must verify.

| Scenario                                           | Status   | Note                                                                                       |
| -------------------------------------------------- | -------- | ------------------------------------------------------------------------------------------ |
| Keep categories independent                        | untested | Read settings before and after saving one category and compare another category.           |
| Apply the selected list within the category        | untested | Compare inclusion, exclusion and all modes using the same three plugins.                   |
| Limit automatic fixes to the selected release line | untested | Check a patch, an unchanged version and newer minor and major versions in both strategies. |
| Continue after a plugin fails                      | untested | Force the first plugin to fail and inspect the subsequent attempt.                         |
