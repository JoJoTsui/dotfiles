"""Compare frozen audit texts with the catalog and pins in the Git index."""

import argparse
from collections import Counter, defaultdict
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
from subprocess import CalledProcessError
import tarfile

from inventory import (
    CURRENT_SKILL_EVIDENCE, PRIVATE_NAME, ROOT_BASE, SOURCE, archive_documents, cached_git_archive, cached_optional_files,
    cached_package_archive, document_claims, frozen_skill_files, git, mapped_documents,
    reviewed_skill_claims, reviewed_working_claims, save_json, skill_cache_slug,
    skill_links, skill_text_surface, write_section_link_inventory, write_skill_inventory, write_tsv,
)
from literal_json import FIELDS as JSON_FIELDS, json_examples
from fenced_example_evidence import FenceSyntaxAudit
from deployment.update_skills import layout_rows, overlay_source
from run_ablation import injected_skill_description, matching_lines


def text_surface(path):
    return skill_text_surface(path) and not PRIVATE_NAME.search(path)


def archive_mapping(archive, members, source, target):
    if source not in members:
        raise ValueError(f"Archive omits mapped source {source}")
    if members[source] is not None:
        paths = [(source, target)]
    else:
        prefix = source + "/"
        paths = [(path, f"{target}/{path[len(prefix):]}") for path in members if path.startswith(prefix)]
    return {to: archive.extractfile(members[original]).read() for original, to in paths
            if members[original] is not None and text_surface(to) and not PRIVATE_NAME.search(original)}


def unix_git_mapping(repo, pin, base, source, target):
    path = (base / source).as_posix()
    entry = git(repo, "--literal-pathspecs", "ls-tree", "-z", pin, "--", path)
    mode, _, object_id = entry.partition(b"\t")[0].split() if entry else (b"", b"", b"")
    if mode in (b"100644", b"100755"):
        if text_surface(target) and not PRIVATE_NAME.search(source):
            return {target: git(repo, "cat-file", "blob", object_id.decode())}
        return {}
    if mode == b"040000":
        data = git(repo, "archive", pin, "--", path)
        with tarfile.open(fileobj=io.BytesIO(data)) as archive:
            # Index from the parent so an empty mapped directory still has an entry.
            prefix = PurePosixPath(path).parent
            members = skill_links.package_members(archive, prefix)
            return archive_mapping(archive, members, PurePosixPath(path).name, target)
    raise ValueError(f"Mapped source is not a pinned regular file or tree: {source}")


def tracked_overlay(catalog, path, target):
    relative = path.relative_to(catalog.parent.parent).as_posix()
    staged = {}
    tracked = git(catalog.parent.parent, "--literal-pathspecs", "ls-files", "-s", "-z", "--", relative)
    for entry in tracked.split(b"\0"):
        if not entry:
            continue
        meta, name = entry.decode().split("\t", 1)
        mode, digest, stage = meta.split()
        if stage != "0" or mode not in {"100644", "100755"}:
            raise ValueError(f"Overlay is not a regular staged file: {name}")
        staged[name] = digest
    files = sorted(entry for entry in path.rglob("*") if entry.is_file()) if path.is_dir() else [path]
    observed = {entry.relative_to(catalog.parent.parent).as_posix(): entry for entry in files}
    if observed.keys() != staged.keys():
        raise ValueError(f"Overlay file membership differs from the index: {relative}")
    documents = {}
    for name, entry in observed.items():
        published = (PurePosixPath(target) / entry.relative_to(path)).as_posix()
        if not text_surface(published) or PRIVATE_NAME.search(name):
            continue
        body = entry.read_bytes()
        digest = hashlib.sha1(f"blob {len(body)}\0".encode() + body).hexdigest()
        if staged[name] != digest:
            raise ValueError(f"Overlay text differs from its staged bytes: {name}")
        documents[published] = body
    return documents


def merge_projection(documents, addition):
    if documents.keys() & addition.keys():
        raise ValueError("Published text paths overlap across layout rows")
    documents.update(addition)


