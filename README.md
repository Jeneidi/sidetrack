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
$ cat ask.txt
Harden login() in src/auth/login.py so it stops swallowing request errors silently.
$ python3 scripts/scope_report.py --request ask.txt

LOOK HERE FIRST (3 of 5 files above the line at 0.37)
  >> 0.86  package-lock.json  (shares few names with the other edits, new file, far from what was asked)
  >> 0.61  requirements.txt  (far from what was asked, shares few names with the other edits, request does not mention dependencies)
  >> 0.52  .github/workflows/ci.yml  (far from what was asked, alone in its folder)
```

The same diff with another request, "Add package-lock.json, upgrade the dependencies in requirements.txt and update the
CI workflow", marks `login.py` and its test instead, and none of those three. (Example diff from [bench/corpus.py](bench/corpus.py).)

## Does it work?

**Test 1: files that people really had taken out.** 250 merged pull requests by coding agents, from 214 repositories the
tool was not fitted on. In 129 of them a person asked to take a file out. Each method has to find those 139 files among 1,492
that stayed.

| Share of taken-out files caught, when 5% of the files that stayed may be marked | |
|---|---|
| Keyword search with the request | 15% |
| Old sidetrack script (pattern flags) | 16% |
| Simple file type rule (lockfiles, ignore files, build output, new write-ups) | 41% |
| New script, but with an empty request | 49% |
| **New script, no model** | **66%** |
| Claude Haiku 5.5 with a plain prompt | 72% |
| New script + that same Haiku answer | 73% |
| Old Claude skill (three verdicts, no score, so this measure is hard on it) | 33% |

The script beats the file type rule by 25 points (95% interval 18 to 35). A plain Haiku prompt is still 5 points ahead of the
script (13 ahead to 9 behind), so add a model when you can. [All three tests, and how they were measured](#the-tests-in-full).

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

The prompt holds the text of every changed file, also new files Git does not track yet. Links are never followed, and files
that look like they hold a secret are left out. That check is rough, so read the prompt first if the repository is private.
No program that a repository names in its own `.git/config` (a diff driver, filter, hook or file monitor) is started.

An answer with a missing file, a wrong shape or a score outside 0 to 100 is an error (exit 2), never a clean result.

As a hook or CI gate: `--fail-on suspect` exits 1 when a file is above the line. `--fail-on strict` uses a higher line with fewer false
alarms: on test 1 it catches 50% of the taken-out files, marks 1.5% of the files that stayed, and marks something in 15% of the clean pull requests
(with the model 67%, 1.9% and 12%). That line was set on the fitting data. `--fail-on high` (the default),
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
2. `scripts/suspicion.py` finds the files that match the request with a word search. Then it follows the links between files:
   rare words in common, the same folder, one naming the other. A fix also touches files the request never mentions.
3. It adds what kind of file each one is, and scores everything with 100 small decision trees (`scripts/weights.json`, plain
   Python). They were fitted on 796 files that reviewers had taken out, and on diffs shown with the right and with the wrong
   request. Without a model, a file the request asks for by name is never marked. A name in a
   sentence that may forbid it ("No package-lock.json changes", "skip x.py") does not count as asking.
4. Plain rules read limits in the request, such as "do not touch the LICENSE", "don't touch anything except src/parser.py" or "only change
   docs/". A file outside such a limit is marked. A sentence the rules do not clearly understand sets no limit, and the file keeps its usual score ([test 3](#the-tests-in-full)).
5. With `--judged`, the model's score and this score are mixed. A model can overrule a limit, but the file and the reason stay in the list.
6. `SKILL.md` has Claude score the files, read the marked ones and end with accept, edit or split.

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

## The tests in full

**Test 1**, the table [above](#does-it-work):

- The new script beats the file type rule by 25 points (95% interval 18 to 35). Reading the request is worth 17 of its points
  (10 to 27).
- **A plain Haiku prompt is still 5 points ahead of the script** (interval: 13 ahead to 9 behind). So the script is
  close to it here, not shown to be equal.
- Adding the script to the Haiku answer does not clearly catch more (+2 points, -2 to 12). It does rank better overall:
  average precision 0.73 against 0.58 (+0.15, 0.08 to 0.22).
- With the line it ships with, the script catches 66% and marks 4.4% of the files that stayed. It still puts a mark on 29% of the
  pull requests nobody complained about (old script 35%). With the model it is 73%, 4.7% and 21%.
- The old Claude skill caught 75% and marked 11.2%. At that rate the new script with the model catches 80% (1 to 23 points
  more) and the script alone 73% (no clear difference).

**Test 2: does the request decide?** Two real pull requests of one repository are put into one diff. With the request of the
first, the files of the second do not belong, and the other way round. 300 repositories, every mix scored with both
requests. A method that ignores the request gets exactly 50%.

| How often a file that does not belong ranks above one that does | |
|---|---|
| Old sidetrack script (pattern flags) | 50% |
| Keyword search with the request | 80% |
| **New script, no model** | **84%** |
| Claude Haiku 5.5 with a plain prompt (160 of the 600) | 95% |
| New script + that same Haiku answer (the same 160) | 96% |

The new script beats the keyword search by 4 points (2 to 6). **Here a model is clearly better:** it understands a request that
shares no words with the code. Use the script in a hook or CI, and add a model when you can.

**Test 3: does it understand "do not touch"?** A few plain rules read limits such as "don't touch anything except src/parser.py". They were tried
on 276 newer requests (September to December 2026) from repositories in no other set. Two model readers said which files each request puts off limits.

| | Marks that are right | Off limits files found | Requests with a wrong mark |
|---|---|---|---|
| Old rule: any file name after "do not change" or "leave" | 80% (70 of 87) | 28% | 15 |
| **New rules** | **86%** (93 of 108, interval 66% to 99%) | 33% | 4 |

**The gain in right marks is not proven** (+6 points, -15 to 24), so this test was not a win. Fewer requests get a wrong mark (4 against 15), but that
count was only compared afterwards. **The rules miss two thirds of the off limits files.** Those files get their usual score, and a model can
still find them. An earlier test gave 80% right marks against 44%. Its errors were used to improve the rules.

How it was measured (tests 1 and 2):

- Every method gets the request and the diff, nothing else. The request is the prompt saved in the pull request, else the linked
  issue, else the title (112 of 250). Agents may edit a title after the work.
- *Taken out* means: a person asked for that file to go, two model readers agree that the comment says so, and the merged pull
  request does not have it. The readers never see a score. No person has checked the labels.
- The method and the plan were committed before both tests were built, and each was scored once. Two earlier tests are
  spent, and both let some later reviewer comments through to the methods. [PLAN.md](PLAN.md) has every plan and every result.
- 42 of the 214 repositories belong to an owner that also has a repository in the fitting data. Without them: 67%, file type rule 44%.
- Tests 1 and 2 score the script without the rules of test 3, which were rewritten later. Turned on, they mark 2 files of one pull request in test 1
  (66.2% becomes 66.9%). The check that a forbidden name is not a request came
  after all tests. It changes no score in test 1 and 9 of 4,358 in test 2.
- Intervals draw whole repositories again 10,000 times (2,000 for average precision and test 2, 5,000 for test 3),
  with the same draw for both methods. All numbers: [test 1](bench/real/named_test_results.json), [test 2](bench/real/mixed_test_results.json),
  [test 3](bench/real/limits_test_results.json).

## Run the tests again

```bash
python3 scripts/scope_report.py --selftest
python3 -m unittest discover -s tests

