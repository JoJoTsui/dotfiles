#!/usr/bin/env python3
"""Merge ordered subscription profiles without exposing their URLs.

The first profile is the primary and keeps its complete configuration and node
names. Later profiles contribute leaf nodes only. Every contributed name gets
a ``[Subscription] `` prefix, which prevents collisions and lets the controller
try subscriptions in primary/fallback order. Mihomo's implicit GLOBAL selector
contains every top-level leaf; an explicit GLOBAL group is extended as well.

Usage::

    merge-subscriptions.py merged.yaml 良心云 primary.yaml Gaom gaom.yaml ...

The merged path may be the primary path itself. All profiles use the flow-style
proxy entries emitted by the subscription converter already supported by the
region and routing transforms.
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from pathlib import Path


PROXY_ENTRY_RE = re.compile(
    r"^[ \t]*-\s*\{\s*name:\s*(?P<qname>['\"]?[^\"',}]+['\"]?),"
    r"(?=[^{}]*\btype:\s*(?:vless|vmess|trojan|hysteria2|ss|socks5?|http|wireguard|tuic|anytls|mieru)\b)"
)
GROUP_LINE_RE = re.compile(
    r"^(?P<head>\s*-\s*\{\s*name:\s*)"
    r"(?P<qname>['\"]?[^\"',}]+['\"]?)"
    r"(?P<mid>,\s*type:\s*[A-Za-z-]+,\s*proxies:\s*\[)"
    r"(?P<body>(?:\"(?:\\.|[^\"\\])*\"|'[^']*'|[^\]\"'])*)"
    r"(?P<tail>\][^}]*\})",
    re.MULTILINE,
)
LABEL_RE = re.compile(r"[\w.-]+", re.UNICODE)


def parse_name(raw: str) -> str:
    raw = raw.strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in ("'", '"'):
        return raw[1:-1]
    return raw


def proxy_entries(text: str, *, strict: bool) -> list[tuple[str, str]]:
    """Return (name, complete line) for top-level flow-style proxy entries."""
    entries: list[tuple[str, str]] = []
    in_proxies = False
    for line in text.splitlines(keepends=True):
        if re.match(r"^proxies:\s*(?:#.*)?(?:\n|$)", line):
            in_proxies = True
            continue
        if in_proxies and line.strip() and not line[0].isspace():
            if re.match(r"^[^\s#][^:]*:(?:\s|$)", line):
                in_proxies = False
        if not in_proxies or not line.lstrip().startswith("-"):
            continue
        match = PROXY_ENTRY_RE.match(line)
        if match is None:
            if strict:
                raise ValueError("unsupported proxy entry; expected one flow-style mapping per line")
            continue
        entries.append((parse_name(match.group("qname")), line))
    return entries


def proxy_block(text: str) -> tuple[int, int]:
    lines = text.splitlines(keepends=True)
    start = next((i for i, line in enumerate(lines)
                  if re.match(r"^proxies:\s*(?:#.*)?(?:\n|$)", line)), None)
    if start is None:
        raise ValueError("primary profile has no proxies block")
    end = len(lines)
    for index in range(start + 1, len(lines)):
        if lines[index].strip() and not lines[index][0].isspace():
            if re.match(r"^[^\s#][^:]*:(?:\s|$)", lines[index]):
                end = index
                break
    return start, end


def renamed_entry(line: str, name: str) -> str:
    match = PROXY_ENTRY_RE.match(line)
    if match is None:
        raise ValueError("internal proxy-entry mismatch")
    start, end = match.span("qname")
    quoted = json.dumps(name, ensure_ascii=False)
    return line[:start] + quoted + line[end:]


def extend_explicit_global(text: str, names: list[str]) -> str:
    if not names:
        return text

    def replace(match: re.Match[str]) -> str:
        if parse_name(match.group("qname")) != "GLOBAL":
            return match.group(0)
        body = match.group("body").strip()
        additions = ", ".join(json.dumps(name, ensure_ascii=False) for name in names)
        separator = ", " if body else ""
        return (match.group("head") + match.group("qname") + match.group("mid")
                + body + separator + additions + match.group("tail"))

    return GROUP_LINE_RE.sub(replace, text)


def merge(destination: Path, sources: list[tuple[str, Path]]) -> None:
    labels = [label for label, _ in sources]
    if len(set(labels)) != len(labels):
        raise ValueError("subscription labels must be unique")
    for label in labels:
        if LABEL_RE.fullmatch(label) is None:
            raise ValueError("subscription labels may contain only letters, numbers, _, ., and -")

    primary_text = sources[0][1].read_text(encoding="utf-8")
    primary_entries = proxy_entries(primary_text, strict=True)
    if not primary_entries:
        raise ValueError("primary subscription has no supported proxy nodes")

    names = [name for name, _ in primary_entries]
    if len(set(names)) != len(names):
        raise ValueError("primary subscription contains duplicate proxy names")
    known = set(names)
    additions: list[str] = []
    added_names: list[str] = []
    for label, path in sources[1:]:
        entries = proxy_entries(path.read_text(encoding="utf-8"), strict=True)
        if not entries:
            raise ValueError(f"fallback subscription {label} has no supported proxy nodes")
        local_names: set[str] = set()
        for original, line in entries:
            name = f"[{label}] {original}"
            if name in known or name in local_names:
                raise ValueError(f"subscription merge would duplicate a proxy name in {label}")
            local_names.add(name)
            additions.append(renamed_entry(line, name))
            added_names.append(name)
        known.update(local_names)

    lines = primary_text.splitlines(keepends=True)
    _, end = proxy_block(primary_text)
    lines[end:end] = additions
    merged = extend_explicit_global("".join(lines), added_names)
    if not merged.endswith("\n"):
        merged += "\n"

    destination.parent.mkdir(parents=True, exist_ok=True)
    mode = destination.stat().st_mode & 0o777 if destination.exists() else 0o600
    descriptor, temporary = tempfile.mkstemp(prefix=f".{destination.name}.merge.", dir=destination.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            output.write(merged)
        os.chmod(temporary, mode)
        os.replace(temporary, destination)
    except BaseException:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise
    print(f"merged {len(sources)} subscriptions: {len(primary_entries)} primary and "
          f"{len(added_names)} fallback nodes")


def main() -> int:
    if len(sys.argv) < 4 or len(sys.argv[2:]) % 2:
        print("usage: merge-subscriptions.py merged.yaml label profile [label profile ...]",
              file=sys.stderr)
        return 2
    destination = Path(sys.argv[1])
    pairs = sys.argv[2:]
    sources = [(pairs[index], Path(pairs[index + 1])) for index in range(0, len(pairs), 2)]
    try:
        merge(destination, sources)
    except (OSError, UnicodeError, ValueError) as error:
        print(f"subscription merge failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
