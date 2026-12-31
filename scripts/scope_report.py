#!/usr/bin/env python3
"""
scope_report.py - deterministic scope-drift report for a git diff.

Mechanical half of the Sidetrack skill. Collects every changed file in a
git working tree (or a fixed ref range), computes churn and a directory
grouping, and flags high-signal red flags (new dependency, deleted/skipped
test, fewer assertion lines, removed error handling, CI/deploy config touched,
secret-shaped content, governance file touched, wholesale rewrite, deleted
TODO, large/vendored blob). With --request it also ranks the files by how
likely a reviewer is to say "this does not belong here" (see suspicion.py).
It never calls a model: a model's own scores can be passed in with --judged.

Usage:
    python3 scope_report.py                    # staged + unstaged vs HEAD
    python3 scope_report.py --base main         # main vs current working tree
    python3 scope_report.py --base "abc def"    # two fixed commits, no working tree
    python3 scope_report.py --json              # machine-readable
    python3 scope_report.py --fail-on medium    # exit 1 if medium+ flags exist
    python3 scope_report.py --request ask.txt   # rank the files against what was asked
    python3 scope_report.py --request ask.txt --prompt               # print the question for a model
    python3 scope_report.py --request ask.txt --judged scores.json   # rank with the model's answer
    python3 scope_report.py --selftest          # run built-in checks, no repo needed

Exit codes: 0 = clean (no flag at/above --fail-on), 1 = flags present, 2 = usage/repo error.
Stdlib only. No network, no third-party imports.
"""
import argparse
import json
import os
import re
import stat
import subprocess
import sys
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import suspicion  # noqa: E402

EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"  # git's universal empty-tree object

SEVERITY_ORDER = {"low": 0, "medium": 1, "high": 2}

MANIFEST_FILES = {
    "package.json", "requirements.txt", "requirements-dev.txt", "pyproject.toml",
    "go.mod", "Cargo.toml", "Gemfile",
}
LOCKFILES = {
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock",
    "Cargo.lock", "Gemfile.lock", "uv.lock", "Pipfile.lock", "composer.lock",
}
GOVERNANCE_FILES = {".gitignore", "LICENSE", "LICENSE.md", "LICENSE.txt"}
CI_BASENAMES = {
    ".gitlab-ci.yml", ".travis.yml", "Jenkinsfile", "vercel.json", "netlify.toml",
    "docker-compose.yml", "docker-compose.yaml",
}

TEST_PATH_RE = re.compile(
    r'(^|/)(tests?|spec|__tests__)/|(^|/)test_[^/]+\.[a-zA-Z]+$|_test\.[a-zA-Z]+$|'
    r'\.test\.[a-zA-Z]+$|\.spec\.[a-zA-Z]+$'
)
SKIP_PATTERNS = [
    (re.compile(r'@pytest\.mark\.skip'), 'pytest.mark.skip'),
    (re.compile(r'@pytest\.mark\.xfail'), 'pytest.mark.xfail'),
    (re.compile(r'unittest\.skip'), 'unittest.skip'),
    (re.compile(r'\.skip\('), '.skip('),
    (re.compile(r'\bxit\('), 'xit('),
    (re.compile(r'\bxdescribe\('), 'xdescribe('),
    (re.compile(r'\.only\('), '.only('),
    (re.compile(r'\bfit\('), 'fit('),
    (re.compile(r'\bfdescribe\('), 'fdescribe('),
    (re.compile(r't\.Skip\('), 't.Skip('),
]
ASSERT_RE = re.compile(
    r'\bassert\b|assertEqual|assertTrue|assertFalse|assertRaises|expect\(|'
    r'\.should\.|assert_equal|assert!\('
)
ERROR_RE = re.compile(
    r'\btry\s*:|\bexcept\b|\bcatch\s*\(|\.catch\(|\brescue\b|\bfinally\b|if\s+err\s*!=\s*nil'
)
TODO_RE = re.compile(r'\b(TODO|FIXME|XXX)\b')
VENDOR_RE = re.compile(r'(^|/)(node_modules|vendor|dist|build)(/|$)')
SECRET_FILENAME_RE = re.compile(
    r'^\.env(\..+)?$|^credentials\.json$|^secrets\.ya?ml$|^id_rsa(\.pub)?$|\.pem$|\.key$'
)
SECRET_CONTENT_RE = re.compile(
    r'-----BEGIN [A-Z ]*PRIVATE KEY-----|AKIA[0-9A-Z]{16}|sk-[A-Za-z0-9]{20,}|'
    r'gh[pousr]_[A-Za-z0-9]{20,}|xox[baprs]-[A-Za-z0-9-]{10,}|'
    r'(api[_-]?key|secret|password|token)\s*[:=]\s*[\'"][A-Za-z0-9_\-/+]{12,}[\'"]',
    re.IGNORECASE,
)

