# Demonstration guide

## Run it

From a fresh checkout, at the repository root:

```
python3 -B demo/run_demo.py
python3 -B demo/run_demo.py --output demo-results
```

The second form also writes `results.json` and `summary.md` into a new directory, which must not exist yet. The runner creates that directory itself, so it never replaces an existing path, and removes it again if a write fails. Compare the files with the committed copies:

```
diff -u demo/results/results.json demo-results/results.json
diff -u demo/results/summary.md demo-results/summary.md
```

## The eight scenarios

| Case | Scenario | Input | Expected answer |
|---|---|---|---|
| T01 | Normal sync, no events | operator, no fault, no events | SYNCED, exit 0 |
| T02 | Rate limit with a retry hint | operator, `limited`, E1 sets A to 4 | SYNCED, wait 2, exit 0 |
| T03 | Lost acknowledgment after a stored event | operator, `lost_ack`, E1 sets A to 4 | SYNCED, one duplicate, wait 1, exit 0 |
| T04 | Read-only profile tries to write | reader, no fault, E1 sets A to 4 | FORBIDDEN, exit 1 |
| T05 | Same event ID, different payload | operator, E1 sets A to 4, then E1 sets A to 5 | CONFLICT, exit 1 |
| T06 | Source changes after delivery | operator, `drift`, E2 sets B to 7 | DRIFT on B, exit 1 |
| T07 | Page two repeats its cursor | operator, `loop`, no events | CURSOR_ERROR, exit 1 |
| T08 | Outage outlasts the single retry | operator, `outage`, no events | RETRY_EXHAUSTED, exit 1 |

The inputs are in `demo/inputs/`. The expected exit codes and exact output lines are in `demo/scenarios.json`. They equal the frozen acceptance cases with the same IDs. The runner never derives them from the program.

## Reading the summary

Status is what the program answered. Check says whether that answer was the expected one. Five scenarios are expected to end with exit 1. Each of those is a PASS when the line and exit code match. A FAIL means the program gave a different line, exit code or standard error than expected, and the runner exits 1.

The trace for T03 lists each exchange: the method, the target and the reply status, with "none" where the fixture closed the connection after storing the event. It is taken in process through the test observer and contains only these fields and the run's own counters.

## Diagnosis

- `the output directory must not exist yet`: choose a new directory name or remove the old one.
- `cannot write the output directory`: the parent directory is missing or not writable, or a write failed. Nothing was left behind.
