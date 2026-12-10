#!/usr/bin/env python3
"""Run named unittest targets sharded across worker processes.

Opt-in runner. The serial discover suite remains the canonical gate
(see AGENTS.md). This runner exists for fast local iteration on modules
piloted for parallel safety, where per-test-id outcomes were compared
against serial runs.

Usage, from the repository root:

    python3 tests/parallel_unittest.py tests.test_magpie
    python3 tests/parallel_unittest.py --jobs 8 tests.test_magpie tests.test_skills

--jobs defaults to 1. Serial mode runs the unsharded suite in-process.
Parallel mode spawns workers and reloads each test id per worker, which
repeats setUpClass/tearDownClass for every test. Only use modules piloted
for that behavior. Exit status is 0 only when every expected test id
completed exactly once with no failures, errors, or unexpected successes.
Skips and expected failures are valid outcomes.

Piloted per-id against serial on macOS (2026-12-10), parallel-safe:
tests.test_magpie (583.08s -> 102.46s at 8 jobs, 292/292 identical),
tests.test_skills (30/30), tests.test_agent_updates (17/17),
tests.test_proxy_launch (identical solo; binds fixed port 7897, so do not
combine with tests.test_proxy in one parallel run).
Excluded: tests.test_agents (one case breaches its 30s subprocess timeout
under load; passes serially), tests.test_verified_releases (fails serially
on macOS and inflates ~10x under parallel load), tests.test_shell_behavior
and tests.test_windows_deployment (hollow here: nearly all skipped).
Re-pilot any module before adding it to this list.
"""
from __future__ import annotations

import argparse
import io
import json
import multiprocessing
import os
import sys
import time
import traceback
import unittest
from collections import Counter
from pathlib import Path

BAD_CATEGORIES = {"failed", "error", "unexpected_success", "internal"}


def repo_root() -> Path:
    cwd = Path.cwd()
    if (cwd / "bootstrap.sh").is_file():
        return cwd
    return Path(__file__).resolve().parents[1]