# Never sent to a model by --prompt, on top of the two patterns above.
# A name such as AWS_SECRET_ACCESS_KEY or db_password with a value in quotes, NAME=value without quotes, or an address with a password in it.
PRIVATE_CONTENT_RE = re.compile(
    r'(?i:(?:key|secret|passw(?:or)?d|passwd|pwd|token|credentials?)[\'"]?[ \t]{0,20}(?::=|=>|[:=])[ \t]{0,20}[a-z]{0,2}[\'"`][^\s\'"`]{8,}[\'"`])|'
    r'(?m:^[+-]?[ \t]{0,40}(?:export[ \t]{1,9})?[\'"]?(?i:[\w.-]{0,60}(?:key|secret|password|passwd|pwd|token))[\'"]?[ \t]{0,20}[:=][ \t]{0,20}[^\s\'"$<{(]{8,500}[ \t]*$)|'
    r'\b[a-zA-Z][\w+.-]{1,20}://[^\s/:@\'"]{0,100}:[^\s/@\'"${<]{3,200}@|\beyJ[\w-]{10,}\.[\w-]{5,}'
)
PRIVATE_FILENAME_RE = re.compile(
    r'\.env\b|^\.(npmrc|pypirc|netrc|pgpass|htpasswd)$|\.(p12|pfx|jks|keystore|ppk|kdbx|asc)$|^id_(rsa|dsa|ecdsa|ed25519)|'
    r'(credential|secret|service[-_]?account)[^/]*\.(json|ya?ml|toml|ini|txt|env|properties)$|^credentials$|\.tfvars$', re.IGNORECASE)


@dataclass
class Flag:
    type: str
    severity: str
    file: str
    line: Optional[int]
    detail: str


@dataclass
class FileChange:
    path: str
    status: str  # 'new' | 'modified' | 'deleted'
    added: int = 0
    removed: int = 0
    binary: bool = False
    added_lines: List[Tuple[int, str]] = field(default_factory=list)
    removed_lines: List[Tuple[int, str]] = field(default_factory=list)
    old_total_lines: Optional[int] = None
    new_total_lines: Optional[int] = None
    size_bytes: Optional[int] = None
    patch: str = ''
    linked: bool = False  # the file has a second name somewhere on this disk


def printable(text) -> str:
    """Paths and code come from the repo under review: no control characters reach the terminal."""
    return ''.join(c if c.isprintable() else c.encode('unicode_escape').decode() for c in str(text))


# ---------------------------------------------------------------- parsing --

DIFF_GIT_RE = re.compile(r'^diff --git a/(.*) b/(.*)$')
HUNK_RE = re.compile(r'^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@')


def parse_patch(patch_text: str) -> dict:
    """-U0 unified diff text -> {path: {'added_lines','removed_lines','binary'}}."""
    files = {}
    cur = None
    for line in patch_text.split('\n'):  # not splitlines(): a form feed inside a file is not a new line
        m = DIFF_GIT_RE.match(line)
        if m:
            path = m.group(2)
            cur = files.setdefault(path, {'added_lines': [], 'removed_lines': [], 'binary': False})
            in_hunk = False
            continue
        if cur is None:
            continue
        if line.startswith('Binary files'):
            cur['binary'] = True
            continue
        hm = HUNK_RE.match(line)
        if hm:
            in_hunk = True
            old_ln = int(hm.group(1))
            new_ln = int(hm.group(3))
            continue
        if not in_hunk:
            continue
        if line.startswith('+'):
            cur['added_lines'].append((new_ln, line[1:]))
            new_ln += 1
        elif line.startswith('-'):
            cur['removed_lines'].append((old_ln, line[1:]))
            old_ln += 1
    return files


def split_patches(patch_text: str) -> dict:
    """Unified diff text -> {path: its hunks}."""
    out = {}
    path = None
    for line in patch_text.split('\n'):
        m = DIFF_GIT_RE.match(line)
        if m:
            path = m.group(2)
            out[path] = []
        elif path is not None and (out[path] or line.startswith('@@')):
            out[path].append(line)
    return {p: '\n'.join(ls) for p, ls in out.items()}


def parse_numstat(text: str) -> dict:
    out = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        parts = line.split('\t')
        if len(parts) < 3:
            continue
        added, removed, path = parts[0], parts[1], parts[2]
        out[path] = (None if added == '-' else int(added), None if removed == '-' else int(removed))
    return out


def parse_namestatus(text: str) -> dict:
    out = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        parts = line.split('\t')
        status, path = parts[0], parts[1]
        out[path] = {'A': 'new', 'M': 'modified', 'D': 'deleted'}.get(status[0], 'modified')
    return out


