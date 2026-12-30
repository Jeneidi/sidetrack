#!/usr/bin/env python3
"""Compare the saved scores: python3 bench/real/evaluate.py final

Needs only the committed files (labels and scores), no model and no download.
Main number: the share of taken-out files a method catches when it may flag 5% of the files
reviewers kept. Ties are split at random (straight lines between ROC points).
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


def average_precision(y, s, w=None):
    _, t, tp, fp = roc(y, s, np.ones(len(y)) if w is None else w)
    return float(np.sum(np.diff(t) * tp / np.maximum(tp + fp, 1e-12)))


def summary(y, s):
    return {'catch@5%': round(catch(y, s), 3), 'catch@10%': round(catch(y, s, at=.10), 3), 'AP': round(average_precision(y, s), 3),
            'n': len(y), 'taken out': int(y.sum())}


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


def main(split):
    sys.path.insert(0, str(HERE.parents[1] / 'scripts'))
    import suspicion
    weights = suspicion.load_weights()
    prs = read_labels(split)
    rows = [((p['id'], path), y, p['id'].split('#')[0], p['kind']) for p in prs for path, y in p['files'] if y is not None]
    key, y = [r[0] for r in rows], np.array([r[1] for r in rows], float)
    repo, kind = np.array([r[2] for r in rows]), np.array([r[3] for r in rows])
    S = {m: np.array([read_scores(split, m)[k] for k in key]) for m in ('flags', 'kinds', 'plain', 'old', 'judge', 'free')
         if (HERE / f'{split}_{m}.jsonl').exists()}
    if 'judge' in S and 'free' in S:
        S['sidetrack'] = np.array([suspicion.blend(j, f, weights) for j, f in zip(S['judge'], S['free'])])
        S['plain+free'] = np.array([suspicion.sigmoid(suspicion.logit(j) + suspicion.logit(f)) for j, f in zip(S['plain'], S['free'])])
    pairs = [('sidetrack', 'old'), ('sidetrack', 'plain'), ('sidetrack', 'judge'), ('sidetrack', 'free'), ('judge', 'plain'),
             ('free', 'flags'), ('free', 'kinds'), ('sidetrack', 'plain+free')]
    out = {'pull requests': len(prs), 'cases': sum(p['kind'] == 'case' for p in prs), 'repositories': len(set(repo)),
           'files scored': len(y), 'taken out': int(y.sum()), 'kept': int((1 - y).sum()), 'methods': {}, 'differences': {}}
    for m, s in S.items():
        first = [np.mean(y[(q := np.array([k[0] == p['id'] for k in key]))][s[q] == s[q].max()]) for p in prs if p['kind'] == 'case']
        lo, hi = bootstrap(y, s, s, repo)[0]
        out['methods'][m] = summary(y, s) | {'catch@5% 95%': [round(lo, 3), round(hi, 3)], 'first file right': round(float(np.mean(first)), 3)}
    for a, b in pairs:
        if a in S and b in S:
            out['differences'][f'{a} - {b}'] = {
                name: [round(f(y, S[a]) - f(y, S[b]), 3), *np.round(bootstrap(y, S[a], S[b], repo, f, d)[1], 3).tolist()]
                for name, f, d in (('catch@5%', catch, 10000), ('AP', average_precision, 2000))}
    for m, cut in (('free', weights['cut_free']), ('sidetrack', weights['cut_judged']), ('old', .75), ('flags', .5), ('plain', .499)):
        if m in S:
            hit = S[m] > cut
            clean = [hit[[k[0] == p['id'] for k in key]].any() for p in prs if p['kind'] == 'ctrl']
            out['methods'][m]['at its own line'] = {
                'caught': round(float(hit[y == 1].mean()), 3), 'kept files flagged': round(float(hit[y == 0].mean()), 3),
                'precision in this mix': round(float(y[hit].mean()), 3), 'controls with a flag': round(float(np.mean(clean)), 3)}
    (HERE / f'{split}_results.json').write_text(json.dumps(out, indent=1) + '\n')
    print(json.dumps(out, indent=1))


if __name__ == '__main__':
    main(sys.argv[1])
