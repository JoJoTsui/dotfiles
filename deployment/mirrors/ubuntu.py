"""Preview, apply or restore Ubuntu archive mirrors. Never run apt or sudo."""
import argparse
import hashlib
import json
import os
import re
import stat
import tempfile
from pathlib import Path


def endpoints():
    # Ubuntu 20.04 and 22.04 ship Python without tomllib. Only the
    # single-line public HTTPS endpoints are needed before installing packages.
    source = Path(__file__).resolve().parents[2] / ".chezmoidata.toml"
    table = source.read_text(encoding="utf-8").partition("[mirrors.tuna]\n")[2].split("\n[", 1)[0]
    entries = re.findall(r'^(ubuntu|ubuntuPorts|dockerUbuntu)\s*=\s*"(https://[A-Za-z0-9.-]+/[\w./-]+)"$', table, re.MULTILINE)
    if sorted(key for key, _ in entries) != ["dockerUbuntu", "ubuntu", "ubuntuPorts"]:
        raise ValueError("missing or invalid Ubuntu mirror endpoints")
    return dict(entries)


def mirror(uri, urls):
    if re.fullmatch(r"https?://(?:[a-zA-Z0-9-]+\.)*archive\.ubuntu\.com/ubuntu/?", uri):
        return urls["ubuntu"]
    if re.fullmatch(r"https?://ports\.ubuntu\.com/ubuntu-ports/?", uri):
        return urls["ubuntuPorts"]
    if uri.rstrip("/") == "https://download.docker.com/linux/ubuntu":
        return urls["dockerUbuntu"]
    return None


def rewrite(text, urls, deb822):
    if not deb822:
        def entry(match):
            prefix, uri, suite = match.groups()
            if suite.endswith("-security"):
                return match[0]
            return prefix + (mirror(uri, urls) or uri)

        return re.sub(r"^([ \t]*deb(?:-src)?[ \t]+(?:\[[^\]\r\n]*\][ \t]+)?)(\S+)(?=[ \t]+(\S+))",
                      entry, text, flags=re.MULTILINE)

    # Split mixed suites so security stays on the exact original URI. Both
    # stanzas retain every other field, including inline Signed-By keys.
    parts = re.split(r"(\r?\n(?:[ \t]*\r?\n)+)", text)
    flags = re.IGNORECASE | re.MULTILINE
    suite_field = re.compile(r"^Suites:[ \t]*([^\r\n]*(?:\r?\n[ \t]+[^\r\n]*)*)", flags)
    for i in range(0, len(parts), 2):
        stanza = parts[i]
        if re.search(r"^Enabled:[ \t]*(no|false|0)\s*$", stanza, flags):
            continue
        uri = re.search(r"^URIs:[ \t]*(\S+)[ \t]*\r?$(?!\n[ \t])", stanza, flags)
        suites = suite_field.search(stanza)
        target = mirror(uri[1], urls) if uri else None
        if not target or not suites:
            continue
        names = suites[1].split()
        if not all(re.fullmatch(r"[a-z0-9.-]+", name) for name in names):
            continue
        regional = [s for s in names if not s.endswith("-security")]
        if not regional:
            continue
        changed = stanza[:uri.start(1)] + target + stanza[uri.end(1):]
        security = [s for s in names if s.endswith("-security")]
        if security:
            newline = "\r\n" if "\r\n" in stanza else "\n"
            changed = suite_field.sub("Suites: " + " ".join(regional), changed, count=1)
            original = suite_field.sub("Suites: " + " ".join(security), stanza, count=1)
            changed = changed.rstrip("\r\n") + newline * 2 + original
        parts[i] = changed
    return "".join(parts)


def replace(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as staged:
        temporary = Path(staged.name)
        try:
            staged.write(data)
            staged.flush()
            if path.exists():
                old = path.stat()
                os.fchown(staged.fileno(), old.st_uid, old.st_gid)
                os.fchmod(staged.fileno(), stat.S_IMODE(old.st_mode))
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def run(root, action):
    apt = root.absolute() / "etc/apt"
    parts = apt / "sources.list.d"
    backup = apt / ".dotfiles-ubuntu-mirrors.json"
    for path in [*reversed(parts.parents), parts, backup]:
        if path.is_symlink():
            raise ValueError(f"refusing symlink {path}")
    if not apt.is_dir():
        raise ValueError(f"missing APT directory {apt}")
    records = {}
    if backup.exists():
        info = backup.stat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o600):
            raise ValueError(f"unsafe or inaccessible backup {backup}")
        records = json.loads(backup.read_bytes())
    files = [apt / "sources.list"]
    if parts.is_dir():
        files.extend(sorted(p for p in parts.iterdir() if re.fullmatch(r"[\w.-]+\.(list|sources)", p.name)))
    urls = {} if action == "restore" else endpoints()
    changes = {}
    seen = set()
    for path in files:
        if path.is_symlink():
            raise ValueError(f"refusing symlink {path}")
        if not path.exists():
            continue
        if not path.is_file() or path.stat().st_nlink != 1:
            raise ValueError(f"unsafe APT source {path}")
        name = str(path.relative_to(apt))
        seen.add(name)
        data = path.read_bytes()
        if name in records:
            original = records[name]["original"].encode("utf-8", "surrogateescape")
            if data != original and hashlib.sha256(data).hexdigest() != records[name]["applied"]:
                raise ValueError(f"source drift at {path}, inspect {backup} before continuing")
        elif action == "restore":
            continue
        else:
            original = data
        target = original
        if action != "restore":
            text = original.decode("utf-8", "surrogateescape")
            target = rewrite(text, urls, path.suffix == ".sources").encode("utf-8", "surrogateescape")
            if name in records and hashlib.sha256(target).hexdigest() != records[name]["applied"]:
                raise ValueError("mirror changed, restore before applying a new profile")
            if target != original:
                records[name] = {"original": text, "applied": hashlib.sha256(target).hexdigest()}
        if target != data:
            changes[path] = target
    if set(records) - seen:
        raise ValueError(f"source drift, a file recorded in {backup} is missing")
    if action != "restore":
        print("Ubuntu:", urls["ubuntu"], "Ports:", urls["ubuntuPorts"], "Docker CE:", urls["dockerUbuntu"])
    for path in changes:
        print(action, path)
    if not changes:
        print("No APT source changes")
    if action == "preview":
        return
    # Journal all originals first. Partial runs can be retried or restored.
    if action == "apply" and changes:
        replace(backup, json.dumps(records).encode())
    for path, data in changes.items():
        replace(path, data)
    if action == "restore":
        backup.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", nargs="?", default="preview", choices=("preview", "apply", "restore"))
    parser.add_argument("--root", type=Path, default=Path("/"), help="filesystem root for a disposable image")
    args = parser.parse_args()
    try:
        run(args.root, args.action)
    except (OSError, ValueError, TypeError, KeyError) as error:
        parser.error(str(error))
