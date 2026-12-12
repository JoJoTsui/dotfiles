"""Export the tracked prose inventory and claim review queue at a frozen revision."""

import argparse
import collections
import csv
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
from subprocess import CalledProcessError
import sys
import tarfile
import tomllib

from fenced_example_evidence import FIELDS as FENCE_FIELDS, PARSER_FIELDS, FenceSyntaxAudit
from run_ablation import (
    PRIVATE_NAME, SOURCE, git, is_history, is_native_skill_role, is_skill_interface, is_text_surface, save_json,
)

if str(SOURCE) not in sys.path:
    sys.path.insert(0, str(SOURCE))
from deployment import skill_links


# Reviewed ranges refer to the frozen audit baseline.
ROOT_BASE = "1a8a5a2e47157601d26405f8faa5416fe7b1f99c"
EVIDENCE = Path(__file__).with_name("claim-evidence.tsv")
WORKING_EVIDENCE = Path(__file__).with_name("working-tree-claim-evidence.tsv")
SKILL_EVIDENCE = Path(__file__).with_name("skill-claim-evidence.tsv")
CURRENT_SKILL_EVIDENCE = Path(__file__).with_name("current-package-claim-evidence.tsv")
CLASSIFICATIONS = {"restatement", "enforceable", "judgment"}
PROMPT_SURFACES = {
    "deployment/agent-payload/agent-definitions/codex/supervisor.toml",
    "deployment/client-settings/opencode.jsonc.tmpl",
}
EMBEDDED_BODY = re.compile(r'developer_instructions = """\n(.*?)\n"""|"prompt"\s*:\s*("(?:\\.|[^"\\])*")', re.S)
CONFIG_COMMENTS = re.compile(r"(?:^[ \t]*(?:#|//)[^\n]*(?:\n|$))+", re.M)
NATIVE_ROLE_FIELDS = re.compile(
    r"^[ \t]*(?P<key>description|developer_instructions)[ \t]*=[ \t]*"
    r"(?:(?P<quote>'''|\"\"\")\n(?P<body>.*?)^(?P=quote)[ \t]*(?:#[^\n]*)?$|[^\n]+$)",
    re.M | re.S,
)
ORDERED_LIST_PREFIX = re.compile(r"^ {0,3}([0-9]{1,9}\.)[ \t]+\S")
MARKER_FIELDS = ("path", "first", "last", "marker", "prior_review", "source_sha256")


def write_tsv(path, headers, records):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(headers)
        writer.writerows(records)


def section_claims(text):
    section = ""
    start = 0
    claimed = []
    fence = None
    last = 0
    for line_number, line in enumerate(text.splitlines() + [""], 1):
        stripped = line.strip()
        marker = re.match(r"^(`{3,}|~{3,})", stripped)
        new_section = not fence and re.match(r"^#{1,6}\s+(.+)", stripped)
        new_list_item = not fence and re.match(r"^(?:[-+*]|\d+[.)])\s+|^\|", stripped)
        if claimed and not fence and (not stripped or new_section or new_list_item or marker):
            joined = " ".join(claimed)
            if joined.startswith(("```", "~~~", "|")):
                yield section, start, last, joined
            else:
                for sentence in re.split(r"(?<=[.!?]) +(?=[A-Z`])", joined):
                    yield section, start, last, sentence
            claimed = []
        if marker:
            char = marker[1][0]
            fence = None if fence == char else (fence or char)
        if new_section:
            section = new_section[1]
            continue
        if stripped and not re.fullmatch(r"\|?\s*[- :|]+\s*\|?", stripped):
            if not claimed:
                start = line_number
            claimed.append(stripped)
            last = line_number
    if claimed:
        yield section, start, last, " ".join(claimed)


def skill_text_surface(path):
    """Include packaged roles while preserving the original ablation's file filter."""
    return is_text_surface(path) or is_native_skill_role(path) or is_skill_interface(path)


