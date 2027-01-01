"""Read-only session metadata for the owner DM. Run via python3 -I -B -."""

import hashlib
import json
import re
import sqlite3
import subprocess
import unicodedata
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path
from time import gmtime, strftime

PRIVATE = re.compile(
    r"token|secret|password|passwd|cookie|authorization|bearer|(?:api|private|access)[ _-]?key"
    r"|passphrase|credential|密码|密钥|令牌|口令|凭据|验证码|访问码|私钥"
    r"|\b(?:gh[pours]_|github_pat_|sk[-_]|xox[baprs]-|AKIA|ASIA[A-Z0-9])|[a-z0-9_-]{24,}"
    r"|(?:^| )--?\w|^(?:git|ssh|curl|bash|sh|python3?|node|codex|claude|opencode) ",
    re.IGNORECASE,
)


def identifier(value, pattern):
    if (
        isinstance(value, str)
        and re.fullmatch(pattern, value)
        and not PRIVATE.search(value)
    ):
        return value
    return None


def label(value, references):
    if not isinstance(value, str):
        return None
    text = unicodedata.normalize("NFKC", value)
    if not re.fullmatch(r"[\w .,:#()+\-。、]+", text):
        return None
    text = " ".join(text.split())
    if not text or PRIVATE.search(text) or any(ref in text for ref in references):
        return None
    return text[:120].rstrip()


def native_session(agent):
    ref = agent.get("agent_session")
    if isinstance(ref, dict) and ref.get("agent") == agent.get("agent"):
        value = ref.get("value")
        if (
            isinstance(value, str)
            and identifier(ref.get("kind"), r"[a-z][a-z0-9_-]{0,31}")
            and value.strip()
            and not re.search(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff]", value)
        ):
            return ref
    return None


def objects(values):
    if not isinstance(values, list):
        raise TypeError
    return [item for item in values if isinstance(item, dict)]


COUNT_RATIO = re.compile(
    r"(?<![\w./\\])\d+(?:[.,]\d+)* */ *\d+(?:[.,]\d+)*(?![\w/\\]|\.\S)", re.ASCII
)


def displayable(sentence):
    return all(
        char.isalnum()
        or char in "_ .,:;!?()#+%&'\"、。—–“”’‘…-"
        or (not char.isascii() and unicodedata.category(char) == "Sm")
        for char in COUNT_RATIO.sub("0", sentence)
    )


def excerpt(value, references):
    if not isinstance(value, str):
        return None
    text = unicodedata.normalize("NFKC", value[:8192])
    text = re.sub(r"(```|~~~).*?(?:\1|\Z)", "", text, flags=re.DOTALL)
    text = re.sub(r"`[^`\n]*`|\]\([^)]+\)", " ", text)
    pieces = []
    for line in text.splitlines():
        if PRIVATE.search(line) and line.rstrip().endswith(":"):
            break
        if line[:1].isspace():
            continue
        line = line.strip().lstrip("#*- ").replace("**", "").replace("[", "")
        if (
            not line
            or PRIVATE.search(line)
            or any(ref in line for ref in references)
            or re.search(
                r"(?i)\b(?:send|派发)\s+(?:orca|t9k)\b|[<>`@$|=]|\.env\b|(?:https?|ssh):|[a-f0-9]{8}-[a-f0-9]{4}-",
                line,
            )
        ):
            continue
        for sentence in re.split(r"(?<=[.!?。])\s+", line):
            if displayable(sentence) and not PRIVATE.search(sentence):
                pieces.append(" ".join(sentence.split()))
        if sum(map(len, pieces)) >= 240:
            break
    msg = " ".join(pieces)
    return msg[:239].rstrip() + "…" if len(msg) > 240 else msg or None


def utc(seconds):
    if type(seconds) in (int, float) and 0 < seconds < 253402300800:
        return strftime("%Y-%m-%dT%H:%M:%SZ", gmtime(seconds))
    return None


def take_summary(row, value, timestamp, source, references):
    summary = excerpt(value, references)
    if summary and timestamp:
        row.update(summary=summary, summaryAt=timestamp, source=source)
        return True
    return False


