#!/usr/bin/env python3
"""Run the eight labeled demonstration scenarios through the real command and summarize them.

Usage, from the repository root:
  python3 -B demo/run_demo.py                     print the Markdown summary
  python3 -B demo/run_demo.py --output NEW_DIR    also write results.json and summary.md into NEW_DIR

Each scenario feeds one invented batch from demo/inputs/ to `python -B -m integration_lab sync` in a child
process. It then checks the exact output line, the exit code and an empty standard error against
demo/scenarios.json. The status (SYNCED, DRIFT, FORBIDDEN and so on) is what the tool answered. The check
(PASS or FAIL) says whether that answer was the expected one, so FORBIDDEN or DRIFT is an expected answer here,
not a failure of the demonstration.

The summary also traces scenario T03 exchange by exchange. The trace is taken in process from the test
instrumentation and contains only the method, the target, the reply status and the run's own counters.

NEW_DIR must not exist. The runner creates it with an exclusive mkdir, so an existing path is never replaced,
and writes each file with an exclusive create. If any write fails, the runner removes the directory it created
and leaves nothing behind.

A scenario whose input is missing or whose child run times out is reported as a FAIL row, not a crash.

Exit: 0 every check passed, 1 a check failed or the trace was missing, 2 bad usage, unreadable or malformed
scenarios, an output directory that was refused or not written, or a failed write to standard output.
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "demo"
STATUSES = ("SYNCED", "DRIFT", "UNAUTHORIZED", "FORBIDDEN", "CONFLICT", "SCHEMA_ERROR", "CURSOR_ERROR",
            "RETRY_EXHAUSTED", "INVALID", "IO_ERROR")
MEANINGS = {
    "SYNCED": "Every read and write succeeded and the replica matches the final source snapshot.",
    "DRIFT": "Every request succeeded, but the final source snapshot differs from the replica.",
    "UNAUTHORIZED": "The fixture refused the synthetic identity (401).",
    "FORBIDDEN": "The identity was valid but lacked the permission for this operation (403).",
    "CONFLICT": "An event ID was reused with a different payload (409). The stored payload was kept.",
    "SCHEMA_ERROR": "A page or snapshot broke the fixed response schema. Nothing after it was sent.",
    "CURSOR_ERROR": "A page returned a cursor the client does not follow. No further request was made.",
    "RETRY_EXHAUSTED": "The single allowed retry failed too. The run stopped.",
    "INVALID": "The batch is outside the closed input schema, so no exchange took place.",
    "IO_ERROR": "An unplanned transport failure stopped the run.",
}
LIMITATIONS = [
    {"id": "invented-data-only",
     "text": "Every identity, item, event and fault is invented. Nothing here describes a real API or provider."},
    {"id": "not-an-auth-boundary",
     "text": "The profile label is not proof of identity. The client and the fixture share one trust domain."},
    {"id": "no-exactly-once",
     "text": "Retry with an event ID ledger avoids a second change here. It does not give exactly-once delivery."},
]
TRACE_CASE = "T03"


SCENARIO_KEYS = {"id": str, "label": str, "input": str, "expect_exit": int, "expect_stdout": str}


def _read_scenarios():
    with open(DEMO / "scenarios.json", encoding="utf-8") as handle:
        return json.load(handle)


def load_scenarios():
    """Read demo/scenarios.json and check its shape. Raises OSError or ValueError."""
    scenarios = _read_scenarios()
    if not isinstance(scenarios, list) or not scenarios:
        raise ValueError("scenarios must be a non-empty list")
    for scenario in scenarios:
        if not isinstance(scenario, dict) or set(scenario) != set(SCENARIO_KEYS) or not all(
                type(scenario[k]) is t for k, t in SCENARIO_KEYS.items()):
            raise ValueError("a scenario has the wrong shape")
    return scenarios


def failed_row(scenario, reason):
    return {"id": scenario["id"], "label": scenario["label"], "exit": -1, "status": "NO_ANSWER", "answer": None,
            "meaning": reason, "check": "FAIL"}


def run_scenario(scenario):
    try:
        data = (ROOT / scenario["input"]).read_bytes()
    except OSError:
        return failed_row(scenario, "The input file could not be read.")
    try:
        proc = subprocess.run([sys.executable, "-B", "-m", "integration_lab", "sync"], input=data,
                              capture_output=True, cwd=ROOT, env={"PATH": os.defpath}, timeout=30, shell=False)
    except subprocess.TimeoutExpired:
        return failed_row(scenario, "The command did not finish within 30 seconds.")
    stdout = proc.stdout.decode("ascii", "replace")
    passed = (proc.returncode == scenario["expect_exit"] and stdout == scenario["expect_stdout"]
              and proc.stderr == b"")
    try:
        answer = json.loads(stdout)
        status = answer["status"]
    except (ValueError, KeyError, TypeError):
        answer, status = None, "NO_ANSWER"
    return {"id": scenario["id"], "label": scenario["label"], "exit": proc.returncode, "status": status,
            "answer": answer, "meaning": MEANINGS.get(status, "No answer was produced."),
            "check": "PASS" if passed else "FAIL"}


def trace(scenario):
    """Replay one scenario in process and list each exchange with the run's counters after it."""
    sys.path.insert(0, str(ROOT))
    try:
        from integration_lab import schema, strictjson, sync
    finally:
        sys.path.pop(0)
    profile, fault, events = schema.document(strictjson.decode((ROOT / scenario["input"]).read_bytes()))
    steps = []

    class Observer:
        run = None

        def __call__(self, phase, request, reply, state):
            if phase != "received":
                return
            method, target = request.split(b" ", 2)[:2]
            status = int(reply.split(b" ", 2)[1]) if reply else None
            steps.append({"exchange": len(steps) + 1, "method": method.decode("ascii"),
                          "target": target.decode("ascii"), "reply": status})

    result = sync.run(profile, fault, events, observer=Observer())
    return {"case": scenario["id"], "steps": steps,
            "totals": {k: result[k] for k in ("requests", "wait", "duplicates", "status")}}


