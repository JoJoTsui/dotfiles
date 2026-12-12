"""Check fenced skill examples at syntax scope without executing their bodies."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tomllib
import warnings

from literal_json import fenced_blocks, parse_example


FIELDS = ("path", "first", "last", "language", "payload_start_byte", "payload_end_byte",
          "source_sha256", "payload_sha256", "result", "claim_review", "claim_sha256")
PARSER_FIELDS = ("language", "parser", "executable_sha256", "options")
SHELLS = {"bash": ("bash", "--noprofile", "--norc", "-n", "-s"), "sh": ("dash", "-n", "-s")}
MAX_PAYLOAD_BYTES = 256 * 1024


def digest(body):
    return hashlib.sha256(body).hexdigest()


class FenceSyntaxAudit:
    def __init__(self):
        self.cache = {}
        self.shells = {}
        for language, (tool, *options) in SHELLS.items():
            executable = shutil.which(tool) if os.name == "posix" else None
            if executable:
                self.shells[language] = (str(Path(executable).resolve()), *options)

    def parser_receipts(self):
        python = Path(sys.executable).resolve()
        version = f"{sys.implementation.name} {sys.version.split()[0]} ({python})"
        fingerprint = digest(python.read_bytes())
        yield "python", version, fingerprint, "exec, dont_inherit=True, optimize=0"
        yield "json", version, fingerprint, "stdlib JSON, unique member names, finite numbers, container"
        yield "toml", version, fingerprint, "stdlib TOML 1.0, strict UTF-8, unique keys"
        for language in SHELLS:
            argv = self.shells.get(language)
            if argv is None:
                yield language, "unavailable", "", ""
                continue
            executable = Path(argv[0])
            version = ""
            if language == "bash":
                output = subprocess.run([str(executable), "--version"], env={"LC_ALL": "C"},
                                        stdin=subprocess.DEVNULL, capture_output=True, timeout=3,
                                        close_fds=True).stdout.decode(errors="replace")
                version = output.partition("\n")[0]
            yield language, f"{executable} {version}".strip(), digest(executable.read_bytes()), json.dumps(argv[1:])

    def check(self, language, payload):
        if language not in {"python", "json", "toml", *SHELLS}:
            return "unsupported-label"
        if not payload.strip():
            return "empty"
        if len(payload) > MAX_PAYLOAD_BYTES:
            return "input-limit"
        key = language, digest(payload)
        if key not in self.cache:
            self.cache[key] = self.parse(language, payload)
        return self.cache[key]

    def parse(self, language, payload):
        if language == "json":
            return parse_example(payload)[0]
        if language in SHELLS:
            return self.check_shell(language, payload)
        try:
            if language == "python":
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", SyntaxWarning)
                    warnings.simplefilter("ignore", DeprecationWarning)
                    compile(payload, "<skill example>", "exec", dont_inherit=True, optimize=0)
            else:
                tomllib.loads(payload.decode("utf-8"))
        except (ValueError, SyntaxError, LookupError, RecursionError):
            return "invalid"
        return "valid"

    def check_shell(self, language, payload):
        argv = self.shells.get(language)
        if argv is None:
            return "parser-unavailable"
        try:
            result = subprocess.run(argv, input=payload, env={"LC_ALL": "C", "PATH": os.defpath},
                                    cwd="/", close_fds=True, timeout=3,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        except subprocess.TimeoutExpired:
            return "parser-timeout"
        if result.returncode:
            return "invalid"
        return "parser-diagnostic" if result.stderr else "valid"

    def results(self, path, body):
        if not path.lower().endswith((".md", ".markdown", ".mdx", ".mdc")):
            return
        file_digest = digest(body)
        for block in fenced_blocks(body):
            language = block.language.decode("utf-8", errors="replace")
            yield (path, block.first, block.last, language, block.start, block.end, file_digest,
                   digest(block.payload), self.check(language, block.payload))
