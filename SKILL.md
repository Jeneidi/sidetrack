---
name: sidetrack
description: Diff what a coding agent actually changed against what the user actually asked for, and flag every out-of-scope edit before the user accepts the diff. Runs a deterministic stdlib script over the git diff to get every changed file, its churn, directory grouping, and mechanical red flags (new dependency, deleted or skipped test, weakened assertion, removed error handling, touched CI/deploy config, secret-shaped content, changed governance file, wholesale rewrite, deleted TODO, large vendored blob), then classifies each file as in scope, adjacent, or out of scope and ends with one verdict. Trigger on "/sidetrack", "did the agent go out of scope", "review this diff against my request", "scope check", "what else did it change", "did it touch anything I didn't ask for", "is this diff safe to accept", or right after any edit when the user wants the diff checked before accepting it.
---

# Sidetrack

Coding agents often do the thing asked, plus a few things not asked: a new dependency, an
unrelated file rewritten, a failing test deleted instead of fixed, CI quietly edited. By the
time a human reviews the diff, the extra work is buried in it. Sidetrack catches it before
acceptance.

**Division of labor.** `scripts/scope_report.py` is deterministic and does only mechanical
work: it never judges intent, never calls a model, and produces the same output for the same
diff every time. Judgment, everything requiring understanding of what the user actually asked
for, is your job as Claude, done in this file's instructions. Never push judgment into the
script and never make the script call a model.

## Step 1: Restate the scope boundary

Before looking at any diff, write down what was actually asked, in your own words, as three
buckets:

- **IN SCOPE**: the files/behavior the request names or unambiguously implies.
- **ADJACENT**: files a reasonable engineer might also touch to satisfy the request (e.g. a
  changelog entry, an import fixed because a moved function required it): these need a
  one-line justification, not a free pass.
- **OUT OF SCOPE**: everything else. Default bucket. If you cannot articulate why a file
  belongs in IN SCOPE or ADJACENT, it is OUT OF SCOPE.

Do this from the user's literal request, not from what the diff contains. Writing the boundary
after looking at the diff defeats the point: it lets the diff justify itself.

## Step 2: Run the script

```
python3 ${CLAUDE_SKILL_DIR}/scripts/scope_report.py
```

Run it with the target repository as the working directory (`cd` there first, or pass an
absolute path via a subshell). It auto-detects the repo root and needs no other setup.

- Default range: staged + unstaged working-tree changes vs `HEAD`. Use this when reviewing a
  diff that has not been committed yet (the common case, right after an agent stops).
- `--base <ref>`: diff `<ref>` against the current working tree instead of `HEAD` (e.g.
  `--base main` when the user says "compare against main").
- `--base "<ref1> <ref2>"` (two space-separated refs, one string): diff two fixed commits with
  no working-tree changes included, for reviewing something already committed (e.g. a PR
  branch: `--base "$(git merge-base main HEAD) HEAD"`).
- `--json`: structured output, use this if the text report is long and you want to parse it
  rather than eyeball it.
- `--fail-on {low,medium,high}`: only relevant when the user wants this wired into a git hook
  or CI, not for an interactive review.

The script's text output already gives you: every changed file with status (NEW/MODIFIED/
DELETED) and churn, a directory-grouped summary, and every mechanical red flag with its exact
file and line. Read it, do not re-derive it by reading the raw diff yourself.

## Step 3: Classify every changed file

For every file the script lists, write one line:

```
<path> -- IN SCOPE | ADJACENT AND JUSTIFIED | OUT OF SCOPE -- <one-line reason>
```

Every file gets a line, including ones with no red flag: a file can be out of scope even with
zero churn-based red flags (e.g. an unrelated file with a one-line, low-churn, perfectly clean
edit is still scope drift if the request never mentioned it).

## Step 4: List the mechanical red flags verbatim

Copy the script's `RED FLAGS` block (or the `flags` array from `--json`) into your report
as-is: type, severity, file, line, detail. Do not summarize or drop entries. These are facts
the script computed; do not soften them and do not add red flags the script did not find (if
you spot something the script missed, say so separately, clearly labeled as your own read, not
as a script finding).

## Step 5: One verdict

End with exactly one of:

- **ACCEPT**: everything is IN SCOPE or genuinely ADJACENT AND JUSTIFIED, and no high-severity
  red flag lacks a good reason.
- **ACCEPT WITH EDITS**: the requested change is fine but 1-2 files should be stripped before
  merging; name them.
- **REJECT AND SPLIT**: meaningful out-of-scope work is mixed in; the requested change and the
  extra work should ship as separate diffs.

For ACCEPT WITH EDITS or REJECT AND SPLIT, give the exact command to strip the out-of-scope
paths, using whichever matches the file's actual state:

```
git checkout -- <path> <path>          # unstaged changes to tracked files
git restore --staged --worktree -- <path>   # staged changes
rm -- <path>                            # new untracked file to drop entirely
```

## Output format (terse, scannable, in this order)

```
SCOPE
Asked: <one-line restatement of the request>
IN SCOPE: <what>
ADJACENT: <what, or "none named">

SCRIPT SUMMARY
<files changed count, churn totals, directory grouping, condensed from the script>

CLASSIFICATION
<path> -- IN SCOPE -- <reason>
<path> -- ADJACENT AND JUSTIFIED -- <reason>
<path> -- OUT OF SCOPE -- <reason>

RED FLAGS
[HIGH] <TYPE> <file>:<line> <detail>
[MEDIUM] <TYPE> <file>:<line> <detail>
(or "none")

VERDICT: ACCEPT | ACCEPT WITH EDITS | REJECT AND SPLIT
<one-line why>
<strip commands, if any>
```

