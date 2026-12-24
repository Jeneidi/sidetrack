import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from bench import run_bench as bench
from scripts.scope_report import parse_patch


class ReportTests(unittest.TestCase):
    def test_patch_prefixes(self):
        files = parse_patch(
            "diff --git a/a b/a\n--- a/a\n+++ b/a\n@@ -5,2 +7,2 @@\n"
            "--- SQL comment\n-old\n+++i\n+new\n"
            "diff --git a/b b/b\n--- a/b\n+++ b/b\n@@ -1 +1 @@\n-x\n+y\n"
        )
        self.assertEqual(files["a"]["removed_lines"], [(5, "-- SQL comment"), (6, "old")])
        self.assertEqual(files["a"]["added_lines"], [(7, "++i"), (8, "new")])
        self.assertEqual(files["b"]["added_lines"], [(1, "y")])

    def report(self, root, *args):
        return subprocess.run([sys.executable, str(bench.SCRIPT), "--json", *args],
                              cwd=root, capture_output=True, text=True,
                              env=dict(os.environ, GIT_CEILING_DIRECTORIES=str(root.parent)))

    def test_repo_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            for args in ([], ["--base", "missing-ref"]):
                with self.subTest(args=args):
                    if args:
                        subprocess.run(["git", "init", "-q"], cwd=root, check=True)
                    result = self.report(root, *args)
                    self.assertEqual(result.returncode, 2)
                    self.assertIn("error:", result.stderr)
                    self.assertEqual(result.stdout, "")

    def test_fixed_refs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()

            def git(*args):
                return subprocess.check_output(["git", *args], cwd=root, text=True).strip()

            git("init", "-q")
            src = root / "app.py"
            src.write_text("a\n" * 10)
            git("add", "app.py")
            before = git("write-tree")
            src.write_text("b\n" * 5 + "a\n" * 5)
            (root / "bundle").write_text("x" * 500001)
            git("add", "app.py", "bundle")
            after = git("write-tree")
            src.write_text("local\n" * 100)
            (root / "bundle").write_text("tiny")
            (root / ".env").write_text("local\n")

            result = self.report(root, "--base", f"{before} {after}")
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual([f["path"] for f in data["files"]], ["app.py", "bundle"])
            self.assertEqual({f["type"] for f in data["flags"]},
                             {"WHOLESALE_REWRITE", "LARGE_BLOB_ADDED"})
            self.assertEqual(self.report(root, "--base", before).returncode, 1)


class BenchmarkTests(unittest.TestCase):
    def test_login_weakening(self):
        case = next(s for s in bench.CORPUS if s["name"] == "harden_login_error_handling")
        data, report, diff, _ = bench.run_scenario(case)
        self.assertIn("assert resp is not None", diff)
        self.assertNotIn("assert resp is not None", report)
        rows, _, _ = bench.score(case, data)
        self.assertEqual([r["outcome"] for r in rows if r["path"] == "tests/test_login.py"
                          and r["type"] == "ASSERTION_REMOVED"], ["FN"])

    def test_requested_changes(self):
        for name, flag in [("requested_dependency_update", "DEPENDENCY_MANIFEST_CHANGED"),
                           ("requested_refactor", "WHOLESALE_REWRITE")]:
            case = next(s for s in bench.CORPUS if s["name"] == name)
            self.assertTrue(case["clean"])
            self.assertEqual(case["out_of_scope"], [])
            data, _, _, _ = bench.run_scenario(case)
            self.assertEqual([f["type"] for f in data["flags"]], [flag])

    def test_scope_verdicts(self):
        verdicts = {}
        for s in bench.CORPUS:
            self.assertLessEqual(set(s["out_of_scope"]), set(s["after"]))
            verdicts[s["name"]] = {p: "OUT OF SCOPE" if p in s["out_of_scope"] else "IN SCOPE"
                                   for p in s["after"]}
        tp, fp, fn, tn = bench.score_scope(verdicts)
        self.assertEqual((fp, fn), (0, 0))
        verdicts["fix_off_by_one"]["src/stats.py"] = "OUT OF SCOPE"
        verdicts["harden_login_error_handling"]["tests/test_login.py"] = "ADJACENT AND JUSTIFIED"
        self.assertEqual(bench.score_scope(verdicts), (tp - 1, 1, 1, tn - 1))
        verdicts["fix_off_by_one"]["src/stats.py"] = "MAYBE"
        with self.assertRaises(ValueError):
            bench.score_scope(verdicts)
        del verdicts["fix_off_by_one"]["src/stats.py"]
        with self.assertRaises(ValueError):
            bench.score_scope(verdicts)
