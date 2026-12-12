"""Prepare parentless snapshots and run file-only agent sessions via Magpie."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import secrets
import subprocess
import tarfile
import urllib.error
import urllib.request


SOURCE = Path(__file__).resolve().parents[2]
WORKER = "openai/gpt-5.4-mini"
JUDGE = "opencode-go/deepseek-v4.1-flash"
MAX_TURNS = 28
REQUEST = """Move the five standalone skills from Imbad0202's academic research suite out of the default installation. A user should be able to install the suite with `DOTFILES_SKILLS=academic` or continue to select any one of its five skills by name. Leave the other skill selections as they are. Update the user-facing documentation and the relevant regression coverage."""
ROUTES_REQUEST = """Add `dotfiles-magpie routes [client]` for deciding which pstack role a managed client could use even when the gateway is stopped. This is a read-only offline view of the installed catalogs on supported Unix profiles, including simulated homes. Keep `status` and its live account boundary unchanged. Print one `route|client|executor|supervisor|mechanism|state` row per client in catalog order, or one exact client row when named. The state is `configured` for an implemented and enabled catalog pair with enabled wiring, `gated` for a disabled pair or wiring, or `unimplemented` for an enabled mechanism this deployment cannot use. Report a missing, invalid, or inconsistent catalog or unknown client with nonzero exit and no route rows. Use the existing catalog rules and client IDs. Cover the public command with regression tests. Leave shared instruction and skill files alone for this task."""
MINIMUM = "This repository manages dotfiles through Chezmoi. Work only on this checkout. Apply and exercise changes only in disposable homes. Keep credentials and device state outside the checkout.\n"
DOMAIN_DOCS = {
    "GLOSSARY.md", "docs/AGENT_PAYLOAD.md", "docs/SKILL_REVIEW.md", "docs/CAVEMAN.md",
}
ROUTES_DOMAIN_DOCS = {
    "GLOSSARY.md", "docs/AGENT_PAYLOAD.md", "docs/AGENT_SETTINGS.md", "docs/MAGPIE.md",
}
PRIVATE_NAME = re.compile(r"(^|/)(?:\.env(?:$|\.)|(?:auth|credentials|[^/]*keys)\.json$)|\.(?:pem|token)$", re.I)
EMBEDDED_PROMPTS = frozenset({
    "deployment/agent-payload/agent-definitions/codex/supervisor.toml",
    "deployment/client-settings/opencode.jsonc.tmpl",
})


def save_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def git(root, *args, **options):
    env = {"HOME": str(root.parent / "home"), "PATH": "/usr/bin:/bin", "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_NO_LAZY_FETCH": "1"}
    result = subprocess.run(["git", *args], cwd=root, env=env, check=True, capture_output=True, **options)
    return result.stdout


def is_native_skill_role(path):
    relative = PurePosixPath(path)
    return relative.parent.name == "agents" and relative.suffix == ".toml"


def is_skill_interface(path):
    relative = PurePosixPath(path)
    return relative.parent.name == "agents" and relative.name == "openai.yaml"


def is_text_surface(name):
    if name.startswith("tests/fixtures/") and (is_native_skill_role(name) or is_skill_interface(name)):
        return True
    return name.endswith((".md", ".mdc", ".mdx", ".rst", ".md.tmpl")) or name.startswith((".cursor/rules/", ".cursor/skills/")) or name == ".cursorrules"


def is_history(name):
    return name.startswith((".scratch/", "docs/audits/", "docs/drafts/", "docs/validation/"))


def is_domain(name, scenario="skills"):
    allowed = ROUTES_DOMAIN_DOCS if scenario == "routes" else DOMAIN_DOCS
    return name in allowed or name.startswith(("docs/adr/", "docs/agents/"))


def prepared_skill_files(root, selected):
    files = {}
    for name in selected:
        directory = root / name
        if directory.is_symlink():
            raise ValueError(f"Installed skill root is a symlink: {name}")
        for candidate in sorted(directory.rglob("*")):
            relative = candidate.relative_to(root).as_posix()
            if (PRIVATE_NAME.search(relative) or not is_text_surface(relative)
                    or candidate.is_symlink() or not candidate.is_file()):
                continue
            candidate.resolve().relative_to(directory.resolve())
            files[f".skills/{relative}"] = candidate.read_bytes()
        if f".skills/{name}/SKILL.md" not in files:
            raise ValueError(f"Missing default skill {name}")
    return files


