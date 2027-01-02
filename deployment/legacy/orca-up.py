"""Restore the notebook's existing Orca profile after account preparation."""

import argparse
import fcntl
import json
import os
import socket
import subprocess
import time
from pathlib import Path


def owns_listener(pid: int, port: int) -> bool:
    # Linux /proc prints the IPv4 address in host byte order. The notebook has no ss.
    endpoint = f"0100007F:{port:04X}"
    with open("/proc/net/tcp", encoding="ascii") as table:
        sockets = {f"socket:[{row[9]}]" for row in map(str.split, table)
                   if row[1] == endpoint and row[3] == "0A"}
    for fd in Path(f"/proc/{pid}/fd").iterdir():
        try:
            if os.readlink(fd) in sockets:
                return True
        except FileNotFoundError:
            continue  # The server can close an unrelated descriptor during the scan.
    return False


def status(launcher: Path, port: int) -> str:
    try:
        reply = subprocess.run([launcher, "status", "--environment", "local", "--json"],
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10, check=True)
        data = json.loads(reply.stdout)
        if data["ok"] is True:
            app, runtime = data["result"]["app"], data["result"]["runtime"]
            # A lost notebook can leave a stale bootstrap. Only Orca may recover its lock.
            if (app["running"] is False and app["pid"] is None
                    and runtime["state"] in ("not_running", "stale_bootstrap")
                    and runtime["reachable"] is False and runtime.get("connectionState") is None):
                return "stopped"
            if (app["running"] is True and type(app["pid"]) is int
                    and runtime["state"] == "ready" and runtime["reachable"] is True
                    and runtime["connectionState"] == "connected" and owns_listener(app["pid"], port)):
                return "ready"
    except (KeyError, TypeError, ValueError, subprocess.SubprocessError):
        pass
    return "unverified"


def ensure_server(launcher: Path, port: int, lock: int) -> None:
    state = status(launcher, port)
    if state == "ready":
        print(f"Orca already running on 127.0.0.1:{port}")
        return
    if state != "stopped":
        raise SystemExit(f"Cannot verify the local Orca server on 127.0.0.1:{port}")

    # An unrelated listener must not send the supervisor into a restart loop.
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", port))
        except OSError as exc:
            raise SystemExit(f"Orca cannot bind 127.0.0.1:{port}: {exc.strerror}") from None

    server = subprocess.Popen(
        [launcher, "serve", "--bind", "127.0.0.1", "--port", str(port), "--no-pairing", "--supervise"],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
        pass_fds=(lock,),
    )
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if server.poll() is not None:
            raise SystemExit(f"Orca supervisor exited during startup (exit {server.returncode})")
        if status(launcher, port) == "ready":
            print(f"Orca started on 127.0.0.1:{port}")
            return
        time.sleep(0.5)
    raise SystemExit(f"Orca did not become ready on 127.0.0.1:{port}. Check the local Orca profile and locks.")


def ensure_skills(launcher: Path) -> None:
    root = Path.home() / ".agents/skills"
    skills = {name: root / name / "SKILL.md" for name in ("orca-cli", "orchestration")}
    if all(path.is_file() for path in skills.values()):
        return

    # Concurrent installers can reject each other's plans. Lock this directory
    # because the server holds the profile lock through pass_fds while it runs.
    root.mkdir(parents=True, exist_ok=True)
    lock = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        deadline = time.monotonic() + 30
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise SystemExit(
                        "Another Orca skill installation is still pending"
                    ) from None
                time.sleep(0.5)
        missing = [name for name, path in skills.items() if not path.is_file()]
        if not missing:
            return
        command = [launcher, "skills", "install", "--agent", "codex"]
        for name in missing:
            command.extend(["--skill", name])
        try:
            subprocess.run(command, check=True, timeout=30)
        except subprocess.SubprocessError as exc:
            raise SystemExit(f"Orca skill installation failed: {exc}") from None
        for path in skills.values():
            if not path.is_file():
                raise SystemExit(f"Orca installer left a missing Codex skill: {path}")
    finally:
        os.close(lock)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=16768)
    port = parser.parse_args().port
    if not 1024 <= port <= 65535:
        parser.error("expected a port from 1024 through 65535")
    home = Path.home()
    launcher = home / ".local/bin/orca-ide"
    profile = home / ".config/orca"
    os.environ.update(XDG_CONFIG_HOME=str(profile.parent), ORCA_USER_DATA_PATH=str(profile))

    # The supervisor inherits this advisory lock so losing SSH before readiness
    # cannot cause a second launch. Orca alone manages its own profile lock files.
    lock = os.open(profile, os.O_RDONLY | os.O_DIRECTORY)
    try:
        deadline = time.monotonic() + 30
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                if status(launcher, port) == "ready":
                    print(f"Orca already running on 127.0.0.1:{port}")
                    break
                if time.monotonic() >= deadline:
                    raise SystemExit("Another Orca startup is still pending") from None
                time.sleep(0.5)
            else:
                ensure_server(launcher, port, lock)
                break
    finally:
        os.close(lock)
    ensure_skills(launcher)


if __name__ == "__main__":
    try:
        main()
    except OSError as exc:
        raise SystemExit(f"Orca startup failed: {exc}") from None