EVENT = re.compile(
    rb'^\s*\{\s*"timestamp"\s*:\s*"(?:(?P<stamp>\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.\d+)?Z|[^"]*)"\s*,'
    rb'(?:\s*"\w+"\s*:\s*\d+\s*,)*\s*"type"\s*:\s*"event_msg"\s*,'
    rb'\s*"payload"\s*:\s*\{\s*"type"\s*:\s*'
    rb'"(?P<event>task_started|turn_aborted|task_complete|item_completed)"\s*[,}]'
)
ITEM = re.compile(
    rb'\s*"thread_id"\s*:\s*"(?P<thread>[^"]+)"\s*,'
    rb'\s*"turn_id"\s*:\s*"(?P<turn>[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})"\s*,'
    rb'\s*"item"\s*:\s*\{\s*"type"\s*:\s*"(?P<kind>\w+)"\s*[,}]'
)
COMMENTARY = re.compile(
    rb'\s*"id"\s*:\s*"[^"]+"\s*,\s*"content"\s*:\s*\[\s*\{\s*"type"\s*:\s*"Text"\s*,'
    rb'\s*"text"\s*:\s*(".*?")\s*}\s*]\s*,'
    rb'\s*"phase"\s*:\s*"commentary"\s*}\s*[,}]'
)
ACTIVITY = {
    b"CommandExecution": "command",
    b"FileChange": "file-change",
    b"McpToolCall": "tool",
    b"SubAgentActivity": "delegation",
}
FINAL_BYTES = 1024 * 1024


def codex_stamp(event):
    if raw := event["stamp"]:
        try:
            return datetime.fromisoformat(raw.decode()).isoformat() + "Z"
        except ValueError:
            pass
    return None


def codex_tail(root, path, key, limit):
    if not isinstance(path, str):
        return b""
    file = Path(path).resolve()
    if (
        not file.name.startswith("rollout-")
        or not file.name.endswith(f"-{key}.jsonl")
        or (root / "sessions").resolve() not in file.parents
        or not file.is_file()
    ):
        return b""
    with file.open("rb") as stream:
        size = stream.seek(0, 2)
        stream.seek(max(0, size - limit))
        return stream.read(limit)


def codex_progress(row, tail, key, references):
    """True blocks fallback even when the latest update is filtered."""
    turn = None
    seen_message = False
    for line in reversed(tail.splitlines()):
        if not (event := EVENT.match(line)):
            continue
        if event["event"] != b"item_completed":
            return turn is not None or event["event"] != b"task_complete"
        item = ITEM.match(line, event.end())
        if not item:
            return True
        if item["thread"] != key.encode():
            continue
        if item["kind"] == b"UserMessage":
            return True
        if turn and item["turn"] != turn:
            break
        turn = item["turn"]
        if activity := ACTIVITY.get(item["kind"]):
            if "activity" not in row and (stamp := codex_stamp(event)):
                row.update(activity=activity, activityAt=stamp)
        elif item["kind"] == b"AgentMessage" and not seen_message:
            seen_message = True
            message = COMMENTARY.match(line, item.end())
            if message and re.search(rb"}\s*}\s*$", line):
                try:
                    text = json.loads(message[1])
                except ValueError:
                    continue
                if take_summary(row, text, codex_stamp(event), "progress", references):
                    return True
        if seen_message and "activity" in row:
            break
    return turn is not None


def codex_final(tail):
    for line in reversed(tail.splitlines()):
        header = EVENT.match(line)
        if not header or header["event"] != b"task_complete":
            continue
        event = json.loads(line)
        payload = event.get("payload")
        if (
            event.get("type") != "event_msg"
            or not isinstance(payload, dict)
            or payload.get("type") != "task_complete"
        ):
            continue
        return payload.get("last_agent_message"), codex_stamp(header)
    return None, None