def mapped_projections(caches, catalog, name, source, path, pin):
    layouts = layout_rows(catalog, name)
    targets = set()
    for original, target, _ in layouts:
        destination = PurePosixPath(target)
        if "\\" in original or "\\" in target or any(
            previous.is_relative_to(destination) or destination.is_relative_to(previous) for previous in targets
        ):
            raise ValueError(f"Unsupported or overlapping mapping for {name}: {target}")
        targets.add(destination)
    local = {}
    upstream = []
    for origin_path, target, origin in layouts:
        if origin == "repo":
            merge_projection(local, tracked_overlay(catalog, overlay_source(catalog, name, origin_path), target))
        else:
            upstream.append((origin_path, target))
    if not upstream:
        return (local, "tracked-overlay"), (local, "tracked-overlay")

    data, prefix, repo = cached_git_archive(caches, skill_cache_slug(source), path, pin)
    if data is None:
        cached, _ = mapped_documents(caches, name, pin, layouts)
        unix = local.copy()
        merge_projection(unix, cached)
        return (unix, "partial-pinned-blob" if unix else "unavailable"), (local, "partial-overlay" if local else "unavailable")

    unix = local.copy()
    windows = local.copy()
    unix_status = windows_status = "pinned-layout"
    try:
        for original, target in upstream:
            merge_projection(unix, unix_git_mapping(repo, pin, prefix, original, target))
    except (CalledProcessError, ValueError, tarfile.TarError):
        unix_status = "partial-unix-layout"
    try:
        with tarfile.open(fileobj=io.BytesIO(data)) as archive:
            members = skill_links.package_members(archive, prefix)
            for original, target in upstream:
                merge_projection(windows, archive_mapping(archive, members, original, target))
    except (ValueError, tarfile.TarError):
        windows_status = "partial-windows-layout"
    return (unix, unix_status), (windows, windows_status)


def plain_projection(caches, kind, source, path, pin):
    data, prefix, _ = cached_package_archive(caches, kind, source, path, pin)
    if data is None:
        return {}, "unavailable"
    try:
        return archive_documents(data, prefix)[0], "pinned-archive"
    except (ValueError, tarfile.TarError):
        return {}, "unsupported-archive"


COMPLETE = {"tracked-overlay", "pinned-layout", "pinned-archive"}


def compare_text(old, actual, relative, complete, mapped_roots=()):
    if relative not in actual:
        if mapped_roots and not any(PurePosixPath(relative).is_relative_to(root) for root in mapped_roots):
            return "excluded-by-layout"
        return "absent" if complete else "unverified"
    if relative not in old:
        return "added"
    return "identical" if old[relative] == actual[relative] else "changed"


def write_current_claims(out, documents, selections, layout, *, fence_audit=None):
    reviewed = reviewed_skill_claims(documents, require_recorded_version=False)
    if CURRENT_SKILL_EVIDENCE.is_file():
        reviewed.update(reviewed_skill_claims(documents, register=CURRENT_SKILL_EVIDENCE, require_recorded_version=False))
    source_by_published_path = {}
    for name, source, target, *origin in layout:
        if origin != ["repo"]:
            continue
        prefix = PurePosixPath(f".skills/{name}/{target}")
        for path in documents:
            if PurePosixPath(path).is_relative_to(prefix):
                source_by_published_path[path] = (PurePosixPath(f"deployment/skill-overlays/{name}/{source}") /
                                                  PurePosixPath(path).relative_to(prefix)).as_posix()
    overlay_reviews = reviewed_working_claims({source: documents[path] for path, source in source_by_published_path.items()})
    for published, source in source_by_published_path.items():
        for section, first, last, claim in document_claims(published, documents[published].decode()):
            decision = overlay_reviews.get((source, section, first, last, claim)) or overlay_reviews.get((source, section, claim))
            if decision:
                reviewed[published, section, first, last, claim] = decision
    write_skill_inventory(out, "current-unix-package", documents, selections, reviewed=reviewed,
                          export_list_markers=True, fence_audit=fence_audit)


