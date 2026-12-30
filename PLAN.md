# Plan, written before the final test was built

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

# First test: result, and why there is a second one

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

# Second test, written before it was built

**Data.** Merged agent pull requests opened from 2026-04-20 to 2026-12-20, after the AIDev data
ends, from repositories in none of the sets above. Same label rules, same
two comment readers. Up to 100 cases and as many controls. Nothing from it has been opened.

**Main measure.** `free` minus `flags`, new script against old script, no model in either: share of
taken-out files caught at 5% false alarms. A win is a paired 95% interval above zero.
**Also reported whatever it shows:** `free` minus `kinds` (strongest rival without a model) and
`sidetrack` (plain + free) minus `plain` (strongest rival with a model), and the plain prompt next to
the free score.

**Cost.** At most $2.20 more, for the comment readers and one Haiku answer per pull request.

**Changes to the search, before any scoring and with only counts seen.** Copilot now rarely keeps its prompt in
the description, and GitHub search does not look inside line comments, so the first searches found 12 usable
pull requests. Instead: all merged Copilot pull requests in that period from the AIDev repositories that
no set above used and that have at least five Copilot pull requests there. The request is the prompt or the
issue the pull request closes, as before. Complaints come from the newest 500 line comments of each repository.
