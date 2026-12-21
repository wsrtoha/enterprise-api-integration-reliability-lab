"""Demonstrations and documents: exact regeneration, failure handling, the diagram, examples, version, limits."""
import ast
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import integration_lab
from support import ROOT, environment, load_oracle, run_cli, stdin_of

DOCS = ["README.md", "SECURITY.md"] + sorted(str(p.relative_to(ROOT)) for p in (ROOT / "docs").rglob("*.md"))


def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


def read_bytes(path):
    with open(path, "rb") as handle:
        return handle.read()


def method_names():
    names = set()
    for path in sorted((ROOT / "tests").glob("test_*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                names.update(n.name for n in node.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_"))
    return names


def load_runner():
    spec = importlib.util.spec_from_file_location("run_demo_under_test", ROOT / "demo" / "run_demo.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Demonstrations(unittest.TestCase):
    def test_scenarios_are_the_frozen_cases_t01_to_t08(self):
        oracle = {c["id"]: c for c in load_oracle()}
        scenarios = json.loads(read("demo/scenarios.json"))
        self.assertEqual([s["id"] for s in scenarios], ["T01", "T02", "T03", "T04", "T05", "T06", "T07", "T08"])
        for s in scenarios:
            case = oracle[s["id"]]
            self.assertEqual((ROOT / s["input"]).read_bytes(), stdin_of(case), s["id"])
            self.assertEqual((s["expect_exit"], s["expect_stdout"]), (case["exit"], case["stdout"]), s["id"])

    def test_regenerated_results_match_the_committed_files_twice(self):
        with tempfile.TemporaryDirectory() as base:
            outputs = []
            for run in ("first", "second"):
                target = os.path.join(base, run)
                proc = subprocess.run([sys.executable, "-B", "demo/run_demo.py", "--output", target], cwd=ROOT,
                                      capture_output=True, env=environment(), timeout=120)
                self.assertEqual((proc.returncode, proc.stderr), (0, b""))
                outputs.append({n: read_bytes(os.path.join(target, n)) for n in ("results.json", "summary.md")})
            self.assertEqual(outputs[0], outputs[1])
            for name, data in outputs[0].items():
                self.assertEqual(data, (ROOT / "demo" / "results" / name).read_bytes(), name)
            self.assertEqual(sorted(os.listdir(base)), ["first", "second"])

    def test_demo_refuses_an_existing_output_directory_and_leaves_it_alone(self):
        with tempfile.TemporaryDirectory() as existing:
            marker = os.path.join(existing, "keep.txt")
            with open(marker, "w", encoding="ascii") as handle:
                handle.write("mine")
            proc = subprocess.run([sys.executable, "-B", "demo/run_demo.py", "--output", existing], cwd=ROOT,
                                  capture_output=True, env=environment(), timeout=60)
            self.assertEqual((proc.returncode, proc.stdout), (2, b""))
            self.assertEqual(os.listdir(existing), ["keep.txt"])
            self.assertEqual(read_bytes(marker), b"mine")

    def test_a_failed_write_leaves_no_partial_or_temporary_directory(self):
        runner = load_runner()
        with tempfile.TemporaryDirectory() as base:
            target = os.path.join(base, "out")
            real_write = runner.write_file
            calls = []

            def failing(directory, name, text):
                calls.append(name)
                if len(calls) == 2:
                    raise OSError("disk full")
                real_write(directory, name, text)

            with mock.patch.object(runner, "write_file", failing), mock.patch.object(sys, "stdout"), \
                    mock.patch.object(sys, "stderr"):
                self.assertEqual(runner.main(["--output", target]), 2)
            self.assertEqual(calls, ["results.json", "summary.md"])
            self.assertEqual(os.listdir(base), [])

    def test_publish_never_replaces_an_existing_directory(self):
        runner = load_runner()
        with tempfile.TemporaryDirectory() as base:
            target = os.path.join(base, "out")
            os.mkdir(target, 0o700)
            with self.assertRaises(FileExistsError):
                runner.publish(target, {"a.txt": "x"})
            self.assertEqual(os.listdir(target), [])
            self.assertEqual(os.stat(target).st_mode & 0o777, 0o700)

    def test_a_failed_summary_write_exits_2_without_traceback(self):
        if not os.path.exists("/dev/full"):
            self.skipTest("no /dev/full on this platform")
        with open("/dev/full", "wb") as full:
            proc = subprocess.run([sys.executable, "-B", "demo/run_demo.py"], cwd=ROOT, stdout=full,
                                  stderr=subprocess.PIPE, env=environment(), timeout=120)
        self.assertEqual(proc.returncode, 2)
        self.assertNotIn(b"Traceback", proc.stderr)

    def test_scenarios_of_the_wrong_shape_exit_2_without_traceback(self):
        runner = load_runner()
        for bad in ([{"id": "T01"}], {"id": "T01"}, [{"id": "T01", "label": "x", "input": 1, "expect_exit": 0,
                                                     "expect_stdout": ""}]):
            with mock.patch.object(runner, "_read_scenarios", return_value=bad), \
                    mock.patch.object(sys, "stdout"), mock.patch.object(sys, "stderr"):
                self.assertEqual(runner.main([]), 2, bad)

    def test_missing_input_or_timeout_is_a_fail_row_not_a_crash(self):
        runner = load_runner()
        scenarios = runner.load_scenarios()
        broken = [dict(scenarios[0], input="demo/inputs/missing.json")] + scenarios[1:]
        results = runner.build(broken)
        self.assertEqual((results["scenarios"][0]["status"], results["scenarios"][0]["check"]), ("NO_ANSWER", "FAIL"))
        with mock.patch.object(runner.subprocess, "run", side_effect=subprocess.TimeoutExpired("x", 30)):
            row = runner.run_scenario(scenarios[1])
        self.assertEqual((row["status"], row["check"], row["exit"]), ("NO_ANSWER", "FAIL", -1))

    def test_unreadable_scenarios_exit_2_without_traceback(self):
        runner = load_runner()
        with mock.patch.object(runner, "load_scenarios", side_effect=ValueError("bad")), \
                mock.patch.object(sys, "stdout"), mock.patch.object(sys, "stderr"):
            self.assertEqual(runner.main([]), 2)

    def test_a_wrong_expectation_is_reported_as_fail_with_exit_1(self):
        runner = load_runner()
        scenarios = runner.load_scenarios()
        scenarios[2] = dict(scenarios[2], expect_exit=1)
        results = runner.build(scenarios)
        self.assertEqual([r["check"] for r in results["scenarios"]], ["PASS", "PASS", "FAIL"] + ["PASS"] * 5)
        self.assertEqual(results["counts"]["checks"], {"FAIL": 1, "PASS": 7})
        with mock.patch.object(runner, "load_scenarios", lambda: scenarios), mock.patch.object(sys, "stdout"):
            self.assertEqual(runner.main([]), 1)

    def test_lost_ack_trace_shows_the_dropped_reply_and_the_replay(self):
        trace = json.loads(read("demo/results/results.json"))["lost_ack_trace"]
        self.assertEqual(trace, {"case": "T03", "totals": {"duplicates": 1, "requests": 5, "status": "SYNCED", "wait": 1},
                                 "steps": [{"exchange": 1, "method": "GET", "reply": 200, "target": "/items"},
                                           {"exchange": 2, "method": "GET", "reply": 200, "target": "/items?cursor=p2"},
                                           {"exchange": 3, "method": "POST", "reply": None, "target": "/events"},
                                           {"exchange": 4, "method": "POST", "reply": 200, "target": "/events"},
                                           {"exchange": 5, "method": "GET", "reply": 200, "target": "/snapshot"}]})
        self.assertIn("| 3 | POST /events | none (connection closed) |", read("demo/results/summary.md"))

    def test_a_missing_trace_fails_the_demonstration(self):
        runner = load_runner()
        with mock.patch.object(runner, "trace", side_effect=RuntimeError("broken")), mock.patch.object(sys, "stdout"):
            self.assertEqual(runner.main([]), 1)

    def test_summary_counts(self):
        results = json.loads(read("demo/results/results.json"))
        self.assertEqual(results["counts"], {"checks": {"FAIL": 0, "PASS": 8},
                                             "statuses": {"CONFLICT": 1, "CURSOR_ERROR": 1, "DRIFT": 1, "FORBIDDEN": 1,
                                                          "RETRY_EXHAUSTED": 1, "SYNCED": 3}})
        self.assertIn("Checks: 8 PASS, 0 FAIL. Statuses: 3 SYNCED, 1 DRIFT, 1 FORBIDDEN, 1 CONFLICT, 1 CURSOR_ERROR, "
                      "1 RETRY_EXHAUSTED.", read("demo/results/summary.md"))


class Documents(unittest.TestCase):
    def test_readme_diagram_is_the_source_diagram(self):
        block = re.search(r"```mermaid\n(.*?)```", read("README.md"), re.S).group(1)
        self.assertEqual(block, read("architecture/components.mmd"))

    def test_readme_example_runs_with_the_stated_result(self):
        readme = read("README.md")
        self.assertIn("```\npython3 -B -m integration_lab sync < demo/inputs/T03.json\n```", readme)
        code, out, err = run_cli(["sync"], (ROOT / "demo" / "inputs" / "T03.json").read_bytes())
        self.assertEqual((code, err), (0, b""))
        self.assertIn("```\n" + out.decode("ascii") + "```", readme)
        self.assertIn("The exit code is 0.", readme)

    def test_version_is_stated_consistently(self):
        self.assertEqual(integration_lab.__version__, "0.1.0")
        self.assertIn("Version 0.1.0.", read("README.md"))
        self.assertIn("version 0.1.0", read("docs/known-limitations.md"))

    def test_limitations_match_the_demo(self):
        table = read("docs/known-limitations.md")
        for item in json.loads(read("demo/results/results.json"))["limitations"]:
            self.assertIn("| %s | %s |" % (item["id"], item["text"]), table)

    def test_requirements_mapping_names_every_test_and_only_real_tests(self):
        named = set(re.findall(r"`(test_[a-z0-9_]+)`", read("docs/requirements-to-tests.md")))
        self.assertEqual(named, method_names())

    def test_test_coverage_counts_are_current(self):
        files = len(list((ROOT / "tests").glob("test_*.py")))
        self.assertIn("%d test methods in %d files" % (len(method_names()), files), read("docs/test-coverage.md"))

    def test_every_relative_link_resolves(self):
        for path in DOCS:
            for target in re.findall(r"\]\(([^)#]+)\)", read(path)):
                self.assertTrue((ROOT / path).parent.joinpath(target).resolve().is_file(), (path, target))

    def test_adrs_name_standards_by_identifier_only(self):
        text = "".join(read(p) for p in DOCS)
        for identifier in ("RFC 9110 section 9.2.2", "RFC 6585 section 4", "RFC 6749 section 3.3", "OpenID Connect",
                           "SAML 2.0"):
            self.assertIn(identifier, text)

    def test_no_web_addresses_outside_the_license(self):
        for path in DOCS:
            self.assertNotRegex(read(path), r"https?" + "://", path)

    def test_documents_use_no_em_dash(self):
        for path in DOCS + ["demo/results/summary.md"]:
            self.assertNotIn("\u2014", read(path), path)


if __name__ == "__main__":
    unittest.main()
