"""Check literal links and plain section anchors in skill Markdown."""

import hashlib
from pathlib import PurePosixPath
import re
from urllib.parse import unquote


INLINE_LINK = re.compile(r"(?<![!\\])\[[^\]\n]+\]\(([^()\n]+)\)")
LITERAL_LINK = re.compile(r"([a-zA-Z0-9_./-]*)(?:#([^#\s]+))?")
INLINE_CODE = re.compile(r"(?<!`)(`+)(?!`).*?(?<!`)\1(?!`)")
ATX_HEADING = re.compile(r"^ {0,3}#{1,6}[ \t]+(.+)$")
SETEXT_RULE = re.compile(r"^ {0,3}(?:=+|-+)[ \t]*$")
CUSTOM_ANCHOR = re.compile(r"<a\s+name=([\"'])([\w.-]+)\1\s*></a>")
FRAGMENT = re.compile(r"[\w./-]+")


def visible_link_lines(text, *, keep_inline_code=False):
    frontmatter = text.startswith(("---\n", "---\r\n"))
    fence = None
    comment = False
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.lstrip()
        if frontmatter:
            if number > 1 and stripped in ("---", "..."):
                frontmatter = False
            continue
        if stripped.startswith(">"):
            continue
        marker = re.match(r"^(`{3,}|~{3,})(.*)", stripped)
        if fence:
            if marker and marker[1].startswith(fence) and not marker[2].strip():
                fence = None
            continue
        if marker and not comment:
            fence = marker[1]
            continue
        masked = INLINE_CODE.sub(lambda match: " " * len(match[0]), line)
        visible = []
        offset = 0
        while offset < len(masked):
            if comment:
                end = masked.find("-->", offset)
                if end == -1:
                    break
                offset = end + 3
                comment = False
            else:
                start = masked.find("<!--", offset)
                if start == -1:
                    visible.append(line[offset:])
                    break
                visible.append(line[offset:start])
                offset = start + 4
                comment = True
        content = "".join(visible)
        if not keep_inline_code:
            content = INLINE_CODE.sub(" ", content)
        if not content.startswith(("    ", "\t")):
            yield number, content


def skill_link_target(source, relative):
    if relative.startswith("/"):
        return None
    parts = source.split("/")[:-1]
    for segment in relative.split("/"):
        if segment == "..":
            if len(parts) == 1:
                return None
            parts.pop()
        elif segment and segment != ".":
            parts.append(segment)
    return "/".join(parts) if len(parts) >= 3 else None


def skill_links(source, text):
    """Yield line, normalized target, fragment, and whether the link requires a directory."""
    for number, line in visible_link_lines(text):
        for link in INLINE_LINK.finditer(line):
            match = LITERAL_LINK.fullmatch(link[1])
            if not match:
                yield number, None, "", False
                continue
            relative, encoded = match.groups()
            target = skill_link_target(source, relative) if relative else source
            fragment = ""
            if target and encoded:
                try:
                    fragment = unquote(encoded, errors="strict")
                except UnicodeDecodeError:
                    fragment = ""
                if not FRAGMENT.fullmatch(fragment):
                    target, fragment = None, ""
            directory = bool(target and relative.endswith(("/", "/.", "/..")))
            yield number, target, fragment, directory


def markdown_anchors(text):
    """Return observed heading/custom anchors and whether absence can be checked."""
    headings = {}
    custom = {}
    previous = (0, "")
    complete = True
    # Container headings and HTML blocks may use syntax outside this scanner.
    if re.search(r"^(?:[ \t]*>|[ \t]{4,}#|[ \t]*(?:[-+*]|[0-9]+[.)])[ \t]+#|"
                 r"[ \t]*<(?:h[1-6]|div|section)\b)|<[^>\n]*\bid[ \t]*=", text, re.M | re.I):
        complete = False
    for number, line in visible_link_lines(text, keep_inline_code=True):
        for match in CUSTOM_ANCHOR.finditer(INLINE_CODE.sub(" ", line)):
            custom.setdefault(match[2], number)
        match = ATX_HEADING.fullmatch(line)
        if match:
            title = re.sub(r"[ \t]+#+[ \t]*$", "", match[1])
            heading_line = number
        elif SETEXT_RULE.fullmatch(line) and previous[0] == number - 1 and previous[1].strip():
            heading_line, title = previous
            if re.match(r"^(?:[-+*]|[0-9]+[.)])[ \t]+", title.lstrip()):
                complete = False
                previous = (0, "")
                continue
        else:
            previous = (number, line)
            continue
        title = INLINE_CODE.sub(lambda code: code[0][len(code[1]):-len(code[1])], title)
        previous = (0, "")
        if re.search(r"[\[\]<>\\`*]|&(?:\w+|#\w+);|(?<!\w)_+\S.*?_+(?!\w)", title):
            complete = False
            continue
        slug = "".join(character for character in title.strip().lower()
                       if character.isalnum() or character in " _-").replace(" ", "-")
        if not slug:
            complete = False
            continue
        anchor = slug
        suffix = 1
        while anchor in headings:
            anchor = f"{slug}-{suffix}"
            suffix += 1
        headings[anchor] = heading_line
    return headings | custom, complete


def section_links(documents):
    """Yield reference locations and anchor evidence for observed Markdown bytes."""
    anchors_by_target = {}
    for source, text in sorted(documents.items()):
        if not source.endswith(".md"):
            continue
        for line, target, fragment, directory in skill_links(source, text):
            if not fragment:
                continue
            target_line = None
            if target not in documents:
                status = "target-unobserved"
            elif directory or not target.endswith(".md"):
                status = "target-format-unsupported"
            else:
                if target not in anchors_by_target:
                    anchors_by_target[target] = markdown_anchors(documents[target])
                anchors, complete = anchors_by_target[target]
                target_line = anchors.get(fragment)
                if target_line is not None:
                    status = "matched"
                else:
                    status = "missing" if complete else "unverified"
            yield source, line, target, fragment, status, target_line


def package_members(archive, prefix):
    """Index a complete regular-file archive as it is copied under one skill root."""
    members = {}
    for member in archive:
        path = PurePosixPath(member.name)
        if path.is_absolute() or ".." in path.parts or "\\" in member.name:
            raise ValueError(f"Unconfined archive member: {member.name}")
        if not (member.isfile() or member.isdir()):
            raise ValueError(f"Unsupported archive member: {member.name}")
        if member.isdir() and prefix.is_relative_to(path):
            continue  # Git archive includes the selected root and its parents.
        relative = path.relative_to(prefix)
        key = relative.as_posix()
        if key == ".":
            raise ValueError("Archive skill root must be a directory")
        if key in members and (member.isfile() or members[key] is not None):
            raise ValueError(f"Conflicting archive paths: {key}")
        members[key] = member if member.isfile() else None
        for parent in relative.parents:
            if parent == PurePosixPath():
                break
            directory = parent.as_posix()
            if members.setdefault(directory, None) is not None:
                raise ValueError(f"Archive file used as a directory: {directory}")
    return members


def package_link_presence(members, source_sha256, pinned_source, target, *, directory=False):
    """Report target presence only for a matching source in a complete package."""
    if pinned_source is None:
        return "source-unavailable"
    if hashlib.sha256(pinned_source).hexdigest() != source_sha256:
        return "source-differs"
    if target not in members:
        return "missing"
    if members[target] is None:
        return "directory"
    return "not-a-directory" if directory else "file"
