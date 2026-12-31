"""Desktop launcher and explicit installation for Ego Lite."""

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

import ego_native


def launch_page(name: str) -> str:
    config = Path.home() / ".config/dotfiles/ego-lite.json"
    pages = json.loads(config.read_text(encoding="utf-8-sig"))
    url = pages.get(name) if isinstance(pages, dict) else None
    if name == "open" and url == "":
        return ""
    if isinstance(url, str):
        parsed = urlsplit(url)
        if (
            parsed.scheme in ("https", "ego")
            and parsed.hostname
            and parsed.username is None
            and all(c.isprintable() and not c.isspace() for c in url)
        ):
            return url
    raise ValueError(f"Expected an ego:// or https:// page for '{name}' in {config}")


def report_skills() -> None:
    home = Path.home()
    roots = (".agents", ".claude", ".minimax", ".codex", ".cursor", ".config/opencode")
    for name in ("ego-lite", "ego-browser"):
        entries = (home / root / "skills" / name / "SKILL.md" for root in roots)
        found = [str(path) for path in entries if path.is_file()]
        if found:
            print(f"{name} skill  " + ", ".join(found))
        elif name == "ego-browser":
            print("No ego-browser skill in the default folders. Finish onboarding in Ego Lite.")
        else:
            print("No ego-lite companion skill in the default folders. Apply the ego-lite area.")


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="dotfiles-ego-lite",
        description=__doc__,
        epilog="Run status to check the app and CLI, install to add a missing app, "
        "open to launch the GUI, or guide to read the bundled agent instructions.",
    )
    parser.add_argument(
        "action",
        choices=("status", "install", "open", "guide"),
        nargs="?",
        default="status",
    )
    parser.add_argument(
        "page", nargs="?", help="configured page to open, e.g. settings or profiles"
    )
    args = parser.parse_args()
    if args.page and args.action != "open":
        parser.error("only open accepts a page name")

    app = ego_native.install() if args.action == "install" else ego_native.discover()
    if args.action in ("status", "install"):
        report_skills()
    if not app:
        raise RuntimeError(
            "Ego Lite is missing. Run dotfiles-ego-lite install to install the GUI."
        )
    if args.action == "open":
        url = launch_page(args.page or "open")
        subprocess.Popen(
            [app.gui, url] if url else [app.gui],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=sys.platform == "darwin",
        )
        return 0
    if args.action != "guide":
        print(f"Ego Lite {app.version}  {app.gui}")
    if not app.cli.is_file() or not os.access(app.cli, os.X_OK):
        raise RuntimeError(
            f"Bundled ego-browser missing or not executable at {app.cli}"
        )
    if args.action == "guide":
        return subprocess.run([app.cli, "skill"], check=False).returncode
    print(f"Bundled ego-browser  {app.cli}")
    registered = shutil.which("ego-browser")
    if registered:
        print(f"PATH  {registered}")
    else:
        print(
            "ego-browser is absent from PATH. Open Ego Lite, finish onboarding and restart your terminal."
        )
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, ValueError) as error:
        sys.exit(f"dotfiles-ego-lite: {error}")