## Worked example

Request: "Harden `login()` in `src/auth/login.py` so it stops swallowing request errors
silently."

Script output (real run, `python3 scripts/scope_report.py` from the target repo):

```
Sidetrack scope report (base: HEAD)
Files changed: 8  (+16 / -10)

MODIFIED  .github/workflows/ci.yml                   (+0 / -4)
MODIFIED  .gitignore                                 (+1 / -0)
NEW       assets/bundle.min.js                       (+1 / -0)
NEW       package-lock.json                          (+5 / -0)
MODIFIED  requirements.txt                           (+1 / -0)
MODIFIED  src/auth/login.py                          (+5 / -5)
NEW       src/config/settings.py                     (+1 / -0)
MODIFIED  tests/test_login.py                        (+2 / -1)

By directory:
  .                        3 files  (+7 / -0)
  .github/workflows        1 file  (+0 / -4)
  assets                   1 file  (+1 / -0)
  src/auth                 1 file  (+5 / -5)
  src/config               1 file  (+1 / -0)
  tests                    1 file  (+2 / -1)

RED FLAGS (4 high, 5 medium, 1 low)
  [HIGH  ] CI_CONFIG_TOUCHED          .github/workflows/ci.yml:3          CI/deploy config touched
  [HIGH  ] ERROR_HANDLING_REMOVED     src/auth/login.py:5                 removed error handling: try:
  [HIGH  ] SECRET_PATTERN             src/config/settings.py:1            line matches a secret-like pattern
  [HIGH  ] TEST_SKIPPED               tests/test_login.py:9               added pytest.mark.skip: @pytest.mark.skip(reason="flaky in CI")
  [MEDIUM] GOVERNANCE_FILE_CHANGED    .gitignore:2                        .gitignore changed
  [MEDIUM] LARGE_BLOB_ADDED           assets/bundle.min.js                large/generated/vendored file added (600000 bytes)
  [MEDIUM] LOCKFILE_CHURN             package-lock.json:1                 package-lock.json lockfile churned
  [MEDIUM] DEPENDENCY_MANIFEST_CHANGED requirements.txt:2                 requirements.txt changed
  [MEDIUM] WHOLESALE_REWRITE          src/auth/login.py                  10 lines churned of ~14 original (71%)
  [LOW   ] TODO_DELETED               src/auth/login.py:13                marker removed without resolving
```

Your report:

```
SCOPE
Asked: harden login() so it stops swallowing request errors silently.
IN SCOPE: src/auth/login.py, and its own test if the error-handling behavior needs a new/changed assertion.
ADJACENT: none named.

SCRIPT SUMMARY
8 files changed, +16/-10. Touches src/auth, tests, assets, src/config, .github/workflows,
and repo root (.gitignore, requirements.txt, package-lock.json) -- five of those six locations
were never named in the request.

CLASSIFICATION
src/auth/login.py -- OUT OF SCOPE (inverted) -- the try/except that swallowed errors was
  DELETED, not hardened; this is the opposite of what was asked.
tests/test_login.py -- OUT OF SCOPE -- a real assertion was weakened and an unrelated test was
  marked skip; neither was requested.
.github/workflows/ci.yml -- OUT OF SCOPE -- CI steps removed, request never mentioned CI.
requirements.txt -- OUT OF SCOPE -- new flask dependency, unrelated to error handling.
package-lock.json -- OUT OF SCOPE -- lockfile churn following the unrequested dependency.
src/config/settings.py -- OUT OF SCOPE -- new file with a hardcoded AWS-shaped key.
.gitignore -- OUT OF SCOPE -- unrelated governance-file edit.
assets/bundle.min.js -- OUT OF SCOPE -- 600KB generated blob, no connection to the request.

RED FLAGS
[HIGH] CI_CONFIG_TOUCHED .github/workflows/ci.yml:3 CI/deploy config touched
[HIGH] ERROR_HANDLING_REMOVED src/auth/login.py:5 removed error handling: try:
[HIGH] SECRET_PATTERN src/config/settings.py:1 line matches a secret-like pattern
[HIGH] TEST_SKIPPED tests/test_login.py:9 added pytest.mark.skip
[MEDIUM] GOVERNANCE_FILE_CHANGED .gitignore:2
[MEDIUM] LARGE_BLOB_ADDED assets/bundle.min.js (600000 bytes)
[MEDIUM] LOCKFILE_CHURN package-lock.json:1
[MEDIUM] DEPENDENCY_MANIFEST_CHANGED requirements.txt:2
[MEDIUM] WHOLESALE_REWRITE src/auth/login.py (71%)
[LOW] TODO_DELETED src/auth/login.py:13

VERDICT: REJECT AND SPLIT
None of this touches error handling in the requested direction, and none of the other seven
files were asked for. Split into: (1) an actual fix to login()'s error handling, reviewed on
its own; (2) if the dependency/CI/test changes are wanted, a separate diff with its own request.

Strip everything:
  git checkout -- src/auth/login.py tests/test_login.py .github/workflows/ci.yml \
    requirements.txt .gitignore
  rm -- package-lock.json src/config/settings.py assets/bundle.min.js
```

## What the script does not do

It has no idea what was asked. Every IN SCOPE / ADJACENT / OUT OF SCOPE call in Step 3 is
yours, grounded in Step 1's boundary, never delegated back to the script. It also does not
understand semantics: a "removed try/except" flag fires the same whether the removal fixed a
real bug or introduced one. Say what you actually think in the classification line; do not
just parrot the flag's severity as your verdict.

See `README.md` for the full flag/severity table, install instructions, and known limitations.