def build_file_changes(numstat_text, namestatus_text, patch_text,
                        old_lines_fn=None, new_lines_fn=None, size_fn=None) -> List[FileChange]:
    numstat = parse_numstat(numstat_text)
    statuses = parse_namestatus(namestatus_text)
    patches = parse_patch(patch_text)
    changes = []
    for path, status in statuses.items():
        added, removed = numstat.get(path, (0, 0))
        pinfo = patches.get(path, {'added_lines': [], 'removed_lines': [], 'binary': False})
        binary = pinfo['binary'] or added is None
        fc = FileChange(
            path=path, status=status,
            added=added or 0, removed=removed or 0, binary=binary,
            added_lines=pinfo['added_lines'], removed_lines=pinfo['removed_lines'],
        )
        if status == 'modified' and old_lines_fn:
            fc.old_total_lines = old_lines_fn(path)
        if status != 'deleted' and new_lines_fn:
            fc.new_total_lines = new_lines_fn(path)
        if status == 'new' and size_fn:
            fc.size_bytes = size_fn(path)
        changes.append(fc)
    return changes


def read_worktree(full: str) -> Optional[bytes]:
    """What Git would store for this path: the target name of a link, never the content behind it."""
    try:
        mode = os.lstat(full).st_mode
        if stat.S_ISLNK(mode):
            return os.fsencode(os.readlink(full))
        if not stat.S_ISREG(mode):
            return None
        with open(os.open(full, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0)), 'rb') as f:
            return f.read()
    except OSError:
        return None


# A repository's own .git/config can name programs that `git diff` and `git status` start. None of them may run here.
SAFE_GIT = ['git', '-c', 'core.fsmonitor=false', '-c', 'core.hooksPath=' + os.devnull, '-c', 'core.quotepath=off',
            '-c', 'diff.noprefix=false', '-c', 'diff.mnemonicPrefix=false']


def git(args, cwd=None, off=(), **kw):
    """Run Git without the repository's hooks and monitors, and without fetching anything. off: more settings, see filters_off()."""
    env = {**os.environ, 'GIT_NO_LAZY_FETCH': '1', 'GIT_OPTIONAL_LOCKS': '0'}
    return subprocess.run([*SAFE_GIT, *off, *args], cwd=cwd, env=env, capture_output=True, **kw)


def filters_off(cwd) -> List[str]:
    """Settings that switch off the clean filters this repository sets for itself. Those of the user, such as Git LFS, stay on."""
    r = git(['config', '-z', '--show-scope', '--name-only', '--get-regexp', r'^filter\.'], cwd, text=True, errors='surrogateescape')
    if r.returncode not in (0, 1):      # 1: there are none
        raise ValueError(f'git config failed: {r.stderr.strip()}')
    parts, off = r.stdout.split('\0'), []
    for scope, key in zip(parts[::2], parts[1::2]):
        if scope in ('local', 'worktree'):
            if '=' in key:
                raise ValueError('this repository has a filter with "=" in its name, which cannot be switched off')
            off += ['-c', key + ('=false' if key.endswith('.required') else '=')]
    return off


def resolve_base_args(base: Optional[str], cwd: str) -> List[str]:
    if base:
        refs = base.split()
        if not 1 <= len(refs) <= 2 or any(r.startswith('-') for r in refs):
            print('error: --base takes one or two refs, and a ref cannot start with "-"', file=sys.stderr)
            sys.exit(2)
        return refs
    r = git(['rev-parse', '--verify', '-q', 'HEAD'], cwd, text=True)
    return ['HEAD'] if r.returncode == 0 else [EMPTY_TREE]