def build(scenarios=None):
    scenarios = scenarios if scenarios is not None else load_scenarios()
    rows = [run_scenario(s) for s in scenarios]
    counts = {"statuses": {s: sum(r["status"] == s for r in rows) for s in STATUSES if any(r["status"] == s for r in rows)},
              "checks": {c: sum(r["check"] == c for r in rows) for c in ("PASS", "FAIL")}}
    traced = [s for s in scenarios if s["id"] == TRACE_CASE]
    try:
        lost_ack = trace(traced[0]) if traced else None
    except Exception:  # the trace is illustrative; its absence must not hide the checked results
        lost_ack = None
    return {"command": "python -B -m integration_lab sync", "scenarios": rows, "counts": counts,
            "lost_ack_trace": lost_ack, "limitations": LIMITATIONS}


def cell(answer):
    if not answer or "requests" not in answer:
        return "none", "none"
    replica = "none" if answer["replica"] is None else " ".join("%s=%d" % kv for kv in sorted(answer["replica"].items()))
    counters = "requests %d, wait %d, duplicates %d" % (answer["requests"], answer["wait"], answer["duplicates"])
    return counters, replica


def markdown(results):
    lines = ["# Demonstration summary", "",
             "Each row ran the real command once. Status is the tool's answer; check says whether it matched "
             "the expected answer.", "",
             "| Case | Scenario | Status | Counters | Replica | Exit | Check |",
             "|---|---|---|---|---|---|---|"]
    for r in results["scenarios"]:
        counters, replica = cell(r["answer"])
        lines.append("| %s | %s | %s | %s | %s | %d | %s |" % (r["id"], r["label"], r["status"], counters, replica,
                                                               r["exit"], r["check"]))
    c = results["counts"]
    lines += ["", "Checks: %d PASS, %d FAIL. Statuses: %s." % (
        c["checks"]["PASS"], c["checks"]["FAIL"], ", ".join("%d %s" % (n, s) for s, n in c["statuses"].items())),
        "", "## What the answers mean", ""]
    for r in results["scenarios"]:
        lines.append("- %s %s: %s" % (r["id"], r["label"], r["meaning"]))
    t = results["lost_ack_trace"]
    lines += ["", "## Lost acknowledgment trace (%s)" % (t["case"] if t else TRACE_CASE), ""]
    if t:
        lines += ["| Exchange | Request | Reply |", "|---|---|---|"]
        for s in t["steps"]:
            lines.append("| %d | %s %s | %s |" % (s["exchange"], s["method"], s["target"],
                                                  "none (connection closed)" if s["reply"] is None else s["reply"]))
        lines += ["", "Totals: %s with requests %d, wait %d, duplicates %d. The first POST was stored before the "
                  "connection closed, so the identical retry received 200 and counted as a duplicate." % (
                      t["totals"]["status"], t["totals"]["requests"], t["totals"]["wait"], t["totals"]["duplicates"])]
    else:
        lines.append("The trace could not be produced.")
    lines += ["", "## Limitations", ""]
    lines += ["- LIMITATION %s: %s" % (item["id"], item["text"]) for item in results["limitations"]]
    return "\n".join(lines) + "\n"


def write_file(directory, name, text):
    fd = os.open(os.path.join(directory, name), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def publish(target, files):
    """Create target exclusively, write every file into it, and remove it again if anything fails."""
    os.mkdir(target, 0o755)
    try:
        for name, text in files.items():
            write_file(target, name, text)
    except BaseException:
        shutil.rmtree(target, ignore_errors=True)
        raise


def main(args):
    if args and not (len(args) == 2 and args[0] == "--output"):
        print("usage: python3 -B demo/run_demo.py [--output NEW_DIR]", file=sys.stderr)
        return 2
    try:
        scenarios = load_scenarios()
    except (OSError, ValueError):
        print("cannot read demo/scenarios.json", file=sys.stderr)
        return 2
    results = build(scenarios)
    summary = markdown(results)
    if args:
        try:
            publish(args[1], {"results.json": json.dumps(results, indent=2, sort_keys=True) + "\n",
                              "summary.md": summary})
        except FileExistsError:
            print("the output directory must not exist yet", file=sys.stderr)
            return 2
        except OSError:
            print("cannot write the output directory", file=sys.stderr)
            return 2
    try:
        sys.stdout.write(summary)
        sys.stdout.flush()
    except OSError:
        try:
            sys.stdout = open(os.devnull, "w", encoding="utf-8")
        except OSError:
            pass
        return 2
    return 0 if results["counts"]["checks"]["FAIL"] == 0 and results["lost_ack_trace"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
