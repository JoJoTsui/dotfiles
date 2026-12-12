"""Record syntax and value evidence for standalone JSON examples."""

from decimal import Decimal, InvalidOperation
import hashlib
import json
import re
from typing import NamedTuple


FENCE = re.compile(rb"^ {0,3}(`{3,}|~{3,})([^\r\n]*?)\s*$")
PLACEHOLDER = re.compile(rb"\{\{|\$\{|<[A-Za-z][^<>\r\n]*>|\.\.\.|\xe2\x80\xa6")
FIELDS = ("path", "fence_first", "fence_last", "payload_first", "payload_last", "source_sha256",
          "payload_sha256", "payload_bytes", "result", "value_sha256")


class FencedBlock(NamedTuple):
    language: bytes
    first: int
    last: int
    start: int
    end: int
    payload: bytes


def fenced_blocks(body):
    """Yield closed top-level fences with one-based lines and exact payload byte offsets."""
    opener = None
    offset = 0
    for line_number, line in enumerate(body.splitlines(keepends=True), 1):
        start = offset
        offset += len(line)
        match = FENCE.fullmatch(line)
        if not match:
            continue
        marker, info = match.groups()
        if opener is None:
            if marker[0] == ord("`") and b"`" in info:
                continue
            opener = line_number, marker, info.strip().lower(), offset
            continue
        first, opening_marker, language, payload_start = opener
        if not info.strip() and marker.startswith(opening_marker):
            yield FencedBlock(language, first, line_number, payload_start, start, body[payload_start:start])
            opener = None


def json_fences(body):
    for block in fenced_blocks(body):
        if block.language == b"json":
            yield block.first, block.last, block.payload


def unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate JSON object member")
    return obj


def reject_constant(constant):
    raise ValueError(f"Unsupported JSON constant {constant}")


def typed_value(value):
    if isinstance(value, dict):
        return "object", [(key, typed_value(member)) for key, member in sorted(value.items())]
    if isinstance(value, list):
        return "array", [typed_value(member) for member in value]
    if isinstance(value, Decimal):
        sign, digits, exponent = value.as_tuple()
        if not value:
            return "number", 0, (0,), 0
        end = len(digits)
        while digits[end - 1] == 0:
            end -= 1
        return "number", sign, digits[:end], exponent + len(digits) - end
    return "scalar", value


def parse_example(payload):
    if PLACEHOLDER.search(payload):
        return "template", ""
    try:
        value = json.loads(payload.decode("utf-8"), object_pairs_hook=unique_object,
                           parse_int=Decimal, parse_float=Decimal, parse_constant=reject_constant)
        if not isinstance(value, (list, dict)):
            return "non-container", ""
        canonical = json.dumps(typed_value(value), separators=(",", ":"))
    except (ValueError, InvalidOperation, RecursionError):
        return "invalid", ""
    return "valid", hashlib.sha256(canonical.encode()).hexdigest()


def json_examples(documents):
    for path, body in sorted(documents.items()):
        if not path.lower().endswith((".md", ".markdown", ".mdx")):
            continue
        digest = hashlib.sha256(body).hexdigest()
        for first, last, payload in json_fences(body):
            result, canonical = parse_example(payload)
            yield (path, first, last, first + 1 if payload else "", last - 1 if payload else "",
                   digest, hashlib.sha256(payload).hexdigest(),
                   len(payload), result, canonical)