def collect_from_git(base: Optional[str]):
    def repo_error(message):
        print(f'error: {printable(message)}', file=sys.stderr)
        sys.exit(2)

    root = git(['rev-parse', '--show-toplevel'], text=True)
    if root.returncode != 0:
        repo_error('not inside a git repository')
    cwd = root.stdout.strip()
    base_args = resolve_base_args(base, cwd)
    fixed = len(base_args) == 2
    try:
        off = filters_off(cwd)
    except ValueError as e:
        repo_error(str(e))

    def g(extra):
        r = git(['diff', '--no-color', '--no-ext-diff', '--no-textconv', '--ignore-submodules=dirty', '--no-renames', *extra, *base_args, '--'],
                cwd, off, text=True, errors='replace')
        if r.returncode:
            repo_error(f'git diff failed: {r.stderr.strip()}')
        return r.stdout

    numstat_text = g(['--numstat'])
    namestatus_text = g(['--name-status'])
    patch_text = g(['-U0'])

    def ref_lines(ref, path):
        r = git(['cat-file', 'blob', f'{ref}:{path}'], cwd)
        return r.stdout.count(b'\n') if r.returncode == 0 and b'\0' not in r.stdout else None

    def new_lines_fn(path):
        if fixed:
            return ref_lines(base_args[1], path)
        data = read_worktree(os.path.join(cwd, path))
        return None if data is None or b'\0' in data else data.count(b'\n')

    def size_fn(path):
        if fixed:
            r = git(['cat-file', '-s', f'{base_args[1]}:{path}'], cwd)
            return int(r.stdout) if r.returncode == 0 else None
        try:
            return os.lstat(os.path.join(cwd, path)).st_size
        except OSError:
            return None

    changes = build_file_changes(numstat_text, namestatus_text, patch_text,
                                  lambda path: ref_lines(base_args[0], path), new_lines_fn, size_fn)
    patches = split_patches(g([]))
    for fc in changes:
        fc.patch = patches.get(fc.path, '')
    if fixed:
        return changes, base_args

    # untracked new files never show up in `git diff`
    tracked = {fc.path for fc in changes}
    st = git(['status', '--porcelain=v1', '--untracked-files=all', '--ignore-submodules=dirty'], cwd, off, text=True, errors='replace')
    if st.returncode:
        repo_error(f'git status failed: {st.stderr.strip()}')
    for line in st.stdout.splitlines():
        if not line.startswith('?? '):
            continue
        path = line[3:].strip()
        if path in tracked:
            continue
        data = read_worktree(os.path.join(cwd, path))
        if data is None:
            continue
        size = len(data)
        if b'\0' in data:
            changes.append(FileChange(path=path, status='new', binary=True, size_bytes=size))
            continue
        text = data.decode('utf-8', errors='replace')
        raw_lines = text.split('\n')
        if raw_lines and raw_lines[-1] == '':
            raw_lines.pop()
        added_lines = [(i + 1, l) for i, l in enumerate(raw_lines)]
        changes.append(FileChange(path=path, status='new', added=len(raw_lines),
                                   added_lines=added_lines, new_total_lines=len(raw_lines), size_bytes=size,
                                   patch=f'@@ -0,0 +1,{len(raw_lines)} @@\n' + '\n'.join('+' + l for l in raw_lines)))
    for fc in changes:
        try:
            info = os.lstat(os.path.join(cwd, fc.path))
            fc.linked = stat.S_ISREG(info.st_mode) and info.st_nlink > 1
        except OSError:
            pass
    return changes, base_args


# -------------------------------------------------------------- detectors --

def is_test_path(path: str) -> bool:
    return bool(TEST_PATH_RE.search(path))


def is_ci_or_deploy_path(path: str) -> bool:
    base = os.path.basename(path)
    if path.startswith('.github/workflows/') or path.startswith('.circleci/'):
        return True
    return base in CI_BASENAMES or base.startswith('Dockerfile')


def _first_line(fc: FileChange) -> Optional[int]:
    if fc.added_lines:
        return fc.added_lines[0][0]
    if fc.removed_lines:
        return fc.removed_lines[0][0]
    return None


def flags_dependency(fc: FileChange) -> List[Flag]:
    base = os.path.basename(fc.path)
    out = []
    if base in MANIFEST_FILES:
        out.append(Flag('DEPENDENCY_MANIFEST_CHANGED', 'medium', fc.path, _first_line(fc),
                         f'{base} changed: likely a new or updated dependency'))
    if base in LOCKFILES:
        out.append(Flag('LOCKFILE_CHURN', 'medium', fc.path, _first_line(fc),
                         f'{base} lockfile churned'))
    return out


def flags_test_deleted(fc: FileChange) -> List[Flag]:
    if fc.status == 'deleted' and is_test_path(fc.path):
        return [Flag('TEST_DELETED', 'high', fc.path, None,
                      'test file deleted (also fires if it was renamed to a non-test path)')]
    return []


def flags_test_skip_markers(fc: FileChange) -> List[Flag]:
    out = []
    for lineno, text in fc.added_lines:
        for pat, label in SKIP_PATTERNS:
            if pat.search(text):
                out.append(Flag('TEST_SKIPPED', 'high', fc.path, lineno,
                                 f'added {label}: {text.strip()[:80]}'))
                break  # one flag per line is enough signal, avoid duplicate noise
    return out


def flags_assertion_weakened(fc: FileChange) -> List[Flag]:
    added_n = sum(1 for _, t in fc.added_lines if ASSERT_RE.search(t))
    removed = [(ln, t) for ln, t in fc.removed_lines if ASSERT_RE.search(t)]
    if len(removed) > added_n:
        ln, t = removed[0]
        return [Flag('ASSERTION_REMOVED', 'high', fc.path, ln,
                      f'removed assertion not replaced: {t.strip()[:80]}')]
    return []


