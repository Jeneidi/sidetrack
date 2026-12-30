#!/usr/bin/env python3
"""Fit the free score and the blend on the fitting sets and write scripts/weights.json.
No repository of named_test or mixed_test is in a fitting set.
Prints out-of-fold numbers (ten folds, whole repositories held out of each)."""
import json
from pathlib import Path

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold

from data import load, suspicion, tool_files
from evaluate import inside, read_scores, summary

REVIEWED = ('dev', 'extra', 'final', 'second', 'named_fit')  # people had files taken out
# a file of a made-up case counts this much of a file a reviewer saw; chosen in cross-validation, see PLAN.md
WEIGHT = {'mixed_fit': .05, 'swapped': .05}
JUDGED = ('dev', 'final', 'second', 'named_fit', 'mixed_fit')  # sets with some saved model answers


STRICT = .10  # the strict line: at most this share of the clean pull requests gets a mark


def sets():
    for s in (*REVIEWED, 'mixed_fit'):
        for p in load(s):
            yield s, p['id'], p['repo'], p['request'], p['files']
    mixes = load('mixed_fit')
    for pair in zip(mixes[::2], mixes[1::2]):
        # one pull request alone, with its own request (0) and with the request of the other one (1)
        for me, other in (pair, pair[::-1]):
            own = [f for f in me['files'] if f['y'] == 0]
            for label, asked in ((0, me['request']), (1, other['request'])):
                yield 'swapped', f"{me['id']} {label}", me['repo'], asked, [f | {'y': label} for f in own]


def table(request=None):
    X, y, repo, key, part = [], [], [], [], []
    for s, pr, where, asked, files in sets():
        for f, x in zip(files, suspicion.features(tool_files({'files': files}), asked if request is None else request)):
            X.append(list(x.values()))
            y.append(-1 if f['y'] is None else f['y'])
            repo.append(where.lower())
            key.append((pr, f['path']))
            part.append(s)
    return np.array(X), np.array(y), np.array(repo), key, np.array(part), list(x)


def fit(X, y, part):
    return HistGradientBoostingClassifier(max_iter=100, learning_rate=.05, max_leaf_nodes=8, min_samples_leaf=30, l2_regularization=5,
                                          early_stopping=False, random_state=0).fit(X, y, [WEIGHT.get(p, 1.0) for p in part])


def nested(nodes, i=0):
    n = nodes[i]
    return round(float(n['value']), 5) if n['is_leaf'] else [
        int(n['feature_idx']), float(n['num_threshold']), nested(nodes, n['left']), nested(nodes, n['right'])]


def main():
    X, y, repo, key, part, names = table()
    ok = y >= 0
    free, blind = np.zeros(len(y)), np.zeros(len(y))
    empty = table('')[0]
    for train, test in GroupKFold(10).split(X, y, repo):
        train = train[ok[train]]
        model = fit(X[train], y[train], part[train])
        free[test], blind[test] = model.predict_proba(X[test])[:, 1], model.predict_proba(empty[test])[:, 1]
    mixed = part == 'mixed_fit'
    swapped = part == 'swapped'
    seen = ~mixed & ~swapped & (part != 'extra')  # extra has cases only
    cut = float(np.quantile(free[seen & (y == 0)], .95))
    asked = X[:, names.index('asked_by_name')] > 0
    clean = {p['id'] for s in ('dev', 'final', 'second') for p in load(s) if p['kind'] == 'ctrl'}
    for name, m in (('named in the request', asked), ('other files', ~asked)):
        print(name, 'taken out by a reviewer:', int((y[m & ~mixed & ~swapped] == 1).sum()), 'of', int((m & ~mixed & ~swapped & ok).sum()))
    free[asked] = np.minimum(free[asked], cut / 2)
    ids = np.array([k[0] for k in key])
    for name, m in (('reviewed', seen & ok), ('mixed', mixed)):
        for how, s in (('free', free), ('free with an empty request', blind)):
            print(name, how, summary(y[m], s[m]), 'right order', round(inside(y[m], s[m], ids[m]), 3))
    for name, m in (('own', swapped & (y == 0)), ('another', swapped & (y == 1))):
        print(f'a pull request with {name} request: files marked', round(float((free[m] > cut).mean()), 3))

    def strict(scores, m):
        """The line that leaves at most a tenth of the clean pull requests in m with a mark."""
        worst = np.array([scores[m & (ids == i)].max() for i in sorted(clean) if (m & (ids == i)).any()])
        return round(float(np.quantile(worst, 1 - STRICT)), 4)
    logit = np.vectorize(suspicion.logit)
    saved = {}
    for s in JUDGED:
        saved |= read_scores(s, 'plain')
    has = np.array([k in saved for k in key]) & ok
    judged = np.array([saved.get(k, 0.5) for k in key])
    Z = np.c_[logit(judged), logit(free)]
    mix = LogisticRegression(alpha=0.0, max_iter=5000).fit(Z[has], y[has], sample_weight=np.where(mixed, .2, 1.0)[has])
    both = mix.predict_proba(Z)[:, 1]
    for where, m in (('reviewed', has & seen), ('mixed', has & mixed)):
        for name, s in (('free', free), ('plain', judged), ('plain + free', both)):
            print('judged part,', where, name, summary(y[m], s[m]), round(inside(y[m], s[m], ids[m]), 3))
    last = fit(X[ok], y[ok], part[ok])
    weights = {
        'signals': names,
        'usual': [round(float(v), 5) for v in np.median(X[seen & (y == 0)], axis=0)],
        'start': float(np.ravel(last._baseline_prediction)[0]),
        'trees': [nested(t.nodes) for step in last._predictors for t in step],
        'blend': [round(float(v), 4) for v in (*mix.coef_[0], mix.intercept_[0])],
        'cut_free': round(cut, 4),
        'cut_judged': round(float(np.quantile(both[has & seen & (y == 0)], .95)), 4),
        'strict_free': strict(free, seen & ok),
        'strict_judged': strict(both, has & seen),
    }
    out = Path(suspicion.WEIGHTS_FILE)
    out.write_text('{' + ',\n'.join(f'"{k}": {json.dumps(v, separators=(",", ":"))}' for k, v in weights.items()) + '}\n')
    theirs = last.predict_proba(X)[:, 1]
    mine = [suspicion.sigmoid(suspicion.tree_sum(x, weights)) for x in X.tolist()]
    assert np.abs(theirs - mine).max() < 1e-3, 'the saved trees do not give the fitted scores'
    print('wrote', out.name, weights['blend'], weights['cut_free'], weights['cut_judged'])


if __name__ == '__main__':
    main()
