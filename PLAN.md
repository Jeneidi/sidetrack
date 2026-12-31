# Read this first

There were three rounds. The third one, at the end of this file, holds the current numbers. The first two tests are spent,
and a review found that both had a fault: the text given to the methods held messages that people wrote while the work was
under review. A few of them were about the very file to be found ("why this file? we don't need it"). Their pull requests are
fitting data now, without those messages. The scores of rounds one and two are in the Git history at commit `f883fd0`.

# Round one: plan, written before the test was built

**Weak point.** The old benchmark is 43 diffs the author wrote, with labels checked against the
tool. It measures whether a pattern matcher fires. The question a user has, "which of these edits
did nobody ask for", was never measured.

**Real data.** Merged pull requests opened by coding agents, from the public
[AIDev](https://huggingface.co/datasets/hao-li/AIDev) dataset (CC BY 4.0, revision `3fccb4d7`).
Each case is cut at the commit where a human first asked to take an edit out.

- *Taken out* (1): a reviewer said on that file that the edit should not be there, and the merged
  pull request no longer has the file. Two model readers label the comment and must agree. They see
  the comment, never the output of a method.
- *Kept* (0): the file was merged and nobody asked to take it out.
- Everything unclear is left out of the score.
- Controls: merged agent pull requests with human line comments and no such request.
- The request is the original prompt saved in the pull request, or the linked issue, plus human
  messages from before the cut. The description is written by the agent afterwards, so it is not used.

**Split.** Half of the repositories by a hash of the name. All choices (rubric, signals, weights,
blend, cut) were made on the dev half: 252 pull requests, 148 taken-out files, plus 94 more cases
from dev repositories to fit the free score. The final half has only been counted: no comment, diff,
request or label from it has been opened. Both halves hold different repositories, but some belong
to the same organisations.

**Main measure.** The share of taken-out files a method catches when it may flag 5% of the kept
files. Every method gets the same false alarm budget, so a method cannot win by flagging more.
Interval: 95%, 10,000 bootstrap draws of whole repositories, paired.

**Methods.** `flags` (old script), `kinds` (file type rule, no model), `free` (new, no model),
`old` (old SKILL.md + old report, Claude Haiku 5.5), `plain` (plain prompt, same model),
`judge` (new rubric, same model), `sidetrack` (judge + free). Same request and diff text for all models.

**Dev numbers** (out of fold by repository for fitted parts; the rubric was written after reading dev
cases, so the judge numbers are optimistic).

| | catches at 5% false alarms |
|---|---|
| kinds | 42% |
| free | 53% |
| plain, earlier run with twice the diff text | 53% |
| judge | 66% |
| sidetrack | 71% |

**What counts as a win.** Main: `sidetrack` minus `old` on the final half has an interval above zero.
Next: `sidetrack` minus `plain`, the strongest simple rival. Third: `free` minus `flags`. All three
are reported whatever they show. The final half is built and scored once. If the method changes after
that, this test is spent and a new one is needed.

**Cost.** Claude Haiku 5.5 for the methods, Claude Sonnet 5.6 and Haiku as comment readers. Cap $15
at list price, $6.64 spent before the final test.

---

# Round one: result, and why there is a second test

242 pull requests, 192 repositories, 156 taken-out files. Catches at 5% false alarms:
old script 14%, file type rule 26%, new free score 36%, old skill 43%, plain prompt 69%, sidetrack 69%.

- The new free score beats the old script by 22 points (13 to 33) and the file type rule by 10 (4 to 18).
- `sidetrack` beats the old skill by 27 points (4 to 37) on the planned measure, but that lead is
  mostly an effect of the measure. The old skill gives three verdicts, not a score. At the false alarm
  rate its own "out of scope" verdict had (8.1%), it catches 69% and `sidetrack` 71% (interval of the
  difference -3 to +24). The new version ranks better. It does not judge clearly better.
- `sidetrack` ties the plain prompt. The 35 line rubric gained 13 points on the dev half and nothing
  here: it was fitted to the cases it was written from.

That test is spent. Its cases were opened to look at the errors. Then:

1. The rubric is dropped for the plain prompt.
2. The free score is refitted on dev + extra + final (436 taken-out files instead of 280). More signals
   and tree models were tried in cross-validation and gave nothing, so the signals stay the same.

# Round two: plan, written before the test was built

**Data, first choice, given up.** Pull requests newer than the AIDev data. Search and then a pass over 1,047
unused repositories (1,953 merged Copilot pull requests with a request) gave 2 cases and no confirmed label.
Reviewers now rarely leave such line comments on them. Nothing was scored.

**Data, used.** The held-out half of AIDev still has repositories that no set above used: those whose pull requests
have no saved prompt and no linked issue. There the title is the only trace of the request. (Wrong as built: the
methods also got the messages written before the cut, in 55 of 112 pull requests.) Same label rules, same two comment readers, as many controls as
cases. Only counts have been seen (282 candidates in 177 repositories, before labels).

**Main measure.** `free` minus `flags`, new script against old script, no model in either: share of
taken-out files caught at 5% false alarms. A win is a paired 95% interval above zero.
**Also reported whatever it shows:** `free` minus `kinds` (strongest rival without a model) and
`sidetrack` (plain + free) minus `plain` (strongest rival with a model), and the plain prompt next to
the free score.

**Cost.** At most $2.20 more, for the comment readers and one Haiku answer per pull request.

# Round two: result

112 pull requests (56 cases, 56 controls), 95 repositories, 69 taken-out files, 905 kept files. Scored once.

- Main: `free` 38%, `flags` 7%, difference 31 points (14 to 41). A win.
- `free` minus `kinds`: 16 points (4 to 28). A win.
- `sidetrack` 78%, `plain` 74%, difference 5 points (-5 to 19). Not shown.
- One of 112 model answers left out a file and counted as 0.5 for every file of that pull request.
- After scoring, the comments behind the 69 taken-out files were read again by the AI agent that built this.
  66 plainly ask to take the edit out, 3 are arguable. No label was changed. No person has checked the labels.

Listed model cost of everything: $13.78 (cap $15).

# Round three: plan, written before the tests were built

**Weak points found in review.** (1) The leaked messages above. (2) The script without a model did not use the request: with
an empty request it caught exactly as many files. (3) `--prompt` followed links out of the repository.

**What changed in the method.**

- The input of every method is the request as it was when the pull request was opened, and the diff. Nothing else.
  The request is the saved prompt, else the linked issue, else the title. An agent may have edited the title later.
- New signals compare each file with the request: a word search, and a walk from the best matches to files that share rare
  words, a folder or a name with them. A file the request names is never marked. A file it says to leave alone always is.
- The fitting data now holds the same diff with two different requests, so that knowing which files are odd is not enough.
- 100 small trees instead of a logistic regression.

**Fitting data.** `dev`, `extra`, `final`, `second`, `named_fit` (796 taken-out files in all), and `mixed_fit` (700 repositories).
Ten-fold cross-validation with whole repositories held out: real removals 47% caught at 5% false alarms (39% with an empty
request, file type rule 31%), mixed diffs 84% right order (50% with an empty request, word search 81%).
These choices were made on that data, so the numbers are a little optimistic: signals, tree size, the weight of the made-up
cases (.05), the prompt (unchanged since round two). Tried and dropped: a table of which request words go with which file
names from 40,000 pull requests, a pairwise "same change" model, word rarity over all repositories, a two-step model.

**Test 1, `named_test`, real removals.** Merged agent pull requests in the held-out half of the repositories, minus every
repository that an earlier set opened. A person asked to take a file out, in a comment on the file or one that names it. Two
model readers must agree, and the merged pull request must not have the file. Rounds one and two found cases by phrases. This
one takes any comment with a word like remove, revert, unneeded or why, and leaves the decision to the readers. As many
controls as there are, up to the number of cases. Only counts have been seen: 520 candidates in 358 repositories, 390 controls.

**Test 2, `mixed_test`, does the request decide?** 300 of those held-out repositories. Two merged pull requests of the same
repository, opened close together, are put into one diff. With the request of one, the files of the other do not belong, and
the other way round. Every mix is scored with both requests, so a method that ignores the request gets exactly 50%.
Made up, but no label is a judgement.

**Main measures. A win needs both paired 95% intervals above zero** (10,000 or 2,000 draws of whole repositories).

1. Test 1: share of taken-out files caught when 5% of the kept files may be flagged, `free` minus `kinds`, the file type rule.
2. Test 2: how often a file that does not belong ranks above one that does in the same diff, `free` minus `words`, the word search.

**Reported whatever they show.** `flags` (old script), `free` against itself with an empty request, `plain` (Claude Haiku 5.5
with a plain prompt, the strongest simple rival), `sidetrack` (plain + free) minus `plain`, `old` (the old Claude skill, test 1),
clean pull requests with a mark, and repositories whose owner is in no fitting set. On test 2 the model is asked about the
first 160 rows (80 mixes) to save cost.

**Cost.** $15 at list price for this round, $1.78 spent before the tests. Rounds one and two cost $13.78.

# Round three: result

Frozen in `727a276`, then built and scored once. After the freeze one crash in `build2.py` was fixed (controls had no `sha`
field) and one line was added to the results (the old skill at its own false alarm rate, marked as added later).

**Test 1, real removals.** 250 pull requests (129 cases, 121 controls), 214 repositories, 139 taken-out files, 1,492 kept.

- Main: `free` 66%, `kinds` 41%, difference 25 points (18 to 35). A win.
- `free` with an empty request: 49%. The request is worth 17 points (10 to 27).
- `flags` 16%, `words` 15%.
- `plain` 72%. `free` minus `plain` is -5 points (-13 to 9).
- `sidetrack` 73%, 2 points over `plain` (-2 to 12), not shown. Average precision 0.73 against 0.58, +0.15 (0.08 to 0.22).
- The old Claude skill marked 11.2% of the kept files and caught 75%. At that rate `sidetrack` catches 80% (difference 1 to 23)
  and `free` 73% (-10 to 18).
- Clean pull requests with a mark: `free` 29%, `flags` 35%, `plain` 31%, `sidetrack` 21%.
- 172 repositories whose owner is in no fitting set: `free` 67%, `kinds` 44%.

**Test 2, mixed diffs.** 300 repositories, 600 diff and request pairs, 4,358 files.

- Main: right order `free` 84%, `words` 80%, difference 4 points (2 to 6). A win.
- `flags` and `free` with an empty request: exactly 50%, as they must.
- 160 pairs with the model: `plain` 95%, `sidetrack` 96%. A model is clearly better than the script here. Two of the 160 answers
  left out a file and count as 0.5.

The numbers on test 1 are higher than in cross-validation for every method (the file type rule too, 41% against 31%). This
test is easier than the fitting sets, so only compare methods inside one test.

After scoring, the AI agent that built this read the comments behind the 139 files. About 130 plainly ask to take the file out,
the others are arguable. No label was changed. No person has checked the labels.

# Round four: the "do not touch" rules, plan written before the test was built

**Weak point found in review.** The rule added in round three took every file name after "do not change" or the word "leave". So
"Don't touch anything except src/parser.py" marked `src/parser.py`, "do not touch the LICENSE" marked nothing, and no model could
correct it. Neither test of round three had a file it matched, so the numbers above did not show it.

**What changed.** `limits()` in `scripts/suspicion.py` reads a sentence only when it is an order to the agent and its object is clearly a
file, a folder or a kind of file. It knows "except", "only", "nothing else", full paths, folders, lists and names without an ending. What it does
not understand decides nothing. A model's answer is mixed in again, so it can correct a mark, but the reason stays in the report.

**The two tests of round three are not used again.** Their methods are scored without these rules (`rules=False`), and the saved scores must
come out byte for byte the same. How many of their files the rules would change is reported, whatever it is.

**Data.** Requests of merged agent pull requests in AIDev that sound like they set a limit. Rows, readers and labels are described in
`bench/real/limits.py`. Development: 272 requests in the `dev` half of the repositories, all read one by one
(old rule: 15 of its 51 marks right. New rules: 71 of 71, but they were written on these. They find 25% of the off limits files in the random part).
That sample was drawn with a slightly narrower filter than the script has now.

**Test, `limits_test`.** The held-out half of the repositories, 240 requests at random plus every other request where the old or the new rules mark a file, at
most 2 per repository in each part. No request of this half was opened, only counts were seen (2,734 requests, 858 repositories before the last filter).

**Main measure.** The share of marks that are right, new minus old, on all of these requests. A win needs the 95% interval (5,000 draws
of whole repositories) above zero, and at least 85% of the new marks right. The share of off limits files found in the random part is reported whatever it is.
The readers are two models, so a plain model prompt cannot be a fair rival here. No person checks the labels.

**Strict line.** `--fail-on strict` uses the line that leaves at most 10% of the clean pull requests in the fitting data with a mark. Set in
`train.py`, not on a test. The trees and the usual lines come out the same as before. What it does on test 1 is reported whatever it is.

**Small fix.** One repository listed a file twice, so 2 of the 4,358 rows of test 2 share one saved score. `build2.py` now keeps one. The saved test is left as it was.

**Cost.** At most $5 for the readers. Development cost $3.38.

# Round four: first result, and a second test planned before it was built

The test above is now called `limits_first`. 240 + 32 requests, 217 repositories, scored once at `38ddecb`: 56 of the 70 new marks right (80%, 58 to 96),
12 of the 27 old marks (44%, 17 to 68), difference 36 points (6 to 68). The interval is above zero, but 80% is under the 85% this plan asked for, so
it is **not a win**. The new rules found 30% of the off limits files in the random part, the old rule 6%.

All 14 wrong marks were read. Causes, fixed for good and not by case: a statement read as an order ("this change only requires..."), "no changes to x are
required", a file named only as the aim of the change ("so it specifies app.csproj"), "only edit existing ...", and RELEASE.md taken for a changelog.
Two forms were added: "or any other file", and "this file:path". That test is spent and is development data from here on (50 of 51 marks right now, but that is no evidence).

**Second test, `limits_test`.** The unread rest of AIDev has only about 14 requests where a rule marks something, too few. So this one uses newer
requests: public pull requests of the Copilot agent from September to December 2026 that keep the person's prompt and hold one of 16 phrases
("do not touch", "only change", "keep unchanged" and so on, the list is in `limits.py`), found with GitHub's search. One pull request for each repository, none
from a repository in AIDev. 240 at random, plus every other one where the old or the new rules mark a file. Only the number of search hits was seen.

Same measures, same win: new minus old share of right marks above zero with its whole interval, and at least 85% of the new marks right.
If it misses again, the README gives the number as it is and the rules do not get a third try.

# Round four: result

Frozen in `22247b5`, then built and scored once. No code of the rules was changed afterwards.

**`limits_test`.** 376 repositories had a usable request, 276 requests were read, one per repository (275 with a clear answer). 1,721 files, 190 off limits.

- Main: 93 of the 108 new marks are right (86%, 66 to 99), 70 of the 87 old marks (80%, 70 to 89). Difference 6 points (-15 to 24). **Not a win.**
  The old rule does better here than on the first test, because the search picks requests that say "do not touch" followed by a file name.
- Off limits files found in the random part: new 33%, old 28%, difference 5 points (-2 to 13). Both miss most of them.
- Compared afterwards, so not evidence like the main measure: 4 requests get a wrong mark from the new rules, 15 from the old rule, difference -4.0
  points of all 276 (-6.9 to -1.1). None of the 17 files the old rule marked by mistake is marked by the new rules. The 15 wrong new marks sit in 4 requests.

**Tests 1 and 2.** The scores without the rules are byte for byte the saved ones. With the rules on, 2 files of one pull request change in test 1 (one labelled
taken out, one without a clear label), and 66.2% becomes 66.9%. In test 2 the scores of 2 files change and no number moves in its first three digits.

**Strict line.** 0.54 without a model, 0.47 with one. On test 1: caught 50%, 1.5% of the kept files marked, 15% of the clean pull requests with a mark. With the model 67%, 1.9%
and 12%.

Listed model cost of this round: $9.57.

# After round four: a forbidden name is not a request

A fresh check found that "No package-lock.json changes." and 14 other ways to forbid a file made the script treat the file as asked for, so its score
was capped below the line. Now a name does not count as asking when the same sentence may forbid it (`not_wanted` in `scripts/suspicion.py`). The
file keeps its usual score, or gets a mark when a limit rule reads the sentence.

This was fixed after every test was built, so it is a bug fix and not a result. It is part of the rules, which tests 1 and 2 leave out, so their saved
scores are the same. With the rules on, it changes no score in test 1. In test 2 it changes 9 of 4,358 files and 4 of them cross the line: 3 that do not
belong and 1 that does. Test 3 counts marks from limits only and does not change.
