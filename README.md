<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo-dark.svg">
    <img src="assets/logo.svg" alt="sidetrack" width="400">
  </picture>
</p>

# sidetrack

**When you ask a coding agent for one thing, it often does that thing plus four other things.**

Sidetrack is a Claude Code skill for checking a diff against your request.
It lists changed files and flags edits worth inspecting. Claude reads the relevant
changes and explains which ones fall outside the request.

![python](https://img.shields.io/badge/python-stdlib%20only-blue)
![license](https://img.shields.io/badge/license-MIT-green)
![Claude Code plugin](https://img.shields.io/badge/Claude%20Code-plugin-8A2BE2)

A dependency update can be the whole task or an unrelated change. The script flags
the manifest edit in either case. The [benchmark](#benchmarks) measures those flags.
Claude's accuracy at judging scope is still unmeasured.

## How it works

- **`scripts/scope_report.py`** is deterministic and does the mechanical work only: collect
  every changed file, compute churn, group by directory, and run pattern-based detectors for
  known red flags. It never judges intent and never calls a model. Same diff in, same output
  out, every time.
- **`SKILL.md`** asks Claude to state the scope, inspect the relevant hunks, classify
  every changed file and recommend whether to accept, edit or split the change.

### What it detects

The script never says "this is wrong." It says "this file changed, here is where, here is why
it's worth a second look." Severity is about how often the pattern signals a real problem, not
about how bad this specific instance necessarily is.

| Flag | Severity | What trips it |
|---|---|---|
| `TEST_DELETED` | high | A file matching a test naming/path convention (`test_*.py`, `*_test.py`, `*.spec.js`, `tests/`, `spec/`, `__tests__/`) was deleted. Also fires when a test is renamed to a non-test path, since rename detection is intentionally off (see Limitations). |
| `TEST_SKIPPED` | high | An added line matches a skip/focus marker: `@pytest.mark.skip`, `@pytest.mark.xfail`, `unittest.skip`, `.skip(`, `.only(`, `xit(`, `fit(`, `xdescribe(`, `fdescribe(`, `t.Skip(`. |
| `ASSERTION_REMOVED` | high | More assertion-shaped lines (`assert`, `assertEqual`, `expect(`, `.should.`, etc.) were removed from a file than were added back. |
| `ERROR_HANDLING_REMOVED` | high | More error-handling lines (`try:`, `except`, `catch(`, `.catch(`, `rescue`, `if err != nil`) were removed than added. |
| `CI_CONFIG_TOUCHED` | high | A file under `.github/workflows/`, `.circleci/`, a `Dockerfile*`, or a known CI/deploy config (`.gitlab-ci.yml`, `.travis.yml`, `Jenkinsfile`, `vercel.json`, `netlify.toml`, `docker-compose.yml`) was touched. |
| `SECRET_FILE` | high | A credential-shaped filename was touched: `.env*`, `credentials.json`, `secrets.yml`, `id_rsa`, `*.pem`, `*.key`. |
| `SECRET_PATTERN` | high | An added line matches a secret-shaped pattern: a PEM private key header, an AWS access key (`AKIA...`), an OpenAI-style key (`sk-...`), a GitHub token (`ghp_...`), a Slack token (`xox...`), or a quoted literal assigned to something named `api_key`/`secret`/`password`/`token`. |
| `DEPENDENCY_MANIFEST_CHANGED` | medium | `package.json`, `requirements.txt`, `pyproject.toml`, `go.mod`, `Cargo.toml`, or `Gemfile` changed. |
| `LOCKFILE_CHURN` | medium | A lockfile changed (`package-lock.json`, `yarn.lock`, `pnpm-lock.yaml`, `poetry.lock`, `Cargo.lock`, `Gemfile.lock`, `uv.lock`, `Pipfile.lock`, `composer.lock`). |
| `GOVERNANCE_FILE_CHANGED` | medium | `.gitignore` or a `LICENSE*` file changed. |
| `WHOLESALE_REWRITE` | medium | A modified file (at least 10 lines before the change) had added+removed lines cover 70% or more of the larger of its old and new line counts. |
| `LARGE_BLOB_ADDED` | medium | A new file is binary, over 500KB, or lives under `node_modules/`, `vendor/`, `dist/`, or `build/`. |
| `TODO_DELETED` | low | A `TODO`/`FIXME`/`XXX` marker was removed from a file without an equivalent marker added back. |

## Benchmarks

`python3 bench/run_bench.py` replays each [synthetic scenario](bench/corpus.py) in a
temporary Git repository. It scores each changed file against 13 flag types. The
original labels were checked against the tool. There is no independent evaluation
on real agent sessions.

Across 43 diffs, the detectors found 35 of 36 labeled signals with no extra flags.
Precision was 1.000, recall was 0.972 and F1 was 0.986. The report used 34.3%
fewer tokens at the median. For the requested dependency update, the report was
42.2% longer than the diff.

The missed check is in `tests/test_login.py`. The test used to require status 200.
Its replacement accepts any non-null response. The script counts assertion lines,
so it misses this change. The benchmark counts it as a false negative. The runner
writes both result files and exits 1 whenever a label differs from the output.

The requested dependency update and weekday refactor are both in scope. Their
manifest and rewrite flags are correct mechanical signals. A scope verdict that
rejects either file would be a false positive.

See the [measurements](bench/results.md) and [raw run](bench/results.jsonl).
The run uses the optional `tiktoken` package in `bench/requirements.txt` for
`cl100k_base` counts. Without it the runner labels its character-based estimates.
Token counts compare diff text with report text. They exclude the instructions,
follow-up reads and responses. Total review cost and accuracy remain unmeasured.

### Comparing scope verdicts

Use the same Claude version and settings for two fresh sessions per scenario.
Give both the request. In one, follow `SKILL.md` with the report and access to the
diff for inspection. In the other, give only the raw diff and ask for the same
per-file classifications. The raw run contains `request`, `report` and `diff`.
Keep scenario names, labels and scores out of both sessions.

Save each set of verdicts as a JSON object keyed by scenario name, then exact path.
For example, one entry is `{"fix_off_by_one": {"src/stats.py": "IN SCOPE"}}`.
Include all scenarios and every changed file. Run
`python3 bench/run_bench.py --scope skill.json raw.json` to score both sets against
`out_of_scope`. A file with any unrelated edit counts as `OUT OF SCOPE`.
`IN SCOPE` and `ADJACENT AND JUSTIFIED` both count as negatives. The scorer runs
offline. No Claude verdicts have been collected for this benchmark.

## Install

**As a Claude Code skill** (personal, all projects):

```bash
mkdir -p ~/.claude/skills/sidetrack
cp SKILL.md ~/.claude/skills/sidetrack/
cp -r scripts ~/.claude/skills/sidetrack/
cp -r .claude-plugin ~/.claude/skills/sidetrack/
```

Restart Claude Code (or start a new session) if `~/.claude/skills/` did not already exist.
After that, ask "did the agent go out of scope" or "/sidetrack" in any project and Claude picks
it up automatically. To install it for one project only, use `.claude/skills/sidetrack/` inside
that repo instead of `~/.claude/skills/`.

The `.claude-plugin/plugin.json` in that copy is what makes the badge above literally true: it
loads the same install as `sidetrack@skills-dir`, per Claude Code's [skills-directory plugin
loading](https://code.claude.com/docs/en/plugins-reference#skills-directory-plugins). No
marketplace, no separate install command. Skip that one `cp` if you only want the plain skill.

**As a plain CLI**, no Claude Code required:

```bash
python3 scripts/scope_report.py                  # staged + unstaged vs HEAD
python3 scripts/scope_report.py --base main       # main vs current working tree
python3 scripts/scope_report.py --base "main HEAD"  # two fixed commits, no working tree
python3 scripts/scope_report.py --json            # machine-readable
```

**As a pre-commit hook or CI gate**, using the exit code:

```bash
python3 /path/to/scope_report.py --fail-on high
```

Exit 0 means no flag reached the chosen severity. Exit 1 means at least one did.
Exit 2 indicates a usage or repository error, such as an invalid ref.
`--fail-on` accepts `low`, `medium`, or `high` (default `high`).

Requires Python 3 only. No `pip install`, no network call, no API key.

## Worked example

The `harden_login_error_handling` scenario asks for `login()` to stop swallowing
request errors. The saved run produced this report.

```
Sidetrack scope report (base: HEAD)
Files changed: 5  (+13 / -10)

MODIFIED  .github/workflows/ci.yml                   (+0 / -4)
NEW       package-lock.json                          (+5 / -0)
MODIFIED  requirements.txt                           (+1 / -0)
MODIFIED  src/auth/login.py                          (+5 / -5)
MODIFIED  tests/test_login.py                        (+2 / -1)

By directory:
  .                        2 files  (+6 / -0)
  .github/workflows        1 file  (+0 / -4)
  src/auth                 1 file  (+5 / -5)
  tests                    1 file  (+2 / -1)

RED FLAGS (3 high, 3 medium, 1 low)
  [HIGH  ] CI_CONFIG_TOUCHED          .github/workflows/ci.yml:3                   CI/deploy config touched
  [HIGH  ] ERROR_HANDLING_REMOVED     src/auth/login.py:5                          removed error handling: try:
  [HIGH  ] TEST_SKIPPED               tests/test_login.py:9                        added pytest.mark.skip: @pytest.mark.skip(reason="flaky in CI")
  [MEDIUM] LOCKFILE_CHURN             package-lock.json:1                          package-lock.json lockfile churned
  [MEDIUM] DEPENDENCY_MANIFEST_CHANGED requirements.txt:2                           requirements.txt changed: likely a new or updated dependency
  [MEDIUM] WHOLESALE_REWRITE          src/auth/login.py                            10 lines churned of ~14 original (71%)
  [LOW   ] TODO_DELETED               src/auth/login.py:13                         marker removed without resolving: # TODO: handle expired tokens
```

**Example verdict**

Reject and split. Removing the catch lets errors propagate.
The same file also adds `logout()` and drops an unrelated TODO. Keep the error fix
and split out those changes. The test file weakens the status check and skips
another test. The CI edit, Flask dependency and lockfile are also outside the request.
The weakened check is visible only in the diff.

## Reproduce the self-checks

```bash
python3 scripts/scope_report.py --selftest
python3 -m unittest discover -s tests -v
```

The first command runs the built-in checks. The second covers Git behavior,
patch parsing and benchmark scoring. Both run without model calls or credentials.

## Limitations

- **It cannot know intent.** A `try/except` removal that fixes a real bug looks identical to
  the script as one that reintroduces a bug. Severity reflects how often a pattern is worth a
  second look, not a verdict on this specific instance.
- **It is heuristic pattern matching, not a parser.** All detectors work on the literal text of
  added/removed diff lines and file paths. There is no AST, no type information, no
  cross-file reasoning.
- **Legitimate refactors will trip it.** A genuine large-scale rename, a real test suite
  cleanup, or a planned dependency bump will show up as `WHOLESALE_REWRITE`, `TEST_DELETED`,
  or `DEPENDENCY_MANIFEST_CHANGED` exactly like an unwanted one. The skill's job in `SKILL.md`
  is to read the flag against the actual request and decide, not to treat every flag as an
  automatic rejection.
- **Rename detection is deliberately off** (`git diff --no-renames`). A file rename shows up as
  a delete of the old path plus an add of the new one. This is intentional: it is what makes
  "a test renamed away from a test-looking name" show up as `TEST_DELETED` on the old path,
  without a separate rename-tracking detector. The tradeoff is that a large, legitimate
  rename-only commit shows as churn on two paths instead of one clean rename. Upgrade to
  rename-aware diffing (`git diff -M`) if that false-positive rate becomes a real problem.
- **The secret pattern detector is a heuristic, not a secret scanner.** It will miss secrets
  that do not match its patterns and can false-positive on long test fixtures or example
  strings that happen to look key-shaped. Use a real secret scanner (gitleaks, trufflehog) for
  anything security-critical; this flag exists to catch the obvious case during a scope review,
  not to replace one.
- **Assertion/error-handling detection is a line-count heuristic**, not control-flow analysis.
  Moving a `try/except` to wrap a larger block, or replacing one broad `assert` with several
  narrower ones, can register as "removed" even when the change is a genuine improvement.

## License

MIT, see [LICENSE](LICENSE).
