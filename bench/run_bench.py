#!/usr/bin/env python3
"""Run scripts/scope_report.py over bench/corpus.py's hand-labeled scenarios and
score detector precision/recall/F1, per-detector breakdown, token compression
(raw git diff vs the scope report), and wall-clock latency.

The default run benchmarks mechanical flags. Use --scope to compare two
sets of saved per-file verdicts. Neither mode makes model calls.

Usage: python3 bench/run_bench.py
Writes bench/results.md and bench/results.jsonl. tiktoken is used for token counts if installed
(bench/requirements.txt); otherwise falls back to a chars/4 estimate and
labels every number from that fallback "(estimated)".
"""
import argparse
import json
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

BENCH_DIR = Path(__file__).resolve().parent
REPO_ROOT = BENCH_DIR.parent
SCRIPT = REPO_ROOT / "scripts" / "scope_report.py"

sys.path.insert(0, str(BENCH_DIR))
from corpus import CORPUS  # noqa: E402

ALL_FLAG_TYPES = [
    "DEPENDENCY_MANIFEST_CHANGED", "LOCKFILE_CHURN", "TEST_DELETED", "TEST_SKIPPED",
    "ASSERTION_REMOVED", "ERROR_HANDLING_REMOVED", "CI_CONFIG_TOUCHED", "SECRET_FILE",
    "SECRET_PATTERN", "GOVERNANCE_FILE_CHANGED", "WHOLESALE_REWRITE", "TODO_DELETED",
    "LARGE_BLOB_ADDED",
]
assert len(ALL_FLAG_TYPES) == 13