def codex_details(row, key, root, query, references):
    thread = query(
        root / "state_5.sqlite",
        """
        SELECT NULLIF(name, first_user_message), updated_at, rollout_path
        FROM threads WHERE id=?
    """,
        key,
    )
    if not thread:
        return
    name, updated, path = thread
    row.update(
        title=label(name, references) or row.get("title"), updatedAt=utc(updated)
    )
    if row["state"] == "working":
        tail = codex_tail(root, path, key, 4 * FINAL_BYTES)
        if codex_progress(row, tail, key, references):
            return
        tail = tail[-FINAL_BYTES:]
    else:
        tail = None
    saved = query(
        root / "memories_1.sqlite",
        """
        SELECT substr(rollout_summary, 1, 8192), source_updated_at
        FROM stage1_outputs WHERE thread_id=? AND source_updated_at>=?
    """,
        key,
        updated,
    )
    if saved and take_summary(
        row, saved[0], utc(saved[1]), "saved-summary", references
    ):
        return
    if tail is None:
        tail = codex_tail(root, path, key, FINAL_BYTES)
    reply, stamp = codex_final(tail)
    take_summary(row, reply, stamp, "last-final", references)


def opencode_details(row, key, database, query, references):
    saved = query(
        database, "SELECT title, time_updated FROM session_v2 WHERE id=?", key
    )
    if not saved:
        return
    title, updated = saved
    row.update(
        title=label(title, references) or row.get("title"),
        updatedAt=utc(updated / 1000),
    )
    if row.get("state") == "working":
        progress = query(
            database,
            """
            SELECT substr(json_extract(p.data, '$.text'), 1, 8192),
                   json_extract(m.data, '$.time.completed')
            FROM session_message m
            JOIN session_part p ON p.message_id=m.id AND p.session_id=m.session_id
            WHERE m.session_id=?1 AND m.type='assistant'
              AND json_extract(m.data, '$.finish')='tool-calls'
              AND json_type(m.data, '$.time.completed')='integer'
              AND m.seq > (
                  SELECT max(seq) FROM session_message WHERE session_id=?1
                  AND (type IN ('user','idle','aborted','error')
                       OR (type='assistant' AND json_extract(data,'$.finish')='stop'))
              )
              AND p.type='text' AND NOT coalesce(json_extract(p.data, '$.synthetic'),0)
              AND NOT coalesce(json_extract(p.data, '$.ignored'),0)
            ORDER BY m.seq DESC, p.ordinal DESC LIMIT 1
            """,
            key,
        )
        if progress:
            take_summary(
                row, progress[0], utc(progress[1] / 1000), "progress", references
            )
        return
    final = query(
        database,
        """
        WITH last_reply AS (
            SELECT id, session_id, json_extract(data, '$.time.completed') AS completed
            FROM session_message
            WHERE session_id=? AND type='assistant' AND json_extract(data, '$.finish')='stop'
              AND json_type(data, '$.time.completed')='integer'
            ORDER BY seq DESC LIMIT 1
        )
        SELECT substr(json_extract(p.data, '$.text'),1,8192), r.completed
        FROM last_reply r JOIN session_part p ON p.message_id=r.id AND p.session_id=r.session_id
        WHERE p.type='text' AND NOT coalesce(json_extract(p.data, '$.synthetic'),0)
          AND NOT coalesce(json_extract(p.data, '$.ignored'),0)
        ORDER BY p.ordinal DESC LIMIT 1
    """,
        key,
    )
    if final:
        take_summary(row, final[0], utc(final[1] / 1000), "last-final", references)


def enrich(entries, home, references):
    with ExitStack() as stack:
        connections = {}

        def query(path, sql, *args):
            try:
                if path not in connections:
                    if not path.is_file():
                        return None
                    db = sqlite3.connect(
                        path.as_uri() + "?mode=ro", uri=True, timeout=0.2
                    )
                    stack.callback(db.close)
                    db.execute("PRAGMA query_only=ON")
                    db.execute("PRAGMA trusted_schema=OFF")
                    connections[path] = db
                return connections[path].execute(sql, args).fetchone()
            except sqlite3.Error:
                return None

        for row, ref in entries:
            key = ref["value"]
            if ref.get("kind") != "id":
                continue
            try:
                if row["agent"] == "codex" and re.fullmatch(
                    r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", key
                ):
                    codex_details(row, key, home / ".codex", query, references)
                elif row["agent"] == "opencode" and re.fullmatch(
                    r"ses_[A-Za-z0-9]{8,64}", key
                ):
                    opencode_details(
                        row,
                        key,
                        home / ".local/share/opencode/opencode.db",
                        query,
                        references,
                    )
            except (OSError, ValueError, TypeError, OverflowError):
                continue


