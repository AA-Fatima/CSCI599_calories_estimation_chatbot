"""Run the matching evaluation.

    python -m app.evaluation.run_matching --system current --split dev
    python -m app.evaluation.run_matching --system vector --split dev
    python -m app.evaluation.run_matching --system current --provider deepseek --split dev

Tune on dev only; run test only for final numbers. Every run writes
data/eval/results/<run>.json (per-case predictions) and appends one row to
data/eval/results/summary.csv with provider, model, date and git commit.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import subprocess
import sys
import time
from dataclasses import asdict
from datetime import UTC, datetime

from loguru import logger

from app.evaluation.matching import EVAL_DIR, load_cases, load_families, score_case, summarize
from app.evaluation.systems import SYSTEMS

RESULTS_DIR = EVAL_DIR / "results"
SUMMARY_FIELDS = [
    "run",
    "date",
    "git_commit",
    "system",
    "provider",
    "model",
    "split",
    "cases",
    "case_accuracy",
    "item_accuracy",
    "item_count_accuracy",
    "recall_at_5",
    "recall_cases",
    "errors",
    "seconds",
]


def _git_commit() -> str:
    # The backend container has no .git: pass GIT_COMMIT=$(git rev-parse --short HEAD).
    if os.environ.get("GIT_COMMIT"):
        return os.environ["GIT_COMMIT"]
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True
        )
        dirty = subprocess.run(
            ["git", "status", "--porcelain", "--", "app"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        return out.stdout.strip() + ("-dirty" if dirty else "")
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


async def run(
    system_name: str, split: str, provider: str | None, limit: int | None, ids: list[str] | None
) -> dict:
    from app.database import AsyncSessionLocal

    cases = load_cases(split)
    if ids:
        cases = [c for c in cases if c["id"] in ids]
    if limit:
        cases = cases[:limit]
    families = load_families()
    system = SYSTEMS[system_name](provider) if system_name == "current" else SYSTEMS[system_name]()
    info = system.describe()

    scores = []
    t0 = time.monotonic()
    for i, case in enumerate(cases, 1):
        async with AsyncSessionLocal() as db:
            try:
                pred = await system.predict(case["query"], case["country"], db)
            finally:
                await db.rollback()  # never keep what the pipeline writes
        s = score_case(case, pred, families)
        scores.append(s)
        mark = "ok " if s.case_correct else "BAD"
        got = ", ".join(p["key"] or f"{p['kind']}:{p['label'][:40]}" for p in s.predicted)
        logger.info(f"[{i}/{len(cases)}] {mark} {case['id']} {case['query']!r} -> {got}")
    seconds = round(time.monotonic() - t0, 1)

    now = datetime.now(UTC)
    run_id = f"{now:%Y-%m-%d_%H%M%S}_{system_name}_{info['provider']}_{split}"
    summary = summarize(scores)
    result = {
        "run": run_id,
        "date": now.isoformat(timespec="seconds"),
        "git_commit": _git_commit(),
        "system": system_name,
        **info,
        "split": split,
        "eval_file": "data/eval/matching_eval.json",
        "summary": summary,
        "cases": [asdict(s) for s in scores],
    }
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    (RESULTS_DIR / f"{run_id}.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8"
    )
    summary_path = RESULTS_DIR / "summary.csv"
    new_file = not summary_path.exists()
    with summary_path.open("a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=SUMMARY_FIELDS)
        if new_file:
            w.writeheader()
        w.writerow(
            {
                "run": run_id,
                "date": result["date"],
                "git_commit": result["git_commit"],
                "system": system_name,
                "provider": info["provider"],
                "model": info["model"],
                "split": split,
                **{k: summary["overall"][k] for k in SUMMARY_FIELDS if k in summary["overall"]},
                "seconds": seconds,
            }
        )
    return result


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--system", choices=sorted(SYSTEMS), required=True)
    p.add_argument("--split", choices=["dev", "test", "all"], default="dev")
    p.add_argument(
        "--provider",
        choices=["openai", "deepseek"],
        default=None,
        help="LLM provider for --system current (default: settings.llm_provider)",
    )
    p.add_argument("--limit", type=int, default=None, help="only the first N cases (smoke test)")
    p.add_argument("--ids", nargs="*", default=None, help="only these case ids")
    p.add_argument("--verbose", action="store_true", help="show the pipeline's own logs")
    args = p.parse_args()

    if args.split == "test":
        print("Running the TEST split: final numbers only, never tune on it.", file=sys.stderr)
    logger.remove()
    if args.verbose:
        logger.add(sys.stderr, level="DEBUG")
    else:
        logger.add(
            sys.stderr,
            level="INFO",
            filter=lambda r: r["name"] == "__main__" or r["name"].endswith("run_matching"),
        )

    result = asyncio.run(run(args.system, args.split, args.provider, args.limit, args.ids))
    o = result["summary"]["overall"]
    print(
        f"\n{result['run']}  ({result['provider']} / {result['model']}, commit {result['git_commit']})"
    )
    for k in (
        "cases",
        "case_accuracy",
        "item_accuracy",
        "item_count_accuracy",
        "recall_at_5",
        "recall_cases",
        "errors",
    ):
        print(f"  {k:20} {o[k]}")
    print("\n  by tag (cases, case_accuracy):")
    for t, v in result["summary"]["by_tag"].items():
        print(f"    {t:14} {v['cases']:4}  {v['case_accuracy']}")


if __name__ == "__main__":
    main()
