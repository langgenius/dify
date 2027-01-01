# App overview statistics coverage gaps

These scenarios have no linked tests yet. Each note identifies what the corresponding test must verify.

| Scenario                             | Status   | Note                                                                                             |
| ------------------------------------ | -------- | ------------------------------------------------------------------------------------------------ |
| Count a local calendar day           | untested | Use a non-UTC time zone and verify both boundaries and debug exclusions.                         |
| Refuse invalid metric requests       | untested | Check inaccessible apps, unsupported modes and invalid start and end dates individually.         |
| Calculate likes per thousand         | untested | Verify the denominator includes messages without likes and test the zero denominator separately. |
| Convert mean latency to milliseconds | untested | Compare the returned average and units for two distinct provider latencies.                      |