def inventory_packages(out, snapshot, caches):
    inside = SOURCE / "deployment"
    receipts = {}
    tables = {}
    baseline = {}
    for name in ("skills.tsv", "skills.lock.tsv", "skill-layouts.tsv"):
        body = git(SOURCE, "show", f":deployment/{name}")
        if (inside / name).read_bytes() != body:
            raise ValueError(f"Package inputs differ from the index: {name}")
        receipts[name] = hashlib.sha256(body).hexdigest()
        tables[name] = [line.split("|") for line in body.decode().splitlines() if line and not line.startswith("#")]
        baseline[name] = [line.split("|") for line in git(SOURCE, "show", f"{ROOT_BASE}:deployment/{name}").decode().splitlines()
                          if line and not line.startswith("#")]
    catalog, lock, layout = tables["skills.tsv"], tables["skills.lock.tsv"], tables["skill-layouts.tsv"]
    pins = {name: pin for name, *pin in lock}
    layouts = defaultdict(list)
    for name, *row in layout:
        layouts[name].append(row)

    frozen = frozen_skill_files(snapshot)
    old_pins = {name: pin for name, *pin in baseline["skills.lock.tsv"]}
    old_layouts = defaultdict(list)
    for name, *row in baseline["skill-layouts.tsv"]:
        old_layouts[name].append(row)
    optional, _ = cached_optional_files(caches, baseline["skills.tsv"], old_pins, old_layouts, frozen)
    old = defaultdict(dict)
    for path, body in (frozen | optional).items():
        _, name, relative = path.split("/", 2)
        if text_surface(relative):
            old[name][relative] = body

    package_rows = []
    file_rows = []
    current = {}
    windows_documents = {}
    for name, kind, source, _, path, selection in catalog:
        pin_kind, pin_source, pin, pin_selection = pins[name]
        if (kind, source, selection) != (pin_kind, pin_source, pin_selection):
            raise ValueError(f"Skill lock differs from catalog: {name}")
        if name in layouts:
            unix, windows = mapped_projections(caches, inside / "skills.tsv", name, source, path, pin)
        else:
            unix = windows = plain_projection(caches, kind, source, path, pin)
        projections = [(files, "missing-skill-root" if status in COMPLETE and "SKILL.md" not in files else status)
                       for files, status in (unix, windows)]
        unix, windows = projections
        package_rows.append((name, selection, kind, pin, unix[1], windows[1]))
        current.update((f".skills/{name}/{relative}", body) for relative, body in unix[0].items())
        windows_documents.update((f".skills/{name}/{relative}", body) for relative, body in windows[0].items())
        mapped_roots = [PurePosixPath(row[1]) for row in layouts[name]] if kind == "git" else []
        for relative in sorted(old[name].keys() | unix[0].keys() | windows[0].keys()):
            row = [name, relative, selection, pin]
            for evidence in (old[name], unix[0], windows[0]):
                body = evidence.get(relative)
                row.extend((len(body), hashlib.sha256(body).hexdigest()) if body is not None else ("", ""))
            row.extend(compare_text(old[name], files, relative, status in COMPLETE, mapped_roots)
                       for files, status in (unix, windows))
            file_rows.append(row)
    current_names = {row[0] for row in catalog}
    for name in sorted(old.keys() & (old_pins.keys() - current_names)):
        _, _, archived_pin, _ = old_pins[name]
        for relative, body in sorted(old[name].items()):
            file_rows.append((name, relative, "withdrawn", archived_pin, len(body),
                              hashlib.sha256(body).hexdigest(), "", "", "", "",
                              "withdrawn", "withdrawn"))
    file_rows.sort(key=lambda row: (row[0], row[1]))
    out.mkdir(parents=True, exist_ok=True)
    write_tsv(out / "current-package-coverage.tsv", ("skill", "selection", "kind", "pin", "unix_proof", "windows_proof"), package_rows)
    write_tsv(out / "current-package-text.tsv",
              ("skill", "path", "selection", "pin", "archived_bytes", "archived_sha256", "unix_bytes",
               "unix_sha256", "windows_bytes", "windows_sha256", "unix_delta", "windows_delta"), file_rows)
    save_json(out / "current-package-summary.json", {
        "staged_tables_sha256": receipts,
        "frozen_manifest_sha256": hashlib.sha256((snapshot / "snapshot.json").read_bytes()).hexdigest(),
        "packages": len(package_rows),
        "unix_proof": dict(Counter(row[-2] for row in package_rows)),
        "windows_proof": dict(Counter(row[-1] for row in package_rows)),
        "unix_deltas": dict(Counter(row[-2] for row in file_rows)),
        "windows_deltas": dict(Counter(row[-1] for row in file_rows)),
    })
    write_current_claims(out, current, {name: selection for name, _, _, _, _, selection in catalog}, layout,
                         fence_audit=FenceSyntaxAudit())
    write_section_link_inventory(out / "current-unix-section-references.tsv", current)
    write_section_link_inventory(out / "current-windows-section-references.tsv", windows_documents)
    write_tsv(out / "current-package-json-examples.tsv", JSON_FIELDS, json_examples(current))
    return frozen, current