pip install -r bench/requirements.txt
python3 bench/real/evaluate.py named_test   # from the saved scores, no model, no download
python3 bench/real/evaluate.py mixed_test
python3 bench/real/limits.py

# rebuild test 1: needs gh, claude and the older sets (build.py dev, extra, final, second)
python3 bench/real/build2.py named test
python3 bench/real/run.py named_test flags kinds words norequest free plain sidetrack old
```

The repo holds pull request ids, file paths, labels and scores. Diffs, requests and comments are fetched, not copied.

## Limits

- **It finds only plainly written limits.** "No code changes in this PR", "leave the login flow alone", "only src/parser.py should be
  changed", "limited to src/parser.py" and "src/parser.py is the only file you may change" set no limit. The files keep their usual score. See test 3.
- **A name that is only mentioned counts as asked for.** "The bug showed up after we changed config.py" keeps `config.py` unmarked.
- **It cannot know intent.** A file you wanted can rank high. The mark means "look", not "wrong".
- **The script matches words, not meaning.** "Translate the page" does not lead it to `locales/fr.json`.
- **Many removals are a matter of taste.** Reviewers also take out tests and source edits that look reasonable. The script misses
  most of those. It is best at lockfiles, ignore files, stray output and write-ups.
- **It ranks files, not lines.** An unasked edit inside a file the task needs is mostly missed.
- **The labels are what reviewers did.** Files that stayed include unasked edits nobody complained about, so some false
  alarms are not false.
- **Mostly GitHub Copilot pull requests** in public repositories. Other agents may drift in other ways.
- GitHub leaves out very large patches (33 of the 1,631 files in test 1). The script ignores the text of such files too.
- A diff can contain text that tries to steer the model. The free score does not read instructions.
- The secret flags are a rough check. Use gitleaks or trufflehog for real scanning.
- Renames show as a delete and an add (`git diff --no-renames`), so a test renamed away is still seen.

## Data

[AIDev](https://huggingface.co/datasets/hao-li/AIDev) (CC BY 4.0) and the GitHub API and search.

## License

MIT, see [LICENSE](LICENSE).