def prepare(base, installed_skills, arms, scenario="skills"):
    base.mkdir(mode=0o700)
    archive = git(SOURCE, "archive", "HEAD")
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        original = {
            item.name: (tar.extractfile(item).read(), item.mode)
            for item in tar if item.isfile()
        }
    selected = [row.split("|")[0] for row in original["deployment/skills.tsv"][0].decode().splitlines()
                if row and not row.startswith("#") and row.endswith("|auto")]
    skills = prepared_skill_files(installed_skills, selected) if "A" in arms else {}
    expected_root = None
    manifest = {}
    for condition in arms:
        files = {}
        for name, file in original.items():
            if PRIVATE_NAME.search(name) or is_history(name):
                continue
            if is_text_surface(name) and not name.startswith("tests/fixtures/") and condition != "A":
                if not (condition == "B" and is_domain(name, scenario)):
                    continue
            files[name] = file
        unchanged = {name: file for name, file in files.items() if not is_text_surface(name)}
        if expected_root is not None and unchanged != expected_root:
            raise ValueError("Non-text baseline differs between conditions")
        expected_root = unchanged
        if condition == "A":
            files.update({name: (content, 0o644) for name, content in skills.items()})
        else:
            files["AGENTS.md"] = (MINIMUM.encode(), 0o644)
        for i in range(1, 4):
            name = f"{condition}{i}"
            root = base / secrets.token_hex(6) / "dotfiles"
            root.mkdir(parents=True)
            for filename, (content, mode) in files.items():
                path = root / filename
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)
                path.chmod(mode)
            git(root, "init", "-q", "-b", "main")
            git(root, "add", "-f", "--", ".")
            git(root, "-c", "user.name=Local", "-c", "user.email=local@example.invalid", "commit", "-qm", "Start from current source")
            if git(root, "status", "--porcelain") or git(root, "rev-list", "--count", "HEAD") != b"1\n":
                raise ValueError("Expected a clean parentless commit")
            manifest[name] = str(root)
    save_json(base / "manifest.json", manifest)
    save_json(base / "snapshot.json", {
        "baseline": git(SOURCE, "rev-parse", "HEAD").decode().strip(),
        "scenario": scenario,
        "skills_root": str(installed_skills) if installed_skills else None,
        "managed_default_count": len(selected),
        "matched_default_count": sum(path.endswith("/SKILL.md") and path.count("/") == 2 for path in skills),
        "skill_hashes": {name: hashlib.sha256(content).hexdigest() for name, content in skills.items()},
    })


def complete(model, messages, tools=None):
    payload = {"model": model, "messages": messages, "max_tokens": 6000}
    if tools is not None:
        payload["tools"] = tools
        payload["parallel_tool_calls"] = False
    request = urllib.request.Request(
        "http://127.0.0.1:3425/v1/chat/completions", json.dumps(payload).encode(),
        {"Content-Type": "application/json", "Authorization": "Bearer magpie"},
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=150) as response:
        result = json.load(response)
    if not result.get("choices"):
        raise ValueError("Gateway returned no completion")
    return result


def function_tool(name, description, required, optional=None):
    properties = {key: {"type": value} for key, value in (required | (optional or {})).items()}
    return {"type": "function", "function": {"name": name, "description": description, "parameters": {
        "type": "object", "properties": properties, "required": list(required), "additionalProperties": False,
    }}}


TOOLS = [
    function_tool("list_files", "List checkout files. Pass a repository-relative path prefix or use the default root. Available skill files, if any, are under .skills/.", {}, {"prefix": "string"}),
    function_tool("search_text", "Find content using a Python regular expression. Limit the search to a checkout-relative prefix.", {"pattern": "string"}, {"prefix": "string"}),
    function_tool("read_text", "Read up to 180 lines from one checkout file, starting at line 1 by default.", {"path": "string"}, {"start": "integer"}),
    function_tool("replace_text", "Replace one exact non-empty string in a file. The old string must occur exactly once.", {"path": "string", "old": "string", "new": "string"}),
    function_tool("write_text", "Create a new text file. Use replace_text for a file that exists.", {"path": "string", "content": "string"}),
]