def native_role_claims(path, text):
    text = text.replace("\r\n", "\n")
    definition = tomllib.loads(text)
    matches = collections.defaultdict(list)
    for match in NATIVE_ROLE_FIELDS.finditer(text):
        key = match["key"]
        if tomllib.loads(match[0]).get(key) == definition.get(key):
            matches[key].append(match)
    for key in ("description", "developer_instructions"):
        if key not in definition:
            continue
        value = definition[key]
        if not isinstance(value, str) or len(matches[key]) != 1:
            raise ValueError(f"Cannot locate native role field {key} in {path}")
        match = matches[key][0]
        if match["body"] == value:
            offset = text.count("\n", 0, match.start("body"))
            for section, first, last, claim in section_claims(value):
                yield section or key, offset + first, offset + last, claim
        elif value:
            first = text.count("\n", 0, match.start()) + 1
            last = text.count("\n", 0, match.end()) + 1
            yield key, first, last, " ".join(value.split())


def invocation_starter_claims(path, text):
    lines = text.splitlines()
    number = next((index for index, line in enumerate(lines)
                   if re.fullmatch(r"interface:[ \t]*(?:#.*)?", line)), None)
    if number is None:
        return
    recorded = False
    for first, line in enumerate(lines[number + 1:], number + 2):
        if line.strip() and not line.startswith((" ", "#")):
            break
        match = re.fullmatch(r"  default_prompt:[ \t]*(.*)", line)
        if not match:
            continue
        value = match[1].strip()
        next_line = next((following for following in lines[first:]
                          if following.strip() and not following.lstrip().startswith("#")), "")
        if recorded or not value or value[0] in "|>'[{}]&*!#" or next_line.startswith("   "):
            raise ValueError(f"Unsupported invocation starter in {path}:{first}")
        if value.startswith('"'):
            try:
                claim, end = json.JSONDecoder().raw_decode(value)
            except ValueError as error:
                raise ValueError(f"Malformed quoted invocation starter in {path}:{first}") from error
            suffix = value[end:].strip()
            if suffix and not suffix.startswith("#"):
                raise ValueError(f"Unexpected invocation starter suffix in {path}:{first}")
        else:
            claim = value.split(" #", 1)[0].rstrip()
        if claim:
            yield "interface.default_prompt", first, first, claim
        recorded = True


def document_claims(path, text):
    if is_native_skill_role(path):
        yield from native_role_claims(path, text)
        return
    if is_skill_interface(path):
        yield from invocation_starter_claims(path, text)
        return
    if path not in PROMPT_SURFACES:
        yield from section_claims(text)
        return
    for match in CONFIG_COMMENTS.finditer(text):
        offset = text.count("\n", 0, match.start())
        comment = re.sub(r"^[ \t]*(?:#|//) ?", "", match[0], flags=re.M)
        for _, first, last, claim in section_claims(comment):
            yield "configuration comments", offset + first, offset + last, claim
    for match in EMBEDDED_BODY.finditer(text):
        field = 1 if match[1] is not None else 2
        offset = text.count("\n", 0, match.start(field))
        body = match[1] if field == 1 else json.loads(match[2])
        for _, first, last, claim in section_claims(body):
            if field == 2:
                first = last = 1
            yield "prompt", offset + first, offset + last, claim


def read_review_rows(register):
    reviews = collections.defaultdict(list)
    with register.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            first, last = int(row["first"]), int(row["last"])
            if first < 1 or last < first or row["classification"] not in CLASSIFICATIONS or not row["evidence"]:
                raise ValueError(f"Invalid reviewed range in {row['path']}:{first}")
            reviews[row["path"]].append((first, last, row["classification"], row["evidence"],
                                         row["claim"] or "", row.get("sha256")))
    return reviews


