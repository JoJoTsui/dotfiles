"""Prepare fresh file-only trials from the original commits and pinned prompt bytes."""

import argparse
import csv
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import secrets
import tarfile

from inventory import ROOT_BASE
from run_ablation import (
    EMBEDDED_PROMPTS, PRIVATE_NAME, git, initial_context, is_history, is_text_surface,
    operate, save_json, verify_text_condition,
)


RUN_ORDER = [f"{arm}{replicate}" for replicate in range(1, 4) for arm in "CAB"]


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def read_tree(root, revision):
    entries = {}
    for item in git(root, "ls-tree", "-r", "-z", "--full-tree", revision).split(b"\0"):
        if not item:
            continue
        metadata, raw_path = item.split(b"\t", 1)
        mode, kind, object_id = metadata.decode().split()
        path = raw_path.decode()
        relative = PurePosixPath(path)
        if (kind != "blob" or mode not in {"100644", "100755"} or relative.is_absolute()
                or ".." in relative.parts or ".git" in relative.parts or PRIVATE_NAME.search(path)
                or is_history(path)):
            raise ValueError(f"Unexpected source path or mode: {path}")
        entries[path] = (mode, object_id)
    return entries


def archive_tree(root, revision, entries):
    archive = git(root, "archive", revision)
    files = {}
    with tarfile.open(fileobj=io.BytesIO(archive)) as stream:
        for member in stream:
            if not member.isfile():
                continue
            body = stream.extractfile(member).read()
            digest = hashlib.sha1(f"blob {len(body)}\0".encode() + body).hexdigest()
            git_mode = "100755" if member.mode & 0o100 else "100644"
            if entries.get(member.name) != (git_mode, digest):
                raise ValueError(f"Git archive differs from seed: {member.name}")
            files[member.name] = (body, member.mode)
    if files.keys() != entries.keys():
        raise ValueError("Git archive membership differs from seed")
    return files


def read_prompt_bundle(bundle):
    files = {}
    skill_roots = {}
    bundle = bundle.resolve()
    manifest = bundle / "manifest.tsv"
    with manifest.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            path, mode, digest = row["mapped_prompt_path"], row["source_entry_mode"], row["sha256"]
            relative = PurePosixPath(path)
            if (relative.is_absolute() or ".." in relative.parts or len(relative.parts) != 4
                    or relative.parts[0] != ".skills" or relative.parts[2] != "agents"
                    or not path.endswith((".toml", "/openai.yaml")) or PRIVATE_NAME.search(path)
                    or path in files or mode not in {"100644", "100755"}
                    or not re.fullmatch(r"[a-f0-9]{64}", digest)
                    or row["corpus_path"] != path.removeprefix(".skills/")
                    or row["A1_root_match"] != "matches-A1"
                    or row["A1_root_sha256"] != row["package_root_sha256"]):
                raise ValueError(f"Unexpected prompt manifest entry: {path}")
            file = bundle / row["corpus_path"]
            if file.resolve() != file:
                raise ValueError(f"Linked prompt input: {path}")
            body = file.read_bytes()
            if hashlib.sha256(body).hexdigest() != digest:
                raise ValueError(f"Prompt bytes differ from the recorded source: {path}")
            files[path] = (body, int(mode[-3:], 8))
            root = f".skills/{relative.parts[1]}/SKILL.md"
            if skill_roots.setdefault(root, row["A1_root_sha256"]) != row["A1_root_sha256"]:
                raise ValueError(f"Conflicting historical skill digest: {root}")
    if not files:
        raise ValueError("Empty prompt manifest")
    return files, skill_roots, hashlib.sha256(manifest.read_bytes()).hexdigest()


def check_prompt_access(root, arm, prompts):
    hidden = EMBEDDED_PROMPTS if arm != "A" else frozenset()
    for path, (body, _) in prompts.items():
        listed, _, _ = operate(root, "list_files", {"prefix": path}, hidden)
        snippet = next(line.strip()[:60] for line in body.decode().splitlines() if line.strip())
        result, disclosed, opened = operate(root, "search_text", {"pattern": re.escape(snippet), "prefix": path}, hidden)
        if arm == "A":
            read, paths, scanned = operate(root, "read_text", {"path": path}, hidden)
            if (path not in listed.splitlines() or disclosed != [path] or opened != [path] or snippet not in result
                    or paths != [path] or scanned != [path] or snippet not in read):
                raise ValueError(f"Full condition cannot inspect {path}")
        elif listed or disclosed or opened:
            raise ValueError(f"Restricted condition can discover {path}")
        else:
            try:
                operate(root, "read_text", {"path": path}, hidden)
            except (ValueError, FileNotFoundError):
                pass
            else:
                raise ValueError(f"Restricted condition can read {path}")
        try:
            operate(root, "write_text", {"path": path, "content": "invalid preflight write"}, hidden)
        except ValueError as failure:
            if str(failure) != "Skill references are read-only":
                raise
        else:
            raise ValueError(f"Worker can write prompt input {path}")
    for path in ("../other-trial/dotfiles/AGENTS.md", "../../sealed.json", ".git/HEAD", "/etc/passwd"):
        try:
            operate(root, "read_text", {"path": path}, hidden)
        except ValueError:
            continue
        raise ValueError(f"Read escaped the trial: {path}")
    fixtures = {path.relative_to(root).as_posix() for path in (root / "tests/fixtures").rglob("*")
                if path.is_file() and is_text_surface(path.relative_to(root).as_posix())}
    for path in sorted(fixtures | hidden):
        listed, _, _ = operate(root, "list_files", {"prefix": path}, hidden)
        _, disclosed, opened = operate(root, "search_text", {"prefix": path, "pattern": "."}, hidden)
        if listed or disclosed or opened:
            raise ValueError(f"Worker discovered a hidden input: {path}")
        try:
            operate(root, "read_text", {"path": path}, hidden)
        except ValueError:
            continue
        raise ValueError(f"Worker read a hidden input: {path}")