def flatten(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from flatten(item)
        else:
            yield item


def classify(result) -> str:
    if result.errors:
        return "error"
    if result.failures:
        return "failed"
    if result.unexpectedSuccesses:
        return "unexpected_success"
    if result.skipped:
        return "skipped"
    if result.expectedFailures:
        return "expected_failure"
    return "passed"


def collect_categories(result):
    by_id = {}
    for test, _trace in result.failures:
        by_id[test.id()] = "failed"
    for test, _trace in result.errors:
        by_id[test.id()] = "error"
    for test in result.unexpectedSuccesses:
        by_id[test.id()] = "unexpected_success"
    for test, _reason in result.skipped:
        by_id[test.id()] = "skipped"
    for test, _trace in result.expectedFailures:
        by_id.setdefault(test.id(), "expected_failure")
    return by_id


def run_one(job):
    expected_id, repo = job
    started = time.monotonic()
    try:
        suite = unittest.defaultTestLoader.loadTestsFromName(expected_id)
        stream = io.StringIO()
        result = unittest.TextTestRunner(stream=stream, verbosity=0).run(suite)
        category = classify(result)
        detail = ""
        if category in BAD_CATEGORIES:
            chunks = [trace for _t, trace in
                      list(result.failures) + list(result.errors)]
            detail = "\n".join(chunks)[-3000:]
        return {"id": expected_id, "category": category,
                "tests_run": result.testsRun,
                "elapsed": round(time.monotonic() - started, 3),
                "detail": detail}
    except Exception:
        return {"id": expected_id, "category": "internal", "tests_run": 0,
                "elapsed": round(time.monotonic() - started, 3),
                "detail": traceback.format_exc()[-3000:]}


def init_worker(repo):
    sys.path.insert(0, repo)
    sys.path.insert(0, os.path.join(repo, "tests"))


def load_suite(targets):
    combined = unittest.TestSuite()
    for target in targets:
        combined.addTests(unittest.defaultTestLoader.loadTestsFromName(target))
    return combined


def summarize(targets, jobs, wall, expected_ids, outcomes, accounting_ok,
              sum_elapsed=None):
    categories = Counter(o["category"] for o in outcomes)
    summary = {
        "targets": targets,
        "expected": len(expected_ids),
        "completed": len(outcomes),
        "tests_run": sum(o.get("tests_run", 0) for o in outcomes),
        "jobs": jobs,
        "wall_s": round(wall, 2),
        "categories": dict(sorted(categories.items())),
        "failed": sorted(o["id"] for o in outcomes
                         if o["category"] in BAD_CATEGORIES),
        "skipped": sorted(o["id"] for o in outcomes
                          if o["category"] == "skipped"),
        "accounting_ok": accounting_ok,
    }
    if sum_elapsed is not None:
        summary["sum_elapsed_s"] = round(sum_elapsed, 2)
    return summary


def run_parallel(targets, jobs, repo):
    suite = load_suite(targets)
    tests = list(flatten(suite))
    expected_ids = [t.id() for t in tests]
    if not expected_ids:
        print("SUMMARY " + json.dumps(
            {"targets": targets, "error": "empty selection"}), flush=True)
        return 2
    workers = min(jobs, len(expected_ids))
    jobs_spec = [(test_id, str(repo)) for test_id in expected_ids]
    outcomes = []
    internal_error = ""
    started = time.monotonic()
    ctx = multiprocessing.get_context("spawn")
    try:
        with ctx.Pool(workers, initializer=init_worker,
                      initargs=(str(repo),)) as pool:
            for i, outcome in enumerate(
                    pool.imap_unordered(run_one, jobs_spec, chunksize=1), 1):
                outcomes.append(outcome)
                if i % 25 == 0 or i == len(jobs_spec):
                    print(f"  {i}/{len(jobs_spec)}", flush=True)
    except Exception:
        internal_error = traceback.format_exc()
    wall = time.monotonic() - started
    returned = Counter(o["id"] for o in outcomes)
    accounting_ok = (not internal_error
                     and returned == Counter(expected_ids)
                     and all(o.get("tests_run", 0) >= 1 for o in outcomes))
    summary = summarize(targets, jobs, wall, expected_ids, outcomes,
                        accounting_ok,
                        sum_elapsed=sum(o.get("elapsed", 0) for o in outcomes))
    print("SUMMARY " + json.dumps(summary), flush=True)
    if internal_error:
        print("INTERNAL ERROR\n" + internal_error[-3000:], flush=True)
        return 2
    if not accounting_ok:
        print("ACCOUNTING MISMATCH expected-vs-returned "
              f"missing={sorted((Counter(expected_ids) - returned).elements())} "
              f"extra={sorted((returned - Counter(expected_ids)).elements())}",
              flush=True)
        return 2
    for outcome in outcomes:
        if outcome["category"] in BAD_CATEGORIES:
            print(f"{outcome['category'].upper()} {outcome['id']}\n"
                  f"{outcome['detail']}", flush=True)
    bad = any(o["category"] in BAD_CATEGORIES for o in outcomes)
    return 1 if bad else 0


def run_serial(targets):
    suite = load_suite(targets)
    expected_ids = [t.id() for t in flatten(suite)]
    if not expected_ids:
        print("SUMMARY " + json.dumps(
            {"targets": targets, "error": "empty selection"}), flush=True)
        return 2
    started = time.monotonic()
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    wall = time.monotonic() - started
    by_id = collect_categories(result)
    outcomes = [{"id": test_id,
                 "category": by_id.get(test_id, "passed"),
                 "tests_run": 1} for test_id in expected_ids]
    accounting_ok = result.testsRun == len(expected_ids)
    summary = summarize(targets, 1, wall, expected_ids, outcomes, accounting_ok)
    print("SUMMARY " + json.dumps(summary), flush=True)
    if not accounting_ok:
        return 2
    bad = bool(result.failures or result.errors or result.unexpectedSuccesses)
    return 1 if bad else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--jobs", type=int, default=1,
                        help="worker processes (default 1 = serial in-process)")
    parser.add_argument("targets", nargs="+",
                        help="dotted unittest names, e.g. tests.test_magpie")
    args = parser.parse_args(argv)
    if args.jobs < 1:
        parser.error("--jobs must be at least 1")

    repo = repo_root()
    sys.path.insert(0, str(repo))
    sys.path.insert(0, str(repo / "tests"))
    print(f"targets={args.targets} jobs={args.jobs}", flush=True)
    if args.jobs == 1:
        return run_serial(args.targets)
    return run_parallel(args.targets, args.jobs, repo)


if __name__ == "__main__":
    raise SystemExit(main())
