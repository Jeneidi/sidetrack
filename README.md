<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo-dark.svg">
    <img src="assets/logo.svg" alt="sidetrack" width="400">
  </picture>
</p>

# sidetrack

**You asked a coding agent for one thing. Which of its edits did nobody ask for?**

Give sidetrack your request and the diff. It ranks the changed files by how likely a reviewer is to say
"this does not belong here". It needs no model and no install. A model's answer can be mixed in.

![python](https://img.shields.io/badge/python-stdlib%20only-blue)
![license](https://img.shields.io/badge/license-MIT-green)
![Claude Code plugin](https://img.shields.io/badge/Claude%20Code-plugin-8A2BE2)

```
$ python3 scripts/scope_report.py --request ask.txt

LOOK HERE FIRST (3 of 5 files above the line at 0.25)
  >> 0.77  package-lock.json  (shares few names with the other edits, new file, lockfile)
  >> 0.49  requirements.txt  (shares few names with the other edits, request does not mention dependencies, dependency manifest)
  >> 0.45  .github/workflows/ci.yml  (request does not mention CI, shares few names with the other edits)
```

(Request: "Harden login() in src/auth/login.py so it stops swallowing request errors silently." An example
diff from [bench/corpus.py](bench/corpus.py).)

## Does it work?

The test uses real, merged pull requests by coding agents. In half of them a human reviewer had a file taken out.
Each method has to find those files. Final test: 112 pull requests from 95 repositories that no earlier step used.

| Share of taken-out files caught, when 5% of the kept files may be flagged | |
|---|---|
| Old sidetrack script (pattern flags) | 7% |
| Simple file type rule (lockfiles, ignore files, build output, new write-ups) | 21% |
| **New script, no model** | **38%** |
| Claude Haiku 5.5 with a plain prompt | 74% |
| New script + that same Haiku answer | 78% |

- The new script beats the old one by 31 points (95% interval 14 to 41) and the file type rule by 16 (4 to 28).
- **A plain prompt to a model catches far more than the script alone.** Adding the script to it gives 5 points
  more, but the interval is -5 to 19, so that gain is not shown.
- With the line it ships with, the script catches 39% and wrongly marks 7.0% of the kept files. The old flags
  caught 19% and marked 13.7%. With the model mixed in it is 77% and 4.4%.

How it was measured:

- A file counts as *taken out* when a reviewer said on it that the edit should not be there and the merged pull
  request no longer has it. Two model readers label each comment without seeing any score, and must agree.
  69 files qualified. Files that were merged without complaint count as *kept* (905).
- The request in this test is only the pull request title. In an [earlier test](bench/real/final_results.json)
  with the full prompt or issue (242 pull requests, 192 other repositories) an earlier fit of the script caught 36%, the old
  one 14%, the file type rule 26%, the plain prompt 69% and the old Claude skill 43%. That skill gives only three verdicts. At
  the false alarm rate it really had (8.1%) it caught 69%, as many as the new version (71%, no clear difference).
- That earlier test also killed an idea: a long rubric that gained 13 points on development data gained
  nothing on new repositories, so it was dropped. [PLAN.md](PLAN.md) has each plan as written before its test.
- Intervals draw whole repositories again 10,000 times, with the same draw for both methods.
  All numbers: [second_results.json](bench/real/second_results.json).

## Use it

```bash
python3 scripts/scope_report.py --request ask.txt                   # staged + unstaged vs HEAD
python3 scripts/scope_report.py --request ask.txt --base main       # main vs the working tree
python3 scripts/scope_report.py --request ask.txt --base "main HEAD"  # two commits
python3 scripts/scope_report.py                                     # flags only, no request
```

Add a model. The script never calls one itself:

```bash
python3 scripts/scope_report.py --request ask.txt --prompt | claude -p --model claude-haiku-5-5 > answer.json
python3 scripts/scope_report.py --request ask.txt --judged answer.json
```

An answer with a missing file, a wrong shape or a score outside 0 to 100 is an error (exit 2), never a clean result.

As a hook or CI gate: `--fail-on suspect` exits 1 when a file is above the line. `--fail-on high` (the default),
`medium` or `low` does the same for the flags below. Exit 2 is a usage or repository error. `--json` prints
everything for other programs.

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

## How it works

1. `scripts/scope_report.py` reads the diff from Git.
2. `scripts/suspicion.py` turns each file into 36 numbers. What kind of file is it: lockfile, ignore file, build
   output, write-up, test, source? Does the request mention it, or dependencies, or CI? Does it share names or a
   folder with the other edits?
3. A logistic regression turns them into one score. Its weights are in `scripts/weights.json`. They were fitted on
   real pull requests where a reviewer had an edit taken out.
4. With `--judged`, the model's score and this score are mixed.
5. `SKILL.md` has Claude score the files, read the marked ones and end with accept, edit or split.

### Flags

The script also lists patterns worth a second look, whatever the request was.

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

The old test for these flags is still here: 43 diffs the author wrote, 35 of 36 expected flags found, none extra
(`python3 bench/run_bench.py`, [results](bench/results.md)). It checks the pattern matcher, not scope.

## Run the tests again

```bash
python3 scripts/scope_report.py --selftest
python3 -m unittest discover -s tests

pip install -r bench/requirements.txt
python3 bench/real/evaluate.py second   # from the saved scores, no model, no download
python3 bench/real/evaluate.py final

python3 bench/real/build.py second      # rebuild the set: needs gh, claude and the earlier sets, about 15 minutes
python3 bench/real/run.py second flags kinds free plain sidetrack
```

The repo holds pull request ids, file paths, labels and scores. Diffs, requests and comments are fetched, not copied.

## Limits

- **It cannot know intent.** A file you wanted can rank high. The mark means "look", not "wrong".
- **Many removals are a matter of taste.** Reviewers also take out tests and docs that look reasonable. All
  methods here miss most of those.
- **It ranks files, not lines.** An unasked edit inside a file the task needs is mostly missed.
- **The labels are what reviewers did.** "Kept" files include unasked edits nobody complained about, so some false
  alarms are not false. Cases were found by phrases such as "revert this file", so quieter complaints are missing.
- **Mostly GitHub Copilot pull requests** in public repositories. Other agents may drift in other ways.
- A diff can contain text that tries to steer the model. The free score does not read instructions.
- The secret flags are a rough check. Use gitleaks or trufflehog for real scanning.
- Renames show as a delete and an add (`git diff --no-renames`), so a test renamed away is still seen.

## Data

[AIDev](https://huggingface.co/datasets/hao-li/AIDev) (CC BY 4.0) and the GitHub API.

## License

MIT, see [LICENSE](LICENSE).
