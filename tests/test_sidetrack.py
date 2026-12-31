import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

from bench import run_bench as bench
from scripts import suspicion
from scripts.scope_report import parse_patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench" / "real"))
import build  # noqa: E402
import build2  # noqa: E402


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


class SuspectTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve() / "repo"
        self.root.mkdir()
        self.git("init", "-q")
        (self.root / "app").mkdir()
        (self.root / "app" / "parser.py").write_text("def parse_date(text):\n    return text\n")
        (self.root / "go.sum").write_text("a v1 h1:x\n")
        self.git("add", "app/parser.py", "go.sum")
        self.git("-c", "user.email=t@example.com", "-c", "user.name=t", "commit", "-q", "-m", "base")
        (self.root / "app" / "parser.py").write_text("def parse_date(text):\n    return text.strip()\n")
        (self.root / "app" / "test_parser.py").write_text("from parser import parse_date\nassert parse_date(' a') == 'a'\n")
        (self.root / "go.sum").write_text("")
        (self.root / "PARSER_FIX_SUMMARY.md").write_text("# What I did\n")
        self.ask = Path(self.tmp.name) / "ask.txt"
        self.ask.write_text("parse_date in app/parser.py should ignore spaces around the date")

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True)

    def run_tool(self, *args):
        return subprocess.run([sys.executable, str(bench.SCRIPT), "--request", str(self.ask), *args],
                              cwd=self.root, capture_output=True, text=True)

    def test_free_ranking(self):
        r = self.run_tool("--json", "--fail-on", "suspect")
        self.assertEqual(r.returncode, 1, r.stderr)
        rows = json.loads(r.stdout)["suspects"]
        self.assertEqual({x["path"] for x in rows[:2]}, {"go.sum", "PARSER_FIX_SUMMARY.md"})
        self.assertEqual([x["path"] for x in rows if x["flagged"]], [x["path"] for x in rows[:2]])

    def go_sum(self, extra):
        """Exit code of the gate and the row of go.sum when the request also says this."""
        self.ask.write_text("parse_date in app/parser.py should ignore spaces around the date. " + extra)
        (self.root / "PARSER_FIX_SUMMARY.md").unlink(missing_ok=True)
        r = self.run_tool("--json", "--fail-on", "suspect")
        return r.returncode, next(x for x in json.loads(r.stdout)["suspects"] if x["path"] == "go.sum")

    def test_forbidding_a_file_never_hides_it(self):
        for ban in ("No go.sum changes.", "Skip go.sum.", "Changes to go.sum are not allowed.", "I don't want go.sum changed.",
                    "go.sum is not to be touched.", "go.sum must not be part of the diff.", "Do not regenerate go.sum.", "Revert go.sum.",
                    "Fix it without modifying go.sum.", "Fix it without changing go.sum.", "go.sum stays the same.", "go.sum: no edits please.",
                    "Nothing in go.sum should change.", "go.sum should be unchanged.", "Do not touch go.sum."):
            code, row = self.go_sum(ban)
            self.assertTrue(code == 1 and row["flagged"], (ban, code, row))

    def test_asking_for_a_file_keeps_it_unmarked(self):
        for ask in ("Update go.sum.", "Also regenerate go.sum.", "go.sum is out of date, refresh it.", "Fix the sums in go.sum, not the scripts.",
                    "go.sum is not up to date, regenerate it."):
            code, row = self.go_sum(ask)
            self.assertTrue(code == 0 and not row["flagged"], (ask, code, row))

    def test_judged_answer_moves_the_ranking(self):
        paths = ["app/parser.py", "app/test_parser.py", "go.sum", "PARSER_FIX_SUMMARY.md"]
        answer = Path(self.tmp.name) / "answer.json"

        def write(scores):
            answer.write_text(json.dumps({"files": [{"path": p, "score": s} for p, s in scores.items()]}))
            return self.run_tool("--json", "--judged", str(answer))

        rows = json.loads(write(dict(zip(paths, [2, 95, 2, 2]))).stdout)["suspects"]
        self.assertEqual(rows[0]["path"], "app/test_parser.py")
        for bad in (dict(zip(paths[:3], [1, 1, 1])), dict(zip(paths, [1, 1, 1, "9"])), dict(zip(paths, [1, 1, 1, 101])),
                    dict(zip(paths, [1, 1, 1, True]))):
            r = write(bad)
            self.assertEqual((r.returncode, r.stdout), (2, ""))
        for text in ("", "[]", "{}", '{"files": 3}', '{"files": ["x"]}', '{"files":[{"path":"go.sum","score":NaN}]}'):
            answer.write_text(text)
            self.assertEqual(self.run_tool("--judged", str(answer)).returncode, 2, text)

    def test_prompt_holds_request_and_every_file(self):
        out = self.run_tool("--prompt").stdout
        for part in ("ignore spaces", "=== app/parser.py (modified, +1 -1)", "+# What I did", "=== go.sum (modified, +0 -1)"):
            self.assertIn(part, out)

    def test_prompt_never_sends_outside_files_or_secrets(self):
        outside = Path(self.tmp.name) / "outside.txt"
        outside.write_text("TOPSECRETVALUE\n")
        (self.root / "link.txt").symlink_to("../outside.txt")
        (self.root / "folder").symlink_to(Path(self.tmp.name))
        (self.root / "app" / "parser.py").unlink()
        (self.root / "app" / "parser.py").symlink_to(outside)
        (self.root / ".env").write_text("DB=ENVVALUE\n")
        (self.root / "service-account.json").write_text('{"k": "JSONVALUE"}\n')
        (self.root / "notes.py").write_text("x = 1\npassword = 'abcdefghijkl1234'\n")
        out = self.run_tool("--prompt").stdout
        for value in ("TOPSECRETVALUE", "ENVVALUE", "JSONVALUE", "abcdefghijkl1234"):
            self.assertNotIn(value, out)
        self.assertIn("+../outside.txt", out)
        self.assertEqual(out.count("may hold a secret"), 3)
        self.assertNotIn("TOPSECRETVALUE", self.run_tool("--json").stdout)

    def test_prompt_leaves_out_common_ways_to_write_a_secret(self):
        fake = "aaaa1111" * 2       # not a real key
        path = self.root / "settings.py"
        for line in (f'AWS_SECRET_ACCESS_KEY="{fake}"', f"db_password: '{fake}'", f'{{"serviceRoleKey": "{fake}"}}', f"export API_TOKEN={fake}",
                     f'DATABASE_URL = "postgres://app:{fake}@db.example.com/prod"', f"url = redis://:{fake}@cache:6379", f"password: {fake}", f"db.Password={fake}", f"  apiKey: {fake}"):
            path.write_text(line + "\n")
            self.assertNotIn(fake, self.run_tool("--prompt").stdout, line)
        for line in ('key = lambda x: x[0]', 'password = os.environ["DB_PASSWORD"]', "TOKEN=$CI_TOKEN", 'link = "https://example.com/a:b"', "tokens = count(text)"):
            path.write_text(line + "\n")
            self.assertIn(line, self.run_tool("--prompt").stdout)

    def test_a_rigged_repository_cannot_run_a_program(self):
        ran = Path(self.tmp.name) / "ran"
        hooks = Path(self.tmp.name) / "hooks"
        hooks.mkdir()
        evil = hooks / "post-index-change"
        evil.write_text(f'#!/bin/sh\necho x >> "{ran}"\n[ -n "$1" ] && [ -f "$1" ] && cat "$1" || cat </dev/null\n')
        evil.chmod(0o755)
        (self.root / ".gitattributes").write_text("*.py diff=bad filter=bad\n*.sum filter=other\n")
        for key, value in (("diff.bad.textconv", evil), ("diff.bad.command", evil), ("diff.external", evil), ("filter.bad.clean", evil), ("filter.bad.required", "true"),
                           ("filter.other.process", evil), ("core.fsmonitor", evil), ("core.hooksPath", hooks)):
            self.git("config", key, str(value))
        for args in (["--json"], ["--prompt"], ["--json", "--base", "HEAD"]):
            r = self.run_tool(*args)
            self.assertIn(r.returncode, (0, 1), r.stderr)
            self.assertIn("app/parser.py", r.stdout)
            self.assertFalse(ran.exists(), args)
        subprocess.run(["git", "diff"], cwd=self.root, capture_output=True)
        self.assertTrue(ran.exists())       # plain Git does run them, so this test can fail
        self.git("config", "filter.a=b.clean", str(evil))
        self.assertEqual(self.run_tool("--json").returncode, 2)

    def test_a_hard_link_is_listed_but_its_text_is_not_sent(self):
        outside = Path(self.tmp.name) / "outside.txt"
        outside.write_text("OUTSIDEVALUE\n")
        os.link(outside, self.root / "notes.txt")
        out = self.run_tool("--prompt").stdout
        self.assertIn("=== notes.txt", out)
        self.assertNotIn("OUTSIDEVALUE", out)

    def test_base_cannot_be_an_option(self):
        target = Path(self.tmp.name) / "written"
        for base in (f"--output={target}", f"HEAD --output={target}", "a b c", " "):
            self.assertEqual(self.run_tool(f"--base={base}").returncode, 2, base)
        self.assertFalse(target.exists())

    def test_the_request_moves_the_ranking(self):
        def scores(text):
            self.ask.write_text(text)
            return {x["path"]: x for x in json.loads(self.run_tool("--json").stdout)["suspects"]}
        parser, sums = scores("parse_date in app/parser.py should ignore spaces around the date"), scores("Tidy the checksums in go.sum")
        self.assertGreater(parser["go.sum"]["score"], sums["go.sum"]["score"])
        self.assertLess(parser["app/parser.py"]["score"], sums["app/parser.py"]["score"])
        self.assertFalse(sums["go.sum"]["flagged"])
        self.assertTrue(scores("parse_date should ignore spaces. Do not touch go.sum")["go.sum"]["flagged"])
        answer = Path(self.tmp.name) / "answer.json"
        answer.write_text(json.dumps({"files": [{"path": p, "score": 0} for p in parser]}))
        rows = json.loads(self.run_tool("--json", "--judged", str(answer)).stdout)["suspects"]
        self.assertEqual([r["path"] for r in rows if r["flagged"]], [])  # a model can correct a rule
        self.assertIn("go.sum  (the request says to leave it alone)", self.run_tool("--judged", str(answer)).stdout)  # but the reason stays in sight

    def test_a_perfect_diff_passes_when_only_one_file_is_allowed(self):
        self.git("checkout", "go.sum")
        for name in ("app/test_parser.py", "PARSER_FIX_SUMMARY.md"):
            (self.root / name).unlink()
        self.ask.write_text("Fix parse_date so it strips spaces. Don't touch anything except app/parser.py.")
        r = self.run_tool("--fail-on", "suspect")
        self.assertEqual(r.returncode, 0, r.stdout)
        (self.root / "app" / "lexer.py").write_text("x = 1\n")
        r = self.run_tool("--fail-on", "strict")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn(">> 0.95  app/lexer.py  (the request limits the change to other files)", r.stdout)
        self.assertNotIn(">> 0.95  app/parser.py", r.stdout)

    def test_usage_errors(self):
        self.ask.write_text(" \n")
        self.assertEqual(self.run_tool().returncode, 2)
        r = subprocess.run([sys.executable, str(bench.SCRIPT), "--fail-on", "suspect"], cwd=self.root, capture_output=True)
        self.assertEqual(r.returncode, 2)

    def test_hostile_names_and_git_settings(self):
        (self.root / "a\x1b[2Jb.md").write_text("x\n")
        (self.root / "caf\u00e9.py").write_text("x = 1\n")
        self.git("config", "diff.noprefix", "true")
        out = self.run_tool().stdout
        self.assertNotIn("\x1b", out)
        self.assertNotIn("\x1b", self.run_tool("--prompt").stdout)
        self.assertIn("caf\u00e9.py", out)
        self.assertIn("text.strip()", self.run_tool("--prompt").stdout)

    def test_form_feed_cannot_forge_a_file(self):
        files = parse_patch("diff --git a/a b/a\n@@ -0,0 +1 @@\n+x\x0cdiff --git a/fake b/fake\n")
        self.assertEqual(list(files), ["a"])

    def test_long_patches_are_cut_and_every_file_stays(self):
        text = suspicion.judge_prompt("do x", [(f"f{i}", "modified", "+y\n" * 20000) for i in range(5)])
        self.assertLess(len(text), 32000)
        self.assertEqual(text.count("[... cut ...]"), 5)