def resolve_review_rows(path, body, rows, *, unchanged):
    """Carry evidence forward only for unchanged claims in the same section."""
    text = body.decode("utf-8")
    claims = list(document_claims(path, text))
    occurrences = collections.Counter((first, last, claim) for _, first, last, claim in claims)
    exact = {}
    ranges = []
    for first, last, action, evidence, claim, _ in rows:
        if not claim:
            ranges.append((first, last, action, evidence))
            continue
        target = (first, last, claim)
        if occurrences[target] != 1 or target in exact:
            raise ValueError(f"Unmatched, ambiguous or duplicate exact claim in {path}:{first}")
        exact[target] = (action, "reviewed", evidence)
    line_count = len(text.splitlines())
    ranges.sort()
    previous_end = 0
    for first, last, _, _ in ranges:
        if first <= previous_end or last > line_count:
            raise ValueError(f"Overlapping or out-of-range review in {path}:{first}")
        previous_end = last

    index = collections.defaultdict(set)
    for section, first, last, claim in claims:
        decision = exact.get((first, last, claim))
        if decision is None:
            decision = next(((action, "reviewed", evidence) for start, end, action, evidence in ranges
                             if start <= first <= end), None)
        key = (path, section, first, last, claim) if unchanged else (path, section, claim)
        index[key].add(decision)
    return {key: next(iter(decisions)) for key, decisions in index.items()
            if len(decisions) == 1 and None not in decisions}


def reviewed_claims(files):
    reviews = read_review_rows(EVIDENCE)
    frozen = git(SOURCE, "archive", ROOT_BASE, "--", *reviews)
    with tarfile.open(fileobj=io.BytesIO(frozen)) as archive:
        result = {}
        for path, rows in reviews.items():
            body = archive.extractfile(path).read()
            result.update(resolve_review_rows(path, body, rows, unchanged=files.get(path) == body))
        return result


def reviewed_working_claims(files):
    reviewed = reviewed_claims(files)
    if WORKING_EVIDENCE.is_file():
        for path, rows in read_review_rows(WORKING_EVIDENCE).items():
            body = files.get(path)
            if body is not None and {row[-1] for row in rows} == {hashlib.sha256(body).hexdigest()}:
                reviewed.update(resolve_review_rows(path, body, rows, unchanged=True))
    return reviewed


def reviewed_skill_claims(files, *, register=None, require_recorded_version=True):
    result = {}
    for path, rows in read_review_rows(register or SKILL_EVIDENCE).items():
        if path not in files:
            continue
        body = files[path]
        digest = hashlib.sha256(body).hexdigest()
        if require_recorded_version and {row[-1] for row in rows} != {digest}:
            raise ValueError(f"Reviewed skill bytes differ from their registered source: {path}")
        matches = [row for row in rows if row[-1] == digest]
        if matches:
            result.update(resolve_review_rows(path, body, matches, unchanged=True))
    return result


def classify(path, section, first, last, claim, reviewed):
    decision = reviewed.get((path, section, first, last, claim)) or reviewed.get((path, section, claim))
    if decision:
        return decision
    tracker_spec = path.startswith(".scratch/") and ("/issues/" in path or path.endswith("/spec.md")) and "/evidence/" not in path
    if (is_history(path) and not tracker_spec) or path == "docs/DEPLOYMENT_DESIGN.md":
        return "judgment", "record", "Historical evidence, ticket, or superseded draft"
    if path.startswith("tests/fixtures/"):
        return "enforceable", "fixture", "Test input, production path deliberately excluded"
    if re.search(r"\b(authorization|consent|deliberate|prefer|trade-?off|judgment|ask the user)\b", claim, re.I):
        return "judgment", "provisional", "Requires contextual review"
    if re.search(r"\b(must|never|always|required|reject|ensure|only|verify|limit|preserve|runs?|follows?)\b", claim, re.I) or claim.startswith(("```", "~~~")):
        return "enforceable", "provisional", "Look for a behavior check before removing"
    if re.search(r"[`|]", claim):
        return "restatement", "provisional", "Compare the described mechanism with source before removing"
    return "judgment", "provisional", "Review whether it contains unique instructions or rationale"