def report(snapshot, home=None):
    if not isinstance(snapshot, dict):
        raise TypeError
    entries = objects(snapshot.get("agents"))
    references = {
        value
        for agent in entries
        if isinstance(ref := agent.get("agent_session"), dict)
        if isinstance(value := ref.get("value"), str) and value
    }
    workspaces = {
        w["workspace_id"]: w.get("label")
        for w in objects(snapshot.get("workspaces", []))
        if isinstance(w.get("workspace_id"), str)
    }
    tabs = {
        (t["workspace_id"], t["tab_id"]): t.get("label")
        for t in objects(snapshot.get("tabs", []))
        if isinstance(t.get("workspace_id"), str) and isinstance(t.get("tab_id"), str)
    }
    agents = []
    sessions = []
    for agent in entries:
        pane = identifier(agent.get("pane_id"), r"w[A-Za-z0-9]+:p[A-Za-z0-9]+")
        client = identifier(agent.get("agent"), r"[a-z][a-z0-9_-]{0,31}")
        if not pane or not client:
            continue
        workspace = identifier(agent.get("workspace_id"), r"w[A-Za-z0-9]+")
        tab = identifier(agent.get("tab_id"), r"(?:w[A-Za-z0-9]+:)?t[A-Za-z0-9]+")
        row = {
            "pane": pane,
            "workspace": workspace,
            "workspaceLabel": label(workspaces.get(workspace), references),
            "tab": tab,
            "tabLabel": label(tabs.get((workspace, tab)), references),
            "agent": client,
            "name": label(agent.get("name"), references),
            "state": identifier(agent.get("agent_status"), r"[a-z][a-z0-9_-]{0,31}"),
        }
        for field, key in (
            ("completion_seq", "completionSeq"),
            ("state_change_seq", "stateChangeSeq"),
        ):
            if type(agent.get(field)) is int and agent[field] >= 0:
                row[key] = agent[field]
        if title := label(agent.get("title"), references):
            row["title"] = title
        if ref := native_session(agent):
            identity = f"{client}:{ref['kind']}:{ref['value']}"
            tag = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:12]
            row["target"] = f"{pane}@{tag}"
            sessions.append((row, ref))
        else:
            row["relation"] = "unavailable"
        agents.append(row)
    if home:
        enrich(sessions, home, references)
    return {
        "checkedAt": strftime("%Y-%m-%dT%H:%M:%SZ", gmtime()),
        "workspaceCount": len(workspaces),
        "tabCount": len(tabs),
        "unlistedAgents": len(entries) - len(agents),
        "agents": [
            {key: value for key, value in row.items() if value is not None}
            for row in sorted(agents, key=lambda row: row["pane"])
        ],
    }


def herdr(timeout, *args):
    result = subprocess.run(
        ["herdr", *args],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=True,
        timeout=timeout,
    )
    data = json.loads(result.stdout)
    if not isinstance(data, dict):
        raise TypeError
    return data


def running_snapshot():
    sessions = herdr(6, "session", "list", "--json")
    default = [
        s for s in objects(sessions.get("sessions")) if s.get("name") == "default"
    ]
    if len(default) != 1 or default[0].get("running") is not True:
        raise ValueError
    response = herdr(8, "--session", "default", "api", "snapshot")
    result = response.get("result") or response
    if not isinstance(result, dict):
        raise TypeError
    return result.get("snapshot", result)


if __name__ == "__main__":
    try:
        print(
            json.dumps(report(running_snapshot(), Path.home()), separators=(",", ":"))
        )
    except (OSError, subprocess.SubprocessError, TypeError, ValueError):
        print('{"error":"Herdr status unavailable"}')
        raise SystemExit(1)
