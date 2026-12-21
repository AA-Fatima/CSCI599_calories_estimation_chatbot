"""Run the matching evaluation.

    python -m app.evaluation.run_matching --system current --split dev --note "baseline"
    python -m app.evaluation.run_matching --system vector --split dev
    python -m app.evaluation.run_matching --system current --provider deepseek --split dev
    python -m app.evaluation.run_matching --rescore   # re-score saved runs on current data

Tune on dev only; run test only for final numbers. Every run writes
data/eval/results/<run>.json (per-case predictions) and appends one row to
data/eval/results/summary.csv with provider, model, date, git commit and a hash of
the eval data (cases + families), so numbers from different data are not mixed up.
One provider per run: the evaluation never falls back to another provider.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import json
import os
import subprocess
import sys
import time
from dataclasses import asdict
from datetime import UTC, datetime

from loguru import logger

from app.evaluation.matching import (
    EVAL_DIR,
    EVAL_FILE,
    FAMILIES_FILE,
    Prediction,
    PredItem,
    load_cases,
    load_families,
    load_family_defaults,
    score_case,
    summarize,
)
from app.evaluation.systems import SYSTEMS

LLM_SYSTEMS = {"current", "llm_hybrid", "v2"}
RESULTS_DIR = EVAL_DIR / "results"
SUMMARY_PATH = RESULTS_DIR / "summary.csv"
METRICS = [
    "cases",
    "case_accuracy_strict",
    "item_accuracy_strict",
    "strict_cases",
    "case_accuracy_lenient",
    "item_accuracy_lenient",
    "estimated_cases",
    "estimated_accuracy_lenient",
    "estimated_rate",
    "item_count_accuracy",
    "recall_at_5",
    "recall_cases",
    "errors",
]
SUMMARY_FIELDS = [
    "run",
    "date",
    "git_commit",
    "system",
    "provider",
    "model",
    "split",
    "note",
    *METRICS,
    "seconds",
    "eval_data_sha",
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


def eval_data_sha() -> str:
    h = hashlib.sha256()
    for path in (EVAL_FILE, FAMILIES_FILE):
        h.update(path.read_bytes())
    return h.hexdigest()[:12]


def summary_row(result: dict) -> dict:
    o = result["summary"]["overall"]
    return {
        **{k: result.get(k, "") for k in SUMMARY_FIELDS if k not in METRICS},
        **{k: o.get(k) for k in METRICS},
    }


def _match_owner(path) -> None:
    """Files written in the container belong to root; give them the results folder's owner."""
    st = RESULTS_DIR.stat()
    try:
        os.chown(path, st.st_uid, st.st_gid)
    except PermissionError:
        pass