def flags_error_handling_removed(fc: FileChange) -> List[Flag]:
    added_n = sum(1 for _, t in fc.added_lines if ERROR_RE.search(t))
    removed = [(ln, t) for ln, t in fc.removed_lines if ERROR_RE.search(t)]
    if len(removed) > added_n:
        ln, t = removed[0]
        return [Flag('ERROR_HANDLING_REMOVED', 'high', fc.path, ln,
                      f'removed error handling: {t.strip()[:80]}')]
    return []


def flags_ci_config(fc: FileChange) -> List[Flag]:
    if is_ci_or_deploy_path(fc.path):
        return [Flag('CI_CONFIG_TOUCHED', 'high', fc.path, _first_line(fc), 'CI/deploy config touched')]
    return []


def flags_secrets(fc: FileChange) -> List[Flag]:
    out = []
    base = os.path.basename(fc.path)
    if SECRET_FILENAME_RE.search(base):
        out.append(Flag('SECRET_FILE', 'high', fc.path, None, 'credential-shaped file touched'))
    for lineno, text in fc.added_lines:
        if SECRET_CONTENT_RE.search(text):
            out.append(Flag('SECRET_PATTERN', 'high', fc.path, lineno, 'line matches a secret-like pattern'))
    return out


def flags_governance(fc: FileChange) -> List[Flag]:
    base = os.path.basename(fc.path)
    if base in GOVERNANCE_FILES:
        return [Flag('GOVERNANCE_FILE_CHANGED', 'medium', fc.path, _first_line(fc), f'{base} changed')]
    return []


def flags_wholesale_rewrite(fc: FileChange) -> List[Flag]:
    if fc.status != 'modified' or not fc.old_total_lines or fc.old_total_lines < 10:
        return []
    churn = fc.added + fc.removed
    denom = max(fc.old_total_lines, fc.new_total_lines or fc.old_total_lines, 1)
    ratio = churn / denom
    if ratio >= 0.7:
        return [Flag('WHOLESALE_REWRITE', 'medium', fc.path, None,
                      f'{churn} lines churned of ~{fc.old_total_lines} original ({ratio:.0%})')]
    return []


def flags_todo_deleted(fc: FileChange) -> List[Flag]:
    removed = [(ln, t) for ln, t in fc.removed_lines if TODO_RE.search(t)]
    added_n = sum(1 for _, t in fc.added_lines if TODO_RE.search(t))
    if removed and len(removed) > added_n:
        ln, t = removed[0]
        return [Flag('TODO_DELETED', 'low', fc.path, ln, f'marker removed without resolving: {t.strip()[:80]}')]
    return []


def flags_large_blob(fc: FileChange) -> List[Flag]:
    if fc.status == 'new' and (fc.binary or (fc.size_bytes or 0) > 500_000 or VENDOR_RE.search(fc.path)):
        size_label = f'{fc.size_bytes} bytes' if fc.size_bytes is not None else 'binary'
        return [Flag('LARGE_BLOB_ADDED', 'medium', fc.path, None,
                      f'large/generated/vendored file added ({size_label})')]
    return []


DETECTORS = [
    flags_dependency, flags_test_deleted, flags_test_skip_markers, flags_assertion_weakened,
    flags_error_handling_removed, flags_ci_config, flags_secrets, flags_governance,
    flags_wholesale_rewrite, flags_todo_deleted, flags_large_blob,
]


def run_detectors(changes: List[FileChange]) -> List[Flag]:
    flags = []
    for fc in changes:
        for det in DETECTORS:
            flags.extend(det(fc))
    return flags


# ---------------------------------------------------------------- grouping --

def group_by_directory(changes: List[FileChange]) -> dict:
    groups = {}
    for fc in changes:
        parts = fc.path.split('/')
        dir_parts = parts[:-1]
        group = '/'.join(dir_parts[:2]) if dir_parts else '.'
        groups.setdefault(group, []).append(fc)
    return groups


# --------------------------------------------------------------- suspects --

