#!/usr/bin/env python3
"""Compare the saved scores: python3 bench/real/evaluate.py named_test

Needs only the committed files (labels and scores), no model and no download.
catch@5%: the share of taken-out files a method catches when it may flag 5% of the files that belong.
Ties are split at random (straight lines between ROC points).
right order: how often a file that does not belong scores above one that does, inside one diff.
Intervals: 10,000 bootstrap draws of whole repositories, the same draw for both methods."""
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).parent


def read_labels(split):
    return [json.loads(l) for l in (HERE / f'{split}_labels.jsonl').read_text().splitlines()]


def read_scores(split, method):
    out = {}
    for l in (HERE / f'{split}_{method}.jsonl').read_text().splitlines():
        r = json.loads(l)
        out.update({(r['id'], p): 0.5 if s is None else s for p, s in r['scores'].items()})
    return out


def roc(y, s, w):
    """False and true positive rates after each distinct score, highest first. w weighs the rows."""
    order = np.argsort(-s, kind='stable')
    s, tp, fp = s[order], np.cumsum((w * y)[order]), np.cumsum((w * (1 - y))[order])
    last = np.r_[s[1:] != s[:-1], True]
    return np.r_[0, fp[last] / fp[-1]], np.r_[0, tp[last] / tp[-1]], tp[last], fp[last]


def catch(y, s, w=None, at=.05):
    f, t, _, _ = roc(y, s, np.ones(len(y)) if w is None else w)
    return float(np.interp(at, f, t))


def inside(y, s, ids, w=None):
    """How often a file nobody asked for scores above a file that was asked for, in the same diff. Ties count half.
    Every diff counts the same. A method that ignores the request gets exactly 50% on the mixed test."""
    out, weight = [], []
    for i in dict.fromkeys(ids):
        m = ids == i
        a, b = s[m & (y == 1)], s[m & (y == 0)]
        if len(a) and len(b):
            out.append(((a[:, None] > b).mean() + (a[:, None] >= b).mean()) / 2)
            weight.append(1 if w is None else w[m][0])
    return float(np.average(out, weights=weight))


def average_precision(y, s, w=None):
    _, t, tp, fp = roc(y, s, np.ones(len(y)) if w is None else w)
    return float(np.sum(np.diff(t) * tp / np.maximum(tp + fp, 1e-12)))


def summary(y, s):
    return {'catch@5%': round(catch(y, s), 3), 'catch@10%': round(catch(y, s, at=.10), 3), 'AP': round(average_precision(y, s), 3),
            'n': len(y), 'do not belong': int(y.sum())}


def bootstrap(y, a, b, repo, measure=catch, draws=10000, seed=7):
    """95% interval of measure(a), and of measure(a) - measure(b)."""
    _, idx = np.unique(repo, return_inverse=True)
    rng, n = np.random.default_rng(seed), idx.max() + 1
    A, D = [], []
    for _ in range(draws):
        w = np.bincount(rng.integers(0, n, n), minlength=n)[idx].astype(float)
        if not (w * y).any():
            continue
        va = measure(y, a, w)
        A.append(va)
        D.append(va - measure(y, b, w))
    return np.quantile(A, [.025, .975]), np.quantile(D, [.025, .975])


METHODS = ('flags', 'kinds', 'words', 'norequest', 'free', 'old', 'plain', 'sidetrack')
FITTED = ('dev', 'extra', 'final', 'second', 'named_fit', 'mixed_fit')
PAIRS = {'named_test': [('free', 'flags'), ('free', 'kinds'), ('free', 'words'), ('free', 'norequest'), ('free', 'plain'),
                        ('sidetrack', 'plain'), ('sidetrack', 'old'), ('plain', 'old')],
         'mixed_test': [('free', 'flags'), ('free', 'words'), ('free', 'norequest'), ('free', 'plain'), ('sidetrack', 'plain')]}