def write_context_comparison(out, frozen, current, trials):
    changed = {path for path in frozen.keys() & current.keys() if frozen[path] != current[path]}
    descriptions = {}
    for path, body in sorted(frozen.items()):
        if path.endswith("/SKILL.md") and path.count("/") == 2:
            description = injected_skill_description(body.decode())
            if description is not None:
                descriptions[path] = description
    expected = {path: hashlib.sha256(body).hexdigest() for path, body in frozen.items()}
    rows = []
    for trial in trials:
        if json.loads((trial / "snapshot.json").read_text())["skill_hashes"] != expected:
            raise ValueError(f"Recorded trial skill snapshot differs: {trial.name}")
        for replicate in ("A1", "A2", "A3"):
            with (trial / f"{replicate}.jsonl").open(encoding="utf-8") as stream:
                header = json.loads(stream.readline())
                events = [json.loads(line) for line in stream]
            shown = header["description_files"]
            if len(shown) != len(descriptions) or set(shown) != descriptions.keys():
                raise ValueError(f"Recorded list of descriptions differs: {trial.name}/{replicate}")
            suffix = "".join(f"\n{path} {descriptions[path]}" for path in shown)
            if not header["messages"][0]["content"].endswith(suffix):
                raise ValueError(f"Recorded description context differs: {trial.name}/{replicate}")
            for path in sorted(changed):
                returned_bodies = 0
                changed_searches = 0
                writes = 0
                for event in events:
                    if event.get("operation") in {"read_text", "search_text"} and path in event["returned_paths"]:
                        returned_bodies += 1
                    if event.get("operation") == "search_text" and path in event["opened_paths"]:
                        pattern = re.compile(event["arguments"]["pattern"])
                        match_before = matching_lines(path, frozen[path].decode().splitlines(), pattern)
                        match_after = matching_lines(path, current[path].decode().splitlines(), pattern)
                        changed_searches += match_before != match_after
                    if event.get("operation") in {"write_text", "replace_text"} and not event["error"]:
                        writes += PurePosixPath(event["arguments"]["path"]).as_posix() == path
                is_root_skill = path.endswith("/SKILL.md") and path.count("/") == 2
                description = injected_skill_description(current[path].decode()) if is_root_skill else None
                rows.append((trial.name, replicate, path, path in header["autoloaded"], path in descriptions,
                             descriptions.get(path) == description, returned_bodies, changed_searches, writes))
    write_tsv(out / "changed-package-context.tsv",
              ("trial", "replicate", "path", "autoloaded_body", "injected_description", "description_unchanged",
               "returned_bodies", "changed_search_matches", "writes"), rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--skill-snapshot", type=Path, required=True)
    parser.add_argument("--cache", type=Path, action="append", required=True)
    parser.add_argument("--transcripts", type=Path, action="append", default=[],
                        help="compare changes against raw full-condition transcripts in this directory")
    args = parser.parse_args()
    frozen, current = inventory_packages(args.out, args.skill_snapshot, args.cache)
    if args.transcripts:
        write_context_comparison(args.out, frozen, current, args.transcripts)