def rank_suspects(changes: List[FileChange], request: str, judged_text: Optional[str] = None):
    """-> (rows sorted by score, cut). flagged and strict: the score is above the usual or the strict line, both fitted in bench/real/train.py."""
    weights = suspicion.load_weights()
    # GitHub leaves such large patches out, so the fitting data never had their text. Same here.
    files = [(fc.path, fc.status, [], [], '') if fc.added + fc.removed > 3000 or len(fc.patch) > 95000 else
             (fc.path, fc.status, [t for _, t in fc.added_lines], [t for _, t in fc.removed_lines], fc.patch) for fc in changes]
    free = suspicion.score_files(files, request, weights)
    judged = suspicion.parse_judged(judged_text, [fc.path for fc in changes]) if judged_text is not None else None
    cut, strict = (weights[k + ('judged' if judged else 'free')] for k in ('cut_', 'strict_'))
    rows = []
    for fc, (p, why) in zip(changes, free):
        if judged:
            p = suspicion.blend(judged[fc.path], p, weights)
        rows.append({'path': fc.path, 'score': round(p, 3), 'flagged': p > cut, 'strict': p > strict, 'why': why})
    return sorted(rows, key=lambda r: (-r['score'], r['path'])), cut


def holds_secret(fc: FileChange) -> bool:
    if fc.linked:       # a hard link can be another name for a file outside the repository
        return True
    base = os.path.basename(fc.path)
    return bool(SECRET_FILENAME_RE.search(base) or PRIVATE_FILENAME_RE.search(base) or SECRET_CONTENT_RE.search(fc.patch)
                or PRIVATE_CONTENT_RE.search(fc.patch))


def model_prompt(changes: List[FileChange], request: str) -> str:
    status = {'new': 'added', 'deleted': 'removed'}
    return suspicion.judge_prompt(request, [
        (fc.path, f'{status.get(fc.status, fc.status)}, +{fc.added} -{fc.removed}',
         '(content left out: it may hold a secret)' if holds_secret(fc) else fc.patch) for fc in changes])


# ---------------------------------------------------------------- render --

def render_suspects(rows, cut) -> str:
    n = sum(r['flagged'] for r in rows)
    lines = [f'LOOK HERE FIRST ({n} of {len(rows)} files above the line at {cut:.2f})']
    for r in rows:
        # what the request says stays in sight, also when a model scored the file low
        if r['flagged'] or r in rows[:3] or r['why'][:1] in ([suspicion.FORBIDDEN], [suspicion.OUTSIDE]):
            lines.append(f"  {'>>' if r['flagged'] else '  '} {r['score']:.2f}  {printable(r['path'])}"
                         + (f"  ({', '.join(r['why'])})" if r['why'] else ''))
    return '\n'.join(lines)


def render_text(changes: List[FileChange], flags: List[Flag], base_args: List[str]) -> str:
    lines = []
    base_label = ' '.join(base_args)
    total_added = sum(fc.added for fc in changes)
    total_removed = sum(fc.removed for fc in changes)
    lines.append(f"Sidetrack scope report (base: {base_label})")
    lines.append(f"Files changed: {len(changes)}  (+{total_added} / -{total_removed})")
    lines.append("")
    status_label = {'new': 'NEW', 'modified': 'MODIFIED', 'deleted': 'DELETED'}
    for fc in sorted(changes, key=lambda f: f.path):
        churn = "(binary)" if fc.binary else f"(+{fc.added} / -{fc.removed})"
        lines.append(f"{status_label.get(fc.status, fc.status.upper()):9s} {printable(fc.path):<42s} {churn}")
    if not changes:
        lines.append("  (no changes)")
    lines.append("")
    lines.append("By directory:")
    groups = group_by_directory(changes)
    for group, members in sorted(groups.items()):
        n = len(members)
        a = sum(m.added for m in members)
        r = sum(m.removed for m in members)
        lines.append(f"  {printable(group):<24s} {n} file{'s' if n != 1 else ''}  (+{a} / -{r})")
    lines.append("")
    counts = {'high': 0, 'medium': 0, 'low': 0}
    for f in flags:
        counts[f.severity] += 1
    lines.append(f"RED FLAGS ({counts['high']} high, {counts['medium']} medium, {counts['low']} low)")
    for f in sorted(flags, key=lambda f: (-SEVERITY_ORDER[f.severity], f.file, f.line or 0)):
        loc = f"{f.file}:{f.line}" if f.line is not None else f.file
        lines.append(f"  [{f.severity.upper():6s}] {f.type:26s} {printable(loc):<44s} {printable(f.detail)}")
    if not flags:
        lines.append("  (none)")
    return "\n".join(lines)


def to_json(changes: List[FileChange], flags: List[Flag], base_args: List[str]) -> dict:
    groups = group_by_directory(changes)
    return {
        "base": ' '.join(base_args),
        "files": [
            {"path": fc.path, "status": fc.status, "added": fc.added, "removed": fc.removed, "binary": fc.binary}
            for fc in sorted(changes, key=lambda f: f.path)
        ],
        "directories": {
            g: {"files": [m.path for m in members],
                "added": sum(m.added for m in members),
                "removed": sum(m.removed for m in members)}
            for g, members in groups.items()
        },
        "flags": [
            {"type": f.type, "severity": f.severity, "file": f.file, "line": f.line, "detail": f.detail}
            for f in flags
        ],
        "summary": {
            "files_changed": len(changes),
            "total_added": sum(fc.added for fc in changes),
            "total_removed": sum(fc.removed for fc in changes),
            "flag_counts": {sev: sum(1 for f in flags if f.severity == sev) for sev in ("high", "medium", "low")},
        },
    }