def frozen_skill_files(snapshot_dir):
    """Read and verify the skill texts from the full condition's initial commit."""
    snapshot = json.loads((snapshot_dir / "snapshot.json").read_bytes())
    expected = snapshot["skill_hashes"]
    if snapshot["baseline"] != ROOT_BASE or not expected:
        raise ValueError("Expected a full-condition skill manifest for the audit baseline")
    manifest = json.loads((snapshot_dir / "manifest.json").read_bytes())
    root = Path(manifest["A1"])
    initial_commits = git(root, "rev-list", "--max-parents=0", "HEAD").decode().splitlines()
    if len(initial_commits) != 1:
        raise ValueError("Expected one initial commit in the full-condition checkout")
    frozen = git(root, "archive", initial_commits[0], "--", ".skills")
    with tarfile.open(fileobj=io.BytesIO(frozen)) as archive:
        members = [member for member in archive if member.isfile()]
        if any(PRIVATE_NAME.search(member.name) for member in members):
            raise ValueError("Private path in the full-condition skill archive")
        files = {member.name: archive.extractfile(member).read() for member in members}
    if {path: hashlib.sha256(body).hexdigest() for path, body in files.items()} != expected:
        raise ValueError("Full-condition skill texts differ from the ablation manifest")
    return files


def archive_documents(data, prefix=PurePosixPath()):
    documents = {}
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        members = skill_links.package_members(archive, prefix)
        for relative, member in members.items():
            if member is not None and skill_text_surface(relative) and not PRIVATE_NAME.search(relative):
                documents[relative] = archive.extractfile(member).read()
    return documents, members


def cached_git_archive(caches, slug, path, pin):
    prefix = PurePosixPath(path)
    if prefix.is_absolute() or ".." in prefix.parts or not re.fullmatch(r"[a-f0-9]{40}", pin):
        raise ValueError(f"Invalid Git source path or revision: {slug}")
    for cache in caches:
        repo = cache / "git" / slug
        if repo.is_symlink() or (repo / ".git").is_symlink() or not (repo / ".git").is_dir():
            continue
        try:
            return git(repo, "archive", pin, "--", path), prefix, repo
        except CalledProcessError:
            continue
    return None, prefix, None


def cached_package_archive(caches, kind, source, path, pin):
    slug = skill_cache_slug(source)
    if kind == "tarball":
        for cache in caches:
            archive = cache / "tarballs" / f"{slug}.tgz"
            if not archive.is_symlink() and archive.is_file():
                data = archive.read_bytes()
                if hashlib.sha256(data).hexdigest() == pin:
                    return data, PurePosixPath(), "SHA-256-verified archive"
        return None, None, "matching pinned archive unavailable"

    if kind != "git":
        raise ValueError(f"Invalid package kind: {kind}")
    data, prefix, _ = cached_git_archive(caches, slug, path, pin)
    return data, prefix, "pinned cached Git archive" if data is not None else "cached Git object unavailable"


def skill_cache_slug(source):
    return re.sub(r"[^A-Za-z0-9._-]", "_", re.sub(r"^[A-Za-z][A-Za-z0-9+.-]*://", "", source).rstrip("/"))


def mapped_documents(caches, name, pin, rows):
    expected = {target: source for source, target, *origin in rows
                if origin != ["repo"] and skill_text_surface(target)}
    for cache in caches:
        root = cache / "mapped" / name / pin
        manifest = root / "source-map.json"
        if not manifest.is_file():
            continue
        entries = json.loads(manifest.read_bytes())
        if any(entries.get(target, {}).get("source") != source for target, source in expected.items()):
            raise ValueError(f"Mapped source manifest differs from the layout: {name}")
        documents = {}
        for target in expected:
            if PRIVATE_NAME.search(target):
                continue
            record = entries[target]
            path = (root / target).resolve()
            path.relative_to(root.resolve())
            body = path.read_bytes()
            digest = hashlib.sha1(f"blob {len(body)}\0".encode() + body).hexdigest()
            if digest != record["blob"]:
                raise ValueError(f"Mapped skill resource differs from its Git blob: {name}/{target}")
            documents[target] = body
        return documents, "verified mapped Git blobs and tracked overlay"
    return {}, "mapped source manifest unavailable"