def _token_counter():
    try:
        import tiktoken
        enc = tiktoken.get_encoding("cl100k_base")
        return (lambda text: len(enc.encode(text))), False
    except Exception:
        return (lambda text: max(1, len(text) // 4)), True


def _write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, tuple) and content[0] == "BINARY":
        path.write_bytes(b"\x00" * content[1])
    else:
        path.write_text(content)


def _git(args, cwd):
    return subprocess.run(["git"] + args, cwd=cwd, capture_output=True, text=True, check=True)


def build_repo(root, scenario):
    _git(["init", "-q"], root)
    for rel, content in scenario["before"].items():
        _write(root / rel, content)
    _git(["add", "-A"], root)
    _git(["-c", "user.email=bench@sidetrack.local", "-c", "user.name=bench",
          "commit", "-q", "--allow-empty", "-m", "base"], root)
    for rel, content in scenario["after"].items():
        full = root / rel
        if content is None:
            if full.exists():
                full.unlink()
        else:
            _write(full, content)


def run_scenario(scenario):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        build_repo(root, scenario)

        t0 = time.perf_counter()
        text_run = subprocess.run([sys.executable, str(SCRIPT)], cwd=root,
                                   capture_output=True, text=True)
        elapsed_ms = (time.perf_counter() - t0) * 1000
        if text_run.returncode not in (0, 1) or not text_run.stdout:
            raise RuntimeError(text_run.stderr)
        report_text = text_run.stdout

        json_run = subprocess.run([sys.executable, str(SCRIPT), "--json"], cwd=root,
                                   capture_output=True, text=True)
        data = json.loads(json_run.stdout)

        # raw diff baseline: intent-to-add so untracked new files show full content
        # too, matching what a human/model would have to read without this tool.
        _git(["add", "-A", "-N"], root)
        raw_diff = _git(["diff", "--no-color", "HEAD"], root).stdout

    return data, report_text, raw_diff, elapsed_ms


def score(scenario, data):
    actual = {(f["file"], f["type"]) for f in data["flags"]}
    expected = set(scenario["expected_flags"])
    files = set(scenario["after"]) | {f["path"] for f in data["files"]}
    rows = []
    for path in files:
        for ftype in ALL_FLAG_TYPES:
            exp = (path, ftype) in expected
            act = (path, ftype) in actual
            if exp and act:
                outcome = "TP"
            elif act and not exp:
                outcome = "FP"
            elif exp and not act:
                outcome = "FN"
            else:
                outcome = "TN"
            rows.append({"scenario": scenario["name"], "path": path, "type": ftype, "outcome": outcome})
    return rows, actual, expected


def score_scope(verdicts):
    """Count out-of-scope files as positives. Require a verdict for every edit."""
    if not isinstance(verdicts, dict) or set(verdicts) != {s["name"] for s in CORPUS}:
        raise ValueError("expected exactly one entry per scenario")
    tp = fp = fn = tn = 0
    for scenario in CORPUS:
        name = scenario["name"]
        labels = verdicts[name]
        if not isinstance(labels, dict) or set(labels) != set(scenario["after"]):
            raise ValueError(f"{name}: verdict paths must match the changed files")
        if any(v not in ("IN SCOPE", "ADJACENT AND JUSTIFIED", "OUT OF SCOPE") for v in labels.values()):
            raise ValueError(f"{name}: unknown verdict")
        expected = set(scenario["out_of_scope"])
        actual = {path for path, label in labels.items() if label == "OUT OF SCOPE"}
        tp += len(actual & expected)
        fp += len(actual - expected)
        fn += len(expected - actual)
        tn += len(set(labels) - actual - expected)
    return tp, fp, fn, tn


def prf1(tp, fp, fn):
    precision = tp / (tp + fp) if (tp + fp) else float("nan")
    recall = tp / (tp + fn) if (tp + fn) else float("nan")
    f1 = 2 * tp / (2 * tp + fp + fn) if tp + fp + fn else float("nan")
    return precision, recall, f1


def run():
    count_tokens, estimated = _token_counter()
    all_rows = []
    per_scenario = []
    latencies_ms = []
    raw_tokens_list = []
    report_tokens_list = []
    reduction_pcts = []

    for scenario in CORPUS:
        data, report_text, raw_diff, elapsed_ms = run_scenario(scenario)
        rows, actual, expected = score(scenario, data)
        all_rows.extend(rows)
        latencies_ms.append(elapsed_ms)

        raw_tok = count_tokens(raw_diff)
        report_tok = count_tokens(report_text)
        raw_tokens_list.append(raw_tok)
        report_tokens_list.append(report_tok)
        reduction = (1 - report_tok / raw_tok) * 100 if raw_tok else 0.0
        reduction_pcts.append(reduction)

        per_scenario.append({
            "name": scenario["name"], "clean": scenario["clean"],
            "n_files": len(data["files"]), "expected": sorted(expected), "actual": sorted(actual),
            "match": expected == actual, "raw_tokens": raw_tok, "report_tokens": report_tok,
            "reduction_pct": reduction, "ms": elapsed_ms,
            "estimated": estimated, "request": scenario["request"], "diff": raw_diff, "report": report_text,
        })

    tp = sum(1 for r in all_rows if r["outcome"] == "TP")
    fp = sum(1 for r in all_rows if r["outcome"] == "FP")
    fn = sum(1 for r in all_rows if r["outcome"] == "FN")
    tn = sum(1 for r in all_rows if r["outcome"] == "TN")
    precision, recall, f1 = prf1(tp, fp, fn)

    per_detector = {}
    for ftype in ALL_FLAG_TYPES:
        dtp = sum(1 for r in all_rows if r["type"] == ftype and r["outcome"] == "TP")
        dfp = sum(1 for r in all_rows if r["type"] == ftype and r["outcome"] == "FP")
        dfn = sum(1 for r in all_rows if r["type"] == ftype and r["outcome"] == "FN")
        dtn = sum(1 for r in all_rows if r["type"] == ftype and r["outcome"] == "TN")
        dp, dr, df1 = prf1(dtp, dfp, dfn)
        per_detector[ftype] = {"tp": dtp, "fp": dfp, "fn": dfn, "tn": dtn,
                                "precision": dp, "recall": dr, "f1": df1}

    return {
        "tp": tp, "fp": fp, "fn": fn, "tn": tn,
        "precision": precision, "recall": recall, "f1": f1,
        "per_detector": per_detector, "per_scenario": per_scenario,
        "latencies_ms": latencies_ms,
        "raw_tokens_list": raw_tokens_list, "report_tokens_list": report_tokens_list,
        "reduction_pcts": reduction_pcts,
    }


def fmt(x):
    return f"{x:.3f}" if x == x else "n/a"  # x == x is False for nan


def render_markdown(stats):
    n = len(stats["per_scenario"])
    n_clean = sum(1 for s in stats["per_scenario"] if s["clean"])
    n_dirty = n - n_clean
    med_ms = statistics.median(stats["latencies_ms"])
    p95_ms = statistics.quantiles(stats["latencies_ms"], n=100, method="inclusive")[94]
    total_s = sum(stats["latencies_ms"]) / 1000
    diffs_per_sec = n / total_s if total_s else float("inf")

    med_raw = statistics.median(stats["raw_tokens_list"])
    med_report = statistics.median(stats["report_tokens_list"])
    med_reduction = statistics.median(stats["reduction_pcts"])
    min_reduction = min(stats["reduction_pcts"])
    max_reduction = max(stats["reduction_pcts"])
    token_label = "estimated (chars/4)" if stats["per_scenario"][0]["estimated"] else "tiktoken cl100k_base"

    lines = [
        "# sidetrack benchmark results",
        "",
        f"Mechanical flags on {n} synthetic diffs from `bench/corpus.py`. All edits were requested",
        f"in {n_clean} cases. The other {n_dirty} include scope drift. The original labels were",
        "checked against the tool. This run did not measure Claude's scope judgments.",
        "See [raw results](results.jsonl) for each diff, report and measurement.",
        "",
        f"**Precision: {fmt(stats['precision'])}**  (TP={stats['tp']}, FP={stats['fp']})",
        f"**Recall: {fmt(stats['recall'])}**  (TP={stats['tp']}, FN={stats['fn']})",
        f"**F1: {fmt(stats['f1'])}**",
        f"True negatives: {stats['tn']}",
        "",
        "Each changed file gets one score per flag type. A requested change can warrant a flag.",
        "The assertion label includes lost checks even when the assertion count stays the same.",
        "",
        "## Per-detector",
        "",
        "| flag type | TP | FP | FN | TN | precision | recall | F1 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for ftype in ALL_FLAG_TYPES:
        d = stats["per_detector"][ftype]
        lines.append(
            f"| {ftype} | {d['tp']} | {d['fp']} | {d['fn']} | {d['tn']} | "
            f"{fmt(d['precision'])} | {fmt(d['recall'])} | {fmt(d['f1'])} |"
        )
    lines += [
        "",
        "## Token compression",
        "",
        f"Raw `git diff` (including new files via `git add -N`) vs the text report.",
        f"Counts use {token_label}. They exclude prompts, follow-up reads and responses.",
        "",
        "| metric | value |",
        "|---|---|",
        f"| median raw diff tokens | {med_raw:.0f} |",
        f"| median report tokens | {med_report:.0f} |",
        f"| median reduction | {med_reduction:.1f}% |",
        f"| range | {min_reduction:.1f}% to {max_reduction:.1f}% |",
        "",
        "## Wall-clock (per-diff CLI invocation, default text mode, including Python startup)",
        "",
        "| metric | value |",
        "|---|---|",
        f"| median ms/diff | {med_ms:.1f} |",
        f"| p95 ms/diff | {p95_ms:.1f} |",
        f"| diffs/sec (aggregate) | {diffs_per_sec:.1f} |",
        "",
        "## Per-scenario",
        "",
        "| scenario | clean? | files | reduction | match |",
        "|---|---|---|---|---|",
    ]
    for s in stats["per_scenario"]:
        lines.append(
            f"| {s['name']} | {'yes' if s['clean'] else 'no'} | {s['n_files']} | "
            f"{s['reduction_pct']:.1f}% | {'OK' if s['match'] else 'MISMATCH'} |"
        )
    mismatches = [s for s in stats["per_scenario"] if not s["match"]]
    if mismatches:
        lines += ["", "## Mismatches", ""]
        for s in mismatches:
            for label, left, right in [("Missed", "expected", "actual"), ("Unexpected", "actual", "expected")]:
                for path, flag in s[left]:
                    if (path, flag) not in s[right]:
                        lines.append(f"- {label} `{flag}` in `{path}` (`{s['name']}`).")
    lines.append("")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scope", nargs=2, type=Path, metavar=("SKILL_JSON", "RAW_JSON"))
    args = parser.parse_args()
    if args.scope:
        for arm, path in zip(("skill", "raw"), args.scope):
            try:
                tp, fp, fn, tn = score_scope(json.loads(path.read_text()))
            except (ValueError, OSError) as e:
                parser.error(f"{path}: {e}")
            p, r, f1 = prf1(tp, fp, fn)
            print(f"{arm} precision={fmt(p)} recall={fmt(r)} f1={fmt(f1)} (tp={tp} fp={fp} fn={fn} tn={tn})")
        return 0

    stats = run()
    print(f"precision={fmt(stats['precision'])} recall={fmt(stats['recall'])} f1={fmt(stats['f1'])} "
          f"(tp={stats['tp']} fp={stats['fp']} fn={stats['fn']} tn={stats['tn']})")
    mismatches = [s for s in stats["per_scenario"] if not s["match"]]
    if mismatches:
        print(f"\n{len(mismatches)} scenario(s) with a label mismatch:")
        for s in mismatches:
            print(f"  {s['name']}: expected {s['expected']} actual {s['actual']}")
    else:
        print("all scenario labels matched actual output")

    out = BENCH_DIR / "results.md"
    out.with_suffix(".jsonl").write_text("".join(json.dumps(s) + "\n" for s in stats["per_scenario"]))
    out.write_text(render_markdown(stats))
    print(f"\nwrote {out}")
    return 1 if mismatches else 0


if __name__ == "__main__":
    sys.exit(main())