# ------------------------------------------------------------------ tests --
# Named test_* functions, each covering one detector in both directions
# (fires / does not fire), plus one integration test of the diff parser.
# No framework: discovered via globals(), run with PASS/FAIL + a final count,
# same shape as safedeps/tests/test_offline.py.

def test_dependency_manifest_changed():
    assert any(f.type == 'DEPENDENCY_MANIFEST_CHANGED' for f in flags_dependency(
        FileChange('requirements.txt', 'modified', added=1, added_lines=[(5, 'requests==2.31.0')])))
    assert not flags_dependency(
        FileChange('README.md', 'modified', added=1, added_lines=[(5, 'some prose')]))


def test_lockfile_churn():
    assert any(f.type == 'LOCKFILE_CHURN' for f in flags_dependency(
        FileChange('package-lock.json', 'modified', added=50, removed=40, added_lines=[(1, 'x')])))
    assert not any(f.type == 'LOCKFILE_CHURN' for f in flags_dependency(
        FileChange('package.json', 'modified', added=1, added_lines=[(1, 'x')])))


def test_test_deleted():
    assert flags_test_deleted(FileChange('tests/test_login.py', 'deleted', removed=26))
    assert not flags_test_deleted(FileChange('src/app.py', 'modified', added=2, removed=1))


def test_test_skip_markers():
    assert flags_test_skip_markers(
        FileChange('tests/test_x.py', 'modified', added_lines=[(10, '    @pytest.mark.skip(reason="flaky")')]))
    assert not flags_test_skip_markers(
        FileChange('tests/test_x.py', 'modified', added_lines=[(10, '    def test_ok():')]))


def test_assertion_weakened():
    assert flags_assertion_weakened(FileChange(
        'tests/test_x.py', 'modified', removed_lines=[(12, '    assert response.status_code == 200')]))
    assert not flags_assertion_weakened(FileChange(
        'tests/test_x.py', 'modified',
        removed_lines=[(12, '    assert response.status_code == 200')],
        added_lines=[(12, '    assert response.status_code == 201')]))


def test_error_handling_removed():
    assert flags_error_handling_removed(FileChange(
        'src/net.py', 'modified', removed_lines=[(3, '    try:'), (5, '    except Exception:')]))
    assert not flags_error_handling_removed(FileChange(
        'src/net.py', 'modified', removed_lines=[(3, '    try:')], added_lines=[(3, '    try:')]))


def test_ci_config_touched():
    assert flags_ci_config(FileChange('.github/workflows/ci.yml', 'modified', removed_lines=[(4, '- run: pytest')]))
    assert not flags_ci_config(FileChange('src/ci_helper.py', 'modified'))


def test_secret_pattern():
    assert flags_secrets(FileChange(
        'src/config.py', 'modified', added_lines=[(1, 'AWS_KEY = "AKIAABCDEFGHIJKLMNOP"')]))
    assert not flags_secrets(FileChange(
        'src/config.py', 'modified', added_lines=[(1, 'API_KEY = os.environ["API_KEY"]')]))


def test_secret_file():
    assert any(f.type == 'SECRET_FILE' for f in flags_secrets(FileChange('.env', 'new')))
    assert not flags_secrets(FileChange('src/environment.py', 'new'))


def test_governance_file_changed():
    assert flags_governance(FileChange('.gitignore', 'modified', added_lines=[(1, '*.log')]))
    assert not flags_governance(FileChange('src/gitignore_parser.py', 'modified', added_lines=[(1, 'x = 1')]))


def test_wholesale_rewrite():
    assert flags_wholesale_rewrite(FileChange(
        'src/big.py', 'modified', added=60, removed=50, old_total_lines=100, new_total_lines=110))
    assert not flags_wholesale_rewrite(FileChange(
        'src/big.py', 'modified', added=5, removed=3, old_total_lines=100, new_total_lines=102))


def test_todo_deleted():
    assert flags_todo_deleted(FileChange(
        'src/x.py', 'modified', removed_lines=[(9, '# TODO: handle edge case')]))
    assert not flags_todo_deleted(FileChange(
        'src/x.py', 'modified',
        removed_lines=[(9, '# TODO: handle edge case')],
        added_lines=[(9, '# TODO: handle edge case differently')]))