def cached_optional_files(caches, catalog, pins, layouts, archived):
    """Read optional skill docs from matching Git objects or hashed archives."""
    files = {}
    coverage = []
    archived_names = {path.split("/", 2)[1] for path in archived}
    for name, kind, source, _, path, selection in catalog:
        if selection == "auto":
            continue
        pin_kind, pin_source, pin, pin_selection = pins[name]
        if (kind, source, selection) != (pin_kind, pin_source, pin_selection):
            raise ValueError(f"Skill lock differs from catalog: {name}")
        if name in archived_names:
            coverage.append((name, selection, pin, "ablation snapshot"))
            continue
        if name in layouts:
            documents, status = mapped_documents(caches, name, pin, layouts[name])
            files.update((f".skills/{name}/{relative}", body) for relative, body in documents.items())
            coverage.append((name, selection, pin, status))
            continue
        data, prefix, status = cached_package_archive(caches, kind, source, path, pin)
        coverage.append((name, selection, pin, status))
        if data is None:
            continue
        documents, _ = archive_documents(data, prefix)
        if "SKILL.md" not in documents:
            raise ValueError(f"Pinned source is missing the skill root: {name}")
        files.update((f".skills/{name}/{relative}", body) for relative, body in documents.items())
    return files, coverage


def ordered_list_markers(text):
    visible = dict(skill_links.visible_link_lines(text))
    for number, line in enumerate(text.splitlines(), 1):
        match = ORDERED_LIST_PREFIX.match(line)
        if match and visible.get(number, "").lstrip().startswith(match[1]):
            yield number, match[1]


def classified_parts(path, content, reviewed, list_markers):
    body = content.decode("utf-8", errors="replace")
    markers = dict(ordered_list_markers(body)) if list_markers is not None else {}
    for section, first, last, claim in document_claims(path, body):
        kind, review, evidence = classify(path, section, first, last, claim, reviewed)
        if markers.get(first) == claim:
            list_markers.append((path, first, last, markers.pop(first), review, hashlib.sha256(content).hexdigest()))
            continue
        yield section, first, last, claim, kind, review, evidence


def repeated_contents_headings(path, body, parts):
    candidates = {
        first: row[1] for section, first, last, claim, *_ in parts
        if first == last and section.casefold() in {"table of contents", "contents"}
        and (row := re.fullmatch(r"(?:[-+*]|[0-9]{1,9}[.)])[ \t]+\[([^\[\]]+)\]\(#[^\s)]+\)", claim))
    }
    if not candidates:
        return {}
    lines = body.splitlines()
    checked = {}
    for _, line, target, _, status, heading_line in skill_links.section_links({path: body}):
        if target != path or status != "matched" or line not in candidates:
            continue
        heading = skill_links.ATX_HEADING.fullmatch(lines[heading_line - 1])
        if heading and " ".join(heading[1].split()).casefold() == " ".join(candidates[line].split()).casefold():
            checked[line] = heading_line
    return checked


