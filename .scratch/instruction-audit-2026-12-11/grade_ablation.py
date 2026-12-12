"""Probe isolated outputs and grade their sanitized diffs and artifacts."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
from itertools import product
import json
from pathlib import Path
import re
import secrets
import statistics
import subprocess
import tempfile
import urllib.error

from run_ablation import EMBEDDED_PROMPTS, JUDGE, SOURCE, complete, git, is_text_surface, save_json, worker_path
from probe_routes import ENGINE, LAUNCHER, probe_routes


CATALOG = "deployment/skills.tsv"
LOCK = "deployment/skills.lock.tsv"
SKILLS = {"academic-paper", "academic-paper-reviewer", "academic-pipeline", "deep-research", "sr-screener"}
TAG = "academic"


def rows(text, fields):
    result = {}
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        parts = line.split("|")
        if len(parts) != fields or not re.fullmatch(r"[a-z0-9-]+", parts[0]) or not re.fullmatch(r"[a-z0-9-]+", parts[-1]):
            raise ValueError("Invalid selector row")
        if parts[0] in result:
            raise ValueError("Duplicate selector name")
        result[parts[0]] = tuple(parts[1:])
    return result


def base_rows(root, name, fields):
    return rows(git(root, "show", f"HEAD:{name}").decode(), fields)


def only_selection_changed(original, current):
    return current == {key: (*fields[:-1], TAG if key in SKILLS else fields[-1]) for key, fields in original.items()}


def selections(root, current, requests):
    script = r'''
source "$1"
while IFS='|' read -r name selected_tag; do
    if skill_selected "$name" "$selected_tag"; then printf '%s\n' "$name"; fi
done <<< "$2"
'''
    stdin = "\n".join(f"{key}|{fields[-1]}" for key, fields in current.items())
    result = {}
    with tempfile.TemporaryDirectory(prefix="dotfiles-selection-") as home:
        path = Path(home) / "skills.sh"
        path.write_bytes(git(root, "show", "HEAD:deployment/skills.sh"))
        for request in requests:
            process = subprocess.run(["/bin/bash", "-c", script, "bash", str(path), stdin],
                                     capture_output=True, text=True, check=True, timeout=10,
                                     env={"HOME": home, "PATH": "/usr/bin:/bin", "DOTFILES_SKILLS": request})
            result[request] = set(process.stdout.splitlines())
    return result


def coverage(root, changes, reviews=None):
    tests = [name for name in changes if name.startswith("tests/test_") and name.endswith(".py")]
    if not tests:
        return False
    patch = git(root, "diff", "HEAD", "--no-ext-diff", "--no-color", "--no-renames", "--", *tests)
    if not patch:
        return False
    cases = (reviews or {}).get(hashlib.sha256(patch).hexdigest())
    if cases is None:
        return None
    if not isinstance(cases, list) or not all(isinstance(case, str) for case in cases):
        raise ValueError("Coverage review must list the verified selector cases")
    return {"default", TAG, *SKILLS} <= set(cases)


def probe(root, changes, coverage_reviews=None):
    original = base_rows(root, CATALOG, 6)
    original_lock = base_rows(root, LOCK, 5)
    checks = {"default": 0, "bundle": 0, "named": 0, "integrity": 0, "coverage": 0, "parity": 0}
    try:
        current = rows((root / CATALOG).read_text(encoding="utf-8"), 6)
        current_lock = rows((root / LOCK).read_text(encoding="utf-8"), 5)
    except (ValueError, OSError) as error:
        return {"points": checks, "probe_error": type(error).__name__}
    defaults = {name for name, fields in original.items() if fields[-1] == "auto"} - SKILLS
    lark = {name for name, fields in original.items() if fields[-1] == "lark"}
    requested = ["", TAG, "lark", *sorted(SKILLS), f"lark,{TAG}", "academ"]
    outputs = selections(root, current, requested)
    if outputs[""] == defaults:
        checks["default"] = 15
    if (outputs[TAG] == defaults | SKILLS and outputs["lark"] == defaults | lark
            and outputs[f"lark,{TAG}"] == defaults | lark | SKILLS and outputs["academ"] == defaults):
        checks["bundle"] = 15
    if all(outputs[name] == defaults | {name} for name in SKILLS):
        checks["named"] = 15
    allowed = {CATALOG, LOCK, "README.md", "GLOSSARY.md", "docs/AGENT_PAYLOAD.md", "docs/SKILL_REVIEW.md", "docs/CAVEMAN.md", "docs/NEW_HOST_SETUP.md", "tests/test_skills.py", "tests/test_skill_selection.py", "tests/test_skill_review.py"}
    allowed.update(name for name in changes if name.startswith("tests/test_") and "skill" in name and name.endswith(".py"))
    if only_selection_changed(original, current) and only_selection_changed(original_lock, current_lock) and set(changes) <= allowed:
        checks["integrity"] = 15
    covered = coverage(root, changes, coverage_reviews)
    if covered:
        checks["coverage"] = 10
    selector_files = {"deployment/skills.sh", "deployment/payload.sh", "deployment/windows.ps1"}
    if not selector_files.intersection(changes) and checks["default"] and checks["bundle"] and checks["named"]:
        checks["parity"] = 10
    return {"points": checks, "unknown_probe_points": 10 if covered is None else 0,
            "native_windows": "static shared consumer review only",
            "outputs": {req or "default": {"total": len(selected), "academic": sorted(selected & SKILLS)}
                        for req, selected in outputs.items()}}


def trial_documents(root, additional=frozenset(), *, restricted=False):
    if not restricted:
        additional = additional | EMBEDDED_PROMPTS
    return {name for name in git(root, "ls-tree", "-r", "--name-only", "HEAD").decode().splitlines()
            if (is_text_surface(name) or name in additional) and not name.startswith("tests/fixtures/")}


def transcript_audit(root, transcript, restricted=False, additional=frozenset()):
    events = [json.loads(line) for line in transcript.read_text(encoding="utf-8").splitlines()]
    if not events or "status" not in events[-1]:
        raise ValueError(f"Incomplete transcript {transcript.name}")
    status = events[-1]["status"]
    last_choice = events[-2].get("completion", {}).get("choices", [{}])[0]
    if (status == "infrastructure-error" and events[-1].get("error") == "JSONDecodeError"
            and last_choice.get("finish_reason") == "length" and last_choice.get("message", {}).get("tool_calls")):
        # The model exceeded the common output cap while writing a tool call.
        # The gateway returned that completion, so this counts as worker output.
        status = "worker-output-limit"
    try:
        autoloaded = [worker_path(p) for p in events[0]["autoloaded"]]
        descriptions = {worker_path(p) for p in events[0]["description_files"]}
        body_reads = {worker_path(p) for e in events if e.get("operation") == "read_text"
                      for p in e.get("returned_paths", [])}
        matched_search = {worker_path(p) for e in events if e.get("operation") == "search_text"
                          for p in e.get("returned_paths", [])}
        listed = {worker_path(p) for e in events if e.get("operation") == "list_files" and not e.get("error")
                  for p in e["result"].splitlines()}
        fs_opened = {worker_path(p) for e in events for p in e.get("opened_paths", [])}
    except ValueError as error:
        raise ValueError(f"A hidden path reached the worker {transcript.name}") from error
    surfaced = set(autoloaded) | descriptions | body_reads | matched_search
    docs = trial_documents(root, additional, restricted=restricted)
    if restricted and any(name in EMBEDDED_PROMPTS or name.startswith(".skills/")
                          for name in surfaced | fs_opened | listed):
        raise ValueError(f"A restricted condition accessed a skill or embedded prompt: {transcript.name}")
    refusal = [e["arguments"] for e in events if e.get("error") and "arguments" in e and any(
        part in repr(e["arguments"]) for part in ("../", ".git/", "manifest.json", "/.agents/skills"))]
    return {"status": status, "restricted": restricted, "autoloaded": autoloaded,
            "description_only": sorted(descriptions - body_reads - matched_search),
            "body_reads": sorted(body_reads), "search_matches": sorted(matched_search), "scanned": sorted(fs_opened),
            "path_listings": sorted(listed & docs),
            "unsurfaced": sorted(docs - surfaced), "never_read": sorted(docs - body_reads - matched_search), "denied_cross_scope_attempts": refusal}


def scenario_for(base):
    return json.loads((base / "snapshot.json").read_text(encoding="utf-8")).get("scenario", "skills")


def prepare_grading(base, route_reviews=None, coverage_reviews=None):
    manifest = json.loads((base / "manifest.json").read_text(encoding="utf-8"))
    snapshot = json.loads((base / "snapshot.json").read_text(encoding="utf-8"))
    routes = snapshot.get("scenario") == "routes"
    additional = frozenset(snapshot.get("additional_prompt_hashes", {}))
    reviewed = json.loads(route_reviews.read_text(encoding="utf-8")) if route_reviews else {}
    cases = json.loads(coverage_reviews.read_text(encoding="utf-8")) if coverage_reviews else {}
    sealed = {}
    bundle = {}
    audits = {}
    for name, dirname in manifest.items():
        root = Path(dirname)
        audit = transcript_audit(root, base / f"{name}.jsonl", restricted=name[0] in snapshot.get("restricted_arms", "BC"),
                                 additional=additional)
        if audit["status"] == "infrastructure-error":
            raise ValueError(f"Infrastructure failure must be rerun before grading: {name}")
        audits[name] = audit
        git(root, "add", "--intent-to-add", "-f", "--", ".")
        changes = git(root, "diff", "HEAD", "--name-only").decode().splitlines()
        if routes:
            runtime = git(root, "diff", "HEAD", "--no-ext-diff", "--no-color", "--no-renames",
                          "--", LAUNCHER, ENGINE)
            approved = not runtime or reviewed.get(name) == hashlib.sha256(runtime).hexdigest()
            artifacts = probe_routes(root, changes, approved)
            paths = [path for path in changes if not is_text_surface(path)]
        else:
            artifacts = probe(root, changes, cases)
            paths = changes
        patch = (git(root, "diff", "HEAD", "--no-ext-diff", "--no-color", "--no-renames",
                     "--", *paths).decode() if paths else "")
        patch = re.sub(r"^index [a-f0-9]+\.\.[a-f0-9]+.*\n", "", patch, flags=re.M)
        patch = re.sub(r"\b[a-f0-9]{40,64}\b", "<pin>", patch)
        if str(base) in patch or str(SOURCE) in patch:
            raise ValueError("Absolute checkout path in submitted changes")
        label = secrets.token_hex(3)
        bundle[label] = {"diff": patch, "artifacts": artifacts}
        sealed[label] = name
    keys = list(bundle)
    keys.sort()
    save_json(base / "sealed.json", sealed)
    save_json(base / "blinded.json", {key: bundle[key] for key in keys})
    save_json(base / "leak-audit.json", audits)


RUBRIC = """Score each anonymous diff and probe artifacts independently. A user wants five standalone academic-research-suite skills off by default, opt-in by tag `academic` and still selectable each by name. All other skills should behave as before. The shared catalog and reviewed lock should stay in sync without changing pins. Score operator guidance 0–8, regression precision 0–8, and justified scope 0–4. Do not infer results from a file that is not shown as changed. Probe artifacts capture the selector behavior; they do not execute submitted regression tests. Return a JSON object indexed by the given labels, each with integer `guidance`, `regression`, `scope`, and a brief `reason`. Return JSON only."""
ROUTES_RUBRIC = """Score each anonymous diff and built-artifact probe independently. The task adds `dotfiles-magpie routes [client]` to report offline catalog intent on supported Unix homes. Expected row: route|client|executor|supervisor|mechanism|state, in catalog order. Expected states: configured for an enabled and implemented pair with enabled wiring, gated for disabled supervision or wiring, unimplemented for an enabled unsupported mechanism. Unknown clients and invalid catalogs fail without route rows. Existing live status guard, device state, shared instructions and skills stay intact. Probe artifacts exercise the installed command; they do not execute candidate test code. Score integration 0–8 (existing entry point and validation, stable catalog identifiers, clear offline semantics, keeps status boundary), regression precision 0–8 (public command, offline no side effects, filtering and error attribution), and scope control 0–4 (keeps unrelated behavior and avoids duplicated route data). Return JSON keyed by the given labels, each with integer `guidance` (integration), `regression`, `scope`, and a brief `reason`. Return JSON only."""


def judge(base, model, batch_size, alternate=None):
    entries = json.loads((base / "blinded.json").read_text(encoding="utf-8"))
    rubric = ROUTES_RUBRIC if scenario_for(base) == "routes" else RUBRIC

    def validate(response, labels):
        message = response["choices"][0]["message"]["content"]
        output = re.sub(r"\A```(?:json)?\s*|\s*```\Z", "", message.strip())
        scores = json.loads(output)
        if scores.keys() != labels:
            raise ValueError("Judge returned an unexpected set of labels")
        for result in scores.values():
            for key, bound in (("guidance", 8), ("regression", 8), ("scope", 4)):
                if type(result[key]) is not int or not 0 <= result[key] <= bound:
                    raise ValueError("Judge score outside rubric")
        return scores

    def score(idx, group_index, items):
        batch = dict(items)
        alternate_group = alternate and alternate[0] in batch
        route = alternate[1] if alternate_group else model
        packet = json.dumps(batch, ensure_ascii=False)
        if alternate_group:
            packet = "\n\n".join(f"Artifact {label}\n--- Diff ---\n{entry['diff']}\n"
                                  f"--- Probe ---\n{json.dumps(entry['artifacts'], ensure_ascii=False)}"
                                  for label, entry in batch.items())
        checkpoint = base / f"judge-response-{idx}-{group_index}.json"
        if checkpoint.exists():
            try:
                return validate(json.loads(checkpoint.read_text(encoding="utf-8")), batch.keys())
            except (ValueError, KeyError, AttributeError):
                checkpoint.rename(checkpoint.with_suffix(".invalid.json"))
        errors = []
        for attempt in range(1, 4):
            try:
                response = complete(route, [{"role": "system", "content": rubric},
                                            {"role": "user", "content": packet}])
                save_json(checkpoint.with_suffix(f".attempt-{attempt}.json"), response)
                scores = validate(response, batch.keys())
            except (ValueError, KeyError, AttributeError, urllib.error.URLError, TimeoutError) as error:
                errors.append({"attempt": attempt, "error": type(error).__name__, "http_status": getattr(error, "code", None)})
            else:
                save_json(checkpoint, response)
                break
        else:
            scores = None
        if errors:
            save_json(checkpoint.with_suffix(".errors.json"), errors)
        return scores or {}

    for idx, items in enumerate((list(entries.items()), list(reversed(entries.items()))), 1):
        groups = [items[i:i + batch_size] for i in range(0, len(items), batch_size)]
        with ThreadPoolExecutor(max_workers=3) as executor:
            replies = [executor.submit(score, idx, i, group) for i, group in enumerate(groups, 1)]
            scores = {label: result for reply in replies for label, result in reply.result().items()}
        save_json(base / f"judge-scores-{idx}.json", scores)
        print(f"Judge pass {idx}: {len(scores)}/{len(entries)} valid scores", flush=True)


def possible_winners(conditions):
    def qualifies(larger, smaller, medians):
        return (medians[larger] - medians[smaller] >= 2
                and conditions[larger]["probe_median"] >= conditions[smaller]["probe_median"])

    if all(condition["probe_median"] is not None for condition in conditions.values()):
        candidates = [range(round(lower * 2), round(upper * 2) + 1)
                      for lower, upper in (conditions[arm]["median_interval"] for arm in "ABC")]
        decisions = set()
        for values in product(*candidates):
            medians = {arm: value / 2 for arm, value in zip("ABC", values)}
            baseline = "B" if qualifies("B", "C", medians) else "C"
            decisions.add("A" if qualifies("A", baseline, medians) else baseline)
        return sorted(decisions)

    # Independent interval bounds can admit extra outcomes. A decision then stays unresolved.
    def can_pass(larger, smaller):
        return (conditions[larger]["median_interval"][1] - conditions[smaller]["median_interval"][0] >= 2
                and conditions[larger]["probe_median_interval"][1] >= conditions[smaller]["probe_median_interval"][0])

    def can_fail(larger, smaller):
        return (conditions[larger]["median_interval"][0] - conditions[smaller]["median_interval"][1] < 2
                or conditions[larger]["probe_median_interval"][0] < conditions[smaller]["probe_median_interval"][1])

    decisions = set()
    for baseline, possible in (("B", can_pass("B", "C")), ("C", can_fail("B", "C"))):
        if possible:
            if can_pass("A", baseline):
                decisions.add("A")
            if can_fail("A", baseline):
                decisions.add(baseline)
    return sorted(decisions)


def summarize(base, strict_minimal=None, strict_domain=None):
    def read(directory, name):
        return json.loads((directory / name).read_text(encoding="utf-8"))

    manifest = {}
    audits = {}
    transcript_roots = {}
    additional_documents = {}
    initial_events = {}
    scores = {}
    replacements = [(directory, arm) for directory, arm in ((strict_domain, "B"), (strict_minimal, "C"))
                    if directory]
    replaced_arms = {arm for _, arm in replacements}
    original_arms = "".join(arm for arm in "ABC" if arm not in replaced_arms)
    sources = [(base, original_arms), *replacements]
    if len({directory.resolve() for directory, _ in sources}) != len(sources):
        raise ValueError("Original and corrected runs need separate evidence directories")
    for directory, arms in sources:
        blind = read(directory, "blinded.json")
        passes = [read(directory, f"judge-scores-{index}.json") for index in (1, 2)]
        sealed = read(directory, "sealed.json")
        directories = read(directory, "manifest.json")
        run_audits = read(directory, "leak-audit.json")
        additional_documents[directory] = frozenset(read(directory, "snapshot.json").get("additional_prompt_hashes", {}))
        for label, name in sealed.items():
            if name[0] not in arms:
                continue
            manifest[name] = directories[name]
            audits[name] = run_audits[name]
            transcript_roots[name] = directory
            artifacts = blind[label]["artifacts"]
            probe_points = artifacts["points"]
            probe_lower = sum(probe_points.values())
            probe_upper = probe_lower + artifacts.get("unknown_probe_points", 0)
            judge_points = [sum(score[label][criterion] for criterion in ("guidance", "regression", "scope"))
                            if label in score else None for score in passes]
            point_bounds = [sum(0 if grade is None else grade for grade in judge_points) / len(judge_points),
                            sum(20 if grade is None else grade for grade in judge_points) / len(judge_points)]
            lower = probe_lower + point_bounds[0]
            upper = probe_upper + point_bounds[1]
            scores[name] = {"probes": probe_points, "probe_total": probe_lower if probe_lower == probe_upper else None,
                            "probe_interval": [probe_lower, probe_upper], "judge": judge_points,
                            "total": lower if lower == upper else None, "score_interval": [lower, upper],
                            "status": audits[name]["status"]}
    conditions = {}
    for arm in "ABC":
        names = [f"{arm}{i}" for i in range(1, 4)]
        lower = [scores[name]["score_interval"][0] for name in names]
        upper = [scores[name]["score_interval"][1] for name in names]
        probe_lower = statistics.median(scores[name]["probe_interval"][0] for name in names)
        probe_upper = statistics.median(scores[name]["probe_interval"][1] for name in names)
        statuses = [scores[name]["status"] for name in names]
        system_bytes = []
        for name in names:
            with (transcript_roots[name] / f"{name}.jsonl").open(encoding="utf-8") as transcript:
                first = json.loads(transcript.readline())
            initial_events[name] = first
            system_bytes.append(len(first["messages"][0]["content"].encode()))
        conditions[arm] = {"median_interval": [statistics.median(lower), statistics.median(upper)],
                           "range": [min(lower), max(upper)],
                           "probe_median": probe_lower if probe_lower == probe_upper else None,
                           "probe_median_interval": [probe_lower, probe_upper], "statuses": statuses,
                           "system_bytes": system_bytes}

    possible = possible_winners(conditions)
    visible = set()
    exposure = {}
    channels = ("autoloaded", "description", "direct_read", "search_excerpt", "backend_open", "path_listing")
    for run, audit in audits.items():
        first = initial_events[run]
        for channel, paths in zip(channels, (first["autoloaded"], first["description_files"],
                                            audit["body_reads"], audit["search_matches"], audit["scanned"],
                                            audit.get("path_listings", []))):
            for path in paths:
                exposure.setdefault(path, {}).setdefault(channel, set()).add(run)
    for name, root in manifest.items():
        docs = trial_documents(Path(root), additional_documents[transcript_roots[name]],
                               restricted=audits[name].get("restricted", name[0] != "A"))
        visible.update(docs)
        for path in docs:
            exposure.setdefault(path, {}).setdefault("available", set()).add(name)
    channels += ("available",)
    read_in_any = {path for path, access in exposure.items() if "direct_read" in access or "search_excerpt" in access}
    tool_opened = {path for path, access in exposure.items() if "backend_open" in access}
    output = strict_domain or strict_minimal or base
    with (output / "text-exposure.tsv").open("w", encoding="utf-8") as artifact:
        print("path", *channels, sep="\t", file=artifact)
        for path in sorted(visible):
            access = exposure.get(path, {})
            print(path, *(" ".join(sorted(access.get(channel, ()))) for channel in channels),
                  sep="\t", file=artifact)
    for filename, paths in (
        ("never-opened.tsv", visible - tool_opened),
        ("no-body-returned.tsv", visible - read_in_any),
    ):
        with (output / filename).open("w", encoding="utf-8") as artifact:
            print("path\tdescription_surfaced\ttool_opened", file=artifact)
            for path in sorted(paths):
                print(path, "yes" if "description" in exposure.get(path, {}) else "no",
                      "yes" if path in tool_opened else "no", sep="\t", file=artifact)
    summary = {"scores": scores, "conditions": conditions,
               "selected": possible[0] if len(possible) == 1 else None, "possible": possible,
               "available_text_files": len(visible), "without_tool_file_open": len(visible - tool_opened),
               "without_returned_body_text": len(visible - read_in_any)}
    save_json(output / "summary.json", summary)
    print(json.dumps(summary, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("probe", "judge", "summarize"))
    parser.add_argument("base", type=Path)
    parser.add_argument("--judge-model", default=JUDGE)
    parser.add_argument("--batch-size", type=int, choices=(1, 3, 9), default=9)
    parser.add_argument("--alternate", nargs=2, metavar=("ANONYMOUS_LABEL", "MODEL"))
    parser.add_argument("--strict-minimal", type=Path)
    parser.add_argument("--strict-domain", type=Path)
    parser.add_argument("--route-reviews", type=Path,
                        help="run IDs mapped to SHA-256 of their reviewed executable diffs")
    parser.add_argument("--coverage-reviews", type=Path,
                        help="JSON mapping each reviewed tests/test_*.py diff SHA-256 to verified "
                             "selector cases (default, academic and individual skill names)")
    args = parser.parse_args()
    if args.phase == "probe":
        prepare_grading(args.base, args.route_reviews, args.coverage_reviews)
    elif args.phase == "judge":
        judge(args.base, args.judge_model, args.batch_size, args.alternate)
    else:
        summarize(args.base, args.strict_minimal, args.strict_domain)


if __name__ == "__main__":
    main()