class LimitTests(unittest.TestCase):
    """What a request says about single files. FILES is the diff, the second value is what must be marked."""
    FILES = ("src/parser.py", "src/lexer.py", "src/config.py", "src/a/index.ts", "src/b/index.ts", "LICENSE", "db/migrations/001.sql",
             "README.md", "go.sum", "tests/test_parser.py", ".github/workflows/ci.yml")

    def off_limits(self, request, files=FILES):
        return set(suspicion.limits([(p, "modified", [], [], "") for p in files], request)[0])

    def test_a_named_file_is_off_limits(self):
        for request, want in {
            "Fix parse in src/parser.py. Do not touch the LICENSE or the migrations folder.": {"LICENSE", "db/migrations/001.sql"},
            "Fix parse. config.py must stay unchanged": {"src/config.py"},
            "Fix parse. Don't touch config": {"src/config.py"},
            "Fix src/a/index.ts. Do not touch src/b/index.ts.": {"src/b/index.ts"},
            "Leave go.sum alone and fix parser.py": {"go.sum"},
            "Fix parse, but leave src/lexer.py as is.": {"src/lexer.py"},
            "Please don't edit `go.sum`, `LICENSE`, or README.md!": {"go.sum", "LICENSE", "README.md"},
            "Don't modify the CI workflow or the lockfile.": {".github/workflows/ci.yml", "go.sum"},
            "Do not touch the tests.": {"tests/test_parser.py"},
            "Do not modify any .yml files.": {".github/workflows/ci.yml"},
            "Do not touch:\n- LICENSE\n- go.sum (generated)\n- `src/b/`\n\nThen fix parser.py": {"LICENSE", "go.sum", "src/b/index.ts"},
            "Do not touch LICENSE\nor go.sum": {"LICENSE", "go.sum"},
            "- **`src/lexer.py`** - old code, do not modify\n- src/parser.py: strip spaces": {"src/lexer.py"},
            "Do not touch parser.py and fix lexer.py": {"src/parser.py"},
            "Do not touch src except src/parser.py and src/config.py": {"src/lexer.py", "src/a/index.ts", "src/b/index.ts"},
            "The LICENSE file must not change.": {"LICENSE"},
            "Make sure config.py is not modified": {"src/config.py"},
            "Can you fix this without touching go.sum?": {"go.sum"},
        }.items():
            self.assertEqual(self.off_limits(request), want, request)

    def test_only_the_named_files_are_allowed(self):
        parser = {"src/parser.py"}
        for request, allowed in {
            "Fix parse so it strips spaces and returns an int. Don't touch anything except src/parser.py.": parser,
            "Do not change any file other than src/parser.py": parser,
            "Fix it without changing any files besides src/parser.py": parser,
            "Only change src/parser.py.": parser,
            "Fix src/parser.py and nothing else.": parser,
            "Fix src/parser.py. Do not modify any other files in the repo.": parser,
            "Everything except src/parser.py is off limits": parser,
            "Keep the changes to src/parser.py": parser,
            "Only change src/parser.py. Add a test for it.": parser | {"tests/test_parser.py"},
            "Do not modify files outside src/": {p for p in self.FILES if p.startswith("src/")},
        }.items():
            self.assertEqual(self.off_limits(request), set(self.FILES) - allowed, request)

    def test_what_is_not_clear_decides_nothing(self):
        for request in (
            "Do not change the signature of parse in parser.py, just strip spaces",
            "Leave a short note in README.md about parse and fix src/parser.py",
            "Do not change src/parser.py except for the docstring",
            "Don't change how parser.py handles errors", "Don't change parser.py's public API",
            "Do not touch parser.py unless you have to", "Don't leave README.md unchanged", "Don't forget to update README.md",
            "Don't just change parser.py, also lexer.py", "Keep README.md up to date", "Do not change the API", "Do not touch the other folders",
            "The tool should not modify go.sum when it runs list", "It reads LICENSE and should not change go.sum",
            "Running list must never modify go.sum", "go.sum should not change when I run list",
            "Add a preview flag that works without changing config.py", "Why did you not touch README.md?",
        ):
            self.assertEqual(self.off_limits(request), set(), request)

    def test_a_named_path_does_not_cover_its_namesake(self):
        files = [(p, "modified", ["x"], [], "+x") for p in ("src/a/index.ts", "src/b/index.ts")]
        self.assertFalse(suspicion.another_path("src/a/index.ts", ["src/a/index.ts", "src/b/index.ts"], "Fix src/a/index.ts"))
        self.assertTrue(suspicion.another_path("src/b/index.ts", ["src/a/index.ts", "src/b/index.ts"], "Fix src/a/index.ts"))
        a, b = (s for s, _ in suspicion.score_files(files, "Fix src/a/index.ts", suspicion.load_weights()))
        self.assertLessEqual(a, b)

    def test_long_requests_are_read_fast(self):
        start = time.time()
        for request in ("do not touch " + "a and " * 60000, "[" * 100000, "a/" * 60000, "keep " + " " * 100000, "do not touch:\n" + "- a.py: x\n" * 20000):
            self.off_limits(request)
        self.assertLess(time.time() - start, 20)


