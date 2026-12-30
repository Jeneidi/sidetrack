"""Shared by run.py, train.py and evaluate.py: turn a saved pull request into what the tool sees."""
import json
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'scripts'), str(Path(__file__).resolve().parent)]
import suspicion  # noqa: E402
from model import WORK  # noqa: E402

STATUS = {'added': 'new', 'removed': 'deleted'}


def load(split):
    return json.loads((WORK / f'{split}.json').read_text())


def request(pr):
    return pr['request'] + '\n' + '\n'.join(pr['later'])


def tool_files(pr):
    out = []
    for f in pr['files']:
        lines = (f['patch'] or '').split('\n')
        out.append((f['path'], STATUS.get(f['status'], 'modified'),
                    [l[1:] for l in lines if l[:1] == '+'], [l[1:] for l in lines if l[:1] == '-']))
    return out


def prompt(pr):
    return suspicion.judge_prompt(pr['request'], pr['later'], [
        (f['path'], f['status'] + (f", was {f['prev']}" if f['prev'] else '') + f", +{f['add']} -{f['rem']}", f['patch'] or '')
        for f in pr['files']])
