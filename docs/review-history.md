# Review history

## v0.1.0 author checks before delivery

A mutation spot-check run by the author changed the code in 11 places. Two changes survived the suite: an arbitrary retry hint of 3 or 99 being followed, and an identity accepted when it expires exactly at the logical instant. Tests for both were added, and both changes now fail the suite.

A separate, read-only audit pass by the same AI tooling, run by the author, reported the items below. Each code item was reproduced first, and the regression tests in `tests/test_regressions.py` failed on the tree before the change.

| Item | Change |
|---|---|
| The client accepted any body on a reply to an event, so a 201 carrying a conflict body or broken JSON still updated the replica | The reply body must match its status exactly; anything else is an unplanned failure. `test_an_event_reply_with_the_wrong_body_fails_closed` |
| A cursor of the wrong type, such as a number or a list, was reported as CURSOR_ERROR | It is now SCHEMA_ERROR. `test_a_cursor_of_the_wrong_type_is_a_schema_error` |
| 429 and 503 were retried on events and the snapshot too, although only the two page reads have planned retries | Those statuses elsewhere now end the run with IO_ERROR. `test_status_retry_applies_only_to_the_two_page_reads` |
| Several rules survived code changes: the 12-exchange cap, the refusal to retry a second lost reply, the snapshot schema, each response-header rule, a refusal on the snapshot and the absence of sleeping | Each now has a test that fails when the rule is removed. |
| The demo printed a traceback and exited 1 when standard output failed, and a scenario file of the wrong shape caused a traceback | Both exit 2 without a traceback. |
| A demo test patched a function the runner never calls, one test name claimed a read bound it did not measure, and the write-failure test covered only the USAGE line | The patch is gone, the name states only what is checked, and the write-failure test now also covers a full run's line. |
| The planted network control in the isolation test used an IPv4 literal that the privacy scan reports | The control now only creates an IPv4 socket, which the audit hook still catches. |
| A module docstring named a file that does not exist, SECURITY.md said input never becomes a header although the validated profile word does, and the cap's IO_ERROR outcome was undocumented | All three corrected. |

Exit 3 with `IO_ERROR` on standard output and exit 130 are part of this specification. The CI step that fails on a ResourceWarning now uses an explicit `if` so it cannot be skipped by reordering.

No review by a second AI provider had happened when this candidate was built.
