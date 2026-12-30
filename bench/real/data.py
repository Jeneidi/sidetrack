"""Shared by run.py, train.py and evaluate.py: turn a saved pull request into what the tool sees."""
import json
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'scripts'), str(Path(__file__).resolve().parent)]
import suspicion  # noqa: E402
from model import WORK  # noqa: E402

STATUS = {'added': 'new', 'removed': 'deleted'}


def load(split):
    """The saved pull requests. The request is cleaned here too, because the oldest sets were saved with GitHub's footer.
    Messages written after the pull request was opened ("later" in the oldest sets) are never passed to a method."""
    prs = json.loads((WORK / f'{split}.json').read_text())
    for p in prs:
        p['request'] = without_footer(p['request'])
    return prs


def without_footer(text):
    """GitHub adds a tips block of its own to the saved prompt. It is not what the person asked for."""
    return text.split('<!-- START COPILOT CODING AGENT TIPS')[0].strip()


def tool_files(pr):
    out = []
    for f in pr['files']:
        lines = (f['patch'] or '').split('\n')
        out.append((f['path'], STATUS.get(f['status'], 'modified'),
                    [l[1:] for l in lines if l[:1] == '+'], [l[1:] for l in lines if l[:1] == '-'], f['patch'] or ''))
    return out


def prompt(pr):
    return suspicion.judge_prompt(pr['request'], [
        (f['path'], f['status'] + (f", was {f['prev']}" if f['prev'] else '') + f", +{f['add']} -{f['rem']}", f['patch'] or '')
        for f in pr['files']])
