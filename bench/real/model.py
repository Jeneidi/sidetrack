"""One Claude call through the logged-in CLI, cached by its exact text, with a spend cap."""
import hashlib
import json
import os
import subprocess
import threading
from pathlib import Path

WORK = Path(os.environ.get('SIDETRACK_WORK', Path(__file__).parent / 'work')).resolve()
CAP = float(os.environ.get('SIDETRACK_CAP', '15'))
RESERVE = 0.10  # held back for each call in flight, so parallel calls cannot pass the cap together
_lock = threading.Lock()
_running = 0


def spent():
    log = WORK / 'cost.jsonl'
    return sum(json.loads(l)['cost'] for l in log.read_text().splitlines()) if log.exists() else 0.0


def ask(prompt, system, model='claude-haiku-5-5', tag=''):
    global _running
    key = hashlib.sha256(json.dumps([prompt, system, model]).encode()).hexdigest()[:24]
    saved = WORK / 'cache' / f'{key}.json'
    if saved.exists():
        return json.loads(saved.read_text())['result']
    for d in ('cache', 'empty'):
        (WORK / d).mkdir(parents=True, exist_ok=True)
    with _lock:
        if spent() + RESERVE * (_running + 1) > CAP:
            raise SystemExit(f'spend cap of ${CAP} reached')
        _running += 1
    try:
        r = subprocess.run(['claude', '-p', '--model', model, '--setting-sources', '', '--strict-mcp-config', '--tools', '',
                            '--system-prompt', system, '--output-format', 'json', '--no-session-persistence'],
                           input=prompt, capture_output=True, text=True, cwd=WORK / 'empty', timeout=580)
        d = json.loads(r.stdout)
        with _lock, open(WORK / 'cost.jsonl', 'a') as f:
            f.write(json.dumps({'tag': tag, 'model': model, 'cost': d.get('total_cost_usd', 0)}) + '\n')
    finally:
        with _lock:
            _running -= 1
    if d.get('is_error'):
        raise RuntimeError(str(d)[:300])
    saved.write_text(json.dumps({'result': d['result'], 'tag': tag}))
    return d['result']


def first_json(text):
    start = min(i for i in (text.find('['), text.find('{')) if i >= 0)
    return json.loads(text[start:max(text.rfind(']'), text.rfind('}')) + 1])
