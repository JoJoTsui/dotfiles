"""Compare pinned Lark references with offline CLI help, schema, and option parsing."""

import argparse
from collections import defaultdict
import ctypes
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

from deployment.update_skills import layout_rows, rows
from inventory import SOURCE, archive_documents, cached_package_archive, document_claims, git, save_json, write_tsv


SHORTCUT = re.compile(r"(?<![a-zA-Z0-9_-])lark-cli ([a-z][a-z0-9-]*) (\+[a-z][a-z0-9-]*)(?![a-zA-Z0-9_-])")
SCHEMA = re.compile(r"(?<![a-zA-Z0-9_-])lark-cli schema ([a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+)(?![a-zA-Z0-9_.<>-])")
FLAG = re.compile(r"^[ \t]+(?:-\w,[ \t]+)?(--[a-z][a-z0-9-]*)(?:[ \t]|$)")
COMMAND_HEADING = re.compile(r"`?(\+[a-z][a-z0-9-]*)`?")
FLAG_ROW = re.compile(r"^\|[ \t]*`(--[a-z][a-z0-9-]*)`[ \t]*\|")
PRIMARY_HEADING = re.compile(r"^# ([a-z][a-z0-9-]*) (\+[a-z][a-z0-9-]*)[ \t]*(?:\n|$)")
PARSER_FLAG = re.compile(r"--[a-z][a-z0-9-]*")
UNKNOWN_OPTION = "--dotfiles-audit-unregistered-option"


def discovery_queries(claim):
    shortcuts = {(domain, action, "--help") for domain, action in SHORTCUT.findall(claim)}
    schemas = {("schema", target, "--format", "json") for target in SCHEMA.findall(claim)}
    return shortcuts | schemas


def valid_query(argv):
    return (argv == ("--version",)
            or (len(argv) in {3, 4} and argv in discovery_queries("lark-cli " + " ".join(argv[:2]))))


def usage_tokens(text):
    _, heading, following = ("\n" + text).partition("\nUsage:\n")
    if not heading:
        return ()
    return tuple(following.splitlines()[0].split()) if following else ()


def schema_matches(parsed, requested):
    def target(entry):
        if not isinstance(entry, dict) or not isinstance(entry.get("name"), str):
            return ""
        return ".".join(entry["name"].split())

    if isinstance(parsed, list):
        return bool(parsed) and all(target(entry).rsplit(".", 1)[0] == requested for entry in parsed)
    return target(parsed) == requested


def observed_identity(argv, returncode, stdout):
    if returncode:
        return "query-error"
    try:
        text = stdout.decode("utf-8")
        if argv[0] == "schema":
            return "matches" if schema_matches(json.loads(text), argv[1]) else "schema-identity-differs"
    except ValueError:
        return "invalid-output"
    return "matches" if usage_tokens(text)[:3] == ("lark-cli", *argv[:2]) else "usage-differs"


def documented_flags(text):
    active = False
    flags = set()
    for line in text.splitlines():
        if line and not line[0].isspace():
            active = line in {"Flags:", "Global Flags:"}
        if active:
            match = FLAG.match(line)
            if match:
                flags.add(match[1])
    return sorted(flags)


def scoped_flags(claims, text=""):
    domains = defaultdict(set)
    for _, _, _, claim in claims:
        for domain, action in SHORTCUT.findall(claim):
            domains[action].add(domain)
    document_domains = set().union(*domains.values())
    primary_heading = PRIMARY_HEADING.match(text)
    primary = primary_heading.groups() if primary_heading else None
    for section, first, last, claim in claims:
        flag = FLAG_ROW.match(claim)
        if not flag:
            continue
        if primary and section == "参数" and primary[0] in domains[primary[1]]:
            yield (*primary, "--help"), (section, first, last, claim), flag[1], "primary-command-table"
            continue
        heading = COMMAND_HEADING.fullmatch(section)
        if not heading:
            continue
        action = heading[1]
        command_domains = domains.get(action, document_domains)
        if len(command_domains) == 1:
            scope = "qualified-command" if action in domains else "single-document-domain"
            yield (next(iter(command_domains)), action, "--help"), (section, first, last, claim), flag[1], scope


def parser_argv(argv, flag):
    if len(argv) != 3 or argv[-1] != "--help" or not valid_query(argv) or not PARSER_FLAG.fullmatch(flag):
        raise ValueError(f"Expected literal shortcut help with one bare long option: {argv!r}, {flag!r}")
    return (*argv, flag)