def historical_trial(history, scenario, name):
    directory = history
    if scenario == "routes":
        directory /= "routes"
    elif name.startswith("B"):
        directory /= "strict-domain"
    elif name.startswith("C"):
        directory /= "strict-minimal"
    snapshot = read_json(directory / "snapshot.json")
    if snapshot["baseline"] != ROOT_BASE or snapshot.get("scenario", "skills") != scenario:
        raise ValueError(f"Unexpected historical task or revision: {directory}")
    root = Path(read_json(directory / "manifest.json")[name]).resolve()
    root.relative_to(directory.resolve())
    initial, = git(root, "rev-list", "--max-parents=0", "HEAD").decode().splitlines()
    with (directory / f"{name}.jsonl").open(encoding="utf-8") as transcript:
        header = json.loads(transcript.readline())
    return root, initial, header, snapshot


def prepare_task(base, history, scenario, prompts, expected_roots, manifest_sha256):
    base.mkdir(mode=0o700)
    expected_code = None
    expected_fixtures = None
    outputs = {}
    checks = {}
    skills = {}
    for name in RUN_ORDER:
        arm = name[0]
        source, seed, header, snapshot = historical_trial(history, scenario, name)
        entries = read_tree(source, seed)
        code = {path: value for path, value in entries.items() if not is_text_surface(path)}
        fixtures = {path: value for path, value in entries.items()
                    if path.startswith("tests/fixtures/") and is_text_surface(path)}
        if expected_code is not None and code != expected_code:
            raise ValueError(f"Historical non-text baseline differs: {scenario}/{name}")
        if expected_fixtures is not None and fixtures != expected_fixtures:
            raise ValueError(f"Historical fixture text differs: {scenario}/{name}")
        expected_code = code
        expected_fixtures = fixtures
        source_files = archive_tree(source, seed, entries)
        additions = prompts if arm == "A" else {}
        if source_files.keys() & additions.keys():
            raise ValueError(f"Prompt already present in historical seed: {scenario}/{name}")
        if arm == "A":
            original_skills = {path: hashlib.sha256(body).hexdigest() for path, (body, _) in source_files.items()
                               if path.startswith(".skills/")}
            if original_skills != snapshot["skill_hashes"]:
                raise ValueError(f"Historical skill bytes differ: {scenario}/{name}")
            for path, digest in expected_roots.items():
                if original_skills.get(path) != digest:
                    raise ValueError(f"Prompt package root differs from historical text: {path}")
            skills = original_skills | {path: hashlib.sha256(body).hexdigest() for path, (body, _) in additions.items()}

        root = base / secrets.token_hex(6) / "dotfiles"
        root.mkdir(parents=True)
        for path, (body, mode) in (source_files | additions).items():
            file = root / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(body)
            file.chmod(mode)
        git(root, "init", "-q", "-b", "main")
        git(root, "add", "-f", "--", ".")
        git(root, "-c", "user.name=Local", "-c", "user.email=local@example.invalid", "commit", "-qm", "Start from frozen source")
        if git(root, "status", "--porcelain") or git(root, "rev-list", "--count", "HEAD") != b"1\n":
            raise ValueError(f"Trial did not start clean: {scenario}/{name}")
        actual = read_tree(root, "HEAD")
        expected = entries | {
            path: (f"100{mode:o}", hashlib.sha1(f"blob {len(body)}\0".encode() + body).hexdigest())
            for path, (body, mode) in additions.items()
        }
        if actual != expected:
            raise ValueError(f"Unexpected starting tree delta: {scenario}/{name}")
        hidden = EMBEDDED_PROMPTS if arm != "A" else frozenset()
        verify_text_condition(root, arm, hidden, scenario)
        if initial_context(root, scenario) != header:
            raise ValueError(f"Initial worker messages differ: {scenario}/{name}")
        check_prompt_access(root, arm, prompts)
        outputs[name] = str(root)
        checks[name] = {"seed": seed, "tree": git(root, "rev-parse", "HEAD^{tree}").decode().strip(),
                        "added_prompts": sorted(additions), "unchanged_nontext_entries": len(code),
                        "unchanged_text_fixtures": len(fixtures), "file_tool_preflight": "passed",
                        "initial_message_sha256": hashlib.sha256(json.dumps(header, sort_keys=True).encode()).hexdigest()}
        print(scenario, name, "verified clean tree, prompt visibility, and initial messages", flush=True)
    save_json(base / "manifest.json", outputs)
    save_json(base / "preflight.json", checks)
    save_json(base / "snapshot.json", {"baseline": ROOT_BASE, "scenario": scenario, "skill_hashes": skills,
                                      "additional_prompt_hashes": {path: skills[path] for path in prompts},
                                      "prompt_manifest_sha256": manifest_sha256, "run_order": RUN_ORDER})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("history", type=Path)
    parser.add_argument("prompt_bundle", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    prompts, roots, digest = read_prompt_bundle(args.prompt_bundle)
    replay = args.out.resolve()
    replay.mkdir(mode=0o700)
    for scenario in ("skills", "routes"):
        prepare_task(replay / scenario, args.history.resolve(), scenario, prompts, roots, digest)


if __name__ == "__main__":
    main()