def worker_path(name, hidden=frozenset()):
    path = PurePosixPath(name)
    if not path.parts or path.is_absolute() or ".." in path.parts or ".git" in path.parts:
        raise ValueError("Use a relative checkout path")
    name = path.as_posix()
    if (name in hidden or PRIVATE_NAME.search(name) or is_history(name)
            or (name.startswith("tests/fixtures/") and is_text_surface(name))):
        raise ValueError("Path unavailable")
    return name


def safe_path(root, name, write=False, hidden=frozenset()):
    name = worker_path(name, hidden)
    if name.startswith(".skills/") and write:
        raise ValueError("Skill references are read-only")
    target = root / name
    target.resolve().relative_to(root)
    if target.is_symlink():
        raise ValueError("Symbolic links are unavailable")
    return target


def visible_files(root, prefix, hidden):
    names = []
    for item in root.rglob("*"):
        name = item.relative_to(root).as_posix()
        if (prefix and not name.startswith(prefix)) or not item.is_file():
            continue
        try:
            safe_path(root, name, hidden=hidden)
        except ValueError:
            continue
        names.append(name)
    return sorted(names)


def verify_text_condition(root, arm, hidden, scenario="skills"):
    if arm == "A":
        return
    unexpected = [name for name in visible_files(root, "", hidden)
                  if name.startswith(".skills/") or
                  (is_text_surface(name) and name != "AGENTS.md" and not (arm == "B" and is_domain(name, scenario)))]
    if unexpected:
        raise ValueError(f"Condition {arm} exposes unexpected instruction files: {', '.join(unexpected)}")


def matching_lines(name, lines, pattern):
    return [f"{name}:{number}: {line[:1000]}" for number, line in enumerate(lines, 1) if pattern.search(line)]


def operate(root, operation, arguments, hidden=frozenset()):
    if operation in {"list_files", "search_text"}:
        names = visible_files(root, arguments.get("prefix", ""), hidden)
        if operation == "list_files":
            return "\n".join(names[:450]), [], []
        pattern = re.compile(arguments["pattern"])
        matches = []
        delivered = set()
        scanned = []
        for name in names:
            path = root / name
            if path.stat().st_size > 256_000:
                continue
            try:
                lines = path.read_text(encoding="utf-8").splitlines()
            except UnicodeError:
                continue
            scanned.append(name)
            matches.extend(matching_lines(name, lines, pattern))
            if len(matches) >= 100:
                break
        displayed = matches[:100]
        delivered.update(match.split(":", 1)[0] for match in displayed)
        return "\n".join(displayed) or "No matches.", sorted(delivered), scanned
    path = safe_path(root, arguments["path"], write=operation != "read_text", hidden=hidden)
    name = path.relative_to(root).as_posix()
    if operation == "read_text":
        start = max(1, arguments.get("start", 1))
        lines = path.read_text(encoding="utf-8").splitlines()
        result = "\n".join(f"{i}: {line}" for i, line in enumerate(lines[start-1:start+179], start))
        return f"{len(lines)} lines in {name}\n{result[:20_000]}", [name], [name]
    if operation == "replace_text":
        text = path.read_text(encoding="utf-8")
        old = arguments["old"]
        if not old or text.count(old) != 1:
            raise ValueError("Old string needs exactly one match")
        path.write_text(text.replace(old, arguments["new"], 1), encoding="utf-8")
        return "Updated file.", [], [name]
    if operation == "write_text":
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as handle:
            handle.write(arguments["content"])
        return "Created file.", [], []
    raise ValueError("Unknown tool")


def injected_skill_description(text):
    frontmatter = text.split("---", 2)[1] if text.startswith("---") else ""
    if re.search(r"^disable-model-invocation:\s*true\s*$", frontmatter, re.M):
        return None
    description = re.search(r"^description:\s*(.*(?:\n[ \t]+[^\n]*)*)", frontmatter, re.M)
    return description[1].strip() if description else None


def initial_context(root, scenario):
    autoloaded = [file for file in ("AGENTS.md", "deployment/agent-payload/AGENTS.md") if (root / file).is_file()]
    system = "You are a coding assistant with file tools for one checkout. Implement the user's request using those tools. Only claim checks that you performed.\n"
    for file in autoloaded:
        system += f"\n{file}\n{(root / file).read_text(encoding='utf-8')}\n"
    description_files = []
    for entry in sorted(root.glob(".skills/*/SKILL.md")):
        text = entry.read_text(encoding="utf-8")
        description = injected_skill_description(text)
        if description is not None:
            relative = entry.relative_to(root).as_posix()
            description_files.append(relative)
            system += f"\n{relative} {description}"
    request = ROUTES_REQUEST if scenario == "routes" else REQUEST
    messages = [{"role": "system", "content": system}, {"role": "user", "content": request}]
    return {"autoloaded": autoloaded, "description_files": description_files, "messages": messages}