def parser_outcome(argv, flag, returncode, stdout, stderr):
    if returncode == 0 and not stderr and observed_identity(argv, returncode, stdout) == "matches":
        return "accepted-bare"
    if returncode != 2 or stdout:
        return "unverified"
    try:
        data = json.loads(stderr)
    except ValueError:
        return "unverified"
    error = data.get("error") if isinstance(data, dict) and data.get("ok") is False else None
    if not isinstance(error, dict) or (error.get("type"), error.get("subtype")) != ("validation", "invalid_argument"):
        return "unverified"
    command = "lark-cli " + " ".join(argv[:2])
    message = error.get("message")
    hint = error.get("hint")
    unknown_flag = (message == f'unknown flag "{flag}" for "{command}"'
                    or (message == f"unknown flag: {flag}"
                        and hint == f"Run `{command} --help` to view available flags"))
    if unknown_flag and error.get("params") == [{"name": flag, "reason": "unknown flag"}]:
        return "unknown-option"
    if message == f"flag needs an argument: {flag}" and hint == f"run `{command} --help` for valid flags":
        return "requires-argument"
    return "unverified"


def deny_network():
    library = ctypes.CDLL("libseccomp.so.2", use_errno=True)
    library.seccomp_init.argtypes = (ctypes.c_uint32,)
    library.seccomp_init.restype = ctypes.c_void_p
    library.seccomp_syscall_resolve_name.argtypes = (ctypes.c_char_p,)
    library.seccomp_rule_add.argtypes = (ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int, ctypes.c_uint)
    library.seccomp_load.argtypes = (ctypes.c_void_p,)
    library.seccomp_release.argtypes = (ctypes.c_void_p,)
    policy = library.seccomp_init(0x7fff0000)
    if not policy:
        raise RuntimeError("Could not allocate the child syscall policy")
    try:
        for name in (b"socket", b"connect"):
            opcode = library.seccomp_syscall_resolve_name(name)
            if opcode < 0 or library.seccomp_rule_add(policy, 0x00050000 | errno.EPERM, opcode, 0):
                raise RuntimeError(f"Could not deny {name.decode()}")
        if library.seccomp_load(policy):
            raise RuntimeError("Could not load the child syscall policy")
    finally:
        library.seccomp_release(policy)


def probe(command, home):
    env = {"HOME": str(home), "XDG_CONFIG_HOME": str(home / "config"), "XDG_CACHE_HOME": str(home / "cache"),
           "XDG_DATA_HOME": str(home / "data"), "PATH": os.defpath, "LANG": "C"}
    return subprocess.run(command, cwd=home, env=env, preexec_fn=deny_network, capture_output=True,
                          timeout=20, stdin=subprocess.DEVNULL)


def pinned_documents(caches):
    catalog = SOURCE / "deployment/skills.tsv"
    lock = catalog.with_name("skills.lock.tsv")
    for path in (catalog, lock, catalog.with_name("skill-layouts.tsv")):
        if path.read_bytes() != git(SOURCE, "show", f":{path.relative_to(SOURCE).as_posix()}"):
            raise ValueError(f"Package input differs from the index: {path.name}")
    pins = {name: pin for name, *pin in rows(lock, 5)}
    for name, kind, source, _, path, selection in rows(catalog, 6):
        if not name.startswith("lark-"):
            continue
        lock_kind, lock_source, pin, lock_selection = pins[name]
        if (kind != "tarball" or (lock_kind, lock_source, lock_selection) != (kind, source, selection)
                or layout_rows(catalog, name)):
            raise ValueError(f"Unexpected Lark package layout: {name}")
        data, prefix, _ = cached_package_archive(caches, kind, source, path, pin)
        if data is None or hashlib.sha256(data).hexdigest() != pin:
            raise ValueError(f"No SHA-verified archive available: {name}")
        documents, _ = archive_documents(data, prefix)
        for relative, body in sorted(documents.items()):
            yield name, relative, pin, body


def collect_references(documents):
    references = []
    flag_rows = []
    for name, relative, pin, body in documents:
        text = body.decode()
        lines = text.splitlines(keepends=True)
        body_sha = hashlib.sha256(body).hexdigest()
        claims = list(document_claims(relative, text))
        receipts = {}
        for section, first, last, claim in claims:
            snippet = "".join(lines[first - 1:last]).encode()
            receipt = (name, relative, section, first, last, pin, body_sha,
                       hashlib.sha256(snippet).hexdigest(), hashlib.sha256(claim.encode()).hexdigest())
            receipts[section, first, last, claim] = receipt
            references.extend((argv, receipt) for argv in sorted(discovery_queries(claim)))
        flag_rows.extend((argv, receipts[claim], flag, scope) for argv, claim, flag, scope in scoped_flags(claims, text))
    return references, flag_rows