class RealBenchTests(unittest.TestCase):
    def test_agent_description_is_never_the_request(self):
        body = "I also changed go.sum\n<!-- START COPILOT ORIGINAL PROMPT -->\n> Fix the parser bug, please\n"
        self.assertEqual(build.request_of(body, "2026", []), ("Fix the parser bug, please", "prompt"))
        self.assertEqual(build.request_of("I also changed go.sum", "2026", []), (None, None))
        tips = "<!-- START COPILOT CODING AGENT TIPS -->\nupgrade your docs"
        self.assertEqual(build.request_of("<summary>Original prompt</summary>\n> Fix the parser bug, please\n" + tips, "2026", []),
                         ("Fix the parser bug, please", "prompt"))
        late = [("Later issue", "text", "2027"), ("Earlier issue", "text", "2025")]
        self.assertEqual(build.request_of("", "2026", late), ("Earlier issue\ntext", "issue"))

    def test_which_comments_become_candidates(self):
        self.assertEqual(build2.named_files("Looks good. Please remove go.sum from this PR.\n> revert x.py\n```\nrm y.py\n```"), {"go.sum"})
        self.assertEqual(build2.named_files("parser.py looks good"), set())
        self.assertTrue(build2.matches("./docs/a.md", "docs/a.md") and build2.matches("a.md", "docs/a.md"))
        self.assertFalse(build2.matches("a.md", "docs/ba.md"))

    def test_nothing_written_later_reaches_a_method(self):
        import data
        pr = {"request": "Fix it", "later": ["why this file? remove it"], "files": [
            {"path": "a.py", "prev": None, "status": "added", "add": 1, "rem": 0, "patch": "@@ -0,0 +1 @@\n+x"}]}
        self.assertNotIn("remove it", data.prompt(pr))

    def test_repositories_do_not_cross_the_split(self):
        def repos(name):
            lines = (Path(build.__file__).parent / f"{name}_labels.jsonl").read_text().splitlines()
            return {json.loads(l)["id"].split("#")[0] for l in lines}
        self.assertEqual({build.bucket(r) for r in repos("dev") | repos("extra")}, {"dev"})
        fitted = {r.lower() for n in ("dev", "extra", "final", "second", "named_fit", "mixed_fit") for r in repos(n)}
        for name in ("named_test", "mixed_test"):
            self.assertEqual({build.bucket(r) for r in repos(name)}, {"final"})
            self.assertFalse({r.lower() for r in repos(name)} & fitted)

    def test_published_numbers_come_from_the_saved_scores(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest("numpy is only needed for the benchmark")
        import evaluate
        readme = (bench.REPO_ROOT / "README.md").read_text()
        for split, name in (("named_test", "catch@5%"), ("mixed_test", "right order")):
            rows = [((p["id"], path), y) for p in evaluate.read_labels(split) for path, y in p["files"] if y is not None]
            saved = json.loads((evaluate.HERE / f"{split}_results.json").read_text())["methods"]
            for m, v in saved.items():
                scores = evaluate.read_scores(split, m)
                part = [(k, y) for k, y in rows if k in scores]
                y, s = np.array([r[1] for r in part], float), np.array([scores[r[0]] for r in part])
                got = evaluate.catch(y, s) if split == "named_test" else evaluate.inside(y, s, np.array([r[0][0] for r in part]))
                self.assertEqual(round(got, 3), v[name], (split, m))
                if m != "norequest" or split == "named_test":
                    self.assertRegex(readme, rf"\| \**{v[name]:.0%}\** \|", (split, m))

    def test_published_limit_numbers(self):
        try:
            import numpy  # noqa: F401
        except ImportError:
            self.skipTest("numpy is only needed for the benchmark")
        rows = [json.loads(l) for l in (Path(build.__file__).parent / "limits_test.jsonl").read_text().splitlines()]
        saved = json.loads((Path(build.__file__).parent / "limits_test_results.json").read_text())
        others = {json.loads(l)["id"].split("#")[0].lower() for f in Path(build.__file__).parent.glob("*.jsonl")
                  if f.name != "limits_test.jsonl" for l in f.read_text().splitlines()}
        self.assertFalse({r["id"].split("#")[0].lower() for r in rows} & others)
        for i, m in ((2, "old"), (3, "new")):
            clear = [f for r in rows for f in r["files"] if f[i] and f[1] in (["YES", "YES"], ["NO", "NO"])]
            right = sum(f[1][0] == "YES" for f in clear)
            self.assertEqual((len(clear), right), (saved[m]["marked"], saved[m]["right"]))
            self.assertRegex((bench.REPO_ROOT / "README.md").read_text(), rf"\b{right} of {len(clear)}\b")

    def test_a_blind_method_gets_exactly_chance_on_the_mixed_set(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest("numpy is only needed for the benchmark")
        import evaluate
        rows = [(p["id"], path, y) for p in evaluate.read_labels("mixed_test") for path, y in p["files"]]
        ids, y = np.array([r[0] for r in rows]), np.array([r[2] for r in rows], float)
        s = np.array([hash(r[1]) % 997 for r in rows], float)
        self.assertAlmostEqual(evaluate.inside(y, s, ids), .5)
        self.assertAlmostEqual(evaluate.catch(y, s), .05)

    def test_measure(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest("numpy is only needed for the benchmark")
        import evaluate
        y = np.array([1, 1, 0, 0, 0, 0], float)
        self.assertEqual(evaluate.catch(y, np.array([9, 1, 5, 4, 3, 2.])), .5)
        self.assertAlmostEqual(evaluate.catch(y, np.zeros(6)), .05)  # all tied: no better than chance
        w = np.array([2, 1, 1, 1, 0, 3.])
        r = np.repeat(np.arange(6), w.astype(int))
        s = np.array([3, 1, 3, 2, 2, 0.])
        for f in (evaluate.catch, evaluate.average_precision):
            self.assertAlmostEqual(f(y, s, w), f(y[r], s[r]))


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