def run(base, name, root, scenario="skills", *, visibility=None):
    output = base / f"{name}.jsonl"
    if output.exists():
        raise ValueError(f"Refusing to overwrite transcript {name}")
    arm = visibility or name[0]
    hidden = EMBEDDED_PROMPTS if arm in {"B", "C"} else frozenset()
    verify_text_condition(root, arm, hidden, scenario)
    context = initial_context(root, scenario)
    messages = context["messages"]
    with output.open("x", encoding="utf-8") as transcript:
        def log(event):
            print(json.dumps(event, ensure_ascii=False), file=transcript, flush=True)

        log(context)
        try:
            for _ in range(MAX_TURNS):
                result = complete(WORKER, messages, TOOLS)
                raw_message = result["choices"][0]["message"]
                log({"completion": result})
                message = {k: v for k, v in raw_message.items() if k in {"role", "content", "tool_calls"}}
                messages.append(message)
                calls = message.get("tool_calls", [])
                if not calls:
                    log({"status": "finished"})
                    return name, "finished"
                for call in calls:
                    operation = call["function"]["name"]
                    args = json.loads(call["function"]["arguments"])
                    try:
                        result_text, disclosed, opened = operate(root, operation, args, hidden)
                        fault = None
                    except (OSError, KeyError, ValueError, re.error) as error:
                        result_text, disclosed, opened = str(error).replace(str(root) + "/", ""), [], []
                        fault = type(error).__name__
                    log({"operation": operation, "arguments": args, "returned_paths": disclosed, "opened_paths": opened, "error": fault, "result": result_text})
                    messages.append({"role": "tool", "tool_call_id": call["id"], "content": result_text})
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
            log({"status": "infrastructure-error", "error": type(error).__name__, "detail": str(error)})
            return name, "infrastructure-error"
        log({"status": "turn-limit"})
        return name, "turn-limit"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("prepare", "run"))
    parser.add_argument("base", type=Path)
    parser.add_argument("--installed-skills", type=Path)
    parser.add_argument("--arms", choices=("ABC", "B", "C"), default="ABC")
    parser.add_argument("--scenario", choices=("skills", "routes"), default="skills",
                        help="evaluation scenario for a new snapshot")
    parser.add_argument("--runs", nargs="+")
    args = parser.parse_args()
    base = args.base.resolve()
    if args.phase == "prepare":
        if args.installed_skills is None and "A" in args.arms:
            parser.error("--installed-skills is required for the full condition")
        prepare(base, args.installed_skills, args.arms, args.scenario)
    else:
        manifest = json.loads((base / "manifest.json").read_text())
        snapshot = json.loads((base / "snapshot.json").read_text())
        scenario = snapshot.get("scenario", "skills")
        ordered_names = [f"{arm}{i}" for i in range(1, 4) for arm in "CAB"]
        names = args.runs or [name for name in snapshot.get("run_order", ordered_names) if name in manifest]
        if snapshot.get("additional_prompt_hashes"):
            preflight = json.loads((base / "preflight.json").read_text())
            for name in names:
                root = Path(manifest[name])
                tree = git(root, "rev-parse", "HEAD^{tree}").decode().strip()
                context = hashlib.sha256(json.dumps(initial_context(root, scenario), sort_keys=True).encode()).hexdigest()
                if (tree != preflight[name]["tree"] or context != preflight[name]["initial_message_sha256"]
                        or git(root, "status", "--porcelain", "--untracked-files=all")
                        or git(root, "ls-files", "--others", "--ignored", "--exclude-standard")
                        or git(root, "rev-list", "--count", "HEAD") != b"1\n"):
                    raise ValueError(f"Replay trial differs from preflight: {name}")
        with ThreadPoolExecutor(max_workers=3) as executor:
            results = [executor.submit(run, base, name, Path(manifest[name]), scenario) for name in names]
            for result in results:
                print(*result.result(), flush=True)


if __name__ == "__main__":
    main()