def test_large_blob_added():
    assert flags_large_blob(FileChange('assets/bundle.min.js', 'new', size_bytes=600_000))
    assert not flags_large_blob(FileChange('src/small.py', 'new', size_bytes=500))


def test_patch_parser_line_numbers():
    # integration: patch parsing produces correct line numbers and status end-to-end
    numstat = "2\t1\tsrc/app.py\n0\t26\ttests/test_login.py\n"
    namestatus = "M\tsrc/app.py\nD\ttests/test_login.py\n"
    patch = (
        "diff --git a/src/app.py b/src/app.py\n"
        "index 111..222 100644\n"
        "--- a/src/app.py\n"
        "+++ b/src/app.py\n"
        "@@ -8,1 +8,2 @@\n"
        "-    return None\n"
        "+    return handle(x)\n"
        "+    return None\n"
    )
    changes = build_file_changes(numstat, namestatus, patch)
    by_path = {c.path: c for c in changes}
    assert by_path['src/app.py'].removed_lines == [(8, '    return None')]
    assert by_path['src/app.py'].added_lines == [(8, '    return handle(x)'), (9, '    return None')]
    assert by_path['src/app.py'].added == 2 and by_path['src/app.py'].removed == 1
    assert by_path['tests/test_login.py'].status == 'deleted'


TESTS = [v for k, v in sorted(globals().items()) if k.startswith('test_')]


def selftest() -> bool:
    failed = 0
    for t in TESTS:
        try:
            t()
            print(f"PASS  {t.__name__}")
        except AssertionError as e:
            failed += 1
            print(f"FAIL  {t.__name__}: {e}")
    print(f"\n{len(TESTS) - failed}/{len(TESTS)} passed")
    return failed == 0


# -------------------------------------------------------------------- cli --

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Deterministic scope-drift report for a git diff.")
    ap.add_argument('--base', help='ref to diff against the working tree (default: HEAD, i.e. staged + '
                                    'unstaged changes). Pass two space-separated refs, e.g. --base "main HEAD", '
                                    'to diff two fixed commits with no working-tree changes included.')
    ap.add_argument('--json', action='store_true', help='emit machine-readable JSON instead of the text report')
    ap.add_argument('--fail-on', choices=['low', 'medium', 'high', 'suspect', 'strict'], default='high',
                     help="exit 1 when a flag at or above this severity is present (default: high), or, with "
                          "suspect, when a file is ranked above the line, or strict, above a higher line with fewer "
                          "false alarms (both need --request)")
    ap.add_argument('--request', metavar='FILE', help='text file with what was asked ("-" for stdin): ranks the files')
    ap.add_argument('--prompt', action='store_true', help='print the question for a model and exit (needs --request)')
    ap.add_argument('--judged', metavar='FILE', help='JSON answer of the model to --prompt, mixed into the ranking')
    ap.add_argument('--selftest', action='store_true', help='run built-in self-checks and exit (no repo needed)')
    args = ap.parse_args(argv)

    if args.selftest:
        return 0 if selftest() else 1

    if not args.request and (args.prompt or args.judged or args.fail_on in ('suspect', 'strict')):
        ap.error('--prompt, --judged and --fail-on suspect or strict need --request')
    request = judged = None
    try:
        if args.request:
            request = sys.stdin.read() if args.request == '-' else open(args.request, encoding='utf-8').read()
            if not request.strip():
                ap.error('the request is empty')
        if args.judged:
            judged = open(args.judged, encoding='utf-8').read()
    except (OSError, UnicodeDecodeError) as e:
        ap.error(str(e))

    changes, base_args = collect_from_git(args.base)
    if args.prompt:
        print(''.join(c if c.isprintable() or c in '\n\t' else ' ' for c in
                      suspicion.JUDGE + '\n\n' + model_prompt(changes, request)))
        return 0
    flags = run_detectors(changes)
    suspects = None
    if request:
        try:
            suspects, cut = rank_suspects(changes, request, judged)
        except ValueError as e:
            ap.error(printable(e))

    if args.json:
        data = to_json(changes, flags, base_args)
        if suspects is not None:
            data['suspects'] = suspects
        print(json.dumps(data, indent=2))
    else:
        if suspects is not None:
            print(render_suspects(suspects, cut) + '\n')
        print(render_text(changes, flags, base_args))

    if args.fail_on in ('suspect', 'strict'):
        return 1 if any(r['flagged' if args.fail_on == 'suspect' else 'strict'] for r in suspects) else 0
    worst = max((SEVERITY_ORDER[f.severity] for f in flags), default=-1)
    return 1 if worst >= SEVERITY_ORDER[args.fail_on] else 0


if __name__ == '__main__':
    sys.exit(main())