def capture_parser_checks(binary, out, home, flag_rows, discovery):
    commands = defaultdict(set)
    for argv, _, flag, _ in flag_rows:
        if discovery[argv][1] == "matches":
            commands[argv].add(flag)
    results = {}
    receipts = []
    for argv, flags in sorted(commands.items()):
        if UNKNOWN_OPTION in flags:
            raise ValueError(f"Parser control collides with a documented option: {argv}")
        for flag in (UNKNOWN_OPTION, *sorted(flags)):
            if flag != UNKNOWN_OPTION and results[argv, UNKNOWN_OPTION][1] != "unknown-option":
                break
            query = parser_argv(argv, flag)
            result = probe([str(binary), *query], home)
            status = parser_outcome(argv, flag, result.returncode, result.stdout, result.stderr)
            index = len(receipts) + 1
            output = f"captures/parser-{index:04}.stdout"
            error = f"captures/parser-{index:04}.stderr"
            (out / output).write_bytes(result.stdout)
            (out / error).write_bytes(result.stderr)
            results[argv, flag] = (index, status)
            receipts.append((index, json.dumps(query), status, result.returncode,
                             hashlib.sha256(result.stdout).hexdigest(), hashlib.sha256(result.stderr).hexdigest(),
                             output, error))
    write_tsv(out / "parser-queries.tsv", ("query", "argv", "outcome", "exit", "stdout_sha256", "stderr_sha256",
                                           "stdout", "stderr"), receipts)
    write_tsv(out / "parser-flags.tsv", ("skill", "path", "section", "first", "last", "archive_sha256",
                                        "source_sha256", "range_sha256", "claim_sha256", "flag", "scope",
                                        "control_query", "parser_query", "outcome"),
              ((*reference, flag, scope, results.get((argv, UNKNOWN_OPTION), ("", ""))[0],
                *results.get((argv, flag), ("", "unverified"))) for argv, reference, flag, scope in flag_rows))


def audit(binary, out, caches):
    references, flag_rows = collect_references(pinned_documents(caches))
    commands = sorted({row[0] for row in references + flag_rows})
    results = {}
    out.mkdir(mode=0o700)
    captures = out / "captures"
    captures.mkdir()
    with TemporaryDirectory(prefix="dotfiles-lark-offline-") as directory:
        home = Path(directory)
        control_source = ("import socket,errno\ntry: socket.socket()\n"
                          "except OSError as error: assert error.errno == errno.EPERM\n"
                          "else: raise SystemExit(3)")
        control = probe([sys.executable, "-c", control_source], home)
        if control.returncode:
            raise ValueError("Socket denial control failed")
        version = probe([str(binary), "--version"], home)
        if version.returncode or not re.fullmatch(r"lark-cli version \S+\n?", version.stdout.decode()):
            raise ValueError("Could not identify the local Lark binary")
        save_json(out / "capture.json", {"binary": str(binary), "binary_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
                                        "version": version.stdout.decode().strip(), "socket_control_exit": control.returncode})
        command_rows = []
        for index, argv in enumerate(commands, 1):
            if not valid_query(argv):
                raise ValueError(f"Unexpected discovery query: {argv}")
            result = probe([str(binary), *argv], home)
            status = observed_identity(argv, result.returncode, result.stdout)
            output = f"captures/{index:04}.stdout"
            error = f"captures/{index:04}.stderr"
            (out / output).write_bytes(result.stdout)
            (out / error).write_bytes(result.stderr)
            flags = documented_flags(result.stdout.decode()) if status == "matches" and argv[0] != "schema" else []
            results[argv] = (index, status, hashlib.sha256(result.stdout).hexdigest(), set(flags))
            command_rows.append((index, json.dumps(argv), status, result.returncode, results[argv][2],
                                 hashlib.sha256(result.stderr).hexdigest(), output, error, " ".join(flags)))
        capture_parser_checks(binary, out, home, flag_rows, results)
    write_tsv(out / "queries.tsv", ("query", "argv", "identity", "exit", "stdout_sha256", "stderr_sha256",
                                    "stdout", "stderr", "flags"), command_rows)
    fields = ("query", "skill", "path", "section", "first", "last", "archive_sha256", "source_sha256",
              "range_sha256", "claim_sha256", "identity", "stdout_sha256")
    write_tsv(out / "references.tsv", fields,
              ((results[argv][0], *reference, *results[argv][1:3]) for argv, reference in references))
    write_tsv(out / "scoped-flags.tsv", (*fields, "flag", "scope", "advertisement"),
              ((results[argv][0], *reference, *results[argv][1:3], flag, scope,
                ("advertised" if flag in results[argv][3] else "absent") if results[argv][1] == "matches" else "unverified")
               for argv, reference, flag, scope in flag_rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--cache", action="append", type=Path, required=True)
    args = parser.parse_args()
    audit(args.binary.resolve(strict=True), args.out, args.cache)


if __name__ == "__main__":
    main()