def append_summary(result: dict) -> None:
    new_file = not SUMMARY_PATH.exists()
    with SUMMARY_PATH.open("a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=SUMMARY_FIELDS)
        if new_file:
            w.writeheader()
        w.writerow(summary_row(result))
    _match_owner(SUMMARY_PATH)


async def run(args: argparse.Namespace) -> dict:
    from app.database import AsyncSessionLocal

    cases = load_cases(args.split)
    if args.ids:
        cases = [c for c in cases if c["id"] in args.ids]
    if args.limit:
        cases = cases[: args.limit]
    families = load_families()
    defaults = load_family_defaults()
    system_cls = SYSTEMS[args.system]
    uses_llm = args.system in LLM_SYSTEMS
    system = system_cls(args.provider) if uses_llm else system_cls()
    info = system.describe()
    if uses_llm:  # one tiny call first: don't start a run with no credits or no network
        from app.ai.llm import get_llm_client

        provider = get_llm_client(args.provider).provider
        if await provider.complete_json("Return JSON.", 'Return {"ok": true}.', 10) is None:
            sys.exit(f"Provider '{provider.name}' does not answer (see the log above).")

    scores = []
    t0 = time.monotonic()
    for i, case in enumerate(cases, 1):
        async with AsyncSessionLocal() as db:
            try:
                pred = await system.predict(case["query"], case["country"], db)
            finally:
                await db.rollback()  # never keep what the pipeline writes
        s = score_case(case, pred, families, defaults=defaults)
        s.trace["candidates"] = pred.candidates
        scores.append(s)
        mark = "ok " if s.case_correct else "BAD"
        got = ", ".join(p["key"] or f"{p['kind']}:{p['label'][:40]}" for p in s.predicted)
        logger.info(f"[{i}/{len(cases)}] {mark} {case['id']} {case['query']!r} -> {got}")

    now = datetime.now(UTC)
    run_id = f"{now:%Y-%m-%d_%H%M%S}_{args.system}_{info['provider']}_{args.split}"
    partial = bool(args.ids or args.limit)
    summary = summarize(scores)
    # LLM failures (quota, outage) make "error" items: such a run measures the provider,
    # not the system, so it is saved but kept out of summary.csv.
    invalid = summary["errors"] > 0
    suffix = "-partial" if partial else "-invalid" if invalid else ""
    result = {
        "run": run_id,
        "date": now.isoformat(timespec="seconds"),
        "git_commit": _git_commit(),
        "system": args.system,
        **info,
        "split": args.split + suffix,
        "note": args.note,
        "seconds": round(time.monotonic() - t0, 1),
        "eval_data_sha": eval_data_sha(),
        "summary": summary,
        "cases": [asdict(s) for s in scores],
    }
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    (RESULTS_DIR / f"{run_id}.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8"
    )
    _match_owner(RESULTS_DIR / f"{run_id}.json")
    if invalid:
        logger.warning(f"{summary['errors']} cases with errors: run kept out of summary.csv")
    if not suffix:  # smoke tests and invalid runs don't go into the summary
        append_summary(result)
    return result


def rescore_all() -> None:
    """Re-score every saved run against the current eval data, from its stored predictions
    (no LLM calls), and rewrite summary.csv. A system's predictions don't depend on the eval
    data, so after a data or scoring fix all runs stay comparable."""
    current_sha = eval_data_sha()
    families = load_families()
    defaults = load_family_defaults()
    cases_by_id = {c["id"]: c for c in load_cases()}
    results = []
    for path in sorted(RESULTS_DIR.glob("*.json")):
        result = json.loads(path.read_text(encoding="utf-8"))
        split = result["split"].removesuffix("-partial").removesuffix("-invalid")
        expected_ids = {i for i, c in cases_by_id.items() if split == "all" or c["split"] == split}
        scores = []
        for old in result["cases"]:
            if old["id"] not in cases_by_id:
                continue  # case deleted since the run
            pred = Prediction(
                items=[PredItem(**p) for p in old["predicted"]],
                candidates=old["trace"].get("candidates", []),
                trace=old["trace"],
            )
            s = score_case(cases_by_id[old["id"]], pred, families, defaults=defaults)
            if "candidates" not in old["trace"]:  # older runs stored only the outcome
                s.recall_at_k = old["recall_at_k"]
            scores.append(s)
        missing = expected_ids - {s.id for s in scores}
        if missing and not result["split"].endswith("-partial"):
            print(f"{path.name}: {len(missing)} newer cases not in this run")
        result["summary"] = summarize(scores)
        result["cases"] = [asdict(s) for s in scores]
        result["eval_data_sha"] = current_sha
        result.setdefault("note", "")
        path.write_text(
            json.dumps(result, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8"
        )
        _match_owner(path)
        print(f"rescored: {path.name}")
        if not result["split"].endswith(("-partial", "-invalid")):
            results.append(result)
    SUMMARY_PATH.unlink(missing_ok=True)
    for r in sorted(results, key=lambda r: r["date"]):
        append_summary(r)


def _check_provider(provider: str | None) -> None:
    from app.ai.llm import get_llm_client

    client = get_llm_client(provider)
    if getattr(client.provider, "_client", None) is None:
        sys.exit(f"No API key for provider '{client.provider.name}': set it in backend/.env.")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--system", choices=sorted(SYSTEMS))
    p.add_argument("--split", choices=["dev", "test", "all"], default="dev")
    p.add_argument(
        "--provider",
        choices=["openai", "deepseek"],
        default=None,
        help="LLM provider for --system current (default: settings.llm_provider)",
    )
    p.add_argument("--note", default="", help="what changed, e.g. 'after normalize()'")
    p.add_argument("--limit", type=int, default=None, help="only the first N cases (smoke test)")
    p.add_argument("--ids", nargs="*", default=None, help="only these case ids")
    p.add_argument("--verbose", action="store_true", help="show the pipeline's own logs")
    p.add_argument("--rescore", action="store_true", help="re-score saved runs, rewrite summary")
    args = p.parse_args()

    if args.rescore:
        rescore_all()
        return
    if not args.system:
        p.error("--system is required")
    if args.system in LLM_SYSTEMS:
        _check_provider(args.provider)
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

    result = asyncio.run(run(args))
    o = result["summary"]["overall"]
    print(f"\n{result['run']}  ({result['provider']} / {result['model']})")
    print(f"commit {result['git_commit']}, eval data {result['eval_data_sha']}")
    for k in METRICS:
        print(f"  {k:28} {o[k]}")
    print("\n  by tag (cases, case_accuracy_lenient):")
    for t, v in result["summary"]["by_tag"].items():
        print(f"    {t:14} {v['cases']:4}  {v['case_accuracy_lenient']}")


if __name__ == "__main__":
    main()
