---
name: sidetrack
description: Diff what a coding agent actually changed against what the user actually asked for, and identify possible out-of-scope edits before the user accepts the diff. Runs a deterministic stdlib script over the git diff to get every changed file, its churn, directory grouping, and mechanical red flags (new dependency, deleted or skipped test, fewer assertion lines, removed error handling, touched CI/deploy config, secret-shaped content, changed governance file, wholesale rewrite, deleted TODO, large vendored blob), then classifies each file as in scope, adjacent, or out of scope and ends with one verdict. Trigger on "/sidetrack", "did the agent go out of scope", "review this diff against my request", "scope check", "what else did it change", "did it touch anything I didn't ask for", "is this diff safe to accept", or right after any edit when the user wants the diff checked before accepting it.
---

# Sidetrack

Coding agents often do the thing asked, plus a few things not asked: a new dependency, an
unrelated file rewritten, a failing test deleted instead of fixed, CI quietly edited. By the
time a human reviews the diff, the extra work is buried in it. Use the report to check the changes before accepting them.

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

Exit 0 means no flag reached the threshold. Exit 1 means a flag did. Exit 2 means
the command failed. Stop and report the error if the command failed.

## Step 3: Classify every changed file

Use the report as a file list. Check the actual edits against the request before giving
a verdict. Read the relevant hunks with `git diff <base> -- <path>` from the repo root.
Use the same base as the report, including both refs for a fixed comparison. For an
untracked file, inspect its contents directly. If the evidence is unavailable, say what
is missing and withhold acceptance.

Read changed tests even if the script reports no lost assertions. It counts assertion
lines. Replacing a status check with a check for a non-null response can leave the
count unchanged. Mark a file OUT OF SCOPE if it mixes requested and unrelated edits.
Name both parts in the reason.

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

See the worked example in `README.md` for a report with a missed assertion change.

## What the script does not do

It has no idea what was asked. Every IN SCOPE / ADJACENT / OUT OF SCOPE call in Step 3 is
yours, grounded in Step 1's boundary, never delegated back to the script. It also does not
understand semantics: a "removed try/except" flag fires the same whether the removal fixed a
real bug or introduced one. Say what you actually think in the classification line; do not
just parrot the flag's severity as your verdict.

See `README.md` for the full flag/severity table, install instructions, and known limitations.