def write_skill_inventory(out, stem, files, selections, *, reviewed=None, export_list_markers=False, fence_audit=None):
    if reviewed is None:
        reviewed = reviewed_skill_claims(files)
    skill_files = []
    skill_claims = []
    list_markers = []
    fence_receipts = []
    contents_receipts = []
    for path, content in sorted(files.items()):
        if PRIVATE_NAME.search(path) or not skill_text_surface(path):
            continue
        _, name, relative = path.split("/", 2)
        body = content.decode("utf-8", errors="replace")
        parts = list(classified_parts(path, content, reviewed, list_markers if export_list_markers else None))
        fences = {(row[1], row[2]): row for row in fence_audit.results(path, content)} if fence_audit else {}
        contents = repeated_contents_headings(path, body, parts)
        starting_count = len(skill_claims)
        for section, first, last, claim, kind, review, evidence in parts:
            if review == "provisional" and first in contents:
                kind, review = "restatement", "reviewed"
                evidence = f"Contents link repeats the heading at line {contents[first]}."
                contents_receipts.append((path, first, contents[first], hashlib.sha256(content).hexdigest()))
            fence = fences.pop((first, last), None) if claim.startswith(("```", "~~~")) else None
            if fence:
                if review == "provisional" and fence[-1] == "valid":
                    kind, review = "enforceable", "syntax-only"
                    evidence = f"Exact {fence[3]} payload parses. See {stem}-fence-syntax.tsv. Runtime claims await evidence."
                fence_receipts.append((*fence, review, hashlib.sha256(claim.encode()).hexdigest()))
            skill_claims.append((name, relative, first, last, section, kind, review, claim, evidence))
        fence_receipts.extend((*fence, "unbound", "") for fence in fences.values())
        skill_files.append((name, selections.get(name, "absent"), relative, len(content), len(skill_claims) - starting_count))
    write_tsv(out / f"{stem}-files.tsv", ("skill", "selection", "path", "bytes", "claim_units"), skill_files)
    write_tsv(out / f"{stem}-claims.tsv",
              ("skill", "path", "first", "last", "section", "classification", "review", "claim", "evidence"),
              skill_claims)
    if export_list_markers:
        write_tsv(out / f"{stem}-list-markers.tsv", MARKER_FIELDS, list_markers)
    write_tsv(out / f"{stem}-contents-restatements.tsv", ("path", "line", "heading_line", "file_sha256"),
              contents_receipts)
    if fence_audit is not None:
        write_tsv(out / f"{stem}-fence-syntax.tsv", FENCE_FIELDS,
                  sorted(fence_receipts, key=lambda row: (row[0], row[1])))
        write_tsv(out / f"{stem}-fence-parsers.tsv", PARSER_FIELDS, fence_audit.parser_receipts())
    totals = collections.Counter((row[5], row[6]) for row in skill_claims)
    write_tsv(out / f"{stem}-claim-counts.tsv", ("classification", "review", "claims"),
              [(kind, review, count) for (kind, review), count in sorted(totals.items())])
    return skill_claims


def write_skill_repetitions(out, claims):
    repeated = collections.defaultdict(list)
    for name, path, first, last, section, _, _, claim, _ in claims:
        normalized = " ".join(claim.split())
        if len(normalized) >= 80:
            repeated[section, normalized].append((name, path, first, last))
    repetitions = []
    for (section, claim), locations in sorted(repeated.items()):
        if len({(name, path) for name, path, _, _ in locations}) < 2:
            continue
        digest = hashlib.sha256(f"{section}\n{claim}".encode()).hexdigest()
        repetitions.extend((digest, *location, section) for location in locations)
    write_tsv(out / "repeated-skill-claims.tsv",
              ("section_claim_sha256", "skill", "path", "first", "last", "section"),
              repetitions)


def cached_link_package(caches, source):
    if source is None:
        return {}, {}, "", "unmapped package unavailable"
    pin = source[-1]
    data, prefix, origin = cached_package_archive(caches, *source)
    if data is not None:
        try:
            documents, members = archive_documents(data, prefix)
            if "SKILL.md" in documents:
                return documents, members, pin, origin
        except (ValueError, tarfile.TarError):
            pass
        origin = "archive cannot prove complete publication paths"
    return {}, {}, pin, origin


def write_section_link_inventory(out, documents):
    hashes = {path: hashlib.sha256(content).hexdigest() for path, content in documents.items()}
    text = {path: content.decode("utf-8", errors="replace") for path, content in documents.items()}
    write_tsv(out, ("source", "line", "source_sha256", "target", "fragment", "status", "target_line",
                    "target_sha256"),
              ((source, line, hashes[source], target, fragment, status, target_line or "", hashes.get(target, ""))
               for source, line, target, fragment, status, target_line in skill_links.section_links(text)))