def main(split):
    cuts = json.loads((HERE.parents[1] / 'scripts' / 'weights.json').read_text())
    prs = read_labels(split)
    rows = [((p['id'], path), y, p['id'].split('#')[0]) for p in prs for path, y in p['files'] if y is not None]
    key, y = [r[0] for r in rows], np.array([r[1] for r in rows], float)
    repo, ids = np.array([r[2] for r in rows]), np.array([k[0] for k in key])
    out = {'pull requests': len(prs), 'cases': sum(p['kind'] == 'case' for p in prs), 'repositories': len(set(repo)),
           'files scored': len(y), 'do not belong': int(y.sum()), 'belong': int((1 - y).sum()), 'methods': {}, 'differences': {}}
    saved = {m: read_scores(split, m) for m in METHODS if (HERE / f'{split}_{m}.jsonl').exists()}
    # a model may have been asked about a part of the set only: every pair is compared on the part both have
    S = {m: np.array([s.get(k, np.nan) for k in key]) for m, s in saved.items()}
    order_draws = 2000

    def right_order(m, part):
        """(value per diff, repository per diff) for one method."""
        each = [(inside(y[ids == i], S[m][ids == i], ids[ids == i]), i.split('#')[0]) for i in dict.fromkeys(ids[part])
                if len(set(y[ids == i])) == 2]
        return np.array([e[0] for e in each]), np.array([e[1] for e in each])

    def mean(_, v, w):
        return float(np.average(v, weights=w))

    for m, s in S.items():
        part = ~np.isnan(s)
        lo, hi = bootstrap(y[part], s[part], s[part], repo[part])[0]
        v, r = right_order(m, part)
        out['methods'][m] = summary(y[part], s[part]) | {
            'catch@5% 95%': [round(float(lo), 3), round(float(hi), 3)], 'right order': round(float(v.mean()), 3),
            'right order 95%': np.round(bootstrap(np.ones(len(v)), v, v, r, mean, order_draws)[0], 3).tolist()}
    for a, b in PAIRS[split]:
        if a in S and b in S:
            part = ~np.isnan(S[a]) & ~np.isnan(S[b])
            va, r = right_order(a, part)
            vb, _ = right_order(b, part)
            sa, sb = S[a][part], S[b][part]
            out['differences'][f'{a} - {b}'] = {
                'pull requests': len(set(ids[part])),
                'catch@5%': [round(catch(y[part], sa), 3), round(catch(y[part], sb), 3), round(catch(y[part], sa) - catch(y[part], sb), 3),
                             *np.round(bootstrap(y[part], sa, sb, repo[part])[1], 3).tolist()],
                'AP': [round(average_precision(y[part], sa), 3), round(average_precision(y[part], sb), 3),
                       round(average_precision(y[part], sa) - average_precision(y[part], sb), 3),
                       *np.round(bootstrap(y[part], sa, sb, repo[part], average_precision, order_draws)[1], 3).tolist()],
                'right order': [round(float(va.mean()), 3), round(float(vb.mean()), 3), round(float((va - vb).mean()), 3),
                                *np.round(bootstrap(np.ones(len(va)), va, vb, r, mean, order_draws)[1], 3).tolist()]}
    for m, cut, name in (('free', cuts['cut_free'], 'at its own line'), ('sidetrack', cuts['cut_judged'], 'at its own line'), ('old', .75, 'at its own line'),
                         ('flags', .5, 'at its own line'), ('plain', .499, 'at its own line'),
                         ('free', cuts['strict_free'], 'at the strict line'), ('sidetrack', cuts['strict_judged'], 'at the strict line')):
        if m in S:
            part = ~np.isnan(S[m])
            hit = S[m] > cut
            clean = {p['id'] for p in prs if p['kind'] == 'ctrl'} & set(ids[part])
            out['methods'][m][name] = {
                'caught': round(float(hit[part & (y == 1)].mean()), 3), 'files that belong marked': round(float(hit[part & (y == 0)].mean()), 3)} | (
                {'clean pull requests with a mark': round(float(np.mean([hit[ids == i].any() for i in clean])), 3)} if clean else {})
    if 'old' in S:
        # Added after the scores were seen: the old skill gives three verdicts, not a score, so 5% is unfair to it.
        # This compares at the false alarm rate that its "out of scope" verdict really had.
        rate = float((S['old'][y == 0] > .75).mean())

        def at_old_rate(y, s, w=None):
            return catch(y, s, w, at=rate)
        out['at the false alarm rate of the old OUT OF SCOPE verdict'] = {
            'files that belong marked': round(rate, 3), **{m: round(at_old_rate(y, S[m]), 3) for m in S},
            **{f'{m} - old': np.round(bootstrap(y, S[m], S['old'], repo, at_old_rate)[1], 3).tolist() for m in ('free', 'sidetrack')}}
    fitted = {p['id'].split('/')[0].lower() for f in FITTED for p in read_labels(f)}
    new = np.array([r.split('/')[0].lower() not in fitted for r in repo])
    out['repositories whose owner is in no fitting set'] = {'repositories': len(set(repo[new])), 'do not belong': int(y[new].sum())} | {
        m: {'catch@5%': round(catch(y[new], S[m][new]), 3), 'right order': round(inside(y[new], S[m][new], ids[new]), 3)}
        for m in ('kinds', 'words', 'free') if m in S}
    (HERE / f'{split}_results.json').write_text(json.dumps(out, indent=1) + '\n')
    print(json.dumps(out, indent=1))


if __name__ == '__main__':
    main(sys.argv[1])
