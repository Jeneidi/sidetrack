#!/usr/bin/env python3
"""Fit the free score and the blend on the dev repositories and write scripts/weights.json.
Prints out-of-fold numbers (ten folds, whole repositories held out of each)."""
import json
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from data import load, request, suspicion, tool_files
from evaluate import read_scores, summary

ALPHA = 20.0


def table(prs):
    X, y, repo, key = [], [], [], []
    for p in prs:
        for f, x in zip(p['files'], suspicion.features(tool_files(p), request(p))):
            X.append(list(x.values()))
            y.append(-1 if f['y'] is None else f['y'])
            repo.append(p['repo'])
            key.append((p['id'], f['path']))
    return np.array(X), np.array(y), np.array(repo), key, list(x)


def model():
    return make_pipeline(StandardScaler(), LogisticRegression(alpha=ALPHA, max_iter=5000))


def main():
    X, y, repo, key, names = table(load('dev'))
    X2, y2, repo2, _, _ = table(load('extra'))
    for use_extra in (False, True):
        free = np.zeros(len(y))
        for train, test in GroupKFold(10).split(X, y, repo):
            train = train[y[train] >= 0]
            more = (y2 >= 0) & ~np.isin(repo2, repo[test]) & use_extra
            fit = model().fit(np.r_[X[train], X2[more]], np.r_[y[train], y2[more]])
            free[test] = fit.predict_proba(X[test])[:, 1]
        print('free score, extra cases', use_extra, summary(y[y >= 0], free[y >= 0]))
    ok = y >= 0
    fit = model().fit(np.r_[X[ok], X2[y2 >= 0]], np.r_[y[ok], y2[y2 >= 0]])
    scale, lr = fit[0], fit[1]
    logit = np.vectorize(suspicion.logit)
    print('kinds', summary(y[ok], np.array([read_scores('dev', 'kinds')[k] for k in key])[ok]))
    # only part of the dev controls were judged, to keep the model cost down
    saved = read_scores('dev', 'judge')
    has = np.array([k in saved for k in key]) & ok
    judged = np.array([saved.get(k, 0.5) for k in key])
    Z = np.c_[logit(judged), logit(free)]
    mix = LogisticRegression(alpha=0.0, max_iter=5000).fit(Z[has], y[has])
    both = mix.predict_proba(Z)[:, 1]
    for name, s in (('free', free), ('judge', judged), ('judge + free', both)):
        print('judged part:', name, summary(y[has], s[has]))
    kept = y == 0
    weights = {
        'intercept': float(lr.intercept_[0]),
        'scorer': {n: round(float(c / s), 5) for n, c, s in zip(names, lr.coef_[0], scale.scale_)},
        'mean': {n: round(float(m), 5) for n, m in zip(names, scale.mean_)},
        'blend': [round(float(v), 4) for v in (*mix.coef_[0], mix.intercept_[0])],
        'cut_free': round(float(np.quantile(free[kept], .95)), 4),
        'cut_judged': round(float(np.quantile(both[has & kept], .95)), 4),
    }
    out = Path(suspicion.WEIGHTS_FILE)
    out.write_text(json.dumps(weights, indent=1) + '\n')
    print('wrote', out.name, weights['blend'], weights['cut_free'], weights['cut_judged'])


if __name__ == '__main__':
    main()