def write_skill_link_inventory(out, documents, origins, input_manifest, caches, archive_sources):
    hashes = {path: hashlib.sha256(content).hexdigest() for path, content in documents.items()}
    receipts = []
    package_receipts = []
    packages = {}
    unsupported = 0
    for path, content in sorted(documents.items()):
        if not path.endswith((".md", ".mdc", ".mdx", ".md.tmpl")):
            continue
        for number, target, fragment, directory in skill_links.skill_links(path, content.decode("utf-8", errors="replace")):
            if target is None:
                unsupported += 1
                continue
            scope = "same-skill" if path.split("/")[1] == target.split("/")[1] else "cross-skill"
            receipts.append((path, number, hashes[path], origins[path], target, fragment,
                             scope, "observed" if target in hashes else "unobserved",
                             hashes.get(target, ""), origins.get(target, "")))
            if scope != "same-skill" or (target in hashes and not directory):
                continue
            _, name, relative = path.split("/", 2)
            if name not in packages:
                packages[name] = cached_link_package(caches, archive_sources.get(name))
            package_docs, members, pin, origin = packages[name]
            status = (skill_links.package_link_presence(
                members, hashes[path], package_docs.get(relative), target.split("/", 2)[2], directory=directory)
                if members else "package-unavailable")
            package_receipts.append((path, number, hashes[path], target, directory, pin, origin, status))
    write_tsv(out / "skill-file-references.tsv",
              ("source", "line", "source_sha256", "source_origin", "target", "fragment", "scope",
               "status", "target_sha256", "target_origin"), receipts)
    write_tsv(out / "skill-package-link-evidence.tsv",
              ("source", "line", "source_sha256", "target", "requires_directory", "pin", "package_origin", "package_presence"),
              package_receipts)
    write_section_link_inventory(out / "skill-section-references.tsv", documents)
    save_json(out / "skill-file-reference-summary.json", {
        "policy": "literal-relative-inline-v1",
        "extractor_sha256": hashlib.sha256(Path(skill_links.__file__).read_bytes()).hexdigest(),
        "exporter_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "input_manifest": input_manifest,
        "records": len(receipts),
        "observed": sum(row[7] == "observed" for row in receipts),
        "unsupported_inline_destinations": unsupported,
        "same_skill_package_presence": dict(collections.Counter(row[-1] for row in package_receipts)),
    })


def inventory(revision, out, installed, working_tree, skill_snapshot, optional_cache):
    skill_tables = {"deployment/skills.tsv"}
    if optional_cache:
        skill_tables.update({"deployment/skills.lock.tsv", "deployment/skill-layouts.tsv"})

    def included(path):
        return (is_text_surface(path) or path in PROMPT_SURFACES or path in skill_tables
                or (path.startswith("deployment/skill-overlays/") and skill_text_surface(path)))

    if working_tree:
        commit = "working tree"
        paths = git(SOURCE, "ls-files", "-z", "--cached", "--others", "--exclude-standard").decode().split("\0")
        files = {path: (SOURCE / path).read_bytes() for path in set(paths)
                 if included(path) and not PRIVATE_NAME.search(path) and (SOURCE / path).is_file()}
    else:
        commit = git(SOURCE, "rev-parse", revision).decode().strip()
        with tarfile.open(fileobj=io.BytesIO(git(SOURCE, "archive", commit))) as archive:
            files = {member.name: archive.extractfile(member).read() for member in archive
                     if member.isfile() and included(member.name) and not PRIVATE_NAME.search(member.name)}
    out.mkdir(parents=True, exist_ok=True)
    reviewed = reviewed_working_claims(files) if working_tree else reviewed_claims(files)
    inventory_rows = []
    claims = []
    list_markers = []
    metadata = []
    deployed_files = []
    selections = {}
    for path, content in sorted(files.items()):
        if path in skill_tables:
            continue
        surface = ("structured-prompt" if path in PROMPT_SURFACES else
                   "fixture" if path.startswith("tests/fixtures/") else "record" if is_history(path) else
                   "managed-instructions" if path == "AGENTS.md" or path.startswith("deployment/agent-payload/") else
                   "managed-skill" if path.startswith("deployment/skill-overlays/") else "reference")
        start = len(claims)
        for section, first, last, claim, kind, confidence, evidence in classified_parts(path, content, reviewed, list_markers):
            claims.append((path, first, last, section, kind, confidence, claim, evidence))
        inventory_rows.append((path, len(content), surface, len(claims) - start))
    def table(path):
        return [line.split("|") for line in files[path].decode().splitlines()
                if line and not line.startswith("#")]

    catalog = table("deployment/skills.tsv")
    for name, kind, source, ref, path, selection in catalog:
        selections[name] = selection
        local = installed / name / "SKILL.md" if installed else None
        byte_size = local.stat().st_size if local and local.is_file() and not local.is_symlink() else ""
        metadata.append((name, selection, kind, source, ref, path, byte_size))
        if local and byte_size and not local.parent.is_symlink():
            for document in sorted(local.parent.rglob("*")):
                relative = document.relative_to(local.parent).as_posix()
                if skill_text_surface(relative) and not document.is_symlink() and document.is_file():
                    deployed_files.append((name, selection, relative, document.stat().st_size))
    write_tsv(out / "files.tsv", ("path", "bytes", "surface", "claim_units"), inventory_rows)
    write_tsv(out / "list-markers.tsv", MARKER_FIELDS, list_markers)
    write_tsv(out / "claims.tsv", ("path", "first", "last", "section", "classification", "review", "claim", "evidence"), claims)
    write_tsv(out / "managed-skills.tsv", ("name", "selection", "kind", "source", "ref", "path", "installed_root_bytes"), metadata)
    write_tsv(out / "deployed-skill-files.tsv", ("skill", "selection", "path", "bytes"), deployed_files)
    evaluated = frozen_skill_files(skill_snapshot) if skill_snapshot else {}
    skill_claims = []
    skill_documents = evaluated.copy()
    origins = dict.fromkeys(evaluated, "frozen-ablation")
    input_manifest = {}
    archive_sources = {}
    fence_audit = FenceSyntaxAudit()
    if skill_snapshot:
        skill_claims.extend(write_skill_inventory(out, "ablation-skill", evaluated, selections, fence_audit=fence_audit))
        input_manifest["frozen-ablation"] = hashlib.sha256((skill_snapshot / "snapshot.json").read_bytes()).hexdigest()
    if optional_cache:
        pins = {name: pin for name, *pin in table("deployment/skills.lock.tsv")}
        layouts = collections.defaultdict(list)
        for name, *row in table("deployment/skill-layouts.tsv"):
            layouts[name].append(row)
        archive_sources = {
            name: (kind, source, path, pins[name][2])
            for name, kind, source, _, path, selection in catalog
            if name not in layouts and [kind, source, selection] == [pins[name][0], pins[name][1], pins[name][3]]
        }
        cached, coverage = cached_optional_files(optional_cache, catalog, pins, layouts, evaluated)
        skill_claims.extend(write_skill_inventory(out, "optional-skill", cached, selections, fence_audit=fence_audit))
        write_tsv(out / "optional-skill-coverage.tsv", ("skill", "selection", "pin", "source_status"), coverage)
        methods = {name: evidence for name, _, _, evidence in coverage}
        for path, body in cached.items():
            if path in skill_documents and skill_documents[path] != body:
                raise ValueError(f"Conflicting skill snapshot bytes: {path}")
            skill_documents[path] = body
            origins.setdefault(path, methods[path.split("/")[1]])
        input_manifest["optional-skill-coverage"] = [
            {"skill": name, "pin": pin, "source": evidence} for name, _, pin, evidence in coverage
        ]
    if skill_claims:
        write_skill_repetitions(out, skill_claims)
        write_skill_link_inventory(out, skill_documents, origins, input_manifest, optional_cache, archive_sources)
    totals = collections.Counter((row[4], row[5]) for row in claims)
    write_tsv(out / "claim-counts.tsv", ("classification", "review", "claims"),
              [(kind, review, count) for (kind, review), count in sorted(totals.items())])
    print(f"{commit}: {len(inventory_rows)} files, {sum(row[1] for row in inventory_rows)} bytes, "
          f"{len(claims)} claim units, {len(metadata)} managed skill rows")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--revision", default=ROOT_BASE)
    parser.add_argument("--installed", type=Path)
    parser.add_argument("--skill-snapshot", type=Path,
                        help="include the archived full-condition skill texts from this ablation directory")
    parser.add_argument("--optional-cache", type=Path, action="append",
                        help="include pinned opt-in skill texts from this read-only cache, repeatable")
    parser.add_argument("--working-tree", action="store_true")
    args = parser.parse_args()
    inventory(args.revision, args.out, args.installed, args.working_tree, args.skill_snapshot, args.optional_cache)
