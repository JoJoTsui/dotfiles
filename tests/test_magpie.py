"""The Magpie catalogs and the apply engine, without a real gateway."""
import hashlib
import http.server
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

try:
    import tomllib
    HAS_TOMLLIB = True
except ModuleNotFoundError:  # pragma: no cover - the content digest needs 3.11 or newer
    tomllib = None
    HAS_TOMLLIB = False

if __package__:
    from .fixtures.magpie_engine import install_engine_shim
else:
    from fixtures.magpie_engine import install_engine_shim

SOURCE = Path(__file__).resolve().parents[1]
CATALOG = SOURCE / "deployment" / "magpie"
CATALOGS = ("providers.tsv", "models.tsv", "specs.tsv", "groups.tsv", "families.tsv", "wiring.tsv", "visible.tsv", "plugins.tsv", "picked.tsv", "supervision.tsv")
ENGINE = SOURCE / "deployment" / "magpie.sh"

FAKE_MAGPIE = '''#!/usr/bin/env python3
"""A fake Magpie CLI that records its commands and serves canned answers."""
import json
import os
import pathlib
import sys

state = pathlib.Path(os.environ["FAKE_MAGPIE_STATE"])
state.mkdir(parents=True, exist_ok=True)
with (state / "argv.log").open("a") as handle:
    handle.write(" ".join(sys.argv[1:]) + "\\n")


def load(name, default):
    path = state / name
    return json.loads(path.read_text()) if path.exists() else default


def save(name, value):
    (state / name).write_text(json.dumps(value))


def write_toml_value(value):
    """One TOML value, or None for a shape this fixture cannot write."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, list) and all(isinstance(item, (str, int, float, bool)) for item in value):
        return "[" + ", ".join(write_toml_value(item) for item in value) + "]"
    return None


def write_toml_table(prefix, table, indent, lines):
    """The entries of one table, in another order and another indentation."""
    for key, value in reversed(list(table.items())):
        if isinstance(value, dict):
            continue
        written = write_toml_value(value)
        if written is None:
            return False
        lines.append("%s%s = %s" % (indent, key, written))
    for key, value in reversed(list(table.items())):
        if not isinstance(value, dict):
            continue
        name = "%s.%s" % (prefix, key) if prefix else key
        lines.append("")
        lines.append("%s[%s]" % (indent, name))
        if not write_toml_table(name, value, indent + "  ", lines):
            return False
    return True


def rewrite_codex_config():
    """Rewrite the base configuration in another layout, with the same content.

    Codex rewrote its own marketplace entry into its own layout: the same keys
    with the same values, in another order and another indentation. The parsed
    configuration is the same configuration.
    """
    config = pathlib.Path(os.environ["HOME"]) / ".codex/config.toml"
    if not config.exists():
        return
    try:
        import tomllib
        value = tomllib.loads(config.read_text())
    except Exception:
        return
    lines = []
    if not write_toml_table("", value, "", lines):
        return
    config.write_text("\\n".join(lines) + "\\n")


def minimax_path():
    """The client configuration the engine and the writer both resolve."""
    data = os.environ.get("MINIMAX_DATA_DIR")
    base = pathlib.Path(data) if data else pathlib.Path(os.environ["HOME"]) / ".minimax"
    return base / "config.yaml"


def minimax_strip(text):
    """The file without the top-level keys Magpie writes.

    The real writer parses the file it belongs to and preserves what is not
    its own. Dropping only its two top-level keys mirrors that for a fixture,
    so the device keys the advisor step must keep stay in place.
    """
    kept = []
    dropping = False
    for line in text.splitlines(keepends=True):
        stripped = line.lstrip(" ")
        indented = bool(line[:1]) and line[:1].isspace()
        if not indented and stripped.strip() and not stripped.startswith("#"):
            dropping = stripped.split(":", 1)[0].strip() in ("custom_provider",
                                                             "defaultModel")
        if not dropping:
            kept.append(line)
    return kept


def minimax_flatten(model):
    return model.replace("/", "~")


def minimax_write(value):
    """Magpie's own entry and default model, preserving everything else."""
    config = minimax_path()
    config.parent.mkdir(parents=True, exist_ok=True)
    text = config.read_text() if config.exists() else ""
    lines = minimax_strip(text)
    while lines and not lines[-1].strip():
        lines.pop()
    if lines and not lines[-1].endswith("\\n"):
        lines[-1] += "\\n"
    if lines:
        lines.append("\\n")
    lines.append("custom_provider:\\n"
                 "  magpie:\\n"
                 "    api: anthropic-messages\\n"
                 "    options:\\n"
                 "      baseURL: " + os.environ["FAKE_MAGPIE_GATEWAY"] + "\\n"
                 "      apiKey: magpie\\n"
                 "    models:\\n")
    for group in load("groups.json", {}):
        flat = minimax_flatten("group/" + group)
        if flat == "group~advisor" and \
                os.environ.get("FAKE_MAGPIE_MINIMAX_SKIP_ADVISOR") == "1":
            continue
        lines.append("      " + flat + ":\\n")
        if flat == "group~advisor" and \
                os.environ.get("FAKE_MAGPIE_MINIMAX_DISABLE_ADVISOR") == "1":
            lines.append("        enabled: false\\n")
        else:
            lines.append("        enabled: true\\n")
    model = value[len("magpie/"):]
    default = os.environ.get("FAKE_MAGPIE_MINIMAX_DEFAULT_MODEL")
    if not default:
        default = "custom_provider:magpie/" + minimax_flatten(model)
    lines.append("defaultModel: " + default + "\\n")
    config.write_text("".join(lines))


def minimax_bare(value):
    """A bare id is not a Magpie model, so Magpie deletes its entry."""
    config = minimax_path()
    config.parent.mkdir(parents=True, exist_ok=True)
    text = config.read_text() if config.exists() else ""
    lines = minimax_strip(text)
    if lines and not lines[-1].endswith("\\n"):
        lines[-1] += "\\n"
    lines.append("defaultModel: " + value + "\\n")
    config.write_text("".join(lines))


argv = sys.argv[1:]
if argv[:1] == ["--version"]:
    print("magpie 0.1.4404")
elif argv[:1] == ["status"]:
    if os.environ.get("FAKE_MAGPIE_FAIL_STATUS") == "1":
        sys.exit(1)
    print(json.dumps({"running": True, "gateway": os.environ["FAKE_MAGPIE_GATEWAY"]}))
elif argv[:2] == ["accounts", "codex"]:
    if os.environ.get("FAKE_MAGPIE_NO_ACCOUNT") == "1":
        print(json.dumps([]))
    else:
        print(json.dumps([{
            "agent": "codex",
            "plan": "prolite",
            "windows": [{
                "name": "7 days",
                "used": 100,
                "remaining": int(os.environ.get("FAKE_MAGPIE_ALLOWANCE", "100")),
                "resetsAt": "2026-11-21T07:12:37+08:00",
            }],
        }]))
elif argv[:2] == ["provider", "add"]:
    if os.environ.get("FAKE_MAGPIE_TOUCH_CODEX") == "1":
        codex = pathlib.Path(os.environ["HOME"]) / ".codex/config.toml"
        # A real change: a new top-level key. A comment is not a change the
        # guard has to report.
        codex.write_text('guard_probe = "changed"\\n' + codex.read_text())
    if os.environ.get("FAKE_MAGPIE_FAIL_PROVIDER_ADD") == "1":
        sys.exit(1)
    providers = load("providers.json", [])
    if argv[2] not in providers:
        providers.append(argv[2])
    save("providers.json", providers)
elif argv[:2] in (["provider", "off"], ["provider", "on"]) and len(argv) == 3:
    if os.environ.get("FAKE_MAGPIE_FAIL_PROVIDER_SWITCH") == "1":
        sys.exit(1)
    if argv[2] not in load("providers.json", []):
        sys.exit(1)
    store = pathlib.Path(os.environ["HOME"]) / ".config/magpie/providers.json"
    store.parent.mkdir(parents=True, exist_ok=True)
    data = {}
    if store.exists():
        try:
            data = json.loads(store.read_text())
        except Exception:
            data = {}
    if not isinstance(data, dict):
        data = {}
    entries = data.get("providers")
    if not isinstance(entries, list):
        entries = []
    data.setdefault("groups", [])
    entry = next((item for item in entries
                  if isinstance(item, dict) and item.get("id") == argv[2]), None)
    if entry is None:
        entry = {"id": argv[2]}
        entries.append(entry)
    if argv[1] == "off":
        entry["off"] = True
    else:
        entry.pop("off", None)
    data["providers"] = entries
    store.write_text(json.dumps(data))
elif argv[:2] == ["plugin", "list"]:
    if os.environ.get("FAKE_MAGPIE_FAIL_PLUGIN_LIST") == "1":
        sys.exit(1)
    default = [] if os.environ.get("FAKE_MAGPIE_EMPTY_PLUGIN_LIST") == "1" else {"loaded": [], "plugins": []}
    print(json.dumps(load("plugins.json", default)))
elif argv[:2] == ["plugin", "add"]:
    plugins = load("plugins.json", {"loaded": [], "plugins": []})
    spec = argv[2][len("npm:"):] if argv[2].startswith("npm:") else argv[2]
    for key in ("loaded", "plugins"):
        entries = plugins.setdefault(key, [])
        if not any(entry.get("spec") == spec for entry in entries):
            entries.append({"spec": spec})
    save("plugins.json", plugins)
elif argv[:2] == ["plugin", "on"]:
    plugins = load("plugins.json", {"loaded": [], "plugins": []})
    loaded = {entry.get("spec") for entry in plugins.get("loaded", [])}
    for entry in plugins.get("plugins", []):
        if entry.get("spec") not in loaded:
            plugins.setdefault("loaded", []).append(entry)
    save("plugins.json", plugins)
elif argv[:1] == ["provider"]:
    sys.exit(0 if argv[1] in load("providers.json", []) else 1)
elif argv[:2] == ["model", "spec"]:
    specs = load("model-specs.json", {})
    if len(argv) == 3:
        current = specs.get(argv[2], {"context": 200000, "custom": False})
        vendor = load("vendor-reasoning.json", {}).get(argv[2], "low,high,max")
        print(argv[2])
        # The real CLI starts the source column at a fixed offset and leaves a
        # single space when the value is too long for that column.
        def row(label, value, source):
            return "  " + label.ljust(9) + "  " + value.ljust(18) + " " + source
        source = "yours · --context auto goes back to the vendor's list" if current["custom"] else "the vendor's list / models.dev"
        print(row("context", str(current["context"]), source))
        print(row("max output", "128k", "the vendor's list / models.dev"))
        if "reasoning" in current:
            print(row("reasoning", current["reasoning"], "yours · --reasoning auto clears this selection"))
        else:
            print(row("reasoning", vendor, "the vendor's list / models.dev"))
    elif len(argv) >= 5 and len(argv) % 2 == 1 and all(
            argv[index] in ("--context", "--reasoning")
            for index in range(3, len(argv), 2)):
        entry = specs.get(argv[2], {"context": 200000, "custom": False})
        for flag, value in zip(argv[3::2], argv[4::2]):
            if flag == "--context":
                if value == "auto":
                    entry["context"] = 200000
                    entry["custom"] = False
                else:
                    try:
                        entry["context"] = int(value)
                    except ValueError:
                        sys.exit(2)
                    entry["custom"] = True
            elif value == "auto":
                entry.pop("reasoning", None)
            else:
                entry["reasoning"] = value
        if not entry.get("custom") and "reasoning" not in entry:
            specs.pop(argv[2], None)
        else:
            specs[argv[2]] = entry
        save("model-specs.json", specs)
        print("saved")
    else:
        sys.exit(2)
elif argv[:2] == ["settings", "get"]:
    print(load("proxy.txt", ""))
elif argv[:2] == ["settings", "set"]:
    save("proxy.txt", argv[3])
elif argv[:2] == ["group", "add"] or argv[:2] == ["group", "set"]:
    groups = load("groups.json", {})
    fields = dict(item.split("=", 1) for item in argv[3:])
    groups[argv[2]] = fields.get("models", groups.get(argv[2], ""))
    save("groups.json", groups)
    providers_path = pathlib.Path(os.environ["HOME"]) / ".config/magpie/providers.json"
    providers_path.parent.mkdir(parents=True, exist_ok=True)
    stored = json.loads(providers_path.read_text()) if providers_path.exists() else {"groups": [], "providers": []}
    if not isinstance(stored, dict):
        stored = {}
    stored.setdefault("groups", [])
    stored.setdefault("providers", [])
    context = fields.get("context", "largest")
    policy = -1 if context == "smallest" else int(context) if context.isdigit() else 0
    for group in stored["groups"]:
        if group.get("id") == argv[2]:
            break
    else:
        group = {"id": argv[2]}
        stored["groups"].append(group)
    group["context"] = policy
    providers_path.write_text(json.dumps(stored))
elif argv[:1] == ["visible"]:
    visible = load("visible.json", {})
    if len(argv) == 1:
        for agent in sorted(visible):
            print("  " + agent + "  " + visible[agent].replace(",", ", ") + "  1 shown, 2 not")
    elif len(argv) == 2:
        print("  Routing groups")
        if argv[1] in visible:
            print("  " + argv[1] + " is shown " + visible[argv[1]].replace(",", ", "))
    else:
        if os.environ.get("FAKE_MAGPIE_FAIL_VISIBLE") == "1":
            sys.exit(1)
        names = argv[2].split(",")
        if "zed" in names and "zed" not in load("providers.json", []):
            print('magpie: zed is no family, provider or group', file=sys.stderr)
            sys.exit(1)
        visible[argv[1]] = argv[2]
        save("visible.json", visible)
        print("saved")
elif argv[:2] == ["dsh", "compact_model"]:
    # The pinned CLI's compact_model field: the getter prints "<Name>
    # compaction model <magpie/<id>|default>", the setter takes an id or a
    # group and stores it without touching dsh's own profile.
    if len(argv) == 2 and os.environ.get("FAKE_MAGPIE_FAIL_DSH_COMPACT_GET") == "1":
        sys.exit(1)
    if len(argv) == 3 and os.environ.get("FAKE_MAGPIE_FAIL_DSH_COMPACT_SET") == "1":
        sys.exit(1)
    current = load("dsh-compact.json", {"value": ""})["value"]
    if len(argv) == 2:
        override = os.environ.get("FAKE_MAGPIE_DSH_COMPACT_GET_OUTPUT")
        if override is not None:
            # A malformed successful answer enters through the same process
            # boundary as a real CLI, so the engine must fail closed on it.
            print(override)
        else:
            print("DeepSeek Harness compaction model " + (("magpie/" + current) if current else "default"))
    else:
        if os.environ.get("FAKE_MAGPIE_TOUCH_CODEX_ON_COMPACT") == "1":
            codex = pathlib.Path(os.environ["HOME"]) / ".codex/config.toml"
            # A real change: a new top-level key.
            codex.write_text('guard_probe = "changed"\\n' + codex.read_text())
        value = argv[2]
        if value.startswith("magpie/"):
            value = value[len("magpie/"):]
        if not value or "/" not in value:
            sys.exit(2)
        save("dsh-compact.json", {"value": value})
        print("✓ DeepSeek Harness compaction model magpie/" + value)
elif argv[0] in ("codex", "opencode", "dsh") and len(argv) >= 2 and argv[1] == "effort":
    efforts = load("efforts.json", {})
    if len(argv) == 2:
        print(argv[0] + " thinking " + efforts.get(argv[0], "default"))
    elif len(argv) == 3 and argv[2] in ("default", "none", "minimal", "low", "medium", "high", "xhigh", "max"):
        efforts[argv[0]] = argv[2]
        save("efforts.json", efforts)
        print("saved")
    else:
        sys.exit(2)
elif argv[:1] == ["dsh"]:
    if len(argv) == 1:
        model = load("dsh.json", {"model": ""})["model"]
        print("  DeepSeek Harness  " + (model or "\\u2014") + "  \\u00b7  thinking \\u2014")
    else:
        mutation = os.environ.get("FAKE_MAGPIE_DSH_PATCH")
        if mutation:
            patch = pathlib.Path(os.environ["HOME"]) / ".dsh/profiles/default/cordis.patch.yml"
            if mutation == "remove":
                patch.unlink()
            elif mutation == "change-official":
                patch.write_text(patch.read_text().replace('name: "official"', 'name: "changed"'))
            elif mutation == "add-unrelated":
                with patch.open("a") as stream:
                    stream.write('- id: fixture-unrelated\\n  name: "extra"\\n')
        save("dsh.json", {"model": argv[1]})
        print("ok")
elif argv[:1] == ["opencode"]:
    data = load("opencode.json", {"model": "", "small": ""})
    if len(argv) == 1:
        print("  OpenCode  " + (data["model"] or "\\u2014") + "  \\u00b7  small " + (data["small"] or "\\u2014"))
    elif len(argv) == 2:
        if os.environ.get("FAKE_MAGPIE_FAIL_OPENCODE") == "1":
            sys.exit(1)
        model = argv[1]
        if model.startswith("group/"):
            model = "magpie/" + model
        data["model"] = model
        save("opencode.json", data)
        print("\\u2713 OpenCode model " + model)
    elif len(argv) == 3 and argv[1] == "small":
        data["small"] = argv[2]
        save("opencode.json", data)
        print("\\u2713 OpenCode small model " + argv[2])
    else:
        sys.exit(2)
elif argv[:1] == ["pi"] and len(argv) == 2:
    # Magpie generates the Pi model file when it wires the agent.
    models = pathlib.Path(os.environ["HOME"]) / ".pi/agent/models.json"
    models.parent.mkdir(parents=True, exist_ok=True)
    models.write_text(json.dumps({"providers": [{"id": "magpie", "name": "Magpie"}]}))
    save("pi.json", {"model": argv[1] if argv[1].startswith("magpie/") else "magpie/" + argv[1]})
    print("ok")
elif argv[:1] == ["pi"] and len(argv) == 1:
    model = load("pi.json", {"model": ""})["model"]
    print("  Pi  " + (model or "\\u2014") + "  \\u00b7  thinking \\u2014")
elif argv[:2] == ["codex", "scope"] and len(argv) == 2:
    # The pinned CLI's read-only scope getter: "<Name> applies to <value>".
    # An empty value is the ordinary integration, shown as "default".
    override = os.environ.get("FAKE_MAGPIE_CODEX_SCOPE_OUTPUT")
    if override is not None:
        # A malformed successful answer enters through the same process
        # boundary as a real CLI, so the engine must fail closed on it.
        print(override)
    else:
        scope = load("codex-scope.json", {"value": ""})["value"]
        print("Codex applies to " + (scope if scope else "default"))
elif argv[:2] == ["codex", "scope"] and len(argv) == 3:
    # Scope selection changes only Magpie's preference, before the next CLI
    # invocation constructs the profile-only adapter. The pinned CLI refuses
    # it while the ordinary Codex integration is connected, and says so.
    if argv[2] != "profile":
        sys.exit(2)
    config = pathlib.Path(os.environ["HOME"]) / ".codex/config.toml"
    if os.environ.get("FAKE_MAGPIE_TOUCH_CODEX_ON_SCOPE_SET") == "1":
        # A setter that changes the base configuration and then fails: the
        # deployment must notice the change instead of assuming the ordinary
        # integration was left alone. The change is a new top-level key: a
        # comment is not a change the guard has to report.
        config.write_text('guard_probe = "changed"\\n' + config.read_text())
    if os.environ.get("FAKE_MAGPIE_TOUCH_CODEX_AUTH_ON_SCOPE_SET") == "1":
        auth = pathlib.Path(os.environ["HOME"]) / ".codex/auth.json"
        auth.write_text('{"changed":true}\\n')
    connected = config.exists() and 'model_provider = "magpie"' in config.read_text()
    if connected or os.environ.get("FAKE_MAGPIE_FAIL_CODEX_SCOPE") == "1":
        print("magpie: disconnect Codex from magpie first, "
              "then change what it applies to", file=sys.stderr)
        sys.exit(1)
    save("codex-scope.json", {"value": "profile"})
    print("✓ Codex applies to profile")
elif argv[:1] == ["codex"] and len(argv) == 2:
    scope = load("codex-scope.json", {"value": ""})["value"]
    if scope != "profile":
        # Selecting a model before profile scope would use the ordinary
        # integration and change the base configuration.
        codex = pathlib.Path(os.environ["HOME"]) / ".codex/config.toml"
        codex.write_text(codex.read_text() + "\\nmodel_provider = \\"magpie\\"\\n")
        sys.exit(2)
    if os.environ.get("FAKE_MAGPIE_RESET_EFFORT_ON_WIRE") == "1":
        save("efforts.json", {"codex": "default", "opencode": "max", "dsh": "max"})
    if os.environ.get("FAKE_MAGPIE_TOUCH_CODEX_AUTH") == "1":
        auth = pathlib.Path(os.environ["HOME"]) / ".codex/auth.json"
        auth.write_text('{"changed":true}\\n')
    if os.environ.get("FAKE_MAGPIE_RESERIALIZE_CODEX") == "1":
        # The device rewrote its own configuration into another layout, with
        # the same content: the guard compares the content, not the bytes.
        rewrite_codex_config()
    profile = pathlib.Path(os.environ["HOME"]) / ".codex/magpie.config.toml"
    if os.environ.get("FAKE_MAGPIE_BREAK_CODEX_PENDING") == "1":
        home = pathlib.Path(os.environ["HOME"])
        config = home / ".codex/config.toml"
        config.write_text('guard_probe = "changed"\\n' + config.read_text())
        (home / ".codex/auth.json").write_text('{"changed":true}\\n')
        pending = home / ".local/state/dotfiles/magpie/codex-profile.pending"
        pending.unlink()
        pending.symlink_to(config)
        sys.exit(1)
    catalog = pathlib.Path(os.environ["HOME"]) / ".codex/magpie-models.json"
    # The mode the writer was handed: the deployment has to make the profile
    # private before the credential is written into it, so the writer can
    # report what it was given.
    save("codex-profile-mode.json", {
        "mode": oct(profile.stat().st_mode & 0o7777) if profile.exists() else "absent",
    })
    if profile.exists():
        # The pinned writer parses the file it writes over and refuses one it
        # cannot read, so a malformed profile is preserved.
        for number, line in enumerate(profile.read_text().splitlines(), 1):
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or stripped.startswith("["):
                continue
            if "=" not in stripped:
                print("magpie: %s: line %d: expected character =" % (profile, number),
                      file=sys.stderr)
                sys.exit(1)
    # The real writer preserves an existing mode and otherwise uses 0644.
    profile.write_text('model_provider = "magpie"\\nmodel = "' + argv[1] +
                       '"\\nmodel_catalog_json = "magpie-models.json"\\n'
                       '[model_providers.magpie]\\nbase_url = "http://127.0.0.1:3425/v1"\\n'
                       'experimental_bearer_token = "fixture-not-a-real-credential"\\n')
    catalog.write_text('{"models":[]}\\n')
    if os.environ.get("FAKE_MAGPIE_FAIL_CODEX_PROFILE") == "1":
        sys.exit(1)
    print("ok")
elif argv[:1] == ["claude"] and argv[1:2] == ["advisor"]:
    # Claude Code's advisor, as Magpie writes it: the route becomes the
    # settings' advisorModel with Magpie's context suffix beside it, and the
    # experimental advisor tool is turned on. A route the gateway does not
    # serve is refused before anything is written, which is the real CLI's
    # fail-closed shape.
    settings = pathlib.Path(os.environ["HOME"]) / ".claude" / "settings.json"
    settings.parent.mkdir(parents=True, exist_ok=True)
    try:
        data = json.loads(settings.read_text()) if settings.exists() else {}
    except Exception:
        data = None
    if not isinstance(data, dict):
        print("magpie: cannot read " + str(settings), file=sys.stderr)
        sys.exit(1)
    if len(argv) == 2:
        route = data.get("advisorModel")
        print("Claude Code advisor model " + (route if route else "default"))
    elif len(argv) == 3:
        if argv[2] != "default" and argv[2] not in [
                "group/" + group for group in load("groups.json", {})]:
            print("magpie: magpie has no routing group " + argv[2], file=sys.stderr)
            sys.exit(2)
        if argv[2] == "default":
            data.pop("advisorModel", None)
            environment = data.get("env")
            if isinstance(environment, dict):
                environment.pop("CLAUDE_CODE_ENABLE_EXPERIMENTAL_ADVISOR_TOOL", None)
        else:
            data["advisorModel"] = argv[2] + "[1m]"
            environment = data.get("env")
            if not isinstance(environment, dict):
                environment = {}
                data["env"] = environment
            environment["CLAUDE_CODE_ENABLE_EXPERIMENTAL_ADVISOR_TOOL"] = "1"
        if os.environ.get("FAKE_MAGPIE_CLAUDE_NO_WRITE") != "1":
            settings.write_text(json.dumps(data, indent=2, sort_keys=True) + "\\n")
        print("ok")
    else:
        sys.exit(2)
elif argv[:1] == ["minimax-code"]:
    # Magpie's native MiniMax Code integration: the getter answers the wired
    # id, and the setter takes it with the magpie/ prefix. A bare id is read
    # as a model that is not Magpie's, so the entry is deleted and the bare
    # id becomes defaultModel; the command fails. The engine must never take
    # that path.
    if len(argv) == 1:
        print(os.environ.get("FAKE_MAGPIE_MINIMAX_GET_OUTPUT")
              or load("minimax-code.json", {"value": "minimax/MiniMax-M4"})["value"])
    elif len(argv) == 2 and argv[1] == "model":
        print("MiniMax Code model "
              + (os.environ.get("FAKE_MAGPIE_MINIMAX_GET_OUTPUT")
                 or load("minimax-code.json", {"value": "minimax/MiniMax-M4"})["value"]))
    elif len(argv) == 2 and argv[1].startswith("magpie/"):
        minimax_write(argv[1])
        save("minimax-code.json", {"value": argv[1]})
        print("ok")
    elif len(argv) == 2:
        minimax_bare(argv[1])
        print("magpie: " + argv[1] + " is not a Magpie model", file=sys.stderr)
        sys.exit(2)
    else:
        sys.exit(2)
elif argv[:1] == ["group"]:
    groups = load("groups.json", {})
    if argv[1] not in groups:
        sys.exit(1)
    print("  " + argv[1] + "  group/" + argv[1])
    print("  routing   " + load("routing.json", {}).get(argv[1], "drain"))
    print("  stays     " + load("stays.json", {}).get(argv[1], "auto"))
    print("  models")
    for index, model in enumerate(groups[argv[1]].split(","), 1):
        print("            " + str(index) + " " + model + "  name")
else:
    print("ok")
'''

MODELS = ["codex/gpt-6.2-sol", "codex/gpt-6.1-sol", "codex/gpt-6.1-terra", "codex/gpt-6-luna", "codex/gpt-6.3-astra",
          "openai/gpt-6.2-sol", "openai/gpt-6.1-sol", "openai/gpt-6.1-terra", "openai/gpt-6-luna", "openai/gpt-6.3-astra",
          "zed/gpt-6-luna",
          "kimi-code-cn/k3.1-pro", "kimi-code-cn/kimi-for-coding",
          "opencode-go/deepseek-v4.1-flash", "opencode-go/deepseek-v4.1-flash-fast",
          "opencode-go/deepseek-v4.1-flash-free", "opencode-go/gpt-6-luna",
          "minimax-cn/MiniMax-M3.1-Flash", "minimax-cn/MiniMax-M4", "minimax-cn/DeepSeek-Flash",
          # The gateway's own routes, published under their model id.
          "auto/gpt-6.1-sol", "auto/gpt-6.1-terra", "auto/gpt-6-luna",
          # The groups the deployment owns, published under their group id.
          "group/chatgpt", "group/workhorse", "group/auto-gpt-6-astra", "group/advisor"]


class MagpieCatalogTests(unittest.TestCase):
    """The catalogs are the deployment's model intent."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="dotfiles-magpie-catalog-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.catalog = self.root / "catalog"
        self.catalog.mkdir()

    def catalog_copy(self):
        """A writable copy of the shipped catalogs."""
        for name in CATALOGS:
            shutil.copy2(CATALOG / name, self.catalog / name)
        return self.catalog

    def write_catalog(self, name, text):
        (self.catalog / name).write_text(text, encoding="utf-8")

    def read_catalog(self, name):
        return (self.catalog / name).read_text(encoding="utf-8")

    @staticmethod
    def catalog_rows(name, root=None):
        """One catalog's data rows, keyed by their first field."""
        rows = {}
        for line in ((root or CATALOG) / name).read_text(encoding="utf-8").splitlines():
            if not line or line.startswith("#"):
                continue
            key, value = line.split("|", 1)
            rows[key] = value
        return rows

    def validate(self, catalog=None):
        """Run the catalog validator over a catalog directory."""
        script = self.root / "validate.sh"
        script.write_text(
            "DEPLOY_SOURCE=" + repr(str(SOURCE)) + "\n"
            "source " + repr(str(SOURCE / "deployment/magpie.sh")) + "\n"
            "magpie_catalog_validate " + repr(str(catalog or self.catalog)) + "\n",
            encoding="utf-8")
        return subprocess.run(["/bin/bash", str(script)], capture_output=True, text=True, timeout=60)

    def test_the_shipped_catalogs_validate(self):
        result = self.validate(CATALOG)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stderr.strip(), "")

    def test_rejected_catalog_credentials_are_not_echoed(self):
        self.catalog_copy()
        lines = self.read_catalog("providers.tsv").splitlines()
        index = next(i for i, line in enumerate(lines) if line and not line.startswith("#"))
        fields = lines[index].split("|")
        fabricated = "fixture" + "x" * 36
        fields[-1] = fabricated
        lines[index] = "|".join(fields)
        self.write_catalog("providers.tsv", "\n".join(lines) + "\n")

        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(fabricated in result.stdout or fabricated in result.stderr,
                         "validator returned its fabricated input")
        self.assertIn(f"catalog value looks like a credential: providers.tsv:{index + 1}", result.stderr)

    def test_every_catalog_declares_its_field_contract(self):
        for catalog in CATALOG.glob("*.tsv"):
            with self.subTest(catalog=catalog.name):
                lines = catalog.read_text(encoding="utf-8").splitlines()
                headers = [line[2:].split("|") for line in lines
                           if re.fullmatch(r"# [a-z][a-z0-9 ]*(?:\|[a-z][a-z0-9 ]*)+", line)]
                self.assertEqual(len(headers), 1)
                fields = headers[0]
                self.assertEqual(len(set(fields)), len(fields))
                allowed = {2, 3} if catalog.name == "specs.tsv" else {len(fields)}
                for number, line in enumerate(lines, 1):
                    if line and not line.startswith("#"):
                        self.assertIn(len(line.split("|")), allowed, f"line {number}")

    def test_every_picked_model_has_an_explicit_context(self):
        picked = self.catalog_rows("picked.tsv")
        direct = {entry for entries in picked.values() for entry in entries.split(",")
                  if not entry.startswith(("group/", "auto/"))}
        specs = {model: value.split("|") for model, value in self.catalog_rows("specs.tsv").items()}
        contexts = {model: int(fields[0]) for model, fields in specs.items()}
        self.assertEqual(set(contexts), direct | {
            "opencode-go/deepseek-v4.1-flash-fast",
            "opencode-go/deepseek-v4.1-flash-free",
        })
        self.assertEqual(contexts["codex/gpt-6.3-astra"], 272000)
        self.assertEqual(contexts["openai/gpt-6.3-astra"], 272000)
        for provider in ("codex", "openai"):
            for model in ("gpt-6.2-sol", "gpt-6.1-sol", "gpt-6.1-terra"):
                self.assertEqual(contexts[f"{provider}/{model}"], 500000)
        for model in ("opencode-go/deepseek-v4.1-flash", "opencode-go/deepseek-v4.1-flash-fast",
                      "opencode-go/deepseek-v4.1-flash-free", "minimax-cn/DeepSeek-Flash",
                      "minimax-cn/MiniMax-M3.1-Flash", "minimax-cn/MiniMax-M4"):
            self.assertEqual(contexts[model], 1000000)
        self.assertEqual(contexts["zed/gpt-6-luna"], 400000)
        self.assertEqual(contexts["kimi-code-cn/k3.1-pro"], 1048576)
        self.assertEqual(contexts["kimi-code-cn/kimi-for-coding"], 1048576)

    def test_only_the_deepseek_flash_models_pin_max_reasoning(self):
        pinned = {model for model, value in self.catalog_rows("specs.tsv").items()
                  if len(value.split("|")) == 2 and value.split("|")[1]}
        self.assertEqual(pinned, {
            "opencode-go/deepseek-v4.1-flash",
            "opencode-go/deepseek-v4.1-flash-fast",
            "opencode-go/deepseek-v4.1-flash-free",
            "minimax-cn/DeepSeek-Flash",
        })
        for model in pinned:
            self.assertEqual(self.catalog_rows("specs.tsv")[model].split("|")[1], "max")

    def test_an_invalid_model_context_is_rejected(self):
        for value in ("0", "-1", "1m", "many", ""):
            with self.subTest(value=value):
                self.catalog_copy()
                text = self.read_catalog("specs.tsv").replace(
                    "openai/gpt-6.3-astra|272000", "openai/gpt-6.3-astra|" + value)
                self.write_catalog("specs.tsv", text)
                result = self.validate()
                self.assertNotEqual(result.returncode, 0)
                expected = "spec row needs 2 or 3 fields" if value == "" else "invalid model context"
                self.assertIn(expected, result.stderr)

    def test_an_unknown_model_reasoning_level_is_rejected(self):
        for value in ("turbo", "max,turbo", "default"):
            with self.subTest(value=value):
                self.catalog_copy()
                text = self.read_catalog("specs.tsv").replace(
                    "opencode-go/deepseek-v4.1-flash|1000000|max",
                    "opencode-go/deepseek-v4.1-flash|1000000|" + value)
                self.write_catalog("specs.tsv", text)
                result = self.validate()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("unknown reasoning level in model spec for "
                              "opencode-go/deepseek-v4.1-flash: " + value.split(",")[-1],
                              result.stderr)

    def test_a_spec_row_with_four_fields_is_rejected(self):
        self.catalog_copy()
        text = self.read_catalog("specs.tsv").replace(
            "openai/gpt-6.3-astra|272000", "openai/gpt-6.3-astra|272000|max|extra")
        self.write_catalog("specs.tsv", text)
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("spec row needs 2 or 3 fields", result.stderr)

    def test_a_spec_for_an_unpicked_model_of_a_declared_provider_is_accepted(self):
        self.catalog_copy()
        text = self.read_catalog("specs.tsv") + "openai/gpt-9-nova|500000|low,max\n"
        self.write_catalog("specs.tsv", text)
        result = self.validate()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_a_spec_with_an_undeclared_provider_is_rejected(self):
        self.catalog_copy()
        text = self.read_catalog("specs.tsv") + "kimi-eu/k3.1-pro|1000000|max\n"
        self.write_catalog("specs.tsv", text)
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("model spec names an undeclared provider: kimi-eu/k3.1-pro", result.stderr)

    def test_an_unknown_provider_preset_is_rejected(self):
        self.catalog_copy()
        text = self.read_catalog("providers.tsv").replace("|kimi-code-cn|env:", "|kimi-code-cn-eu|env:")
        self.write_catalog("providers.tsv", text)
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unknown Magpie provider preset", result.stderr)

    def test_an_invalid_provider_enabled_flag_is_rejected(self):
        self.catalog_copy()
        text = self.read_catalog("providers.tsv").replace(
            "env:KIMI_CODE_CN_API_KEY|yes|no", "env:KIMI_CODE_CN_API_KEY|yes|maybe")
        self.write_catalog("providers.tsv", text)
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("invalid provider enabled flag: maybe", result.stderr)

    def test_a_duplicate_group_id_is_rejected(self):
        self.catalog_copy()
        text = self.read_catalog("groups.tsv")
        self.write_catalog("groups.tsv", text + "workhorse|workhorse.minimax|drain|auto|yes|duplicate|smallest\n")
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("duplicate group id: workhorse", result.stderr)

    def test_a_member_role_that_does_not_exist_is_rejected(self):
        self.catalog_copy()
        text = self.read_catalog("groups.tsv").replace("openai.terra:high,", "openai.terra:high,conductor.absent,")
        self.write_catalog("groups.tsv", text)
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("names an unknown model role: conductor.absent", result.stderr)

    def test_a_group_member_that_is_not_declared_is_rejected(self):
        self.catalog_copy()
        text = self.read_catalog("groups.tsv").replace("chatgpt|openai.astra:medium,", "chatgpt|group/absent,")
        self.write_catalog("groups.tsv", text)
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("names an undeclared group: absent", result.stderr)

    def test_a_group_without_a_reachable_model_role_is_rejected(self):
        self.catalog_copy()
        text = self.read_catalog("groups.tsv").replace(
            "chatgpt|openai.astra:medium,openai.sol:medium,openai.terra:high,chatgpt.astra:medium,chatgpt.sol:medium,chatgpt.terra:high,conductor.kimi:max|drain|auto|yes|unified OpenAI API then ChatGPT subscription stack|smallest",
            "chatgpt|group/workhorse|drain|auto|no|nothing|smallest")
        text = text.replace(
            "workhorse|workhorse.minimax-deepseek:max,conductor.deepseek:max|drain|auto|yes|daily execution on DeepSeek V4.1 Flash via MiniMax then OpenCode Go|smallest",
            "workhorse|group/chatgpt|drain|auto|yes|nothing|smallest")
        self.write_catalog("groups.tsv", text)
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("has no model role", result.stderr)

    def test_the_unified_groups_and_the_pinned_effort_are_declared(self):
        providers = (CATALOG / "providers.tsv").read_text(encoding="utf-8").splitlines()
        self.assertIn("openai|openai|env:OPENAI_API_KEY|yes|yes", providers)
        self.assertIn("kimi-code-cn|kimi-code-cn|env:KIMI_CODE_CN_API_KEY|yes|no", providers)
        self.assertIn("zed|zed|plugin-account|no|no", providers)
        models = (CATALOG / "models.tsv").read_text(encoding="utf-8").splitlines()
        self.assertIn("openai.sol|openai/gpt-6.1-sol|yes", models)
        self.assertIn("openai.terra|openai/gpt-6.1-terra|yes", models)
        groups = [line for line in (CATALOG / "groups.tsv").read_text(encoding="utf-8").splitlines()
                  if line and not line.startswith("#")]
        self.assertEqual([line.split("|")[0] for line in groups],
                         ["chatgpt", "workhorse", "auto-gpt-6-astra", "advisor"])
        self.assertEqual(groups[0].split("|")[4], "yes", "a hidden chatgpt group loses model discovery")
        # The gateway's own routes are offered, not declared: the deployment
        # names them and never writes their routing.
        families = [line for line in (CATALOG / "families.tsv").read_text(encoding="utf-8").splitlines()
                    if line and not line.startswith("#")]
        self.assertEqual([line.split("|")[0] for line in families],
                         ["auto-gpt-6-1-sol", "auto-gpt-6-1-terra", "auto-gpt-6-luna"])
        self.assertEqual([line.split("|")[1] for line in families],
                         ["auto/gpt-6.1-sol", "auto/gpt-6.1-terra", "auto/gpt-6-luna"])
        self.assertEqual([line.split("|")[2] for line in families],
                         ["codex,openai,zed", "codex,openai", "zed"])
        self.assertEqual(groups[0].split("|")[1],
                         "openai.astra:medium,openai.sol:medium,openai.terra:high,chatgpt.astra:medium,chatgpt.sol:medium,chatgpt.terra:high,conductor.kimi:max")
        self.assertEqual(groups[1].split("|")[1],
                         "workhorse.minimax-deepseek:max,conductor.deepseek:max")
        self.assertEqual(groups[2].split("|")[1],
                         "chatgpt.astra:medium,openai.astra:medium")
        self.assertEqual(groups[3].split("|")[1],
                         "conductor.minimax:max,chatgpt.astra:medium,openai.astra:medium,conductor.codex-sol:medium,conductor.kimi:max")
        self.assertTrue(all(line.split("|")[6] == "smallest" for line in groups))

    def test_an_unknown_reasoning_effort_is_rejected(self):
        self.catalog_copy()
        text = self.read_catalog("groups.tsv").replace("conductor.kimi:max", "conductor.kimi:turbo")
        self.write_catalog("groups.tsv", text)
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unknown reasoning effort in group member: conductor.kimi:turbo", result.stderr)

    def test_an_unknown_agent_effort_is_rejected(self):
        for value, message in (("ultra", "unknown wiring effort: ultra"),
                               ("-", "wiring agent codex needs a default effort")):
            with self.subTest(value=value):
                self.catalog_copy()
                text = self.read_catalog("wiring.tsv").replace(
                    "codex|group/advisor|magpie|yes|max",
                    f"codex|group/advisor|magpie|yes|{value}")
                self.write_catalog("wiring.tsv", text)
                result = self.validate()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)

    def test_a_group_reference_cannot_carry_a_reasoning_effort(self):
        self.catalog_copy()
        text = self.read_catalog("groups.tsv").replace("chatgpt|openai.astra:medium,", "chatgpt|group/chatgpt:max,")
        self.write_catalog("groups.tsv", text)
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("a group member cannot carry a reasoning effort: group/chatgpt:max", result.stderr)

    def test_a_value_that_looks_like_a_key_is_rejected(self):
        self.catalog_copy()
        text = self.read_catalog("providers.tsv").replace(
            "env:KIMI_CODE_CN_API_KEY", "env:sk-fixture-catalog-key")
        self.write_catalog("providers.tsv", text)
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("looks like a credential", result.stderr)

    def test_a_row_with_the_wrong_field_count_is_rejected(self):
        self.catalog_copy()
        text = self.read_catalog("providers.tsv").replace("chatgpt|codex|codex-account|yes", "chatgpt|codex|codex-account")
        self.write_catalog("providers.tsv", text)
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("provider row needs 5 fields", result.stderr)

    def test_a_wired_group_that_is_not_declared_is_rejected(self):
        self.catalog_copy()
        text = self.read_catalog("wiring.tsv").replace("group/workhorse", "group/absent")
        self.write_catalog("wiring.tsv", text)
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("names an undeclared group: absent", result.stderr)

    def test_a_model_candidate_with_an_undeclared_provider_is_rejected(self):
        self.catalog_copy()
        text = self.read_catalog("models.tsv").replace("kimi-code-cn/k3.1-pro", "kimi-eu/k3.1-pro")
        self.write_catalog("models.tsv", text)
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("names an undeclared provider: kimi-eu", result.stderr)

    def test_an_unknown_visible_agent_is_rejected(self):
        self.catalog_copy()
        text = self.read_catalog("visible.tsv").replace("claude|chatgpt", "claudex|chatgpt")
        self.write_catalog("visible.tsv", text)
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("visible names an unknown agent: claudex", result.stderr)

    def test_an_unknown_visible_group_or_provider_is_rejected(self):
        self.catalog_copy()
        text = self.read_catalog("visible.tsv").replace("pi|chatgpt,", "pi|workhors,")
        self.write_catalog("visible.tsv", text)
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("visible agent pi names an unknown group, provider or route: workhors", result.stderr)

    def test_a_picked_route_that_is_not_declared_is_rejected(self):
        self.catalog_copy()
        text = self.read_catalog("picked.tsv").replace("auto/gpt-6.1-sol", "auto/gpt-9-nova")
        self.write_catalog("picked.tsv", text)
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("picked model names an undeclared provider: auto", result.stderr)

    def test_a_picked_route_that_is_not_visible_to_the_agent_is_rejected(self):
        self.catalog_copy()
        visible = self.read_catalog("visible.tsv").replace(
            "pi|chatgpt,workhorse,auto-gpt-6-1-sol,auto-gpt-6-1-terra,auto-gpt-6-luna,auto-gpt-6-astra,codex,openai,zed,",
            "pi|chatgpt,workhorse,auto-gpt-6-1-terra,auto-gpt-6-luna,auto-gpt-6-astra,codex,openai,zed,")
        self.write_catalog("visible.tsv", visible)
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("picked route is not visible to pi: auto/gpt-6.1-sol", result.stderr)

    def test_a_route_the_catalog_does_not_declare_is_rejected(self):
        self.catalog_copy()
        text = self.read_catalog("families.tsv").replace("auto/gpt-6.1-sol", "auto/gpt-9-nova")
        self.write_catalog("families.tsv", text)
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("picked model names an undeclared provider: auto", result.stderr)

    def test_a_family_provider_that_is_undeclared_is_rejected(self):
        self.catalog_copy()
        text = self.read_catalog("families.tsv").replace(
            "auto-gpt-6-1-sol|auto/gpt-6.1-sol|codex,openai,zed|",
            "auto-gpt-6-1-sol|auto/gpt-6.1-sol|codex,absent,zed|")
        self.write_catalog("families.tsv", text)
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("family auto-gpt-6-1-sol names an undeclared provider: absent",
                      result.stderr)

    def test_a_picked_model_with_an_undeclared_provider_is_rejected(self):
        self.catalog_copy()
        text = self.read_catalog("picked.tsv").replace(
            "opencode-go/deepseek-v4.1-flash", "kimi-eu/deepseek-v4.1-flash")
        self.write_catalog("picked.tsv", text)
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("picked model names an undeclared provider: kimi-eu/deepseek-v4.1-flash", result.stderr)

    def test_a_picked_group_that_is_not_declared_is_rejected(self):
        self.catalog_copy()
        text = self.read_catalog("picked.tsv").replace("group/workhorse", "group/absent")
        self.write_catalog("picked.tsv", text)
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("picked group is not declared: group/absent", result.stderr)

    def test_a_picked_provider_outside_the_visible_row_is_rejected(self):
        self.catalog_copy()
        visible = self.read_catalog("visible.tsv").replace(
            "pi|chatgpt,workhorse,auto-gpt-6-1-sol,auto-gpt-6-1-terra,auto-gpt-6-luna,auto-gpt-6-astra,codex,openai,zed,",
            "pi|chatgpt,workhorse,auto-gpt-6-1-sol,auto-gpt-6-1-terra,auto-gpt-6-luna,auto-gpt-6-astra,codex,openai,")
        self.write_catalog("visible.tsv", visible)
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("picked provider is not visible to pi: zed/gpt-6-luna", result.stderr)

    def test_a_plugin_source_that_looks_like_a_credential_is_rejected(self):
        self.catalog_copy()
        text = self.read_catalog("plugins.tsv").replace(
            "@magpie-community/opencode-zed-auth", "sk-fixture-plugin-key")
        self.write_catalog("plugins.tsv", text)
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("looks like a credential", result.stderr)

    def test_a_plugin_without_an_exact_version_is_rejected(self):
        self.catalog_copy()
        text = self.read_catalog("plugins.tsv").replace("|0.1.19|yes", "|latest|yes")
        self.write_catalog("plugins.tsv", text)
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("invalid plugin version: latest", result.stderr)

    def test_a_duplicate_plugin_name_is_rejected(self):
        self.catalog_copy()
        text = self.read_catalog("plugins.tsv") + "zed|@magpie-community/other|1.0.0|yes\n"
        self.write_catalog("plugins.tsv", text)
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("duplicate plugin name: zed", result.stderr)

    def test_a_missing_catalog_is_rejected(self):
        self.catalog_copy()
        (self.catalog / "wiring.tsv").unlink()
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("catalog is missing: wiring.tsv", result.stderr)

    def test_minimax_code_is_declared_as_a_magpie_agent(self):
        groups = self.catalog_rows("groups.tsv")
        self.assertEqual(
            groups["advisor"],
            "conductor.minimax:max,chatgpt.astra:medium,openai.astra:medium,conductor.codex-sol:medium,conductor.kimi:max|drain|auto|yes|"
            "unified review and planning on MiniMax M4 then subscription Astra, API Astra and Sol|smallest")
        self.assertEqual(self.catalog_rows("wiring.tsv")["minimax-code"],
                         "group/workhorse|magpie|yes|-")
        # Every wired agent sees the same groups and providers and picks the
        # same route set, including the shared advisor review route.
        for agent in ("codex", "opencode", "pi", "dsh", "minimax-code"):
            with self.subTest(kind="visible", agent=agent):
                self.assertEqual(self.catalog_rows("visible.tsv")[agent],
                                 self.catalog_rows("visible.tsv")["claude"])
            with self.subTest(kind="picked", agent=agent):
                self.assertEqual(self.catalog_rows("picked.tsv")[agent],
                                 self.catalog_rows("picked.tsv")["claude"])

    def test_automatic_groups_only_use_the_selected_providers(self):
        groups = self.catalog_rows("groups.tsv")
        roles = self.catalog_rows("models.tsv")
        for group, providers in {
            "chatgpt": ["openai", "openai", "openai", "codex", "codex", "codex", "kimi-code-cn"],
            "workhorse": ["minimax-cn", "opencode-go"],
            "auto-gpt-6-astra": ["codex", "openai"],
            "advisor": ["minimax-cn", "codex", "openai", "codex", "kimi-code-cn"],
        }.items():
            members = groups[group].split("|")[0].split(",")
            self.assertEqual(len(members), len(providers))
            for member, provider in zip(members, providers):
                candidates = roles[member.partition(":")[0]].split("|")[0].split(",")
                self.assertEqual({model.split("/")[0] for model in candidates}, {provider})

    def test_opencode_is_wired_and_supervised(self):
        self.assertEqual(self.catalog_rows("wiring.tsv")["opencode"],
                         "group/advisor|magpie|yes|max")
        self.assertEqual(self.catalog_rows("supervision.tsv")["opencode"],
                         "group/advisor|group/workhorse|orchestrator|yes")
        for name in ("visible.tsv", "picked.tsv"):
            self.assertIn("opencode", self.catalog_rows(name))
        # The worker route must be visible to and picked for the agent or the
        # gateway does not serve it to OpenCode's subagent, and the main
        # advisor route must be picked too. The lists carry both groups for
        # every wired agent, as minimax-code's do.
        self.assertEqual(self.catalog_rows("visible.tsv")["opencode"],
                         self.catalog_rows("visible.tsv")["claude"])
        self.assertEqual(self.catalog_rows("picked.tsv")["opencode"],
                         self.catalog_rows("picked.tsv")["claude"])
        self.assertTrue(self.catalog_rows("picked.tsv")["opencode"]
                        .endswith(",group/advisor"))

    def test_every_supervision_route_is_a_magpie_group_with_the_mechanism_direction(self):
        # Every second route is a gateway group. Native advisors and reviewer
        # children put group/advisor second; orchestrators put it first and
        # delegate to group/workhorse children.
        for agent, row in self.catalog_rows("supervision.tsv").items():
            executor, second, mechanism = row.split("|")[:3]
            if second == "-":
                continue
            if mechanism == "orchestrator":
                self.assertEqual((executor, second), ("group/advisor", "group/workhorse"), agent)
            else:
                self.assertEqual(second, "group/advisor", agent)

    def test_the_codex_workhorse_definition_uses_the_catalog_route(self):
        route = self.catalog_rows("supervision.tsv")["codex"].split("|")[1]
        payload = (SOURCE / "deployment/agent-payload/agent-definitions/codex/workhorse.toml").read_text(encoding="utf-8")
        self.assertIn('model = "' + route + '"', payload)

    def test_a_wiring_row_for_minimax_code_names_a_declared_group(self):
        self.catalog_copy()
        text = self.read_catalog("wiring.tsv").replace(
            "minimax-code|group/workhorse|magpie|yes|-", "minimax-code|group/absent|magpie|yes|-")
        self.write_catalog("wiring.tsv", text)
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("agent minimax-code names an undeclared group: absent", result.stderr)

    def test_the_advisor_route_must_be_a_declared_group(self):
        self.catalog_copy()
        text = "".join(line for line in self.read_catalog("groups.tsv").splitlines(keepends=True)
                       if not line.startswith("advisor|"))
        self.write_catalog("groups.tsv", text)
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("supervision agent minimax names an undeclared supervisor group: advisor",
                      result.stderr)

    def test_a_picked_advisor_group_must_be_visible_to_minimax_code(self):
        self.catalog_copy()
        lines = self.read_catalog("visible.tsv").splitlines(keepends=True)
        lines = [line.replace(",minimax-cn,advisor\n", ",minimax-cn\n")
                 if line.startswith("minimax-code|") else line for line in lines]
        self.write_catalog("visible.tsv", "".join(lines))
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("picked group is not visible to minimax-code: group/advisor", result.stderr)





    def rewrite(self, old, new, name="supervision.tsv"):
        self.catalog_copy()
        text = self.read_catalog(name)
        self.assertIn(old, text)
        self.write_catalog(name, text.replace(old, new))

    def test_the_catalog_declares_a_pair_per_client(self):
        rows = self.catalog_rows("supervision.tsv")
        self.assertEqual(rows["minimax"], "group/workhorse|group/advisor|native-advisor|yes")
        self.assertEqual(rows["claude"], "group/workhorse|group/advisor|native-advisor|yes")
        self.assertEqual(rows["codex"], "group/advisor|group/workhorse|orchestrator|yes")
        self.assertEqual(rows["opencode"], "group/advisor|group/workhorse|orchestrator|yes")
        for agent in ("kimi", "qoder"):
            self.assertEqual(rows[agent].split("|")[2], "subagent")
            self.assertEqual(rows[agent].split("|")[3], "no")
        for agent in ("pi", "dsh"):
            self.assertEqual(rows[agent], "group/workhorse|-|route-only|no")

    def test_the_built_in_routes_match_the_shipped_rows(self):
        # The engine carries the catalog's current routes so the MiniMax Code
        # editor can run without a catalog directory; a row and its built-in
        # fallback must not drift.
        script = self.root / "routes.sh"
        script.write_text(
            "source " + repr(str(SOURCE / "deployment/magpie.sh")) + "\n"
            'printf "%s %s\\n" "$MAGPIE_MINIMAX_ADVISOR_TARGET" '
            '"$MAGPIE_CLAUDE_ADVISOR_ROUTE"\n',
            encoding="utf-8")
        result = subprocess.run(["/bin/bash", str(script)], capture_output=True,
                                text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        minimax_route, claude_route = result.stdout.split()
        rows = self.catalog_rows("supervision.tsv")
        self.assertEqual(rows["minimax"].split("|")[1], minimax_route)
        self.assertEqual(rows["claude"].split("|")[1], claude_route)

    def test_a_row_without_five_fields_is_rejected(self):
        self.rewrite("claude|group/workhorse|group/advisor|native-advisor|yes",
                     "claude|group/workhorse|group/advisor|yes")
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("supervision row needs 5 fields", result.stderr)

    def test_an_unknown_mechanism_is_rejected(self):
        self.rewrite("|native-advisor|yes\nclaude", "|reviewer|yes\nclaude")
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unknown supervision mechanism: reviewer", result.stderr)

    def test_a_duplicate_agent_is_rejected(self):
        self.rewrite("minimax|group/workhorse|group/advisor|native-advisor|yes\n",
                     "minimax|group/workhorse|group/advisor|native-advisor|yes\n"
                     "minimax|group/workhorse|group/advisor|native-advisor|yes\n")
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("supervision names the agent twice: minimax", result.stderr)

    def test_an_undeclared_executor_group_is_rejected(self):
        self.rewrite("claude|group/workhorse|", "claude|group/absent|")
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("supervision agent claude names an undeclared executor group: absent",
                      result.stderr)

    def test_an_undeclared_supervisor_group_is_rejected(self):
        self.rewrite("claude|group/workhorse|group/advisor|",
                     "claude|group/workhorse|group/absent|")
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("supervision agent claude names an undeclared supervisor group: absent",
                      result.stderr)

    def test_a_supervisor_route_other_than_advisor_is_rejected(self):
        self.rewrite("claude|group/workhorse|group/advisor|",
                     "claude|group/workhorse|group/chatgpt|")
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("supervision agent claude supervisor must be group/advisor: "
                      "group/chatgpt", result.stderr)

    def test_an_orchestrator_worker_route_other_than_workhorse_is_rejected(self):
        self.rewrite("codex|group/advisor|group/workhorse|orchestrator|yes",
                     "codex|group/advisor|group/chatgpt|orchestrator|yes")
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("supervision agent codex orchestrator worker route must be "
                      "group/workhorse: group/chatgpt", result.stderr)

    def test_an_orchestrator_executor_must_be_the_advisor_route(self):
        self.rewrite("codex|group/advisor|group/workhorse|orchestrator|yes",
                     "codex|group/chatgpt|group/workhorse|orchestrator|yes")
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("supervision agent codex orchestrator executor must be "
                      "group/advisor: group/chatgpt", result.stderr)

    def check_adapters(self, catalog=None):
        """Run the adapter check an apply runs after catalog validation."""
        script = self.root / "adapters.sh"
        script.write_text(
            "DEPLOY_SOURCE=" + repr(str(SOURCE)) + "\n"
            "source " + repr(str(SOURCE / "deployment/magpie.sh")) + "\n"
            "magpie_catalog_validate " + repr(str(catalog or self.catalog)) + " || exit 1\n"
            "magpie_supervision_check_adapters\n",
            encoding="utf-8")
        return subprocess.run(["/bin/bash", str(script)], capture_output=True, text=True, timeout=60)

    def test_an_enabled_mechanism_without_an_adapter_is_refused_by_the_adapter_check(self):
        self.rewrite("codex|group/advisor|group/workhorse|orchestrator|yes",
                     "codex|group/advisor|group/workhorse|profile|yes")
        # The catalog itself accepts the intent, so an operator can declare a
        # mechanism before it is built; only an apply refuses to promise it.
        self.assertEqual(self.validate().returncode, 0)
        result = self.check_adapters()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("supervision agent codex names the mechanism profile, which this "
                      "deployment does not implement", result.stderr)

    def test_an_enabled_pair_off_its_wiring_group_is_rejected(self):
        self.rewrite("claude|group/workhorse|group/advisor|native-advisor|yes",
                     "claude|group/chatgpt|group/advisor|native-advisor|yes")
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("supervision agent claude runs on group/chatgpt but its wiring row "
                      "names group/workhorse", result.stderr)

    def test_an_active_supervisor_must_be_visible_and_picked(self):
        for missing in (("visible.tsv",), ("picked.tsv",), ("visible.tsv", "picked.tsv")):
            with self.subTest(missing=missing):
                self.catalog_copy()
                for catalog in missing:
                    lines = self.read_catalog(catalog).splitlines()
                    prefix = "minimax-code|"
                    entry = "advisor" if catalog == "visible.tsv" else "group/advisor"
                    for index, line in enumerate(lines):
                        if line.startswith(prefix):
                            names = line.removeprefix(prefix).split(",")
                            names.remove(entry)
                            lines[index] = prefix + ",".join(names)
                    self.write_catalog(catalog, "\n".join(lines) + "\n")
                result = self.validate()
                self.assertNotEqual(result.returncode, 0)
                if "picked.tsv" in missing:
                    self.assertIn("supervision agent minimax requires group/advisor in picked.tsv", result.stderr)
                else:
                    self.assertIn("picked group is not visible to minimax-code: group/advisor", result.stderr)
        wiring = self.read_catalog("wiring.tsv")
        self.write_catalog("wiring.tsv", wiring.replace("minimax-code|group/workhorse|magpie|yes|-",
                                                        "minimax-code|group/workhorse|magpie|no|-"))
        result = self.validate()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_pair_without_a_supervisor_route_cannot_name_one(self):
        self.rewrite("pi|group/workhorse|-|route-only|no",
                     "pi|group/workhorse|group/advisor|route-only|no")
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("supervision agent pi has no supervisor mechanism but names a route",
                      result.stderr)

    def test_a_pair_without_a_supervisor_route_cannot_be_enabled(self):
        self.rewrite("pi|group/workhorse|-|route-only|no",
                     "pi|group/workhorse|-|route-only|yes")
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("supervision agent pi cannot be enabled: route-only has no supervisor",
                      result.stderr)



if __name__ == "__main__":
    unittest.main()
class MagpieVisibilityTests(unittest.TestCase):
    """Visibility keeps only names the gateway can currently accept."""

    def test_an_unpublished_route_is_omitted(self):
        script = "\n".join([
            "source " + repr(str(ENGINE)),
            "MAGPIE_GROUP_IDS='|workhorse|'",
            "MAGPIE_GROUP_MODELS='|workhorse=minimax-cn/model|'",
            "MAGPIE_PROVIDER_PRESET_IDS='|openai|'",
            "MAGPIE_PROVIDER_READY='|openai|'",
            "MAGPIE_FAMILY_NAME=(auto-route)",
            "MAGPIE_FAMILY_ID=(auto/missing)",
            "MAGPIE_FAMILY_NAMES='|auto-route|'",
            "magpie_visible_names_for 'workhorse,openai,auto-route' '|openai/gpt||minimax-cn/model|'",
        ]) + "\n"
        result = subprocess.run(["/bin/bash", "-c", script],
                                env={"HOME": "/tmp", "PATH": "/usr/bin:/bin"},
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "workhorse,openai")

    def test_a_route_with_every_provider_switched_off_is_omitted_and_unpicked(self):
        script = "\n".join([
            "source " + repr(str(ENGINE)),
            "MAGPIE_PROVIDER_DISABLED_IDS='|zed|'",
            "MAGPIE_GROUP_IDS='|workhorse|'",
            "MAGPIE_GROUP_MODELS='|workhorse=minimax-cn/model|'",
            "MAGPIE_PROVIDER_PRESET_IDS='|openai|zed|'",
            "MAGPIE_PROVIDER_READY='|openai|'",
            "MAGPIE_FAMILY_NAME=(auto-route)",
            "MAGPIE_FAMILY_ID=(auto/missing)",
            "MAGPIE_FAMILY_NAMES='|auto-route|'",
            "MAGPIE_FAMILY_ID_NAMES='|auto/missing=auto-route|'",
            "MAGPIE_FAMILY_PROVIDERS_ROWS='|auto-route=zed|'",
            "printf '%s|' \"$(magpie_visible_names_for 'workhorse,openai,auto-route' '|openai/gpt||auto/missing||minimax-cn/model|')\"",
            "magpie_picked_effective 'group/workhorse,auto/missing,openai/gpt,zed/gpt'",
        ]) + "\n"
        result = subprocess.run(["/bin/bash", "-c", script],
                                env={"HOME": "/tmp", "PATH": "/usr/bin:/bin"},
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "workhorse,openai|group/workhorse,openai/gpt")


class MagpieMinimaxEditorTests(unittest.TestCase):
    """The MiniMax Code editor: line based, standard library only.

    The advisor step is the only writer of the four scalars it owns. Its seam
    is the small plan/write program the engine runs, so every shape it must
    refuse is exercised without an apply.
    """

    ENTRY = (
        "custom_provider:\n"
        "  magpie:\n"
        "    api: anthropic-messages\n"
        "    options:\n"
        "      baseURL: http://127.0.0.1:3425\n"
        "      apiKey: magpie\n"
        "    models:\n"
        "      group~workhorse:\n"
        "        enabled: true\n"
        "      group~advisor:\n"
        "        enabled: true\n"
        "defaultModel: custom_provider:magpie/group~workhorse\n")

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="dotfiles-magpie-minimax-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.data = self.root / "minimax"
        self.data.mkdir()
        self.config = self.data / "config.yaml"

    def run_editor(self, mode="write"):
        script = self.root / "editor.sh"
        script.write_text(
            "source " + repr(str(ENGINE)) + "\n"
            "magpie_minimax_config_run " + mode + "\n", encoding="utf-8")
        environ = {
            "HOME": str(self.root / "home"),
            "PATH": "/usr/bin:/bin",
            "MAGPIE_PYTHON": sys.executable,
            "MINIMAX_DATA_DIR": str(self.data),
        }
        return subprocess.run(["/bin/bash", str(script)], env=environ,
                              capture_output=True, text=True, timeout=60)

    def seed(self, text):
        self.config.write_text(text, encoding="utf-8")

    def assert_refused(self, text=None, mode="write", message=None, raw=None):
        if raw is not None:
            self.config.write_bytes(raw)
        else:
            self.seed(text)
        before = self.config.read_bytes()
        result = self.run_editor(mode)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        if message:
            self.assertIn(message, result.stdout)
        self.assertEqual(self.config.read_bytes(), before)

    def test_the_editor_sets_the_four_advisor_scalars(self):
        self.seed(self.ENTRY + "provider:\n  minimax:\n    apiKey: device-owned\n")
        result = self.run_editor()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "changed")
        text = self.config.read_text(encoding="utf-8")
        self.assertIn("advisor:\n  enabled: true\n  mode: tool\n", text)
        self.assertIn("defaultAdvisor:\n  enabled: true\n"
                      "  model: custom_provider:magpie/group~advisor\n", text)
        # Magpie's entry and the device's own provider block are untouched.
        self.assertIn(self.ENTRY, text)
        self.assertIn("provider:\n  minimax:\n    apiKey: device-owned\n", text)

    def test_the_editor_keeps_the_device_keys_comments_and_order(self):
        device = (
            "# the device's own configuration\n"
            "provider:\n"
            "  minimax:\n"
            "    apiKey: device-owned\n"
            "beta:\n"
            "  advisor: false\n"
            "advisor:\n"
            "  reviewEverySteps: 4\n"
            "\n"
            "defaultAdvisor:\n"
            "  thinking:\n"
            "    effort: high\n"
            "  contextWindow: 200000\n"
            "# the end\n")
        self.seed(device + self.ENTRY)
        result = self.run_editor()
        self.assertEqual(result.returncode, 0, result.stderr)
        text = self.config.read_text(encoding="utf-8")
        self.assertIn("# the device's own configuration\n", text)
        self.assertIn("beta:\n  advisor: false\n", text)
        # The owned scalars join their block at the end, keeping the keys the
        # deployment does not own.
        self.assertIn("advisor:\n  reviewEverySteps: 4\n"
                      "  enabled: true\n  mode: tool\n", text)
        self.assertIn("defaultAdvisor:\n  thinking:\n    effort: high\n"
                      "  contextWindow: 200000\n  enabled: true\n"
                      "  model: custom_provider:magpie/group~advisor\n", text)
        # Order is kept: the comment that closed the file stays after the
        # block it followed, and Magpie's entry stays last.
        self.assertLess(text.index("# the device's own configuration"),
                        text.index("provider:\n"))
        self.assertLess(text.index("provider:\n"), text.index("beta:\n"))
        self.assertLess(text.index("advisor:\n  reviewEverySteps: 4"),
                        text.index("# the end"))
        self.assertLess(text.index("# the end"), text.index("custom_provider:\n"))

    def test_the_editor_appends_a_missing_block_at_the_end(self):
        self.seed(self.ENTRY)
        result = self.run_editor()
        self.assertEqual(result.returncode, 0, result.stderr)
        text = self.config.read_text(encoding="utf-8")
        self.assertTrue(text.endswith(
            "advisor:\n  enabled: true\n  mode: tool\n"
            "\ndefaultAdvisor:\n  enabled: true\n"
            "  model: custom_provider:magpie/group~advisor\n"), text)

    def test_an_inline_comment_on_a_replaced_scalar_survives(self):
        self.seed(self.ENTRY + "advisor:\n  enabled: false  # keep me\n  mode: proactive\n")
        result = self.run_editor()
        self.assertEqual(result.returncode, 0, result.stderr)
        text = self.config.read_text(encoding="utf-8")
        self.assertIn("  enabled: true # keep me\n", text)
        self.assertIn("  mode: tool\n", text)

    def test_the_editor_writes_nothing_when_the_bytes_already_match(self):
        self.seed(self.ENTRY +
                  "advisor:\n  enabled: true\n  mode: tool\n"
                  "defaultAdvisor:\n  enabled: true\n"
                  "  model: custom_provider:magpie/group~advisor\n")
        before = self.config.read_bytes()
        os.utime(self.config, (1000000000, 1000000000))
        result = self.run_editor()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "unchanged")
        self.assertEqual(self.config.read_bytes(), before)
        self.assertEqual(self.config.stat().st_mtime_ns, 1000000000 * 10 ** 9)

    def test_the_editor_keeps_the_mode_and_leaves_no_temporary_file(self):
        self.seed(self.ENTRY)
        self.config.chmod(0o640)
        (self.data / "sentinel").write_text("device state\n", encoding="utf-8")
        result = self.run_editor()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.config.stat().st_mode & 0o777, 0o640)
        self.assertEqual(sorted(path.name for path in self.data.iterdir()),
                         ["config.yaml", "sentinel"])

    def test_the_plan_accepts_a_missing_file_without_creating_it(self):
        result = self.run_editor("plan")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "changed")
        self.assertFalse(self.config.exists())

    def test_the_editor_refuses_a_missing_file(self):
        result = self.run_editor("write")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("the MiniMax Code configuration is missing", result.stdout)
        self.assertFalse(self.config.exists())

    def test_the_editor_refuses_a_symlink(self):
        target = self.root / "device.yaml"
        target.write_text(self.ENTRY, encoding="utf-8")
        self.config.symlink_to(target)
        result = self.run_editor()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("is not a regular file", result.stdout)
        self.assertEqual(target.read_text(encoding="utf-8"), self.ENTRY)
        self.assertTrue(self.config.is_symlink())

    def test_the_editor_refuses_a_directory(self):
        self.config.mkdir()
        result = self.run_editor()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("is not a regular file", result.stdout)

    def test_the_editor_refuses_a_file_that_is_not_utf8(self):
        self.assert_refused(raw=b"advisor:\n  mode: \xff\n", message="is not UTF-8")

    def test_the_editor_refuses_a_duplicate_managed_block(self):
        self.assert_refused(
            self.ENTRY + "advisor:\n  enabled: true\nadvisor:\n  mode: tool\n",
            message="the advisor block appears more than once")

    def test_the_editor_refuses_a_duplicate_owned_scalar(self):
        self.assert_refused(
            self.ENTRY + "advisor:\n  enabled: true\n  enabled: false\n",
            message="advisor.enabled appears more than once")

    def test_the_editor_refuses_an_inline_block(self):
        for inline in ("advisor: {}\n", "advisor: null\n", "defaultAdvisor: []\n"):
            with self.subTest(inline=inline):
                self.assert_refused(self.ENTRY + inline,
                                    message="carries an inline value")

    def test_the_editor_refuses_a_block_scalar(self):
        self.assert_refused(
            self.ENTRY + "advisor:\n  mode: |\n    proactive\n",
            message="advisor.mode carries a block scalar")

    def test_the_plan_refuses_a_shape_the_write_would_refuse(self):
        self.assert_refused(self.ENTRY + "advisor: {}\n", mode="plan",
                            message="carries an inline value")

    def test_the_editor_refuses_a_missing_advisor_route(self):
        entry = self.ENTRY.replace(
            "      group~advisor:\n        enabled: true\n", "")
        self.assert_refused(entry,
                            message="does not list the advisor model: "
                                    "custom_provider.magpie.models.group~advisor")

    def test_the_editor_refuses_a_disabled_advisor_route(self):
        entry = self.ENTRY.replace(
            "      group~advisor:\n        enabled: true\n",
            "      group~advisor:\n        enabled: false\n")
        self.assert_refused(entry,
                            message="does not list the advisor model: "
                                    "custom_provider.magpie.models.group~advisor")

    def test_a_quoted_model_key_still_names_the_advisor_route(self):
        entry = self.ENTRY.replace(
            "      group~advisor:\n", "      \"group~advisor\":\n")
        self.seed(entry)
        result = self.run_editor()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("advisor:\n  enabled: true\n  mode: tool\n",
                      self.config.read_text(encoding="utf-8"))

    def test_the_route_probe_reports_present_absent_and_disabled(self):
        self.seed(self.ENTRY)
        result = self.run_editor("route")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "present")
        self.seed(self.ENTRY.replace("      group~advisor:\n        enabled: true\n", ""))
        self.assertEqual(self.run_editor("route").stdout.strip(), "absent")
        self.seed(self.ENTRY.replace("      group~advisor:\n        enabled: true\n",
                                     "      group~advisor:\n        enabled: false\n"))
        self.assertEqual(self.run_editor("route").stdout.strip(), "disabled")
        self.config.unlink()
        self.assertEqual(self.run_editor("route").stdout.strip(), "absent")

    def test_the_status_answer_names_only_the_drifted_key_paths(self):
        self.seed(self.ENTRY +
                  "advisor:\n  enabled: true\n  mode: tool\n"
                  "defaultAdvisor:\n  enabled: true\n"
                  "  model: custom_provider:magpie/group~advisor\n")
        result = self.run_editor("status")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "on")
        self.seed(self.ENTRY.replace("      group~advisor:\n        enabled: true\n", "") +
                  "advisor:\n  enabled: true\n  mode: proactive\n"
                  "defaultAdvisor:\n  enabled: true\n"
                  "  model: custom_provider:magpie/group~workhorse\n")
        result = self.run_editor("status")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(),
                         "drift|advisor.mode,defaultAdvisor.model,"
                         "custom_provider.magpie.models.group~advisor")
        self.assertNotIn("group~workhorse", result.stdout)

    def test_the_status_answer_is_unreadable_for_a_shape_the_editor_refuses(self):
        self.seed(self.ENTRY + "advisor: {}\n")
        result = self.run_editor("status")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "unreadable")

    def test_the_default_model_is_reported_unquoted(self):
        self.seed(self.ENTRY.replace(
            "defaultModel: custom_provider:magpie/group~workhorse",
            "defaultModel: \"custom_provider:magpie/group~workhorse\""))
        result = self.run_editor("default-model")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(),
                         "value|custom_provider:magpie/group~workhorse")


class MagpieApplyHarness:
    """Shared apply/command fixtures. Not a TestCase: subclasses that mix
    this in inherit the fake gateway and runners, not each other's cases."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="dotfiles-magpie-apply-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.home = self.root / "home"
        self.home.mkdir()
        # The engine stages its temporary files through mktemp, so the tests
        # give it a temporary directory of their own instead of the system's.
        self.tmp = self.root / "tmp"
        self.tmp.mkdir()
        self.tools = self.root / "tools"
        self.tools.mkdir()
        self.fake = self.tools / "magpie"
        self.fake.write_text(FAKE_MAGPIE, encoding="utf-8")
        self.fake.chmod(0o755)
        # The guard compares the parsed content of the device's Codex
        # configuration, and it needs a python3 with the standard library's
        # tomllib module to parse it. The system python3 of this host is
        # older than 3.11, so the interpreter of this run stands in for the
        # managed one and the comparison is exercised the way a device
        # exercises it.
        (self.tools / "python3").symlink_to(sys.executable)
        curl = self.tools / "curl"
        curl.write_text(
            "#!/bin/sh\nallowed=0\n"
            "for arg do\n"
            "  case \"$arg\" in\n"
            "    \"${FAKE_MAGPIE_GATEWAY:-not-set}\"/*) allowed=1 ;;\n"
            "    http://*|https://*) printf 'unexpected URL in synthetic test\\n' >&2; exit 98 ;;\n"
            "  esac\n"
            "done\n"
            "[ \"$allowed\" = 1 ] || exit 98\n"
            "exec /usr/bin/curl \"$@\"\n", encoding="utf-8")
        curl.chmod(0o755)
        self.catalog = self.root / "catalog"
        self.catalog.mkdir()
        for name in CATALOGS:
            shutil.copy2(CATALOG / name, self.catalog / name)
        self.state = self.home / ".fake-magpie"
        self.chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        self.native_cli = self.tools / "magpie-native"
        self.native_cli.write_text(
            "#!/bin/sh\n"
            "case \"$1\" in\n"
            "  --version) echo 'magpie 0.1.4404' ;;\n"
            "  *) exit 0 ;;\n"
            "esac\n", encoding="utf-8")
        self.native_cli.chmod(0o755)
        # The installer verifies cached CLI bytes against the release catalog
        # before it executes them, so the fixture's release catalog carries the
        # synthetic CLI's own digest for both native Linux targets. This keeps
        # the fake apply paths off the network without weakening that check.
        digest = hashlib.sha256(self.native_cli.read_bytes()).hexdigest()
        self.native_release_catalog = self.root / "native-releases.tsv"
        self.native_release_catalog.write_text(
            "magpie|0.1.4404|linux-amd64|https://example.invalid/magpie-cli-linux-amd64|"
            + digest + "\n"
            "magpie|0.1.4404|linux-arm64|https://example.invalid/magpie-cli-linux-arm64|"
            + digest + "\n"
            "magpie|0.1.4404|macos-amd64|https://example.invalid/magpie-cli-darwin-amd64|"
            + digest + "\n"
            "magpie|0.1.4404|macos-arm64|https://example.invalid/magpie-cli-darwin-arm64|"
            + digest + "\n",
            encoding="utf-8")
        self.server = self.gateway()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def gateway(self):
        """A gateway that serves the canned model list on loopback."""

        class Handler(http.server.BaseHTTPRequestHandler):
            def reply(self, code, payload):
                body = json.dumps(payload).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                models = self.server.models
                if self.server.provider_state is not None:
                    path = self.server.provider_state / "providers.json"
                    providers = json.loads(path.read_text()) if path.exists() else []
                    models = [model for model in models if model.split("/", 1)[0] in providers]
                self.reply(200, {"object": "list",
                                 "data": [{"id": model} for model in models]})

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                request = json.loads(self.rfile.read(length) or b"{}")
                self.server.completions.append(request.get("model"))
                self.server.last_request = request
                if self.server.reject_completions:
                    self.reply(500, {"error": {"message": "the provider echoed a private-fixture-value"}})
                    return
                self.reply(200, {"choices": [{"message": {"role": "assistant",
                                                          "content": "pong"}}]})

            def log_message(self, *arguments):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.completions = []
        server.models = list(MODELS)
        server.provider_state = None
        server.reject_completions = False
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server

    def seed_home(self, credentials=True):
        """A device with the client files Magpie may touch."""
        # Key-based providers are already provisioned in Magpie; codex uses
        # the credential-free account path and can still be added by apply.
        self.state.mkdir(parents=True, exist_ok=True)
        providers = self.state / "providers.json"
        if not providers.exists():
            providers.write_text(json.dumps(["zed", "opencode-go", "kimi-code-cn", "minimax-cn", "openai"]), encoding="utf-8")
        (self.home / ".codex").mkdir(parents=True, exist_ok=True)
        (self.home / ".codex/config.toml").write_text('model = "gpt-6-luna"\n', encoding="utf-8")
        # The payload copier's workhorse definition, as a wired device
        # carries it; the magpie apply never writes it.
        agents = self.home / ".codex/agents"
        agents.mkdir(parents=True, exist_ok=True)
        workhorse = agents / "workhorse.toml"
        if not workhorse.exists():
            workhorse.write_text('name = "workhorse"\nmodel = "group/workhorse"\n',
                                  encoding="utf-8")
        (self.home / ".claude").mkdir(parents=True, exist_ok=True)
        if not (self.home / ".claude/settings.json").exists():
            (self.home / ".claude/settings.json").write_text('{"model":"opus"}\n', encoding="utf-8")
        (self.home / ".pi/agent").mkdir(parents=True, exist_ok=True)
        (self.home / ".pi/agent/settings.json").write_text('{"defaultProvider":"x"}\n', encoding="utf-8")
        (self.home / ".dsh/profiles/default").mkdir(parents=True, exist_ok=True)
        (self.home / ".dsh/profiles/default/cordis.patch.yml").write_text(
            '- id: llm-deepseek\n  name: "official"\n', encoding="utf-8")
        if not credentials:
            return
        store = self.home / ".config/dotfiles"
        store.mkdir(parents=True, exist_ok=True)
        (store / "magpie.env").write_text(
            "KIMI_CODE_CN_API_KEY=sk-fixture-kimi\nOPENAI_API_KEY=sk-fixture-openai\n", encoding="utf-8")
        (store / "magpie.env").chmod(0o600)
        (self.home / ".local/share/opencode").mkdir(parents=True, exist_ok=True)
        (self.home / ".local/share/opencode/auth.json").write_text(
            json.dumps({"opencode-go": {"key": "sk-fixture-opencode"}}), encoding="utf-8")
        (self.home / ".pi/agent/auth.json").write_text(
            json.dumps({"minimax-cn": {"key": "sk-fixture-minimax"}}), encoding="utf-8")

    def provision(self, presets):
        """Record the providers Magpie already knows on a headless host."""
        self.state.mkdir(parents=True, exist_ok=True)
        (self.state / "providers.json").write_text(json.dumps(list(presets)), encoding="utf-8")

    def healthy_client_wiring(self):
        """The client files a device carries once the gateway wired them.

        The status reads the live files, so a healthy fixture has to hold the
        real wiring: Claude's gateway endpoint, the conductor work tiers, the
        Terra background aliases and classifier, its advisor route, Pi's
        default provider, model and thinking level, and the model file Magpie
        generates for Pi. DSH's live compaction field holds the workhorse
        route. The subagent model is
        absent: subagents inherit their parent natively and a device-owned
        override is not deployment drift.
        """
        claude = self.home / ".claude/settings.json"
        claude.parent.mkdir(parents=True, exist_ok=True)
        claude.write_text(json.dumps({
            "env": {
                "ANTHROPIC_AUTH_TOKEN": "magpie",
                "ANTHROPIC_BASE_URL": "http://127.0.0.1:3425",
                "ANTHROPIC_DEFAULT_FABLE_MODEL": "group/workhorse",
                "ANTHROPIC_DEFAULT_HAIKU_MODEL": "group/workhorse",
                "ANTHROPIC_DEFAULT_OPUS_MODEL": "group/workhorse",
                "ANTHROPIC_DEFAULT_SONNET_MODEL": "group/workhorse",
                "ANTHROPIC_SMALL_FAST_MODEL": "group/workhorse",
                "CLAUDE_CODE_AUTO_MODE_MODEL": "group/workhorse",
                "CLAUDE_CODE_EFFORT_LEVEL": "max",
                "CLAUDE_CODE_ENABLE_EXPERIMENTAL_ADVISOR_TOOL": "1",
            },
            "model": "opus",
            "advisorModel": "group/advisor[1m]",
        }, indent=2) + "\n", encoding="utf-8")
        pi = self.home / ".pi/agent/settings.json"
        pi.parent.mkdir(parents=True, exist_ok=True)
        pi.write_text(json.dumps({
            "defaultProvider": "magpie",
            "defaultModel": "group/workhorse",
            "defaultThinkingLevel": "max",
            "modelThinkingLevels": {"magpie/group/workhorse": "max"},
        }, indent=2) + "\n", encoding="utf-8")
        models = self.home / ".pi/agent/models.json"
        models.write_text(json.dumps({"providers": [{"id": "magpie", "name": "Magpie"}]}),
                          encoding="utf-8")
        minimax = self.home / ".minimax/config.yaml"
        minimax.parent.mkdir(parents=True, exist_ok=True)
        minimax.write_text(
            "provider:\n"
            "  minimax:\n"
            "    apiKey: device-owned-official-key\n"
            "custom_provider:\n"
            "  magpie:\n"
            "    api: anthropic-messages\n"
            "    options:\n"
            "      baseURL: http://127.0.0.1:3425\n"
            "      apiKey: magpie\n"
            "    models:\n"
            "      group~workhorse:\n"
            "        enabled: true\n"
            "      group~advisor:\n"
            "        enabled: true\n"
            "defaultModel: custom_provider:magpie/group~workhorse\n"
            "advisor:\n"
            "  reviewEverySteps: 10\n"
            "  enabled: true\n"
            "  mode: tool\n"
            "defaultAdvisor:\n"
            "  enabled: true\n"
            "  model: custom_provider:magpie/group~advisor\n", encoding="utf-8")
        minimax.chmod(0o600)
        profile = self.home / ".codex/magpie.config.toml"
        profile.write_text('model_provider = "magpie"\nmodel = "group/advisor"\n'
                           'model_catalog_json = "magpie-models.json"\n'
                           '[model_providers.magpie]\nbase_url = "http://127.0.0.1:3425/v1"\n'
                           'experimental_bearer_token = "fixture-not-a-real-credential"\n', encoding="utf-8")
        profile.chmod(0o600)
        (self.home / ".codex/magpie-models.json").write_text('{"models":[]}\n', encoding="utf-8")
        # The Magpie-owned agents report their live route through the CLI, so
        # a healthy fixture seeds the same answers a wired device gives.
        self.state.mkdir(parents=True, exist_ok=True)
        (self.state / "efforts.json").write_text(
            json.dumps({agent: "max" for agent in ("codex", "opencode", "dsh")}), encoding="utf-8")
        (self.state / "dsh.json").write_text(json.dumps({"model": "group/workhorse"}), encoding="utf-8")
        (self.state / "minimax-code.json").write_text(
            json.dumps({"value": "magpie/group/workhorse"}), encoding="utf-8")
        (self.state / "opencode.json").write_text(
            json.dumps({"model": "magpie/group/advisor", "small": ""}), encoding="utf-8")
        opencode = self.home / ".config/opencode/opencode.jsonc"
        opencode.parent.mkdir(parents=True, exist_ok=True)
        opencode.write_text(json.dumps({
            "agent": {"workhorse": {"mode": "subagent", "model": "magpie/group/workhorse"}},
        }, indent=2) + "\n", encoding="utf-8")
        codex_agents = self.home / ".codex/agents"
        codex_agents.mkdir(parents=True, exist_ok=True)
        (codex_agents / "workhorse.toml").write_text(
            'name = "workhorse"\nmodel = "group/workhorse"\n', encoding="utf-8")

    def apply(self, *, credentials=True, environment=None, setup=None, merger=False, premerge=False,
              platform="macos", shell=None):
        """Run the apply engine against the fake gateway.

        The merger flag adds the deployment's client-settings merger, so the
        engine migrates the repo-owned client files the way the deployment
        step does. The platform flag selects the macOS application or the
        native CLI a headless host runs. The shell flag injects lines before
        the engine is sourced, so a test can declare the bootstrap's agent
        selection the way agents.sh does.
        """
        self.seed_home(credentials)
        if setup:
            setup()
        lines = ["export HOME=" + repr(str(self.home))]
        lines += list(shell or [])
        environ = {
            "HOME": str(self.home),
            "PATH": f"{self.tools}:/usr/bin:/bin:/usr/sbin:/sbin",
            "MAGPIE_BIN": str(self.fake),
            "MAGPIE_CATALOG_DIR": str(self.catalog),
            "MAGPIE_PROXY_URL": "http://127.0.0.1:7897",
            "FAKE_MAGPIE_STATE": str(self.state),
            "FAKE_MAGPIE_GATEWAY": "http://127.0.0.1:%d" % self.server.server_address[1],
            "MAGPIE_APP": str(self.fake),
            "DEPLOY_PLATFORM": platform,
            "XDG_STATE_HOME": str(self.home / ".local/state"),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "TMPDIR": str(self.tmp),
        }
        if platform in ("linux", "wsl"):
            # A headless host runs the native CLI. The fixture stands in for
            # the pinned release, so the tests never reach the network. Point
            # at the fixture catalog, whose digest matches the fake CLI bytes;
            # the source catalog assertions below keep reading the real one.
            environ["MAGPIE_CLI_BIN"] = str(self.native_cli)
            environ["MAGPIE_RELEASE_CATALOG"] = str(self.native_release_catalog)
        if merger:
            self.write_chezmoi_config()
            lines += [
                "export DEPLOY_SOURCE=" + repr(str(SOURCE)),
                "export DEPLOY_HOME=$HOME",
                "export DEPLOY_CHEZMOI=" + repr(str(self.chezmoi)),
                "export TMPDIR=" + repr(str(self.home / ".cache/tmp")),
                'fail() { printf \'dotfiles: %s\\n\' "$*" >&2; exit 1; }',
                'source "$DEPLOY_SOURCE/deployment/payload.sh"',
                'source "$DEPLOY_SOURCE/deployment/client-settings.sh"',
            ]
        lines.append("source " + repr(str(ENGINE)))
        if premerge:
            lines += [
                'DEPLOY_MAGPIE_BACKUP_SOURCE=$(magpie_snapshot_clients)',
                'deploy_client_settings',
            ]
        lines.append("magpie_apply")
        script = self.root / "apply.sh"
        script.write_text("\n".join(lines) + "\n", encoding="utf-8")
        environ.update(environment or {})
        return subprocess.run(["/bin/bash", str(script)], env=environ,
                              capture_output=True, text=True, timeout=120)

    def write_chezmoi_config(self):
        """The device's chezmoi config, with the platform the merge reads."""
        config = self.home / ".config/chezmoi/chezmoi.toml"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text('[data]\n    platform = "macos"\n    role = "workstation"\n'
                          '    arch = "aarch64"\n    kimiApiKey = "REPLACE_ME"\n', encoding="utf-8")
        cache = self.home / ".cache/tmp"
        cache.mkdir(parents=True, exist_ok=True)

    def run_command(self, *arguments, environment=None, brief=None):
        command = self.home / ".local/bin/dotfiles-magpie"
        if not command.exists():
            command.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(SOURCE / "dot_local/bin/executable_dotfiles-magpie", command)
            command.chmod(0o755)
            # The test-only shim makes the real command accept this isolated
            # fixture without weakening its production account/platform guard.
            engine_dir = self.home / ".local/share/dotfiles/magpie"
            engine_dir.mkdir(parents=True, exist_ok=True)
            install_engine_shim(engine_dir, name="engine.sh")
            catalogs = self.home / ".config/dotfiles/magpie"
            catalogs.mkdir(parents=True, exist_ok=True)
            for name in CATALOGS:
                shutil.copy2(self.catalog / name, catalogs / name)
        environ = {
            "HOME": str(self.home),
            "PATH": f"{self.tools}:/usr/bin:/bin:/usr/sbin:/sbin",
            "MAGPIE_BIN": str(self.fake),
            "MAGPIE_PROXY_URL": "http://127.0.0.1:7897",
            "FAKE_MAGPIE_STATE": str(self.state),
            "FAKE_MAGPIE_GATEWAY": "http://127.0.0.1:%d" % self.server.server_address[1],
            "MAGPIE_APP": str(self.fake),
            "DEPLOY_PLATFORM": "macos",
            "XDG_STATE_HOME": str(self.home / ".local/state"),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "TMPDIR": str(self.tmp),
        }
        environ.update(environment or {})
        return subprocess.run([str(command), *arguments], env=environ, input=brief,
                              capture_output=True, text=True, timeout=120)

    def commands(self):
        """Every command the fake Magpie recorded."""
        log = self.state / "argv.log"
        if not log.exists():
            return []
        return [line for line in log.read_text(encoding="utf-8").splitlines() if line]

    def state_file(self):
        return self.home / ".local/state/dotfiles/magpie/state.tsv"

    def dsh_compact_value(self):
        """The compaction id the fake gateway holds, empty when unset."""
        path = self.state / "dsh-compact.json"
        return json.loads(path.read_text())["value"] if path.exists() else ""

    def dsh_compact_commands(self):
        return [command for command in self.commands()
                if command.startswith("dsh compact_model")]

    def minimax_config(self, data_dir=None):
        """The client configuration the engine and the fake CLI resolve."""
        base = Path(data_dir) if data_dir else self.home / ".minimax"
        return base / "config.yaml"

    def catalog_entries(self, name):
        entries = {}
        for line in (CATALOG / name).read_text(encoding="utf-8").splitlines():
            if not line or line.startswith("#"):
                continue
            key, value = line.split("|", 1)
            entries[key] = value
        return entries

    def catalog_specs(self):
        """specs.tsv rows as (model, context, reasoning)."""
        specs = []
        for model, value in self.catalog_entries("specs.tsv").items():
            context, _, reasoning = value.partition("|")
            specs.append((model, context, reasoning))
        return specs

    def enabled_provider_presets(self):
        """The provider presets whose providers.tsv enabled switch is yes."""
        enabled = {}
        for line in (CATALOG / "providers.tsv").read_text(encoding="utf-8").splitlines():
            if not line or line.startswith("#"):
                continue
            fields = line.split("|")
            enabled[fields[1]] = fields[4] == "yes"
        return enabled

    def enabled_family_names(self):
        """The gateway families whose providers include an enabled switch."""
        enabled = self.enabled_provider_presets()
        names = set()
        for line in (CATALOG / "families.tsv").read_text(encoding="utf-8").splitlines():
            if not line or line.startswith("#"):
                continue
            fields = line.split("|")
            if any(enabled.get(provider, False) for provider in fields[2].split(",")):
                names.add(fields[0])
        return names

    def effective_picked_entries(self, entries):
        enabled = self.enabled_provider_presets()
        families = self.enabled_family_names()
        ids = {}
        for line in (CATALOG / "families.tsv").read_text(encoding="utf-8").splitlines():
            if not line or line.startswith("#"):
                continue
            fields = line.split("|")
            ids[fields[1]] = fields[0]
        return ",".join(entry for entry in entries.split(",")
                        if entry.startswith(("group/", "auto/"))
                        and (not entry.startswith("auto/") or
                             entry not in ids or ids[entry] in families)
                        or (not entry.startswith(("group/", "auto/")) and
                            enabled.get(entry.split("/", 1)[0], False)))

    def effective_visible_names(self, names):
        enabled = self.enabled_provider_presets()
        disabled = {preset for preset, active in enabled.items() if not active}
        families = self.enabled_family_names()
        inactive_families = set()
        for line in (CATALOG / "families.tsv").read_text(encoding="utf-8").splitlines():
            if not line or line.startswith("#"):
                continue
            fields = line.split("|")
            if fields[0] not in families:
                inactive_families.add(fields[0])
        return ",".join(name for name in names.split(",")
                        if name not in disabled and name not in inactive_families)

    def assert_codex_profile_collision_preserved(self, name, link=False):
        target = self.home / "device-codex-file"
        collision = self.home / ".codex" / name

        def setup():
            target.write_text("device-owned\n", encoding="utf-8")
            if link:
                collision.symlink_to(target)
            else:
                collision.write_text("device-owned\n", encoding="utf-8")
                collision.chmod(0o600)

        result = self.apply(setup=setup)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Codex profile", result.stderr)
        self.assertEqual(target.read_text(encoding="utf-8"), "device-owned\n")
        if not link:
            self.assertEqual(collision.read_text(encoding="utf-8"), "device-owned\n")
        self.assertTrue(collision.is_symlink() if link else not collision.is_symlink())
        self.assertFalse(any(command.startswith((
            "provider add ", "settings set ", "plugin add ", "group add ",
            "visible claude ", "pi ", "dsh ", "codex ")) for command in self.commands()),
            self.commands())
        self.assertFalse(self.state_file().exists())
        status = self.run_command("status")
        self.assertNotEqual(status.returncode, 0)
        self.assertIn("wiring|codex|blocked", status.stdout)
        self.assertIn("symlink" if link else "unrecorded Codex profile", status.stdout)
        self.assertEqual(target.read_text(encoding="utf-8"), "device-owned\n")






























































    def write_catalog(self, name, text):
        (self.catalog / name).write_text(text, encoding="utf-8")

    def read_catalog(self, name):
        return (self.catalog / name).read_text(encoding="utf-8")









































































    def claude_settings(self):
        return json.loads((self.home / ".claude/settings.json").read_text(encoding="utf-8"))

    def rewrite_catalog(self, name, old, new):
        path = self.catalog / name
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new), encoding="utf-8")













class MagpieApplyTests(MagpieApplyHarness, unittest.TestCase):
    """The apply engine drives the gateway through a fake Magpie CLI."""

    def test_an_existing_device_codex_profile_is_not_adopted_or_overwritten(self):
        self.assert_codex_profile_collision_preserved("magpie.config.toml")
    def test_an_existing_device_codex_catalog_is_not_adopted_or_overwritten(self):
        self.assert_codex_profile_collision_preserved("magpie-models.json")
    def test_a_linked_codex_profile_is_refused_without_touching_its_target(self):
        self.assert_codex_profile_collision_preserved("magpie.config.toml", link=True)
    def test_a_linked_codex_home_is_refused_without_writing_through_the_link(self):
        target = self.home / "device-codex"
        target.mkdir()
        (target / "config.toml").write_text('model = "chatgpt-native"\n', encoding="utf-8")
        codex = self.home / ".codex"

        def setup():
            shutil.rmtree(codex)
            codex.symlink_to(target)

        result = self.apply(setup=setup)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Codex home is a symlink", result.stderr)
        self.assertEqual((target / "config.toml").read_text(encoding="utf-8"),
                         'model = "chatgpt-native"\n')
        self.assertEqual(sorted(path.name for path in target.iterdir()), ["config.toml"])
        self.assertFalse(any(command.startswith((
            "provider add ", "settings set ", "plugin add ", "group add ",
            "visible ", "pi ", "dsh ", "codex ")) for command in self.commands()),
            self.commands())
        self.assertFalse(self.state_file().exists())
    def test_a_hard_linked_codex_profile_is_refused_and_its_other_name_is_preserved(self):
        alias = self.home / "device-profile.toml"
        profile = self.home / ".codex/magpie.config.toml"

        def setup():
            alias.write_text('model = "device-model"\n', encoding="utf-8")
            os.link(alias, profile)

        result = self.apply(setup=setup)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("other names", result.stderr)
        self.assertEqual(alias.read_text(encoding="utf-8"), 'model = "device-model"\n')
        self.assertEqual(profile.read_text(encoding="utf-8"), 'model = "device-model"\n')
        self.assertFalse(any(command.startswith((
            "provider add ", "settings set ", "plugin add ", "group add ",
            "visible ", "pi ", "dsh ", "codex ")) for command in self.commands()),
            self.commands())
        self.assertFalse(self.state_file().exists())
    def test_a_hard_linked_codex_catalog_is_refused_and_its_other_name_is_preserved(self):
        alias = self.home / "device-models.json"
        catalog = self.home / ".codex/magpie-models.json"

        def setup():
            alias.write_text('{"device":true}\n', encoding="utf-8")
            os.link(alias, catalog)

        result = self.apply(setup=setup)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("other names", result.stderr)
        self.assertEqual(alias.read_text(encoding="utf-8"), '{"device":true}\n')
        self.assertEqual(catalog.read_text(encoding="utf-8"), '{"device":true}\n')
        self.assertFalse(self.state_file().exists())
    def test_a_recorded_codex_profile_with_another_name_is_refused_and_kept(self):
        self.assertEqual(self.apply().returncode, 0)
        profile = self.home / ".codex/magpie.config.toml"
        alias = self.home / "device-profile.toml"
        os.link(profile, alias)
        status = self.run_command("status")
        self.assertNotEqual(status.returncode, 0)
        self.assertIn("wiring|codex|blocked (the Codex profile path has other names", status.stdout)
        alias.write_text('model = "device-model"\n', encoding="utf-8")
        commands = len(self.commands())

        result = self.apply()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("other names", result.stderr)
        self.assertEqual(alias.read_text(encoding="utf-8"), 'model = "device-model"\n')
        self.assertEqual(profile.read_text(encoding="utf-8"), 'model = "device-model"\n')
        self.assertFalse(any(command.startswith(("codex ", "provider add ", "group add "))
                             for command in self.commands()[commands:]), self.commands()[commands:])
    def test_a_fresh_codex_home_is_created_privately(self):
        def setup():
            shutil.rmtree(self.home / ".codex")

        result = self.apply(setup=setup)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        home = self.home / ".codex"
        self.assertTrue(home.is_dir())
        self.assertEqual(home.stat().st_mode & 0o777, 0o700)
        profile = home / "magpie.config.toml"
        self.assertTrue(profile.is_file())
        self.assertEqual(profile.stat().st_mode & 0o777, 0o600)
        self.assertTrue((home / "magpie-models.json").is_file())
        # The base configuration and authentication stay device-owned: the
        # deployment never creates them.
        self.assertFalse((home / "config.toml").exists())
        self.assertFalse((home / "auth.json").exists())
    def test_a_codex_home_that_is_a_file_is_refused(self):
        codex = self.home / ".codex"

        def setup():
            shutil.rmtree(codex)
            codex.write_text("not a directory\n", encoding="utf-8")

        result = self.apply(setup=setup)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Codex home is not a directory", result.stderr)
        self.assertEqual(codex.read_text(encoding="utf-8"), "not a directory\n")
        self.assertFalse(self.state_file().exists())
    def test_a_connected_ordinary_codex_integration_stops_the_apply_before_the_gateway_changes(self):
        def setup():
            (self.home / ".codex/config.toml").write_text(
                'model = "magpie/openai/gpt-6.1-sol"\nmodel_provider = "magpie"\n',
                encoding="utf-8")

        result = self.apply(setup=setup)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ordinary Codex integration is connected", result.stderr)
        # The scope getter is read-only and the last command: nothing was
        # changed, and the ordinary integration was neither disconnected nor
        # retagged.
        self.assertEqual(self.commands()[-1], "codex scope")
        self.assertFalse(any(command.startswith((
            "provider add ", "settings set ", "plugin add ", "group add ",
            "visible ", "pi ", "dsh ", "codex group")) for command in self.commands()),
            self.commands())
        self.assertEqual((self.home / ".codex/config.toml").read_text(encoding="utf-8"),
                         'model = "magpie/openai/gpt-6.1-sol"\nmodel_provider = "magpie"\n')
        self.assertFalse(self.state_file().exists())
    def test_a_refused_codex_scope_stops_the_apply_before_the_gateway_changes(self):
        result = self.apply(environment={"FAKE_MAGPIE_FAIL_CODEX_SCOPE": "1"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cannot select the separate Codex profile", result.stderr)
        # The claim that the ordinary integration was left alone is backed by
        # the hashes the preflight compared, not by the failed command.
        self.assertIn("the Codex configuration and authentication are unchanged", result.stderr)
        self.assertFalse(any(command.startswith((
            "provider add ", "settings set ", "plugin add ", "group add ",
            "visible ", "pi ", "dsh ", "codex group")) for command in self.commands()),
            self.commands())
        self.assertFalse(self.state_file().exists())
    def test_an_unreadable_codex_scope_stops_the_apply_before_the_gateway_changes(self):
        result = self.apply(environment={"FAKE_MAGPIE_CODEX_SCOPE_OUTPUT": "Codex applies to maybe"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cannot read the Codex scope", result.stderr)
        self.assertFalse(any(command.startswith((
            "provider add ", "settings set ", "plugin add ", "group add ",
            "visible ", "pi ", "dsh ")) for command in self.commands()), self.commands())
        self.assertFalse(self.state_file().exists())
    def test_a_failed_codex_scope_getter_stops_the_apply_before_the_gateway_changes(self):
        # A CLI whose read-only scope getter prints a valid answer and then
        # fails: the answer is not evidence of a scope, so the apply stops
        # before the gateway changes.
        wrapper = self.tools / "magpie-broken-scope"
        wrapper.write_text(
            "#!/bin/sh\n"
            "if [ \"$1\" = codex ] && [ \"$2\" = scope ] && [ \"$#\" -eq 2 ]; then\n"
            "  printf 'Codex applies to profile\\n'\n"
            "  exit 44\n"
            "fi\n"
            "exec '" + str(self.fake) + "' \"$@\"\n", encoding="utf-8")
        wrapper.chmod(0o755)
        result = self.apply(environment={"MAGPIE_BIN": str(wrapper)})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cannot read the Codex scope", result.stderr)
        self.assertFalse(any(command.startswith((
            "provider add ", "settings set ", "plugin add ", "group add ",
            "visible ", "pi ", "dsh ", "codex ")) for command in self.commands()), self.commands())
        self.assertFalse(self.state_file().exists())
    def test_a_codex_scope_setter_that_changes_the_base_configuration_is_reported(self):
        result = self.apply(environment={"FAKE_MAGPIE_TOUCH_CODEX_ON_SCOPE_SET": "1",
                                         "FAKE_MAGPIE_FAIL_CODEX_SCOPE": "1"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("the Codex configuration changed while selecting its profile", result.stderr)
        self.assertNotIn("the Codex configuration and authentication are unchanged", result.stderr)
        self.assertFalse(any(command.startswith((
            "provider add ", "settings set ", "plugin add ", "group add ",
            "visible ", "pi ", "dsh ", "codex group")) for command in self.commands()), self.commands())
        self.assertFalse(self.state_file().exists())
    def test_a_codex_scope_setter_that_changes_the_authentication_is_reported(self):
        result = self.apply(environment={"FAKE_MAGPIE_TOUCH_CODEX_AUTH_ON_SCOPE_SET": "1",
                                         "FAKE_MAGPIE_FAIL_CODEX_SCOPE": "1"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("the Codex authentication changed while selecting its profile", result.stderr)
        self.assertNotIn("the Codex configuration and authentication are unchanged", result.stderr)
        self.assertFalse(any(command.startswith((
            "provider add ", "settings set ", "plugin add ", "group add ",
            "visible ", "pi ", "dsh ", "codex group")) for command in self.commands()), self.commands())
        self.assertFalse(self.state_file().exists())
    def test_a_codex_profile_with_an_unreadable_link_count_is_refused_before_any_change(self):
        self.assertEqual(self.apply().returncode, 0)
        profile = self.home / ".codex/magpie.config.toml"
        alias = self.home / "device-profile.toml"
        profile.write_text(profile.read_text(encoding="utf-8").replace(
            'model = "group/advisor"', 'model = "group/chatgpt"'), encoding="utf-8")
        alias.write_text(profile.read_text(encoding="utf-8"), encoding="utf-8")
        profile.unlink()
        os.link(alias, profile)
        before = alias.read_bytes()
        state = self.state_file().read_text(encoding="utf-8")
        # A stat that cannot answer leaves the link count unknown: an unknown
        # count is never one link.
        broken = self.tools / "stat"
        broken.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        broken.chmod(0o755)
        commands = len(self.commands())
        result = self.apply()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("link count", result.stderr)
        self.assertEqual(alias.read_bytes(), before)
        self.assertFalse(any(command.startswith(("codex ", "provider add ", "group add "))
                             for command in self.commands()[commands:]), self.commands()[commands:])
        # The refused apply recorded nothing new.
        self.assertEqual(self.state_file().read_text(encoding="utf-8"), state)
    def test_a_malformed_recorded_codex_profile_is_preserved_and_reported(self):
        self.assertEqual(self.apply().returncode, 0)
        profile = self.home / ".codex/magpie.config.toml"
        profile.write_text("device-owned-bytes\n", encoding="utf-8")
        profile.chmod(0o600)
        state = self.state_file().read_text(encoding="utf-8")

        result = self.apply()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cannot wire the Codex profile", result.stderr)
        self.assertIn("cannot be read and is preserved", result.stderr)
        self.assertEqual(profile.read_text(encoding="utf-8"), "device-owned-bytes\n")
        # The failed apply recorded nothing new.
        self.assertEqual(self.state_file().read_text(encoding="utf-8"), state)
    def test_the_codex_profile_preserves_base_config_auth_and_credentials(self):
        base = self.home / ".codex/config.toml"
        auth = self.home / ".codex/auth.json"

        def setup():
            base.write_text('model = "gpt-6.3-astra"\nmodel_provider = "openai"\n'
                            'forced_login_method = "chatgpt"\n', encoding="utf-8")
            auth.write_text('{"tokens":{"access_token":"fixture-not-a-real-credential"}}\n', encoding="utf-8")
            auth.chmod(0o600)

        result = self.apply(setup=setup)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(base.read_text(encoding="utf-8"),
                         'model = "gpt-6.3-astra"\nmodel_provider = "openai"\n'
                         'forced_login_method = "chatgpt"\n')
        self.assertEqual(auth.read_text(encoding="utf-8"),
                         '{"tokens":{"access_token":"fixture-not-a-real-credential"}}\n')
        commands = self.commands()
        self.assertIn("codex scope profile", commands)
        self.assertIn("codex group/advisor", commands)
        self.assertLess(commands.index("codex scope profile"),
                        commands.index("codex group/advisor"))
        profile = self.home / ".codex/magpie.config.toml"
        self.assertEqual(profile.stat().st_mode & 0o777, 0o600)
        self.assertIn('model = "group/advisor"', profile.read_text(encoding="utf-8"))
        self.assertTrue((self.home / ".codex/magpie-models.json").is_file())
        backups = list((self.home / ".local/state/dotfiles/magpie/backups").iterdir())
        self.assertEqual(len(backups), 1)
        self.assertEqual((backups[0] / ".codex/config.toml").read_bytes(), base.read_bytes())
        self.assertEqual((backups[0] / ".codex/auth.json").read_bytes(), auth.read_bytes())
        self.assertEqual((backups[0] / ".codex/auth.json").stat().st_mode & 0o777, 0o600)

        profile_mtime = profile.stat().st_mtime_ns
        result = self.apply(setup=setup)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        commands = self.commands()
        self.assertEqual(commands.count("codex scope profile"), 1)
        self.assertEqual(commands.count("codex group/advisor"), 1)
        self.assertEqual(profile.stat().st_mtime_ns, profile_mtime)
    def test_a_codex_auth_change_aborts_and_keeps_its_backup(self):
        auth = self.home / ".codex/auth.json"

        def setup():
            auth.write_text('{"tokens":{"access_token":"fixture-original"}}\n', encoding="utf-8")
            auth.chmod(0o600)

        result = self.apply(setup=setup, environment={"FAKE_MAGPIE_TOUCH_CODEX_AUTH": "1"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Codex authentication changed", result.stderr)
        backups = list((self.home / ".local/state/dotfiles/magpie/backups").iterdir())
        self.assertEqual(len(backups), 1)
        self.assertEqual((backups[0] / ".codex/auth.json").read_text(encoding="utf-8"),
                         '{"tokens":{"access_token":"fixture-original"}}\n')
        self.assertFalse(self.state_file().exists())
    def test_a_codex_configuration_rewritten_in_another_layout_is_not_a_change(self):
        # The shape of the incident: Codex rewrote its own marketplace entry
        # into its own layout. The parsed configuration is the same
        # configuration, so the apply succeeds and the guard reports no
        # change.
        if not HAS_TOMLLIB:
            self.skipTest("the content digest needs a python3 with the standard library's tomllib")
        config = self.home / ".codex/config.toml"
        seeded = ('[marketplaces.openai-bundled]\nsource_type = "local"\n'
                  'source = "/tmp/openai-bundled"\n'
                  '[marketplaces.openai-primary-runtime]\nsource_type = "local"\n'
                  'source = "/tmp/openai-primary-runtime"\n')

        def setup():
            config.write_text(seeded, encoding="utf-8")

        result = self.apply(setup=setup, environment={"FAKE_MAGPIE_RESERIALIZE_CODEX": "1"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("the Codex configuration and authentication are unchanged", result.stdout)
        final = config.read_text(encoding="utf-8")
        self.assertNotEqual(final, seeded)
        self.assertEqual(tomllib.loads(final), tomllib.loads(seeded))
    def test_failed_profile_record_still_reports_both_guarded_codex_changes(self):
        result = self.apply(environment={"FAKE_MAGPIE_BREAK_CODEX_PENDING": "1"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("pending record is a symlink", result.stderr)
        self.assertIn("Codex configuration changed during profile wiring", result.stderr)
        self.assertIn("Codex authentication changed during profile wiring", result.stderr)
        self.assertFalse(self.state_file().exists())
    def test_an_interrupted_codex_profile_write_retries_without_adopting_drift(self):
        result = self.apply(environment={"FAKE_MAGPIE_FAIL_CODEX_PROFILE": "1"})
        self.assertNotEqual(result.returncode, 0)
        profile = self.home / ".codex/magpie.config.toml"
        self.assertEqual(profile.stat().st_mode & 0o777, 0o600)
        self.assertFalse(self.state_file().exists())
        self.assertEqual((self.home / ".codex/config.toml").read_text(encoding="utf-8"),
                         'model = "gpt-6-luna"\n')
        status = self.run_command("status")
        self.assertNotEqual(status.returncode, 0)
        self.assertIn("wiring|codex|recoverable", status.stdout)
        self.assertIn("pending fingerprints match", status.stdout)

        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("codex scope profile", self.commands())
        self.assertTrue(self.state_file().is_file())
        self.assertFalse(self.state_file().with_name("codex-profile.pending").exists())
        status = self.run_command("status")
        self.assertIn("wiring|codex|group/advisor", status.stdout)
        self.assertNotIn("wiring|codex|recoverable", status.stdout)
    def test_an_excluded_codex_selection_preserves_profile_and_gateway_lists(self):
        profile = self.home / ".codex/magpie.config.toml"

        def setup():
            profile.write_text("device-owned-profile\n", encoding="utf-8")
            profile.chmod(0o600)
            (self.home / ".codex/magpie-models.json").write_text('{"device":true}\n', encoding="utf-8")
            settings = self.home / ".config/magpie/settings.json"
            settings.parent.mkdir(parents=True, exist_ok=True)
            settings.write_text(json.dumps({"pickedModels": {"codex": ["device/model"]}}), encoding="utf-8")
            (self.state / "visible.json").write_text(json.dumps({"codex": "device-provider"}), encoding="utf-8")

        result = self.apply(shell=["DEPLOY_AGENTS=(claude pi dsh)"], setup=setup)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(profile.read_text(encoding="utf-8"), "device-owned-profile\n")
        settings = json.loads((self.home / ".config/magpie/settings.json").read_text(encoding="utf-8"))
        self.assertEqual(settings["pickedModels"]["codex"], ["device/model"])
        self.assertEqual(json.loads((self.state / "visible.json").read_text(encoding="utf-8"))["codex"],
                         "device-provider")
        self.assertFalse(any(command.startswith(("codex ", "visible codex "))
                             for command in self.commands()), self.commands())
        self.assertIn("selection|codex|excluded", self.state_file().read_text(encoding="utf-8"))
    def test_excluding_then_reselecting_codex_keeps_profile_ownership(self):
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        profile = self.home / ".codex/magpie.config.toml"
        before = profile.read_bytes()

        result = self.apply(shell=["DEPLOY_AGENTS=(claude pi dsh)"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(profile.read_bytes(), before)
        status = self.run_command("status")
        self.assertIn("wiring|codex|excluded", status.stdout)

        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(profile.read_bytes(), before)
        self.assertEqual(self.commands().count("codex group/advisor"), 1)
    def test_reapplication_repairs_codex_profile_drift(self):
        self.assertEqual(self.apply().returncode, 0)
        profile = self.home / ".codex/magpie.config.toml"
        profile.write_text(profile.read_text(encoding="utf-8").replace(
            'model = "group/advisor"', 'model = "group/chatgpt"'))
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('model = "group/advisor"', profile.read_text(encoding="utf-8"))
        self.assertEqual(self.commands().count("codex group/advisor"), 2)
    def test_the_codex_profile_is_private_before_the_writer_runs(self):
        # A profile that a device chmod, a copy, or an older run left at
        # another mode must not receive the gateway credential while another
        # user can read it.
        self.assertEqual(self.apply().returncode, 0)
        profile = self.home / ".codex/magpie.config.toml"
        profile.chmod(0o644)

        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(profile.stat().st_mode & 0o777, 0o600)
        # The writer itself saw the private profile: the repair happened
        # before the write, not after it.
        recorded = json.loads((self.state / "codex-profile-mode.json").read_text())
        self.assertEqual(recorded["mode"], "0o600")
    def test_a_failed_codex_writer_leaves_the_profile_private(self):
        # A failed write must not leave a readable credential behind.
        self.assertEqual(self.apply().returncode, 0)
        profile = self.home / ".codex/magpie.config.toml"
        profile.chmod(0o644)

        result = self.apply(environment={"FAKE_MAGPIE_FAIL_CODEX_PROFILE": "1"})
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(profile.stat().st_mode & 0o777, 0o600)
        recorded = json.loads((self.state / "codex-profile-mode.json").read_text())
        self.assertEqual(recorded["mode"], "0o600")
    def test_interrupted_profile_files_cannot_be_changed_then_adopted(self):
        self.assertNotEqual(self.apply(environment={"FAKE_MAGPIE_FAIL_CODEX_PROFILE": "1"}).returncode, 0)
        profile = self.home / ".codex/magpie.config.toml"
        profile.write_text(profile.read_text(encoding="utf-8") + "\n# device edit\n")
        before = profile.read_bytes()
        status = self.run_command("status")
        self.assertNotEqual(status.returncode, 0)
        self.assertIn("wiring|codex|blocked", status.stdout)
        self.assertIn("do not match their pending record", status.stdout)
        self.assertEqual(profile.read_bytes(), before)
        command_count = len(self.commands())
        result = self.apply()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("pending record", result.stderr)
        self.assertEqual(profile.read_bytes(), before)
        self.assertFalse(any(command.startswith("codex ")
                             for command in self.commands()[command_count:]))
    def test_a_mislabeled_pending_fingerprint_does_not_authorize_retry(self):
        self.assertNotEqual(self.apply(environment={"FAKE_MAGPIE_FAIL_CODEX_PROFILE": "1"}).returncode, 0)
        record = self.state_file().with_name("codex-profile.pending")
        changed = record.read_text(encoding="utf-8").replace("profile|", "unexpected|", 1)
        record.write_text(changed, encoding="utf-8")

        status = self.run_command("status")
        self.assertIn("wiring|codex|blocked", status.stdout)
        result = self.apply()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("pending record", result.stderr)
        self.assertEqual(record.read_text(encoding="utf-8"), changed)
        self.assertFalse(self.state_file().exists())
    def test_the_apply_preserves_existing_providers_and_wires_clients(self):
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        commands = self.commands()
        self.assertIn("provider add codex", commands)
        self.assertEqual([command for command in commands if command.startswith("provider add")],
                         ["provider add codex"])
        self.assertFalse(any("sk-fixture" in command for command in commands))
        self.assertTrue(any(command.startswith("group add advisor models=") for command in commands))
        self.assertEqual([command for command in commands if command == "pi group/workhorse"],
                         ["pi group/workhorse"])
        self.assertEqual([command for command in commands if command == "dsh group/workhorse"],
                         ["dsh group/workhorse"])
        self.assertTrue(self.state_file().is_file())
    def test_the_apply_wires_minimax_code_through_magpie_with_the_prefixed_id(self):
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        commands = self.commands()
        # Magpie's field value for this agent carries the magpie/ prefix. A
        # bare id is read as a model that is not Magpie's, and Magpie then
        # deletes its own entry.
        self.assertIn("minimax-code magpie/group/workhorse", commands)
        self.assertNotIn("minimax-code group/workhorse", commands)
        self.assertIn("minimax-code", commands)
        names = self.effective_visible_names(self.catalog_entries("visible.tsv")["minimax-code"])
        self.assertIn("visible minimax-code " + names, commands)
        picks = self.effective_picked_entries(
            self.catalog_entries("picked.tsv")["minimax-code"]).split(",")
        self.assertIn("group/advisor", picks)
        settings = json.loads((self.home / ".config/magpie/settings.json").read_text())
        self.assertEqual(settings["pickedModels"]["minimax-code"], picks)
        for agent in ("claude", "codex", "pi", "dsh"):
            self.assertIn(agent, settings["pickedModels"])
        config = self.minimax_config().read_text(encoding="utf-8")
        self.assertIn("defaultModel: custom_provider:magpie/group~workhorse", config)
        self.assertIn("group~advisor:", config)
    def test_the_apply_never_passes_a_bare_minimax_code_id(self):
        # The fake mirrors the pinned CLI: a bare id is not a Magpie model, so
        # the entry is deleted and the command fails. Feeding it one proves
        # the fixture would catch that path; the apply that follows proves the
        # engine takes the prefixed one.
        self.seed_home()
        self.state.mkdir(parents=True, exist_ok=True)
        (self.state / "groups.json").write_text(json.dumps({"advisor": "kimi-code-cn/k3.1-pro:max"}))
        environment = {
            "HOME": str(self.home),
            "PATH": f"{self.tools}:/usr/bin:/bin",
            "FAKE_MAGPIE_STATE": str(self.state),
            "FAKE_MAGPIE_GATEWAY": "http://127.0.0.1:%d" % self.server.server_address[1],
        }
        bare = subprocess.run([str(self.fake), "minimax-code", "group/workhorse"],
                              env=environment, capture_output=True, text=True, timeout=60)
        self.assertEqual(bare.returncode, 2, bare.stdout + bare.stderr)
        self.assertNotIn("custom_provider:", self.minimax_config().read_text(encoding="utf-8"))
        self.assertEqual(self.minimax_config().read_text(encoding="utf-8"),
                         "defaultModel: group/workhorse\n")
        # The direct call is not part of the apply's own command record.
        (self.state / "argv.log").unlink()
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("minimax-code magpie/group/workhorse", self.commands())
        self.assertNotIn("minimax-code group/workhorse", self.commands())
    def test_the_apply_writes_the_advisor_keys_and_preserves_the_device_configuration(self):
        device = (
            "# The device's own MiniMax Code configuration.\n"
            "provider:\n"
            "  minimax:\n"
            "    apiKey: device-owned-not-a-secret\n"
            "beta:\n"
            "  advisor: false\n"
            "advisor:\n"
            "  reviewEverySteps: 4\n"
            "\n"
            "defaultAdvisor:\n"
            "  thinking:\n"
            "    effort: high\n"
            "  contextWindow: 200000\n"
            "# The end of the device's own file.\n")

        def setup():
            config = self.minimax_config()
            config.parent.mkdir(parents=True, exist_ok=True)
            config.write_text(device, encoding="utf-8")

        result = self.apply(setup=setup)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        text = self.minimax_config().read_text(encoding="utf-8")
        # Every device line survives in its order; the owned scalars join
        # their blocks. Magpie's entry is generated last.
        self.assertTrue(text.startswith(device.split("advisor:\n")[0]), text)
        self.assertIn("# The end of the device's own file.\n\ncustom_provider:\n", text)
        position = -1
        for line in device.splitlines():
            if not line or line in ("advisor:", "  enabled: true", "  mode: tool",
                                    "defaultAdvisor:"):
                continue
            index = text.find(line + "\n", position + 1)
            self.assertGreater(index, position, line)
            position = index
        self.assertIn("advisor:\n  reviewEverySteps: 4\n"
                      "  enabled: true\n  mode: tool\n", text)
        self.assertIn("defaultAdvisor:\n  thinking:\n    effort: high\n"
                      "  contextWindow: 200000\n  enabled: true\n"
                      "  model: custom_provider:magpie/group~advisor\n", text)
        self.assertIn("beta:\n  advisor: false\n", text)
        self.assertIn("apiKey: device-owned-not-a-secret\n", text)
    def test_the_apply_replaces_the_advisor_scalars_it_owns(self):
        def setup():
            config = self.minimax_config()
            config.parent.mkdir(parents=True, exist_ok=True)
            config.write_text(
                "advisor:\n  enabled: false\n  mode: tool\n  reviewEverySteps: 6\n"
                "defaultAdvisor:\n  enabled: false\n  contextWindow: 100000\n"
                "  model: minimax/MiniMax-M4\n", encoding="utf-8")

        result = self.apply(setup=setup)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        text = self.minimax_config().read_text(encoding="utf-8")
        self.assertIn("advisor:\n  enabled: true\n  mode: tool\n"
                      "  reviewEverySteps: 6\n", text)
        self.assertIn("defaultAdvisor:\n  enabled: true\n  contextWindow: 100000\n"
                      "  model: custom_provider:magpie/group~advisor\n", text)
    def test_a_second_apply_leaves_the_advisor_configuration_alone(self):
        self.assertEqual(self.apply().returncode, 0)
        config = self.minimax_config()
        before = config.read_bytes()
        os.utime(config, (1000000000, 1000000000))
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(config.read_bytes(), before)
        self.assertEqual(config.stat().st_mtime_ns, 1000000000 * 10 ** 9)
        self.assertIn("the MiniMax Code advisor already uses "
                      "custom_provider:magpie/group~advisor", result.stdout)
    def test_an_aliased_minimax_configuration_is_refused_and_left_untouched(self):
        target = self.root / "device-minimax.yaml"
        target.write_text("advisor:\n  enabled: false\n", encoding="utf-8")

        def setup():
            config = self.minimax_config()
            config.parent.mkdir(parents=True, exist_ok=True)
            config.symlink_to(target)

        result = self.apply(setup=setup)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("is not a regular file", result.stderr)
        self.assertEqual(target.read_text(encoding="utf-8"),
                         "advisor:\n  enabled: false\n")
        self.assertTrue(self.minimax_config().is_symlink())
    def test_the_apply_refuses_an_entry_without_the_advisor_route(self):
        result = self.apply(environment={"FAKE_MAGPIE_MINIMAX_SKIP_ADVISOR": "1"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("does not list the advisor model: "
                      "custom_provider.magpie.models.group~advisor", result.stderr)
    def test_the_apply_refuses_a_disabled_advisor_route(self):
        result = self.apply(environment={"FAKE_MAGPIE_MINIMAX_DISABLE_ADVISOR": "1"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("does not list the advisor model: "
                      "custom_provider.magpie.models.group~advisor", result.stderr)
    def test_the_apply_records_the_advisor_route_and_prints_it(self):
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("dotfiles: magpie: the MiniMax Code advisor uses "
                      "custom_provider:magpie/group~advisor", result.stdout)
        self.assertIn("minimax-advisor|group/advisor",
                      self.state_file().read_text(encoding="utf-8"))
    def test_the_advisor_change_backs_up_the_client_configuration(self):
        device = "advisor:\n  enabled: false\n  reviewEverySteps: 4\n"

        def setup():
            config = self.minimax_config()
            config.parent.mkdir(parents=True, exist_ok=True)
            config.write_text(device, encoding="utf-8")
            config.chmod(0o600)

        result = self.apply(setup=setup)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        backups = list((self.home / ".local/state/dotfiles/magpie/backups").iterdir())
        self.assertEqual(len(backups), 1)
        record = backups[0] / "minimax/config.yaml"
        self.assertTrue(record.is_file())
        # The plan reads the file before Magpie's writer touches it, so the
        # backup holds the exact bytes the device had.
        self.assertEqual(record.read_text(encoding="utf-8"), device)
        self.assertEqual(record.stat().st_mode & 0o777, 0o600)
    def test_a_missing_advisor_route_forces_a_rewire(self):
        self.assertEqual(self.apply().returncode, 0)
        config = self.minimax_config()
        config.write_text(config.read_text(encoding="utf-8").replace(
            "      group~advisor:\n        enabled: true\n", ""), encoding="utf-8")
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("the MiniMax Code entry does not list the advisor", result.stdout)
        self.assertEqual([command for command in self.commands()
                          if command == "minimax-code magpie/group/workhorse"],
                         ["minimax-code magpie/group/workhorse"] * 2)
        self.assertIn("group~advisor:", config.read_text(encoding="utf-8"))
    def test_a_missing_minimax_configuration_is_recreated_by_the_wiring(self):
        self.assertEqual(self.apply().returncode, 0)
        config = self.minimax_config()
        config.unlink()
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        text = config.read_text(encoding="utf-8")
        self.assertIn("advisor:\n  enabled: true\n  mode: tool\n", text)
        self.assertIn("model: custom_provider:magpie/group~advisor\n", text)
        self.assertEqual([command for command in self.commands()
                          if command == "minimax-code magpie/group/workhorse"],
                         ["minimax-code magpie/group/workhorse"] * 2)
    def test_an_agent_selection_without_minimax_leaves_the_advisor_alone(self):
        device = "advisor:\n  enabled: false\n  mode: tool\n"

        def setup():
            config = self.minimax_config()
            config.parent.mkdir(parents=True, exist_ok=True)
            config.write_text(device, encoding="utf-8")
            (self.state / "visible.json").write_text(
                json.dumps({"minimax-code": "device-provider"}))
            settings = self.home / ".config/magpie/settings.json"
            settings.parent.mkdir(parents=True, exist_ok=True)
            settings.write_text(json.dumps(
                {"pickedModels": {"minimax-code": ["device/model"]}}))

        result = self.apply(shell=["DEPLOY_AGENTS=(claude pi)"], setup=setup)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.minimax_config().read_text(encoding="utf-8"), device)
        self.assertFalse(any(command.startswith("minimax-code") for command in self.commands()))
        self.assertFalse(any(command.startswith("visible minimax-code")
                             for command in self.commands()))
        settings = json.loads((self.home / ".config/magpie/settings.json").read_text())
        self.assertEqual(settings["pickedModels"]["minimax-code"], ["device/model"])
        self.assertEqual(json.loads((self.state / "visible.json").read_text())["minimax-code"],
                         "device-provider")
        recorded = self.state_file().read_text(encoding="utf-8")
        self.assertIn("selection|minimax-code|excluded", recorded)
        self.assertNotIn("minimax-advisor|", recorded)
        self.assertNotIn("wiring|minimax-code|", recorded)
        # Including the agent again wires it and records the advisor.
        result = self.apply(shell=["DEPLOY_AGENTS=(claude pi minimax)"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("minimax-code magpie/group/workhorse", self.commands())
        recorded = self.state_file().read_text(encoding="utf-8")
        self.assertIn("wiring|minimax-code|group/workhorse", recorded)
        self.assertIn("minimax-advisor|group/advisor", recorded)
        self.assertNotIn("selection|minimax-code|excluded", recorded)
    def test_an_excluded_minimax_apply_retains_the_recorded_wiring(self):
        self.assertEqual(self.apply().returncode, 0)
        result = self.apply(shell=["DEPLOY_AGENTS=(claude pi)"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        recorded = self.state_file().read_text(encoding="utf-8")
        self.assertIn("selection|minimax-code|excluded", recorded)
        self.assertIn("wiring|minimax-code|group/workhorse", recorded)
        marker = len(self.commands())
        result = self.apply(shell=["DEPLOY_AGENTS=(claude pi minimax)"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("the agent minimax-code is already wired to group/workhorse",
                      result.stdout)
        self.assertNotIn("minimax-code magpie/group/workhorse", self.commands()[marker:])
    def test_a_parked_minimax_wiring_row_leaves_the_advisor_alone(self):
        wiring = self.catalog / "wiring.tsv"
        wiring.write_text(wiring.read_text(encoding="utf-8").replace(
            "minimax-code|group/workhorse|magpie|yes|-", "minimax-code|group/workhorse|magpie|no|-"))
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(any(command.startswith("minimax-code") for command in self.commands()))
        self.assertFalse(self.minimax_config().exists())
        self.assertNotIn("minimax-advisor|",
                         self.state_file().read_text(encoding="utf-8"))
    def test_a_repo_owned_minimax_wiring_row_leaves_the_advisor_alone(self):
        wiring = self.catalog / "wiring.tsv"
        wiring.write_text(wiring.read_text(encoding="utf-8").replace(
            "minimax-code|group/workhorse|magpie|yes|-", "minimax-code|group/workhorse|repo|yes|-"))
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(any(command.startswith("minimax-code") for command in self.commands()))
        self.assertFalse(self.minimax_config().exists())
        self.assertNotIn("minimax-advisor|",
                         self.state_file().read_text(encoding="utf-8"))
    def test_the_apply_resolves_minimax_data_dir_when_it_is_set(self):
        data = self.root / "device-minimax"
        result = self.apply(environment={"MINIMAX_DATA_DIR": str(data)})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        text = (data / "config.yaml").read_text(encoding="utf-8")
        self.assertIn("advisor:\n  enabled: true\n  mode: tool\n", text)
        self.assertFalse((self.home / ".minimax").exists())
    def test_a_minimax_code_getter_that_answers_another_model_fails_the_apply(self):
        result = self.apply(environment={"FAKE_MAGPIE_MINIMAX_GET_OUTPUT": "minimax/MiniMax-M4"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("the MiniMax Code getter answers minimax/MiniMax-M4 instead of "
                      "magpie/group/workhorse", result.stderr)
        self.assertTrue(list((self.home / ".local/state/dotfiles/magpie/backups").iterdir()))
    def test_a_minimax_code_default_model_without_the_magpie_provider_fails_the_apply(self):
        result = self.apply(environment={"FAKE_MAGPIE_MINIMAX_DEFAULT_MODEL": "group/workhorse"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("does not select a Magpie default model", result.stderr)
    def test_the_apply_runs_its_commands_in_the_declared_order(self):
        self.assertEqual(self.apply().returncode, 0)
        commands = self.commands()
        order = ["codex scope profile", "provider add codex", "settings set proxy",
                 "plugin add npm:@magpie-community/opencode-zed-auth@0.1.19",
                 "group add chatgpt", "group add workhorse", "group add auto-gpt-6-astra", "group add advisor",
                 "visible claude chatgpt,workhorse,auto-gpt-6-1-sol,auto-gpt-6-1-terra,auto-gpt-6-astra,codex,openai,opencode-go,minimax-cn,advisor", "visible codex chatgpt,workhorse,auto-gpt-6-1-sol,auto-gpt-6-1-terra,auto-gpt-6-astra,codex,openai,opencode-go,minimax-cn,advisor", "visible pi chatgpt,workhorse,auto-gpt-6-1-sol,auto-gpt-6-1-terra,auto-gpt-6-astra,codex,openai,opencode-go,minimax-cn,advisor", "visible dsh chatgpt,workhorse,auto-gpt-6-1-sol,auto-gpt-6-1-terra,auto-gpt-6-astra,codex,openai,opencode-go,minimax-cn,advisor",
                 "codex group/advisor", "pi group/workhorse", "dsh group/workhorse"]
        positions = []
        for command in order:
            matches = [index for index, recorded in enumerate(commands) if recorded.startswith(command)]
            self.assertEqual(len(matches), 1, command)
            positions.append(matches[0])
        self.assertEqual(positions, sorted(positions))
    def test_the_visible_catalog_narrows_each_agent_after_the_groups(self):
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for command in self.commands():
            if command.startswith("visible "):
                self.assertNotIn("--only-picked", command)
        names = "chatgpt,workhorse,auto-gpt-6-1-sol,auto-gpt-6-1-terra,auto-gpt-6-astra,codex,openai,opencode-go,minimax-cn"
        narrowing = [command for command in self.commands() if len(command.split()) == 3
                     and command.startswith("visible ")]
        self.assertEqual(narrowing, ["visible claude " + names + ",advisor",
                                     "visible codex " + names + ",advisor",
                                     "visible opencode " + names + ",advisor",
                                     "visible pi " + names + ",advisor",
                                     "visible dsh " + names + ",advisor",
                                     "visible minimax-code " + names + ",advisor"])
    def test_the_apply_writes_the_picked_models_and_is_idempotent(self):
        self.assertEqual(self.apply().returncode, 0)
        settings = self.home / ".config/magpie/settings.json"
        expected = {}
        for line in (CATALOG / "picked.tsv").read_text(encoding="utf-8").splitlines():
            if not line or line.startswith("#"):
                continue
            agent, entries = line.split("|", 1)
            expected[agent] = self.effective_picked_entries(entries).split(",")
        data = json.loads(settings.read_text(encoding="utf-8"))
        self.assertEqual(data["pickedModels"], expected)
        self.assertEqual(settings.stat().st_mode & 0o777, 0o600)
        before = settings.read_text(encoding="utf-8")
        self.assertEqual(self.apply().returncode, 0)
        self.assertEqual(settings.read_text(encoding="utf-8"), before)
    def test_the_picked_write_preserves_other_settings_and_picks(self):
        def setup():
            settings = self.home / ".config/magpie/settings.json"
            settings.parent.mkdir(parents=True, exist_ok=True)
            settings.write_text(json.dumps({
                "theme": "dark",
                "proxy": "direct",
                "pickedModels": {"other": ["other/model"]},
            }), encoding="utf-8")

        self.assertEqual(self.apply(setup=setup).returncode, 0)
        data = json.loads((self.home / ".config/magpie/settings.json").read_text(encoding="utf-8"))
        self.assertEqual(data["theme"], "dark")
        self.assertEqual(data["proxy"], "direct")
        self.assertEqual(data["pickedModels"]["other"], ["other/model"])
        self.assertIn("claude", data["pickedModels"])
        self.assertIn("group/workhorse", data["pickedModels"]["claude"])
    def test_a_failing_visible_aborts_the_apply(self):
        result = self.apply(environment={"FAKE_MAGPIE_FAIL_VISIBLE": "1"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cannot narrow the agent claude to chatgpt,workhorse,auto-gpt-6-1-sol,auto-gpt-6-1-terra,auto-gpt-6-astra,codex,openai,opencode-go,minimax-cn", result.stderr)
    def test_a_visibility_only_run_rewires_and_backs_up_the_client_lists(self):
        self.assertEqual(self.apply().returncode, 0)
        backups = self.home / ".local/state/dotfiles/magpie/backups"
        before = sorted(path.name for path in backups.iterdir())
        state = self.state_file()
        state_mtime = state.stat().st_mtime_ns
        # The gateway forgets the narrowing; every other piece still matches.
        (self.state / "visible.json").unlink()
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        after = sorted(path.name for path in backups.iterdir())
        # The forced rewire rewrites Pi/DSH/OpenCode model lists, so it backs
        # them up; the recorded provider/group/wiring state itself is unchanged.
        self.assertEqual(len(after), len(before) + 1, after)
        self.assertEqual(state.stat().st_mtime_ns, state_mtime)
        self.assertEqual([command for command in self.commands() if len(command.split()) == 3
                          and command.startswith("visible ")][-6:],
                         ["visible claude chatgpt,workhorse,auto-gpt-6-1-sol,auto-gpt-6-1-terra,auto-gpt-6-astra,codex,openai,opencode-go,minimax-cn,advisor",
                          "visible codex chatgpt,workhorse,auto-gpt-6-1-sol,auto-gpt-6-1-terra,auto-gpt-6-astra,codex,openai,opencode-go,minimax-cn,advisor",
                          "visible opencode chatgpt,workhorse,auto-gpt-6-1-sol,auto-gpt-6-1-terra,auto-gpt-6-astra,codex,openai,opencode-go,minimax-cn,advisor",
                          "visible pi chatgpt,workhorse,auto-gpt-6-1-sol,auto-gpt-6-1-terra,auto-gpt-6-astra,codex,openai,opencode-go,minimax-cn,advisor", "visible dsh chatgpt,workhorse,auto-gpt-6-1-sol,auto-gpt-6-1-terra,auto-gpt-6-astra,codex,openai,opencode-go,minimax-cn,advisor",
                          "visible minimax-code chatgpt,workhorse,auto-gpt-6-1-sol,auto-gpt-6-1-terra,auto-gpt-6-astra,codex,openai,opencode-go,minimax-cn,advisor"])
    def test_the_apply_registers_the_account_before_installing_the_plugin(self):
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        commands = self.commands()
        installs = [command for command in commands
                    if command == "plugin add npm:@magpie-community/opencode-zed-auth@0.1.19"]
        self.assertEqual(len(installs), 1, commands)
        self.assertLess(commands.index("provider add codex"), commands.index(installs[0]))
        self.assertNotIn("plugin on zed", commands)
    def test_a_fresh_homes_empty_plugin_array_installs_the_pin_once(self):
        environment = {"FAKE_MAGPIE_EMPTY_PLUGIN_LIST": "1"}
        first = self.apply(environment=environment)
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        second = self.apply(environment=environment)
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertEqual([command for command in self.commands() if command.startswith("plugin add")],
                         ["plugin add npm:@magpie-community/opencode-zed-auth@0.1.19"])
    def test_a_present_plugin_is_not_installed_or_turned_on_again(self):
        spec = "@magpie-community/opencode-zed-auth@0.1.19"

        def seed_plugin():
            self.state.mkdir(parents=True, exist_ok=True)
            (self.state / "plugins.json").write_text(
                json.dumps({"loaded": [{"spec": spec}], "plugins": [{"spec": spec}]}), encoding="utf-8")

        result = self.apply(setup=seed_plugin)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        commands = self.commands()
        self.assertEqual([command for command in commands if command.startswith("plugin add")], [])
        self.assertEqual([command for command in commands if command.startswith("plugin on")], [])
    def test_a_plugin_that_is_installed_but_off_is_turned_on(self):
        spec = "@magpie-community/opencode-zed-auth@0.1.19"

        def seed_plugin():
            self.state.mkdir(parents=True, exist_ok=True)
            (self.state / "plugins.json").write_text(
                json.dumps({"loaded": [], "plugins": [{"spec": spec}]}), encoding="utf-8")

        result = self.apply(setup=seed_plugin)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        commands = self.commands()
        self.assertEqual([command for command in commands if command == "plugin on zed"], ["plugin on zed"])
        self.assertEqual([command for command in commands if command.startswith("plugin add")], [])
    def test_an_unreadable_plugin_list_never_installs_on_a_guess(self):
        script = self.root / "apply.sh"
        self.seed_home()
        script.write_text(
            "export HOME=" + repr(str(self.home)) + "\n"
            "source " + repr(str(ENGINE)) + "\n"
            "magpie_apply\n",
            encoding="utf-8")
        environment = {
            "HOME": str(self.home),
            "PATH": f"{self.tools}:/usr/bin:/bin:/usr/sbin:/sbin",
            "MAGPIE_BIN": str(self.fake),
            "MAGPIE_CATALOG_DIR": str(self.catalog),
            "MAGPIE_PROXY_URL": "http://127.0.0.1:7897",
            "FAKE_MAGPIE_STATE": str(self.state),
            "FAKE_MAGPIE_GATEWAY": "http://127.0.0.1:%d" % self.server.server_address[1],
            "FAKE_MAGPIE_FAIL_PLUGIN_LIST": "1",
            "MAGPIE_APP": str(self.fake),
            "DEPLOY_PLATFORM": "macos",
            "XDG_STATE_HOME": str(self.home / ".local/state"),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "TMPDIR": str(self.tmp),
        }
        result = subprocess.run(["/bin/bash", str(script)], env=environment,
                                capture_output=True, text=True, timeout=120)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cannot read the Magpie plugin list", result.stderr)
        self.assertEqual([command for command in self.commands() if command.startswith("plugin add")], [])
    def test_model_contexts_are_written_before_groups_and_not_rewritten(self):
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        commands = self.commands()
        active = {preset for preset, active in self.enabled_provider_presets().items() if active}
        specs = [
            f"model spec {model} --context {context} --reasoning {reasoning or 'auto'}"
            for model, context, reasoning in self.catalog_specs()
            if model.split("/", 1)[0] in active
        ]
        self.assertEqual([command for command in commands
                          if command.startswith("model spec ") and " --context " in command],
                         specs, commands)
        group_at = next(index for index, command in enumerate(commands)
                        if command.startswith("group add chatgpt "))
        self.assertLess(commands.index(specs[0]), group_at)

        (self.state / "argv.log").unlink()
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(any(command.startswith("model spec ") and " --context " in command
                             for command in self.commands()), self.commands())

    def test_the_apply_writes_deepseek_flash_reasoning_max(self):
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        commands = self.commands()
        deepseek = (
            "opencode-go/deepseek-v4.1-flash",
            "opencode-go/deepseek-v4.1-flash-fast",
            "opencode-go/deepseek-v4.1-flash-free",
            "minimax-cn/DeepSeek-Flash",
        )
        for model in deepseek:
            with self.subTest(model=model):
                self.assertIn(f"model spec {model} --context 1000000 --reasoning max", commands)
        specs = json.loads((self.state / "model-specs.json").read_text(encoding="utf-8"))
        for model in deepseek:
            with self.subTest(state=model):
                self.assertEqual(specs[model], {
                    "context": 1000000, "custom": True, "reasoning": "max",
                })
        self.assertIn("model spec openai/gpt-6.3-astra --context 272000 --reasoning auto", commands)
        self.assertNotIn("reasoning", specs["openai/gpt-6.3-astra"])

    def test_an_empty_reasoning_field_clears_a_narrowed_selection(self):
        def seed():
            (self.state / "model-specs.json").write_text(json.dumps({
                "openai/gpt-6.3-astra": {
                    "context": 272000, "custom": True, "reasoning": "max",
                },
            }), encoding="utf-8")

        result = self.apply(setup=seed)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(
            "the model openai/gpt-6.3-astra will return to the vendor reasoning levels",
            result.stdout)
        self.assertIn("model spec openai/gpt-6.3-astra --context 272000 --reasoning auto",
                      self.commands())
        specs = json.loads((self.state / "model-specs.json").read_text(encoding="utf-8"))
        self.assertEqual(specs["openai/gpt-6.3-astra"], {"context": 272000, "custom": True})

    def test_reasoning_levels_are_compared_without_order(self):
        text = self.read_catalog("specs.tsv").replace(
            "openai/gpt-6.3-astra|272000", "openai/gpt-6.3-astra|272000|low,max")
        self.write_catalog("specs.tsv", text)

        def seed():
            (self.state / "model-specs.json").write_text(json.dumps({
                "openai/gpt-6.3-astra": {
                    "context": 272000, "custom": True, "reasoning": "max,low",
                },
            }), encoding="utf-8")

        result = self.apply(setup=seed)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(any(command.startswith("model spec openai/gpt-6.3-astra ")
                             for command in self.commands()), self.commands())

    def test_a_long_reasoning_selection_matches_its_catalog_row(self):
        levels = "none,minimal,low,medium,high,xhigh,max"
        text = self.read_catalog("specs.tsv").replace(
            "openai/gpt-6.3-astra|272000", "openai/gpt-6.3-astra|272000|" + levels)
        self.write_catalog("specs.tsv", text)

        def seed():
            (self.state / "model-specs.json").write_text(json.dumps({
                "openai/gpt-6.3-astra": {
                    "context": 272000, "custom": True, "reasoning": levels,
                },
            }), encoding="utf-8")

        result = self.apply(setup=seed)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(any(command.startswith("model spec openai/gpt-6.3-astra ")
                             for command in self.commands()), self.commands())

    def test_effort_defaults_follow_wiring_and_are_not_rewritten(self):
        def seed_efforts():
            (self.state / "efforts.json").write_text(json.dumps({
                "codex": "high", "opencode": "default", "dsh": "medium",
                "minimax-code": "default",
            }))

        result = self.apply(setup=seed_efforts)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        commands = self.commands()
        for agent, group in (("codex", "group/advisor"), ("opencode", "group/advisor"),
                             ("dsh", "group/workhorse")):
            with self.subTest(agent=agent):
                self.assertLess(commands.index(f"{agent} {group}"),
                                commands.index(f"{agent} effort max"), commands)
        self.assertFalse(any(command.startswith(("claude effort ", "pi effort ", "minimax-code effort "))
                             for command in commands), commands)
        self.assertEqual(json.loads((self.state / "efforts.json").read_text())["minimax-code"], "default")

        (self.state / "argv.log").unlink()
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(any(" effort " in command for command in self.commands()), self.commands())

    def test_a_merge_with_missing_claude_and_pi_settings_uses_their_defaults(self):
        if not self.chezmoi:
            self.skipTest("client settings merge requires chezmoi")

        def remove_settings():
            (self.home / ".claude/settings.json").unlink()
            (self.home / ".pi/agent/settings.json").unlink()

        result = self.apply(merger=True, setup=remove_settings)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        claude = json.loads((self.home / ".claude/settings.json").read_text())
        pi = json.loads((self.home / ".pi/agent/settings.json").read_text())
        self.assertEqual(claude["env"]["CLAUDE_CODE_EFFORT_LEVEL"], "max")
        self.assertEqual(pi["defaultThinkingLevel"], "max")
        self.assertEqual(pi["modelThinkingLevels"]["magpie/group/workhorse"], "max")

    def test_wiring_rechecks_an_effort_that_was_already_correct(self):
        def seed_efforts():
            (self.state / "efforts.json").write_text(json.dumps({
                "codex": "max", "opencode": "max", "dsh": "max",
            }))

        result = self.apply(setup=seed_efforts,
                            environment={"FAKE_MAGPIE_RESET_EFFORT_ON_WIRE": "1"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads((self.state / "efforts.json").read_text())["codex"], "max")
        codex = [command for command in self.commands() if command.startswith("codex ")]
        self.assertEqual(codex[-2:], ["codex effort", "codex effort max"], codex)

    def test_a_failed_optimization_record_write_precedes_every_optimization_mutation(self):
        failing_writer = """printf() {
    if [ "$1" = '%s\\n' ] && [ "$2" = '# model|id|tokens|own|levels|reasoning-own; group|id|context; effort|agent|value' ]; then
        return 1
    fi
    builtin printf "$@"
}"""
        result = self.apply(shell=[failing_writer])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cannot record the previous Magpie model and agent settings", result.stderr)
        commands = self.commands()
        self.assertFalse(any(command.startswith("model spec ") and " --context " in command
                             for command in commands), commands)
        self.assertFalse(any(command.startswith(("group add ", "group set ")) for command in commands), commands)
        self.assertFalse(any(command.endswith(" effort max") for command in commands), commands)

    def test_the_optimization_backup_keeps_only_reversible_nonsecret_values(self):
        def seed_previous_settings():
            (self.state / "model-specs.json").write_text(json.dumps({
                "openai/gpt-6.3-astra": {
                    "context": 922000, "custom": True, "reasoning": "low,max",
                },
            }))
            (self.state / "groups.json").write_text(json.dumps({
                "workhorse": "opencode-go/deepseek-v4.1-flash:high,minimax-cn/DeepSeek-Flash:high",
            }))
            providers = self.home / ".config/magpie/providers.json"
            providers.parent.mkdir(parents=True, exist_ok=True)
            providers.write_text(json.dumps({
                "providers": [],
                "groups": [{"id": "workhorse", "context": 0}],
            }))
            (self.state / "efforts.json").write_text(json.dumps({
                "codex": "high", "opencode": "default", "dsh": "medium",
            }))

        result = self.apply(setup=seed_previous_settings)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        backups = list((self.home / ".local/state/dotfiles/magpie/backups").iterdir())
        self.assertEqual(len(backups), 1)
        record = backups[0] / "optimization.tsv"
        self.assertEqual(record.stat().st_mode & 0o777, 0o600)
        rows = record.read_text().splitlines()
        for expected in (
                "model|openai/gpt-6.3-astra|922000|yes|low,max|yes",
                "model|minimax-cn/MiniMax-M4|200000|no|low,high,max|no",
                "model|opencode-go/deepseek-v4.1-flash|200000|no|low,high,max|no",
                "group|workhorse|largest",
                "effort|codex|high", "effort|opencode|default", "effort|dsh|medium"):
            with self.subTest(expected=expected):
                self.assertIn(expected, rows)
        self.assertFalse(any("private-fixture-value" in row or "sk-fixture" in row for row in rows))
        self.assertFalse((backups[0] / ".config/magpie/providers.json").exists())

    def test_the_optimization_record_restores_a_partial_apply(self):
        def seed_previous_settings():
            (self.state / "model-specs.json").write_text(json.dumps({
                "openai/gpt-6.3-astra": {
                    "context": 922000, "custom": True, "reasoning": "low,max",
                },
            }))
            (self.state / "groups.json").write_text(json.dumps({
                "advisor": "minimax-cn/MiniMax-M4:max,codex/gpt-6.3-astra:medium,openai/gpt-6.3-astra:medium,codex/gpt-6.2-sol:medium",
                "workhorse": "minimax-cn/DeepSeek-Flash:high,opencode-go/deepseek-v4.1-flash:high",
            }))
            providers = self.home / ".config/magpie/providers.json"
            providers.parent.mkdir(parents=True, exist_ok=True)
            providers.write_text(json.dumps({
                "providers": [],
                "groups": [{"id": "advisor", "context": 500000},
                           {"id": "workhorse", "context": 0}],
            }))
            (self.state / "efforts.json").write_text(json.dumps({
                "codex": "high", "opencode": "default", "dsh": "medium",
            }))

        result = self.apply(shell=["umask 000"], setup=seed_previous_settings,
                            environment={"FAKE_MAGPIE_FAIL_DSH_COMPACT_SET": "1"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cannot set the DeepSeek Harness compaction model", result.stderr)
        self.assertEqual(json.loads((self.state / "model-specs.json").read_text())
                         ["openai/gpt-6.3-astra"]["context"], 272000)
        self.assertEqual(json.loads((self.state / "efforts.json").read_text())["codex"], "max")
        backups = list((self.home / ".local/state/dotfiles/magpie/backups").iterdir())
        self.assertEqual(len(backups), 1)
        record = backups[0] / "optimization.tsv"
        self.assertEqual(record.stat().st_mode & 0o777, 0o600)
        self.assertFalse((backups[0] / ".config/magpie/providers.json").exists())

        environment = {"HOME": str(self.home), "FAKE_MAGPIE_STATE": str(self.state),
                       "PATH": "/usr/bin:/bin"}
        for row in record.read_text().splitlines():
            if not row or row.startswith("#"):
                continue
            fields = row.split("|")
            kind, name, value = fields[:3]
            if kind == "model":
                context = value if fields[3] == "yes" else "auto"
                levels = fields[4] if fields[5] == "yes" else "auto"
                command = [str(self.fake), "model", "spec", name,
                           "--context", context, "--reasoning", levels]
            elif kind == "group":
                command = [str(self.fake), "group", "set", name, "context=" + value]
            else:
                command = [str(self.fake), name, "effort", value]
            restored = subprocess.run(command, env=environment, capture_output=True, text=True, timeout=10)
            self.assertEqual(restored.returncode, 0, restored.stdout + restored.stderr)

        specs = json.loads((self.state / "model-specs.json").read_text())
        self.assertEqual(specs["openai/gpt-6.3-astra"], {
            "context": 922000, "custom": True, "reasoning": "low,max",
        })
        self.assertNotIn("minimax-cn/MiniMax-M4", specs)
        groups = json.loads((self.home / ".config/magpie/providers.json").read_text())["groups"]
        policies = {group["id"]: group["context"] for group in groups}
        self.assertEqual(policies["advisor"], 500000)
        self.assertEqual(policies["workhorse"], 0)
        self.assertEqual(json.loads((self.state / "efforts.json").read_text()), {
            "codex": "high", "opencode": "default", "dsh": "medium",
        })

    def test_the_unified_groups_write_the_requested_member_order(self):
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        commands = self.commands()
        chatgpt = [command for command in commands if command.startswith("group add chatgpt")]
        self.assertEqual(chatgpt, [
            "group add chatgpt models=openai/gpt-6.3-astra:medium,openai/gpt-6.1-sol:medium,"
            "openai/gpt-6.1-terra:high,codex/gpt-6.3-astra:medium,codex/gpt-6.1-sol:medium,"
            "codex/gpt-6.1-terra:high routing=drain stays=auto listed=yes context=smallest"],
            commands)
        workhorse = [command for command in commands if command.startswith("group add workhorse")]
        self.assertEqual(workhorse, [
            "group add workhorse models=minimax-cn/DeepSeek-Flash:max,opencode-go/deepseek-v4.1-flash:max "
            "routing=drain stays=auto listed=yes context=smallest"], commands)
        advisor = [command for command in commands if command.startswith("group add advisor")]
        self.assertEqual(advisor, [
            "group add advisor models=minimax-cn/MiniMax-M4:max,codex/gpt-6.3-astra:medium,"
            "openai/gpt-6.3-astra:medium,codex/gpt-6.2-sol:medium "
            "routing=drain stays=auto listed=yes context=smallest"],
            commands)
        self.assertNotIn("group add openai-stack", " ".join(commands))
        self.assertNotIn("group add conductor", " ".join(commands))
        self.assertNotIn("kimi-code-cn/k3.1-pro", " ".join(commands))
    def test_a_local_proxy_is_resolved_at_call_time(self):
        self.seed_home()
        config = self.home / ".config/chezmoi/chezmoi.toml"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text('[data]\n    proxyUrl = "http://127.0.0.1:7890"\n', encoding="utf-8")
        helper = self.tools / "with-proxy"
        helper.parent.mkdir(parents=True, exist_ok=True)
        helper.write_text('#!/bin/sh\n[ "$1" = --print-url-if-available ] && echo http://127.0.0.1:7897\n', encoding="utf-8")
        helper.chmod(0o755)
        environment = {"MAGPIE_PROXY_URL": "", "PATH": f"{self.tools}:/usr/bin:/bin"}
        result = self.apply(environment=environment)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("settings set proxy http://127.0.0.1:7897", self.commands())
    def test_an_unavailable_default_proxy_preserves_the_gateway_setting(self):
        self.seed_home()
        config = self.home / ".config/chezmoi/chezmoi.toml"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text('[data]\n    proxyUrl = "http://127.0.0.1:7890"\n', encoding="utf-8")
        shutil.copy2(SOURCE / "dot_local/bin/executable_with-proxy", self.tools / "with-proxy")
        (self.tools / "with-proxy").chmod(0o755)
        nc = self.tools / "nc"
        nc.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        nc.chmod(0o755)
        (self.state / "proxy.txt").write_text(json.dumps("http://proxy.example.invalid:8080"))
        result = self.apply(environment={"MAGPIE_PROXY_URL": ""})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(any(command.startswith("settings set proxy") for command in self.commands()))
        self.assertEqual(json.loads((self.state / "proxy.txt").read_text()),
                         "http://proxy.example.invalid:8080")
        self.assertIn("no proxy endpoint available", result.stdout)
    def test_proxy_credentials_never_enter_apply_output_or_settings_argv(self):
        self.seed_home()
        for value in ("http://user:private-fixture-value@localhost:7890",
                      "https://proxy.invalid/?key=private-fixture-value"):
            result = self.apply(environment={"MAGPIE_PROXY_URL": value})
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("private-fixture-value", result.stdout + result.stderr)
            self.assertFalse(any("private-fixture-value" in command for command in self.commands()))

    def test_a_custom_local_template_proxy_is_used_as_it_is(self):
        self.seed_home()
        config = self.home / ".config/chezmoi/chezmoi.toml"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text('[data]\n    proxyUrl = "http://127.0.0.1:1234"\n', encoding="utf-8")
        result = self.apply(environment={"MAGPIE_PROXY_URL": ""})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("settings set proxy http://127.0.0.1:1234", self.commands())
    def test_an_explicit_template_environment_overrides_the_default_probe(self):
        result = self.apply(environment={"MAGPIE_PROXY_URL": "",
                                         "HTTP_PROXY_URL": "http://127.0.0.1:7890"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("settings set proxy http://127.0.0.1:7890", self.commands())
    def test_a_remote_proxy_from_the_template_is_used_as_it_is(self):
        self.seed_home()
        config = self.home / ".config/chezmoi/chezmoi.toml"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text('[data]\n    proxyUrl = "http://proxy.example.invalid:8080"\n', encoding="utf-8")
        result = self.apply(environment={"MAGPIE_PROXY_URL": ""})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("settings set proxy http://proxy.example.invalid:8080", self.commands())
    def test_the_missing_cask_is_reported_with_the_install_command(self):
        result = self.apply(environment={"MAGPIE_APP_ROOT": str(self.root / "no-apps")})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("brew install --cask magpie", result.stderr)
    def test_macos_never_passes_a_missing_provider_key_in_arguments(self):
        result = self.apply(setup=lambda: self.provision(["zed"]))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("magpie tui", result.stderr)
        self.assertNotIn("sk-fixture", result.stdout + result.stderr)
        self.assertFalse(any(command.startswith("provider add") for command in self.commands()))
        self.assertFalse(any("sk-fixture" in command for command in self.commands()))
    def test_a_missing_optional_provider_warns_and_the_apply_continues(self):
        text = self.read_catalog("providers.tsv").replace(
            "minimax-cn|minimax-cn|json:~/.pi/agent/auth.json:minimax-cn.key|yes",
            "minimax-cn|minimax-cn|json:~/.pi/agent/auth.json:minimax-cn.key|no")
        self.write_catalog("providers.tsv", text)

        # Keep the optional key in the fixture store, but omit its provider.
        result = self.apply(setup=lambda: self.provision(
            ["opencode-go", "kimi-code-cn", "openai", "zed"]))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("the provider minimax-cn needs its key provisioned interactively", result.stderr)
        self.assertFalse(any("sk-fixture" in command for command in self.commands()))
    def test_an_unavailable_optional_group_member_is_skipped_and_the_group_still_applies(self):
        self.server.models = [model for model in MODELS if not model.endswith("/MiniMax-M4")]
        result = self.apply(setup=lambda: self.provision(
            ["opencode-go", "kimi-code-cn", "minimax-cn", "openai"]))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("the optional member conductor.minimax of advisor is not served; skipped",
                      result.stderr)
        groups = json.loads((self.state / "groups.json").read_text())
        self.assertEqual(groups["advisor"],
                         "codex/gpt-6.3-astra:medium,openai/gpt-6.3-astra:medium,codex/gpt-6.2-sol:medium")
        written = [command for command in self.commands()
                   if command.startswith(("group add workhorse", "group set workhorse"))]
        self.assertTrue(written, self.commands())
        models = written[0].split("models=")[1].split()[0]
        self.assertEqual(models,
                         "minimax-cn/DeepSeek-Flash:max,opencode-go/deepseek-v4.1-flash:max")
    def test_an_absent_plugin_account_is_not_reported_as_a_tui_key(self):
        self.write_catalog("providers.tsv", self.read_catalog("providers.tsv").replace(
            "zed|zed|plugin-account|no|no", "zed|zed|plugin-account|no|yes"))
        result = self.apply(shell=["DEPLOY_AGENTS=(claude pi dsh)"], setup=lambda: self.provision(
            ["opencode-go", "kimi-code-cn", "minimax-cn", "openai"]))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("the provider zed has no credential", result.stdout)
        self.assertNotIn("zed preset", result.stderr)
        narrowing = [command for command in self.commands() if len(command.split()) == 3
                     and command.startswith("visible ")]
        self.assertEqual(len(narrowing), 3, narrowing)
        for command in narrowing:
            names = command.split()[2].split(",")
            self.assertNotIn("zed", names)
            self.assertIn("openai", names)
            self.assertIn("workhorse", names)
    def test_an_absent_optional_key_provider_is_reported_on_native_hosts(self):
        # A key-requiring provider that is optional and absent must be reported
        # without putting a key in argv on either native platform. The available
        # providers and groups still apply.
        text = self.read_catalog("providers.tsv").replace(
            "minimax-cn|minimax-cn|json:~/.pi/agent/auth.json:minimax-cn.key|yes",
            "minimax-cn|minimax-cn|json:~/.pi/agent/auth.json:minimax-cn.key|no")
        self.write_catalog("providers.tsv", text)
        for platform in ("linux", "wsl"):
            with self.subTest(platform=platform):
                def setup():
                    # A fresh fake state per platform keeps each subtest a
                    # standalone apply. Every key provider but minimax-cn is
                    # present; the absent provider's fixture credential stays
                    # in the store so passing it to the CLI would be detectable.
                    shutil.rmtree(self.state, ignore_errors=True)
                    shutil.rmtree(self.home / ".local/state/dotfiles/magpie", ignore_errors=True)
                    for name in ("magpie.config.toml", "magpie-models.json"):
                        (self.home / ".codex" / name).unlink(missing_ok=True)
                    self.provision(["opencode-go", "kimi-code-cn", "openai", "zed"])

                result = self.apply(platform=platform, setup=setup)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("the provider minimax-cn needs its key provisioned interactively",
                              result.stderr)
                # No provider add for the absent provider, and no key in argv.
                self.assertNotIn("provider add minimax-cn", self.commands())
                self.assertFalse(any("sk-fixture" in command for command in self.commands()),
                                 self.commands())
                # The apply proceeds through the available providers and groups.
                self.assertIn("provider add codex", self.commands())
                self.assertTrue(self.state_file().is_file())
    def test_astra_uses_older_model_only_when_newer_is_unavailable(self):
        self.server.models.append("codex/gpt-6-astra")
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        groups = json.loads((self.state / "groups.json").read_text())
        self.assertEqual(groups["auto-gpt-6-astra"], "codex/gpt-6.3-astra:medium,openai/gpt-6.3-astra:medium")
        self.server.models.remove("codex/gpt-6.3-astra")
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        groups = json.loads((self.state / "groups.json").read_text())
        self.assertEqual(groups["auto-gpt-6-astra"], "codex/gpt-6-astra:medium,openai/gpt-6.3-astra:medium")
    def test_advisor_uses_older_sol_only_when_newer_is_unavailable(self):
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        groups = json.loads((self.state / "groups.json").read_text())
        self.assertEqual(groups["advisor"],
                         "minimax-cn/MiniMax-M4:max,codex/gpt-6.3-astra:medium,openai/gpt-6.3-astra:medium,codex/gpt-6.2-sol:medium")
        self.server.models = [model for model in MODELS if not model.startswith("codex/gpt-6.2-sol") and model != "codex/gpt-6.2-sol"]
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        groups = json.loads((self.state / "groups.json").read_text())
        self.assertEqual(groups["advisor"],
                         "minimax-cn/MiniMax-M4:max,codex/gpt-6.3-astra:medium,openai/gpt-6.3-astra:medium,codex/gpt-6.1-sol:medium")
    def test_new_chatgpt_provider_is_added_before_resolving_its_models(self):
        self.server.provider_state = self.state
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("provider add codex", self.commands())
        groups = json.loads((self.state / "groups.json").read_text())
        self.assertIn("codex/gpt-6.2-sol:medium", groups["advisor"])
        backups = list((self.home / ".local/state/dotfiles/magpie/backups").iterdir())
        self.assertEqual(len(backups), 1)
        self.assertEqual((backups[0] / ".codex/config.toml").read_text(), 'model = "gpt-6-luna"\n')
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.commands().count("provider add codex"), 1)
    def test_failed_provider_registration_still_checks_codex_guard(self):
        result = self.apply(environment={"FAKE_MAGPIE_TOUCH_CODEX": "1",
                                         "FAKE_MAGPIE_FAIL_PROVIDER_ADD": "1"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("the Codex configuration changed during the apply", result.stderr)
        backups = list((self.home / ".local/state/dotfiles/magpie/backups").iterdir())
        self.assertEqual(len(backups), 1)
        self.assertEqual((backups[0] / ".codex/config.toml").read_text(), 'model = "gpt-6-luna"\n')
        self.assertFalse(self.state_file().exists())
    def test_missing_model_after_provider_registration_preserves_backup_and_client_state(self):
        self.server.provider_state = self.state
        self.server.models = [model for model in MODELS if model != "codex/gpt-6.1-terra"]
        result = self.apply()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("chatgpt.terra has no model", result.stderr)
        self.assertEqual(self.commands().count("provider add codex"), 1)
        self.assertFalse(any(command.startswith(("group add ", "visible claude ", "pi ", "dsh "))
                             for command in self.commands()))
        self.assertFalse(self.state_file().exists())
        backups = list((self.home / ".local/state/dotfiles/magpie/backups").iterdir())
        self.assertEqual(len(backups), 1)
    def test_missing_required_chatgpt_account_stops_before_gateway_mutation(self):
        result = self.apply(environment={"FAKE_MAGPIE_NO_ACCOUNT": "1"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("required credential is missing: chatgpt", result.stderr)
        self.assertFalse(any(command.startswith(("provider add ", "plugin add ", "plugin on ",
                                                  "group add ", "group set ", "settings set ",
                                                  "visible claude ", "visible pi ", "pi ", "dsh "))
                             for command in self.commands()))
        self.assertFalse(self.state_file().exists())
    def test_a_required_model_without_a_live_match_fails_with_the_model_list(self):
        self.seed_home()
        text = self.read_catalog("providers.tsv").replace(
            "kimi-code-cn|kimi-code-cn|env:KIMI_CODE_CN_API_KEY|yes|no",
            "kimi-code-cn|kimi-code-cn|env:KIMI_CODE_CN_API_KEY|yes|yes")
        self.write_catalog("providers.tsv", text)
        text = self.read_catalog("models.tsv").replace(
            "conductor.kimi|kimi-code-cn/k3.1-pro|yes", "conductor.kimi|kimi-code-cn/k3.9-absent|yes")
        self.write_catalog("models.tsv", text)
        result = self.apply()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("the model role conductor.kimi has no model the gateway serves", result.stderr)
        self.assertIn("kimi-code-cn/k3.1-pro", result.stderr)
    def test_an_optional_candidate_is_reported_and_skipped(self):
        self.seed_home()
        text = self.read_catalog("providers.tsv").replace(
            "kimi-code-cn|kimi-code-cn|env:KIMI_CODE_CN_API_KEY|yes|no",
            "kimi-code-cn|kimi-code-cn|env:KIMI_CODE_CN_API_KEY|yes|yes")
        self.write_catalog("providers.tsv", text)
        text = self.read_catalog("models.tsv").replace(
            "conductor.kimi|kimi-code-cn/k3.1-pro|yes", "conductor.kimi|kimi-code-cn/k3.1-pro,kimi-code-cn/k3.9-absent?|yes")
        self.write_catalog("models.tsv", text)
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("the optional model kimi-code-cn/k3.9-absent is not served; skipped", result.stdout)
    def test_an_apply_without_a_gateway_fails_with_the_open_command(self):
        self.seed_home()
        silent = self.tools / "silent-magpie"
        silent.parent.mkdir(parents=True, exist_ok=True)
        silent.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        silent.chmod(0o755)
        result = self.apply(environment={"MAGPIE_BIN": str(silent)})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("the gateway does not answer", result.stderr)
        self.assertIn("open the Magpie app", result.stderr)
        self.assertFalse(self.state_file().exists())
    def test_an_apply_on_a_platform_without_magpie_reports_the_skip(self):
        self.seed_home()
        script = self.root / "apply.sh"
        script.write_text(
            "export HOME=" + repr(str(self.home)) + "\n"
            "source " + repr(str(ENGINE)) + "\n"
            "magpie_apply\n",
            encoding="utf-8")
        environment = {
            "HOME": str(self.home),
            "PATH": f"{self.tools}:/usr/bin:/bin:/usr/sbin:/sbin",
            "MAGPIE_BIN": str(self.fake),
            "MAGPIE_CATALOG_DIR": str(self.catalog),
            "DEPLOY_PLATFORM": "windows",
        }
        result = subprocess.run(["/bin/bash", str(script)], env=environment,
                                capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Magpie is not available on this platform; skipped", result.stdout)
        self.assertEqual(self.commands(), [])
    def test_the_release_catalog_owns_the_pinned_linux_digests(self):
        rows = (CATALOG / "releases.tsv").read_text(encoding="utf-8").splitlines()
        self.assertIn("magpie|0.1.6492|linux-amd64|https://github.com/yetone/magpie/releases/download/"
                      "v0.1.6492/magpie-cli-linux-amd64|"
                      "d18a233728ced506838d6b35cbea49793f6c4e0dd3f76db04ff0e0e95ec1380d", rows)
        self.assertIn("magpie|0.1.6492|linux-arm64|https://github.com/yetone/magpie/releases/download/"
                      "v0.1.6492/magpie-cli-linux-arm64|"
                      "6dedbc78f09151413070e67a946537c5153f5c4d2d9d80918aae9c6a64dd0dc9", rows)
        # The catalog also pins the macOS CLI assets used when the app is absent.
        self.assertIn("magpie|0.1.6492|macos-amd64|https://github.com/yetone/magpie/releases/download/"
                      "v0.1.6492/magpie-cli-darwin-amd64|"
                      "d6e9a5cc41dbf4db45261cb7d417253edcc3e89fe684b812d261716a2e66c3a4", rows)
        self.assertIn("magpie|0.1.6492|macos-arm64|https://github.com/yetone/magpie/releases/download/"
                      "v0.1.6492/magpie-cli-darwin-arm64|"
                      "7d9c037dae61bb7384efc296c24055464797759c889eeec4558698915b3763b5", rows)
        # The catalog carries the Windows targets too, so the version and the
        # digests of the release live in one place for the later adapter.
        self.assertTrue(any(row.startswith("magpie|0.1.6492|windows-amd64|") for row in rows))
        self.assertTrue(any(row.startswith("magpie|0.1.6492|windows-arm64|") for row in rows))
    def test_the_release_catalog_validates(self):
        script = self.root / "release.sh"
        script.write_text(
            "DEPLOY_SOURCE=" + repr(str(SOURCE)) + "\n"
            "source " + repr(str(ENGINE)) + "\n"
            "magpie_release_validate " + repr(str(CATALOG / "releases.tsv")) + "\n",
            encoding="utf-8")
        result = subprocess.run(["/bin/bash", str(script)], capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stderr.strip(), "")
    def test_release_target_resolves_both_macos_architectures(self):
        for arch, expected in (("x86_64", "macos-amd64"), ("aarch64", "macos-arm64")):
            with self.subTest(arch=arch):
                result = subprocess.run(
                    ["/bin/bash", "-c", 'source "$1"; magpie_release_target', "fixture", str(ENGINE)],
                    env={"HOME": str(self.root), "PATH": "/usr/bin:/bin", "DEPLOY_PLATFORM": "macos",
                         "DEPLOY_ARCH": arch}, capture_output=True, text=True, timeout=60)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, expected)
    def test_a_release_row_without_a_digest_is_rejected(self):
        catalog = self.root / "releases.tsv"
        catalog.write_text(
            "magpie|0.1.4404|linux-amd64|https://example.invalid/magpie-cli-linux-amd64|short\n",
            encoding="utf-8")
        script = self.root / "release.sh"
        script.write_text(
            "DEPLOY_SOURCE=" + repr(str(SOURCE)) + "\n"
            "source " + repr(str(ENGINE)) + "\n"
            "magpie_release_validate " + repr(str(catalog)) + "\n",
            encoding="utf-8")
        result = subprocess.run(["/bin/bash", str(script)], capture_output=True, text=True, timeout=60)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("the Magpie release digest must be a lowercase SHA-256", result.stderr)
    def test_a_release_row_without_https_is_rejected(self):
        catalog = self.root / "releases.tsv"
        catalog.write_text(
            "magpie|0.1.4404|linux-amd64|http://example.invalid/magpie|"
            "8d22941cff747677d09dce8131e74d76f06f0acfc1af249f942cbbbec058dfba\n",
            encoding="utf-8")
        script = self.root / "release.sh"
        script.write_text(
            "DEPLOY_SOURCE=" + repr(str(SOURCE)) + "\n"
            "source " + repr(str(ENGINE)) + "\n"
            "magpie_release_validate " + repr(str(catalog)) + "\n",
            encoding="utf-8")
        result = subprocess.run(["/bin/bash", str(script)], capture_output=True, text=True, timeout=60)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("the Magpie release URL must use HTTPS", result.stderr)
    def test_macos_apply_uses_the_verified_cli_when_the_app_is_missing(self):
        # The installed fixture is also the gateway CLI: leave MAGPIE_BIN
        # unset so the engine must select the verified native executable.
        self.native_cli.write_text(FAKE_MAGPIE, encoding="utf-8")
        digest = hashlib.sha256(self.native_cli.read_bytes()).hexdigest()
        self.native_release_catalog.write_text(
            "magpie|0.1.4404|macos-amd64|https://example.invalid/asset|" + digest + "\n"
            "magpie|0.1.4404|macos-arm64|https://example.invalid/asset|" + digest + "\n",
            encoding="utf-8")
        result = self.apply(environment={
            "MAGPIE_BIN": "",
            "MAGPIE_APP": str(self.root / "missing-app"),
            "MAGPIE_CLI_BIN": str(self.native_cli),
            "MAGPIE_RELEASE_CATALOG": str(self.native_release_catalog),
        })
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("the CLI 0.1.4404 is installed", result.stdout)
        self.assertIn("status --json", self.commands())
    def test_the_native_apply_wires_the_clients_only_after_the_gateway_answers(self):
        def provision_existing():
            # Every key-requiring provider is already provisioned; only the
            # credential-free Codex account is added by this apply.
            self.provision(["opencode-go", "kimi-code-cn", "minimax-cn", "openai", "zed"])

        result = self.apply(platform="linux", setup=provision_existing)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        commands = self.commands()
        self.assertEqual(commands[0], "status --json")
        self.assertLess(commands.index("status --json"), commands.index("provider add codex"))
        self.assertIn("the CLI 0.1.4404 is installed", result.stdout)
        self.assertTrue(self.state_file().is_file())
    def test_the_native_apply_fails_with_the_start_command_when_the_gateway_is_down(self):
        result = self.apply(platform="linux", environment={"FAKE_MAGPIE_FAIL_STATUS": "1",
                                                           "MAGPIE_START_ATTEMPTS": "2"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("the gateway does not answer", result.stderr)
        self.assertIn("dotfiles-magpie start", result.stderr)
        # A headless host owns no service registration: the deployment never
        # writes a systemd unit, a login item, or a registry key.
        self.assertFalse((self.home / ".config/systemd").exists())
        self.assertFalse((self.home / ".local/share/systemd").exists())
        self.assertFalse((self.home / ".config/systemd/user").exists())
        # No client is wired to a gateway that is not there.
        self.assertEqual([command for command in self.commands() if command.startswith("provider add")], [])
        self.assertFalse(self.state_file().exists())
    def test_the_temporary_deployment_proxy_is_not_written_into_the_gateway(self):
        # The deployment started this proxy: its URL matches DEPLOY_PROXY_URL
        # and it recorded a PID, so it owns the endpoint even on port 7890.
        url = "http://127.0.0.1:7890"
        result = self.apply(platform="linux", environment={
            "MAGPIE_PROXY_URL": url,
            "DEPLOY_PROXY_URL": url,
            "DEPLOY_PROXY_PID": "4242",
        }, setup=lambda: self.provision(
            ["codex", "opencode-go", "kimi-code-cn", "minimax-cn", "openai", "zed"]))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("settings set proxy", self.commands())
        self.assertIn("the deployment proxy is temporary", result.stdout)
    def test_macos_app_does_not_persist_the_temporary_proxy(self):
        url = "http://127.0.0.1:7890"
        result = self.apply(credentials=False, environment={
            "MAGPIE_PROXY_URL": url,
            "DEPLOY_PROXY_URL": url,
            "DEPLOY_PROXY_PID": "4242",
        }, setup=lambda: self.provision(
            ["codex", "opencode-go", "kimi-code-cn", "minimax-cn", "openai", "zed"]))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(any(command.startswith("settings set proxy") for command in self.commands()))
        self.assertIn("deployment proxy is temporary", result.stdout)
    def test_macos_cli_fallback_does_not_persist_the_temporary_proxy(self):
        url = "http://127.0.0.1:7890"
        result = self.apply(credentials=False, environment={
            "MAGPIE_APP": str(self.root / "missing-app"),
            "MAGPIE_CLI_BIN": str(self.native_cli),
            "MAGPIE_RELEASE_CATALOG": str(self.native_release_catalog),
            "MAGPIE_PROXY_URL": url,
            "DEPLOY_PROXY_URL": url,
            "DEPLOY_PROXY_PID": "4242",
        }, setup=lambda: self.provision(
            ["codex", "opencode-go", "kimi-code-cn", "minimax-cn", "openai", "zed"]))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(any(command.startswith("settings set proxy") for command in self.commands()))
        self.assertIn("deployment proxy is temporary", result.stdout)
    def test_a_device_proxy_on_a_deployment_port_is_written_into_the_gateway(self):
        # Same port, no ownership: the deployment reuses a proxy already on
        # 7890, so DEPLOY_PROXY_URL names it but no PID is recorded. It belongs
        # to the device and must be preserved, not treated as temporary.
        url = "http://127.0.0.1:7890"
        result = self.apply(platform="linux", environment={
            "MAGPIE_PROXY_URL": url,
            "DEPLOY_PROXY_URL": url,
        }, setup=lambda: self.provision(
            ["codex", "opencode-go", "kimi-code-cn", "minimax-cn", "openai", "zed"]))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("settings set proxy " + url, self.commands())
        self.assertNotIn("the deployment proxy is temporary", result.stdout)
    def test_a_proxy_at_a_different_url_is_not_the_deployment_proxy(self):
        # A recorded PID and URL are not enough: the proxy the gateway resolves
        # must be the exact URL the deployment started to be owned.
        result = self.apply(platform="linux", environment={
            "MAGPIE_PROXY_URL": "http://127.0.0.1:7890",
            "DEPLOY_PROXY_URL": "http://127.0.0.1:7891",
            "DEPLOY_PROXY_PID": "4242",
        }, setup=lambda: self.provision(
            ["codex", "opencode-go", "kimi-code-cn", "minimax-cn", "openai", "zed"]))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("settings set proxy http://127.0.0.1:7890", self.commands())
        self.assertNotIn("the deployment proxy is temporary", result.stdout)
    def test_a_device_proxy_is_written_into_the_gateway(self):
        result = self.apply(platform="linux", setup=lambda: self.provision(
            ["codex", "opencode-go", "kimi-code-cn", "minimax-cn", "openai", "zed"]))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("settings set proxy http://127.0.0.1:7897", self.commands())
    def test_the_launcher_runs_the_native_cli_on_a_headless_host(self):
        launcher = self.home / ".local/bin/magpie"
        launcher.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(SOURCE / "dot_local/bin/executable_magpie", launcher)
        launcher.chmod(0o755)
        cli = self.root / "magpie-native-cli"
        cli.write_text("#!/bin/sh\necho 'magpie 0.1.4404'\n", encoding="utf-8")
        cli.chmod(0o755)
        result = subprocess.run([str(launcher), "--version"],
                                env={"HOME": str(self.home), "PATH": "/usr/bin:/bin",
                                     "DEPLOY_PLATFORM": "linux", "MAGPIE_CLI": str(cli)},
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("magpie 0.1.4404", result.stdout)
    def test_the_launcher_names_the_install_command_when_the_native_cli_is_missing(self):
        launcher = self.home / ".local/bin/magpie"
        launcher.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(SOURCE / "dot_local/bin/executable_magpie", launcher)
        launcher.chmod(0o755)
        result = subprocess.run([str(launcher), "--version"],
                                env={"HOME": str(self.home), "PATH": "/usr/bin:/bin",
                                     "DEPLOY_PLATFORM": "linux"},
                                capture_output=True, text=True, timeout=60)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("dotfiles-magpie install", result.stderr)
    def test_the_backups_are_private_and_only_ten_are_kept(self):
        self.seed_home()
        backups = self.home / ".local/state/dotfiles/magpie/backups"
        for index in range(10):
            stale = backups / ("20200101T0000%02dZ" % index)
            stale.mkdir(parents=True)
            (stale / "settings.json").write_text("{}", encoding="utf-8")
            (stale / "settings.json").chmod(0o600)
        self.assertEqual(self.apply().returncode, 0)
        kept = sorted(path.name for path in backups.iterdir())
        self.assertEqual(len(kept), 10)
        self.assertNotIn("20200101T000000Z", kept)
        latest = backups / kept[-1]
        # Claude's and Pi's settings.json share a basename; both survive.
        self.assertTrue((latest / ".claude/settings.json").is_file())
        self.assertTrue((latest / ".pi/agent/settings.json").is_file())
        self.assertTrue((latest / "dsh-default/cordis.patch.yml").is_file())
        for path in backups.rglob("*"):
            if path.is_file():
                self.assertEqual(path.stat().st_mode & 0o777, 0o600, path)
    def test_the_apply_limits_codex_to_its_profile_and_writes_only_the_claude_advisor(self):
        self.apply()
        commands = self.commands()
        # The repository owns Claude Code's model, endpoint, and environment;
        # the one Claude Code field the deployment asks Magpie for is the
        # advisor, and no other field or alias reaches the CLI.
        self.assertEqual([command for command in commands if command.startswith("claude")],
                         ["claude advisor group/advisor"])
        self.assertEqual([command for command in commands if command.startswith("codex ")],
                         ["codex scope", "codex scope profile", "codex effort", "codex group/advisor", "codex effort", "codex effort max"])
        self.assertFalse(any(command.startswith("accounts add") for command in commands))
        self.assertFalse(any(command.startswith("accounts import") for command in commands))
        self.assertEqual([command for command in commands if command.startswith("accounts")],
                         ["accounts codex --json"])
    def test_the_apply_sets_the_proxy_once(self):
        self.apply()
        settings = [command for command in self.commands() if command.startswith("settings set")]
        self.assertEqual(settings, ["settings set proxy http://127.0.0.1:7897"])
    def test_a_missing_required_provider_fails_with_provisioning_guidance(self):
        result = self.apply(credentials=False, setup=lambda: self.provision(["zed"]))
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("kimi-code-cn preset", result.stderr)
        self.assertIn("opencode-go preset", result.stderr)
        self.assertIn("magpie tui", result.stderr)
    def test_a_linux_apply_fails_closed_before_passing_a_provider_key_in_argv(self):
        result = self.apply(platform="linux", setup=lambda: self.provision(["zed"]))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("provisioned interactively", result.stderr)
        self.assertIn("apply again", result.stderr)
        # The CLI takes the key in argv and does not prompt; the TUI is the
        # masked entry point. The old text wrongly sent the operator to
        # `magpie provider add <preset>` to paste a key at a prompt.
        self.assertIn("magpie tui", result.stderr)
        self.assertNotIn("kimi-code-cn preset", result.stderr)
        self.assertNotIn("run: magpie provider add", result.stderr)
        self.assertNotIn("paste the key at the prompt", result.stderr)
        # A key passed to `provider add` would be readable from another
        # process's argv, so no provider is added and no fixture key appears.
        self.assertFalse(any("sk-fixture" in command for command in self.commands()),
                         self.commands())
        self.assertEqual([command for command in self.commands()
                          if command.startswith("provider add")], [])
    def test_a_required_key_provider_stops_the_wsl_apply_before_mutations(self):
        result = self.apply(platform="wsl", setup=lambda: self.provision(["zed"]))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("provisioned interactively", result.stderr)
        self.assertIn("magpie tui", result.stderr)
        # A required, used key provider still stops the apply before any
        # mutation: no provider is added, no key reaches argv, no state written.
        self.assertEqual([command for command in self.commands()
                          if command.startswith("provider add")], [])
        self.assertFalse(any("sk-fixture" in command for command in self.commands()),
                         self.commands())
        self.assertFalse(self.state_file().exists())
    def test_a_linux_apply_keeps_an_already_provisioned_provider_working(self):
        result = self.apply(platform="linux", setup=lambda: self.provision(
            ["codex", "opencode-go", "kimi-code-cn", "minimax-cn", "openai", "zed"]))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual([command for command in self.commands()
                          if command.startswith("provider add")], [])
    def test_a_linux_apply_still_adds_the_credential_free_codex_account(self):
        result = self.apply(platform="linux", setup=lambda: self.provision(
            ["opencode-go", "kimi-code-cn", "minimax-cn", "openai", "zed"]))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual([command for command in self.commands()
                          if command.startswith("provider add")], ["provider add codex"])
    def test_gateway_backup_preserves_settings_before_the_initial_merge(self):
        if not self.chezmoi:
            self.skipTest("client settings merge requires chezmoi")
        result = self.apply(merger=True, premerge=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        backups = list((self.home / ".local/state/dotfiles/magpie/backups").iterdir())
        self.assertEqual(len(backups), 1)
        self.assertEqual((backups[0] / ".claude/settings.json").read_text(), '{"model":"opus"}\n')
        self.assertEqual((backups[0] / ".pi/agent/settings.json").read_text(), '{"defaultProvider":"x"}\n')
        claude = json.loads((self.home / ".claude/settings.json").read_text())
        self.assertEqual(claude["env"]["ANTHROPIC_BASE_URL"], "http://127.0.0.1:3425")
        self.assertEqual(claude["env"]["CLAUDE_CODE_EFFORT_LEVEL"], "max")
        pi = json.loads((self.home / ".pi/agent/settings.json").read_text())
        self.assertEqual(pi["defaultThinkingLevel"], "max")
        self.assertEqual(pi["modelThinkingLevels"]["magpie/group/workhorse"], "max")
    def test_a_second_apply_writes_nothing(self):
        self.assertEqual(self.apply().returncode, 0)
        state = self.state_file()
        before = state.stat().st_mtime_ns
        files = sorted(str(path) for path in (self.home / ".local/state/dotfiles/magpie").rglob("*"))
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(state.stat().st_mtime_ns, before)
        self.assertEqual(sorted(str(path) for path in (self.home / ".local/state/dotfiles/magpie").rglob("*")),
                         files)
    def test_a_changed_codex_configuration_aborts_the_apply_and_keeps_the_backup(self):
        script = self.root / "apply.sh"
        self.seed_home()
        script.write_text(
            "export HOME=" + repr(str(self.home)) + "\n"
            "source " + repr(str(ENGINE)) + "\n"
            "magpie_apply\n",
            encoding="utf-8")
        environment = {
            "HOME": str(self.home),
            "PATH": f"{self.tools}:/usr/bin:/bin:/usr/sbin:/sbin",
            "MAGPIE_BIN": str(self.fake),
            "MAGPIE_CATALOG_DIR": str(self.catalog),
            "MAGPIE_PROXY_URL": "http://127.0.0.1:7897",
            "FAKE_MAGPIE_STATE": str(self.state),
            "FAKE_MAGPIE_GATEWAY": "http://127.0.0.1:%d" % self.server.server_address[1],
            "FAKE_MAGPIE_TOUCH_CODEX": "1",
            "MAGPIE_APP": str(self.fake),
            "DEPLOY_PLATFORM": "macos",
            "XDG_STATE_HOME": str(self.home / ".local/state"),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "TMPDIR": str(self.tmp),
        }
        result = subprocess.run(["/bin/bash", str(script)], env=environment,
                                capture_output=True, text=True, timeout=120)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("the Codex configuration changed during the apply", result.stderr)
        backups = list((self.home / ".local/state/dotfiles/magpie/backups").iterdir())
        self.assertTrue(backups)
        self.assertTrue((backups[0] / ".codex/config.toml").is_file())
    def test_the_apply_leaves_the_dsh_profile_alone(self):
        self.seed_home()
        patch = self.home / ".dsh/profiles/default/cordis.patch.yml"
        before = patch.read_bytes()
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(patch.read_bytes(), before)
        self.assertEqual([command for command in self.commands() if command.startswith("codex ")],
                         ["codex scope", "codex scope profile", "codex effort", "codex group/advisor", "codex effort", "codex effort max"])
    def test_a_changed_official_deepseek_row_aborts_the_apply(self):
        result = self.apply(environment={"FAKE_MAGPIE_DSH_PATCH": "change-official"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("the official DeepSeek row of the DSH profile default changed", result.stderr)

    def test_a_removed_dsh_profile_reports_the_missing_official_row(self):
        result = self.apply(environment={"FAKE_MAGPIE_DSH_PATCH": "remove"})
        patch = self.home / ".dsh/profiles/default/cordis.patch.yml"
        self.assertFalse(patch.exists())
        backup_root = self.home / ".local/state/dotfiles/magpie/backups"
        backups = list(backup_root.glob("*/dsh-default/cordis.patch.yml"))
        self.assertEqual(len(backups), 1)
        self.assertIn('- id: llm-deepseek\n  name: "official"\n', backups[0].read_text())
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("the official DeepSeek row of the DSH profile default is missing", result.stderr)
        self.assertNotIn("the official DeepSeek row of every DSH profile is unchanged", result.stdout)

    def test_an_added_unrelated_dsh_row_keeps_the_official_row_valid(self):
        result = self.apply(environment={"FAKE_MAGPIE_DSH_PATCH": "add-unrelated"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        patch = self.home / ".dsh/profiles/default/cordis.patch.yml"
        self.assertIn("- id: fixture-unrelated", patch.read_text())

    def test_the_apply_keeps_the_codex_configuration_untouched(self):
        codex = self.home / ".codex/config.toml"
        self.apply()
        self.assertEqual(codex.read_text(encoding="utf-8"), 'model = "gpt-6-luna"\n')
    def test_the_reapply_repairs_a_missing_pi_model_file(self):
        self.assertEqual(self.apply().returncode, 0)
        models = self.home / ".pi/agent/models.json"
        self.assertTrue(models.is_file())
        # Magpie generates the model file when it wires Pi. A device that lost
        # it keeps the recorded wiring, so only the file proves the wiring is
        # gone.
        models.unlink()
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("the Pi model file is missing", result.stdout)
        self.assertTrue(models.is_file())
        # The agent is wired again even though the recorded state still names
        # the group.
        self.assertEqual([command for command in self.commands() if command == "pi group/workhorse"],
                         ["pi group/workhorse", "pi group/workhorse"])
        self.assertIn("wiring|pi|group/workhorse", self.state_file().read_text(encoding="utf-8"))
    def test_the_reapply_repairs_opencode_wiring_drift(self):
        self.assertEqual(self.apply().returncode, 0)
        state = self.state / "opencode.json"
        data = json.loads(state.read_text())
        data["model"] = "magpie/group/chatgpt"
        state.write_text(json.dumps(data))
        status = self.run_command("status")
        self.assertNotEqual(status.returncode, 0)
        self.assertIn("wiring|opencode|drift (group/chatgpt)", status.stdout)
        recorded = self.state_file().read_text(encoding="utf-8")
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        # The recorded state still named the group; only the live getter proved
        # the wiring was gone, so the reapply has to wire it again.
        self.assertEqual([command for command in self.commands()
                          if command == "opencode group/advisor"],
                         ["opencode group/advisor", "opencode group/advisor"])
        self.assertEqual(self.state_file().read_text(encoding="utf-8"), recorded)
        self.assertEqual(json.loads(state.read_text())["model"], "magpie/group/advisor")
    def test_the_gateway_migration_writes_the_opencode_workhorse_and_keeps_device_state(self):
        if not self.chezmoi:
            self.skipTest("client settings merge requires chezmoi")
        config = self.home / ".config/opencode/opencode.jsonc"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(json.dumps({
            "model": "opencode-go/deepseek-v4.1-flash",
            "providers": {"opencode-go": {"models": {"deepseek-v4.1-flash": {}}}},
            "agent": {"device": {"mode": "primary"}},
        }), encoding="utf-8")
        result = self.apply(merger=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("opencode group/advisor", self.commands())
        data = json.loads(config.read_text(encoding="utf-8"))
        # Magpie adds its provider and the workhorse child beside the device's
        # own provider and agent record; it does not replace them. The main
        # session's model is Magpie's advisor route, while the device's own
        # models stay selectable in the client.
        self.assertEqual(data["providers"], {"opencode-go": {"models": {
            "deepseek-v4.1-flash": {}, "qwen4-max": {"disabled": True}}}})
        self.assertEqual(data["agent"]["device"], {"mode": "primary"})
        self.assertEqual(data["agent"]["workhorse"]["mode"], "subagent")
        self.assertEqual(data["agent"]["workhorse"]["model"], "magpie/group/workhorse")
        self.assertEqual(data["agent"]["workhorse"]["permission"]["task"], "deny")
        self.assertNotIn("supervisor", data["agent"])
        # Every automatic model slot the deployment writes names only the
        # cheap workhorse route: a manually selected heavy session model may
        # be picked by hand, but no automatic path (title, summary, compaction,
        # delegated subagents) may spend on a native heavy model. Build and
        # Plan stay unpinned so they follow the session's manual choice.
        for name in ("title", "summary", "compaction", "explore", "general"):
            self.assertEqual(data["agent"][name], {"model": "magpie/group/workhorse"}, name)
        # The top-level model slot is Magpie's own write on a real run (the
        # fake CLI records it in state instead); the wiring catalog test
        # pins that route. Here the deployment-written agent records are
        # the automatic slots under test.
        automatic = [record.get("model") for record in data["agent"].values()
                     if isinstance(record, dict)]
        for model in automatic:
            if model is not None:
                self.assertEqual(model, "magpie/group/workhorse")
        # The pre-migration bytes are in the backup the Magpie step made.
        backups = list((self.home / ".local/state/dotfiles/magpie/backups").iterdir())
        self.assertEqual(len(backups), 1)
        self.assertIn('"opencode-go"', (backups[0] / ".config/opencode/opencode.jsonc").read_text())
        status = self.run_command("status")
        self.assertIn("supervision|opencode|group/advisor|group/workhorse|orchestrator|on",
                      status.stdout)

    def test_the_gateway_migration_retires_the_managed_opencode_supervisor_record(self):
        if not self.chezmoi:
            self.skipTest("client settings merge requires chezmoi")
        config = self.home / ".config/opencode/opencode.jsonc"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(json.dumps({
            "agent": {
                "supervisor": {
                    "mode": "subagent",
                    "model": "magpie/group/advisor",
                    "description": "Reviews the executor's plan and diff at checkpoints and returns a verdict.",
                    "prompt": "You are the supervisor. Follow the Supervision section of the shared instructions.",
                },
                "device": {"mode": "primary"},
            },
        }), encoding="utf-8")
        result = self.apply(merger=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        data = json.loads(config.read_text(encoding="utf-8"))
        self.assertNotIn("supervisor", data["agent"])
        self.assertEqual(data["agent"]["workhorse"]["model"], "magpie/group/workhorse")
        self.assertEqual(data["agent"]["device"], {"mode": "primary"})

    def test_a_device_opencode_workhorse_record_is_preserved_and_reported(self):
        if not self.chezmoi:
            self.skipTest("client settings merge requires chezmoi")
        config = self.home / ".config/opencode/opencode.jsonc"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(json.dumps({
            "agent": {"workhorse": {"mode": "subagent", "model": "magpie/group/chatgpt"}},
        }), encoding="utf-8")
        result = self.apply(merger=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        data = json.loads(config.read_text(encoding="utf-8"))
        self.assertEqual(data["agent"]["workhorse"]["model"], "magpie/group/chatgpt")
        status = self.run_command("status")
        self.assertNotEqual(status.returncode, 0)
        self.assertIn("supervision|opencode|group/advisor|group/workhorse|orchestrator|"
                      "drift (group/chatgpt)", status.stdout)

    def test_opencode_loads_the_workhorse_subagent_without_delegation(self):
        opencode = os.environ.get("DOTFILES_TEST_OPENCODE")
        if not opencode or not self.chezmoi:
            self.skipTest("requires the pinned OpenCode CLI and chezmoi")
        result = self.apply(merger=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        env = {
            "HOME": str(self.home), "PATH": "/usr/bin:/bin",
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "XDG_DATA_HOME": str(self.home / ".local/share"),
            "XDG_STATE_HOME": str(self.home / ".local/state"),
            "XDG_CACHE_HOME": str(self.home / ".cache"),
            "OPENCODE_DISABLE_MODELS_FETCH": "true", "OPENCODE_DISABLE_AUTOUPDATE": "true",
        }
        result = subprocess.run([opencode, "debug", "agents", "--standalone"], env=env,
                                cwd=self.home, capture_output=True, text=True, check=False, timeout=35)
        self.assertEqual(result.returncode, 0, result.stderr)
        agents = {row["id"]: row for row in json.loads(result.stdout)}
        workhorse = agents["workhorse"]
        self.assertEqual(workhorse["model"], {"providerID": "magpie", "id": "group/workhorse"})
        self.assertEqual(workhorse["mode"], "subagent")
        denied = {rule["action"] for rule in workhorse["permissions"] if rule["effect"] == "deny"}
        self.assertIn("subagent", denied)
        self.assertNotIn("edit", denied)
        self.assertIn("Do not edit outside the assigned scope", workhorse["system"])
        for name in ("explore", "general"):
            self.assertEqual(agents[name]["model"], {"providerID": "magpie", "id": "group/workhorse"})

    def test_the_apply_routes_dsh_compaction_to_workhorse(self):
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.dsh_compact_value(), "group/workhorse")
        self.assertEqual(self.dsh_compact_commands(),
                         ["dsh compact_model", "dsh compact_model group/workhorse"])
        self.assertIn("dsh-compact|group/workhorse", self.state_file().read_text(encoding="utf-8"))
    def test_a_second_apply_does_not_rewrite_the_compaction_choice(self):
        self.assertEqual(self.apply().returncode, 0)
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("compaction already uses group/workhorse", result.stdout)
        # The first apply reads then sets; the second reads again and stops.
        # The recorded order is getter, setter, getter.
        self.assertEqual(self.dsh_compact_commands(),
                         ["dsh compact_model", "dsh compact_model group/workhorse",
                          "dsh compact_model"])
    def test_an_already_correct_compaction_choice_is_left_alone(self):
        self.seed_home()
        self.state.mkdir(parents=True, exist_ok=True)
        (self.state / "dsh-compact.json").write_text(json.dumps({"value": "group/workhorse"}))
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.dsh_compact_commands(), ["dsh compact_model"])
    def test_the_compaction_group_stays_workhorse_when_the_main_wiring_moves_to_advisor(self):
        # Compaction is a lightweight auxiliary route. Moving DSH's main
        # session group to the advisor tier must not drag it along; the
        # enabled Magpie-owned row still only gates whether we set it at all.
        wiring = self.catalog / "wiring.tsv"
        wiring.write_text(wiring.read_text().replace(
            "dsh|group/workhorse|magpie|yes|max", "dsh|group/advisor|magpie|yes|max"))
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.dsh_compact_value(), "group/workhorse")
        self.assertIn("dsh compact_model group/workhorse", self.commands())
        # The DSH session itself still starts on the advisor group.
        self.assertIn("dsh group/advisor", self.commands())
    def test_a_disabled_dsh_wiring_row_leaves_compaction_alone(self):
        wiring = self.catalog / "wiring.tsv"
        wiring.write_text(wiring.read_text().replace(
            "dsh|group/workhorse|magpie|yes|max", "dsh|group/workhorse|magpie|no|max"))
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.dsh_compact_value(), "")
        self.assertEqual(self.dsh_compact_commands(), [])
    def test_the_compaction_change_backs_up_its_previous_value(self):
        self.seed_home()
        self.state.mkdir(parents=True, exist_ok=True)
        (self.state / "dsh-compact.json").write_text(json.dumps({"value": "codex/gpt-6-luna"}))
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        backups = self.home / ".local/state/dotfiles/magpie/backups"
        directories = list(backups.iterdir())
        self.assertEqual(len(directories), 1)
        record = directories[0] / "dsh-compact-model.txt"
        self.assertEqual(record.read_text().strip(), "codex/gpt-6-luna")
        self.assertEqual(record.stat().st_mode & 0o777, 0o600)
    def test_the_compaction_set_preserves_unrelated_state(self):
        self.seed_home()
        self.state.mkdir(parents=True, exist_ok=True)
        # The fake CLI stores the proxy as JSON. Seeding it any other way makes
        # the getter unreadable, which would rewrite it for unrelated reasons.
        proxy = self.state / "proxy.txt"
        original = json.dumps("http://127.0.0.1:7897").encode()
        proxy.write_bytes(original)
        patch = self.home / ".dsh/profiles/default/cordis.patch.yml"
        before = patch.read_bytes()
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(patch.read_bytes(), before)
        self.assertEqual(proxy.read_bytes(), original)
        self.assertEqual(self.dsh_compact_value(), "group/workhorse")
    def test_a_codex_change_during_compaction_aborts_and_keeps_the_backup(self):
        result = self.apply(environment={"FAKE_MAGPIE_TOUCH_CODEX_ON_COMPACT": "1"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("the Codex configuration changed during the apply", result.stderr)
        self.assertTrue(list((self.home / ".local/state/dotfiles/magpie/backups").iterdir()))
    def test_an_unreadable_compaction_read_aborts_without_setting_it(self):
        result = self.apply(environment={"FAKE_MAGPIE_FAIL_DSH_COMPACT_GET": "1"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cannot read the DeepSeek Harness compaction model", result.stderr)
        self.assertEqual(self.dsh_compact_value(), "")
        self.assertEqual([command for command in self.commands()
                          if command == "dsh compact_model group/workhorse"], [])
    def test_a_failing_compaction_set_aborts_the_apply(self):
        result = self.apply(environment={"FAKE_MAGPIE_FAIL_DSH_COMPACT_SET": "1"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cannot set the DeepSeek Harness compaction model", result.stderr)
        self.assertEqual(self.dsh_compact_value(), "")
    def test_an_unavailable_gateway_never_sets_compaction(self):
        result = self.apply(platform="linux", environment={"FAKE_MAGPIE_FAIL_STATUS": "1",
                                                           "MAGPIE_START_ATTEMPTS": "0"})
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.dsh_compact_commands(), [])
    def test_a_repo_owned_dsh_wiring_row_leaves_compaction_alone(self):
        wiring = self.catalog / "wiring.tsv"
        wiring.write_text(wiring.read_text().replace(
            "dsh|group/workhorse|magpie|yes|max", "dsh|group/workhorse|repo|yes|max"))
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.dsh_compact_value(), "")
        self.assertEqual(self.dsh_compact_commands(), [])
    def test_an_agent_selection_without_dsh_preserves_gateway_settings(self):
        def setup():
            settings = self.home / ".config/magpie/settings.json"
            settings.parent.mkdir(parents=True, exist_ok=True)
            settings.write_text(json.dumps({"pickedModels": {"dsh": ["device/model"]}}))
            (self.state / "visible.json").write_text(json.dumps({"dsh": "device-provider"}))
            (self.state / "dsh-compact.json").write_text(json.dumps({"value": "device/model"}))

        result = self.apply(shell=["DEPLOY_AGENTS=(claude pi)"], setup=setup)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        settings = json.loads((self.home / ".config/magpie/settings.json").read_text())
        self.assertEqual(settings["pickedModels"]["dsh"], ["device/model"])
        self.assertIn("pi", settings["pickedModels"])
        self.assertEqual(json.loads((self.state / "visible.json").read_text())["dsh"], "device-provider")
        self.assertEqual(self.dsh_compact_value(), "device/model")
        self.assertFalse(any(command.startswith(("dsh ", "visible dsh "))
                             for command in self.commands()))
        self.assertNotIn("wiring|dsh|", self.state_file().read_text())
        result = self.apply(shell=["DEPLOY_AGENTS=(claude pi dsh)"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("dsh group/workhorse", self.commands())
        self.assertIn("wiring|dsh|group/workhorse", self.state_file().read_text())
        self.assertNotIn("selection|dsh|excluded", self.state_file().read_text())
    def test_an_agent_selection_without_dsh_leaves_compaction_alone(self):
        # The public bootstrap resolves DOTFILES_AGENTS (or --agents) into
        # DEPLOY_AGENTS before it sources the engine. A selection that leaves
        # DSH out must not touch its compaction field even though the wiring
        # row is enabled and Magpie-owned.
        result = self.apply(shell=["DEPLOY_AGENTS=(claude pi)"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.dsh_compact_value(), "")
        self.assertEqual(self.dsh_compact_commands(), [])
    def test_an_agent_selection_with_dsh_keeps_the_compaction_route(self):
        result = self.apply(shell=["DEPLOY_AGENTS=(claude pi dsh)"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.dsh_compact_value(), "group/workhorse")
        self.assertEqual(self.dsh_compact_commands(),
                         ["dsh compact_model", "dsh compact_model group/workhorse"])
    def test_the_apply_fails_closed_on_a_malformed_getter_answer(self):
        # The fake CLI prints a successful but unparsable answer at the process
        # boundary. Apply must not treat it as an unset field and must never
        # hand an invented value to the setter. The pinned answers themselves
        # (default, matching, other value) are covered through apply above and
        # through status below; no private getter is called here.
        for output in (
            "garbage",
            "DeepSeek Harness compaction model surprise",
            "DeepSeek Harness compaction model magpie/group",
            "DeepSeek Harness compaction model magpie//workhorse",
            "DeepSeek Harness compaction model magpie/group/workhorse/extra",
        ):
            with self.subTest(output=output):
                result = self.apply(environment={"FAKE_MAGPIE_DSH_COMPACT_GET_OUTPUT": output})
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("cannot read the DeepSeek Harness compaction model", result.stderr)
                self.assertEqual(self.dsh_compact_value(), "")
                self.assertEqual([command for command in self.commands()
                                  if command == "dsh compact_model group/workhorse"], [])
    def test_the_claude_advisor_is_written_through_magpie(self):
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("claude advisor group/advisor", self.commands())
        self.assertEqual(self.claude_settings()["advisorModel"], "group/advisor[1m]")
        self.assertEqual(
            self.claude_settings()["env"]["CLAUDE_CODE_ENABLE_EXPERIMENTAL_ADVISOR_TOOL"], "1")
        recorded = self.state_file().read_text(encoding="utf-8")
        self.assertIn("claude-advisor|group/advisor", recorded)
        self.assertIn("supervision|claude|native-advisor", recorded)
        self.assertIn("supervision|minimax|native-advisor", recorded)
        self.assertIn("dotfiles: magpie: the Claude Code advisor uses group/advisor", result.stdout)
        self.assertIn("dotfiles: magpie: the claude supervision pair uses group/workhorse "
                      "and group/advisor (native-advisor)", result.stdout)
    def test_a_client_already_on_the_route_is_left_alone(self):
        # Magpie writes a context suffix beside the route, and the same route
        # under another suffix is still the same route: neither is a change.
        for value in ("group/advisor[1m]", "group/advisor[200k]", "group/advisor"):
            with self.subTest(advisor=value):
                def setup():
                    (self.home / ".claude/settings.json").write_text(
                        json.dumps({"model": "opus", "advisorModel": value}), encoding="utf-8")

                result = self.apply(setup=setup)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertNotIn("claude advisor group/advisor", self.commands())
                self.assertIn("the Claude Code advisor already uses group/advisor", result.stdout)
    def test_a_client_on_another_route_is_rewritten(self):
        def setup():
            (self.home / ".claude/settings.json").write_text(
                json.dumps({"model": "opus", "advisorModel": "group/workhorse[1m]"}),
                encoding="utf-8")

        result = self.apply(setup=setup)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("claude advisor group/advisor", self.commands())
        self.assertEqual(self.claude_settings()["advisorModel"], "group/advisor[1m]")
    def test_a_refused_write_fails_the_apply(self):
        result = self.apply(environment={"FAKE_MAGPIE_CLAUDE_NO_WRITE": "1"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("did not take group/advisor", result.stderr)
        self.assertNotIn("claude-advisor|", self.state_file().read_text(encoding="utf-8")
                         if self.state_file().exists() else "")
    def test_a_parked_catalog_row_leaves_the_advisor_alone(self):
        self.rewrite_catalog("supervision.tsv",
                             "claude|group/workhorse|group/advisor|native-advisor|yes",
                             "claude|group/workhorse|group/advisor|native-advisor|no")
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("claude advisor group/advisor", self.commands())
        recorded = self.state_file().read_text(encoding="utf-8")
        self.assertNotIn("claude-advisor|", recorded)
        self.assertNotIn("supervision|claude|", recorded)
        self.assertIn("supervision|minimax|native-advisor", recorded)
    def test_the_selection_leaves_the_claude_advisor_alone(self):
        result = self.apply(shell=["DEPLOY_AGENTS=(pi)"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("claude advisor group/advisor", self.commands())
        recorded = self.state_file().read_text(encoding="utf-8")
        self.assertIn("selection|claude|excluded", recorded)
        self.assertNotIn("claude-advisor|", recorded)
    def test_an_enabled_mechanism_without_an_adapter_stops_the_apply(self):
        self.rewrite_catalog("supervision.tsv",
                             "codex|group/advisor|group/workhorse|orchestrator|yes",
                             "codex|group/advisor|group/workhorse|profile|yes")
        result = self.apply()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("supervision agent codex names the mechanism profile", result.stderr)
        self.assertFalse(any(command.startswith(("group add ", "provider add "))
                             for command in self.commands()))
    def test_status_reports_every_pair(self):
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        opencode = self.home / ".config/opencode/opencode.jsonc"
        opencode.parent.mkdir(parents=True, exist_ok=True)
        opencode.write_text(json.dumps({
            "agent": {"workhorse": {"mode": "subagent", "model": "magpie/group/workhorse"}},
        }), encoding="utf-8")
        status = self.run_command("status")
        self.assertIn("supervision|claude|group/workhorse|group/advisor|native-advisor|on",
                      status.stdout)
        self.assertIn("supervision|minimax|group/workhorse|group/advisor|native-advisor|on",
                      status.stdout)
        self.assertIn("supervision|codex|group/advisor|group/workhorse|orchestrator|on",
                      status.stdout)
        self.assertIn("supervision|opencode|group/advisor|group/workhorse|orchestrator|on",
                      status.stdout)
        self.assertIn("supervision|pi|group/workhorse|-|route-only|gated", status.stdout)
    def test_status_fails_on_a_drifted_advisor(self):
        self.assertEqual(self.apply().returncode, 0)
        settings = self.home / ".claude/settings.json"
        device = json.loads(settings.read_text(encoding="utf-8"))
        device["advisorModel"] = "group/workhorse[1m]"
        settings.write_text(json.dumps(device), encoding="utf-8")
        status = self.run_command("status")
        self.assertNotEqual(status.returncode, 0)
        self.assertIn("supervision|claude|group/workhorse|group/advisor|native-advisor|"
                      "drift (group/workhorse)", status.stdout)
    def test_status_fails_on_a_drifted_codex_workhorse(self):
        self.assertEqual(self.apply().returncode, 0)
        definition = self.home / ".codex/agents/workhorse.toml"
        definition.write_text('name = "workhorse"\nmodel = "group/advisor"\n',
                              encoding="utf-8")
        status = self.run_command("status")
        self.assertNotEqual(status.returncode, 0)
        self.assertIn("supervision|codex|group/advisor|group/workhorse|orchestrator|"
                      "drift (group/advisor)", status.stdout)
    def test_status_reports_an_excluded_pair_as_gated(self):
        result = self.apply(shell=["DEPLOY_AGENTS=(pi)"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        status = self.run_command("status")
        self.assertIn("supervision|claude|group/workhorse|group/advisor|native-advisor|gated",
                      status.stdout)
        self.assertIn("supervision|minimax|group/workhorse|group/advisor|native-advisor|gated",
                      status.stdout)
    def test_status_reports_an_unimplemented_pair_as_a_failure(self):
        self.assertEqual(self.apply().returncode, 0)
        self.run_command("status")
        managed = self.home / ".config/dotfiles/magpie/supervision.tsv"
        managed.write_text(managed.read_text(encoding="utf-8").replace(
            "codex|group/advisor|group/workhorse|orchestrator|yes",
            "codex|group/advisor|group/workhorse|profile|yes"), encoding="utf-8")
        status = self.run_command("status")
        self.assertNotEqual(status.returncode, 0)
        self.assertIn("supervision|codex|group/advisor|group/workhorse|profile|unimplemented",
                      status.stdout)


class MagpieProviderSwitchTests(MagpieApplyHarness, unittest.TestCase):
    """The providers.tsv enabled field switches a provider and all its models."""

    def set_provider_enabled(self, role, enabled):
        path = self.catalog / "providers.tsv"
        text = path.read_text(encoding="utf-8")
        lines = text.splitlines(keepends=True)
        for index, line in enumerate(lines):
            if line.startswith(role + "|"):
                ending = "\n" if line.endswith("\n") else ""
                fields = line.rstrip("\n").split("|")
                fields[4] = enabled
                lines[index] = "|".join(fields) + ending
                break
        else:
            self.fail("providers.tsv has no %s row" % role)
        path.write_text("".join(lines), encoding="utf-8")

    def set_kimi_enabled(self, enabled):
        self.set_provider_enabled("kimi-code-cn", enabled)

    def assert_kimi_hidden(self):
        groups = json.loads((self.state / "groups.json").read_text(encoding="utf-8"))
        for group, models in groups.items():
            self.assertNotIn("kimi-code-cn/", models, group)
        settings = json.loads(
            (self.home / ".config/magpie/settings.json").read_text(encoding="utf-8"))
        for agent, picks in settings["pickedModels"].items():
            self.assertFalse(any(pick.startswith("kimi-code-cn/") for pick in picks), agent)
        visible = json.loads((self.state / "visible.json").read_text(encoding="utf-8"))
        for agent, names in visible.items():
            self.assertNotIn("kimi-code-cn", names.split(","), agent)
        specs = json.loads((self.state / "model-specs.json").read_text(encoding="utf-8"))
        self.assertFalse(any(model.startswith("kimi-code-cn/") for model in specs))
        state = self.state_file().read_text(encoding="utf-8")
        self.assertIn("provider|kimi-code-cn|disabled", state)

    def assert_kimi_active(self):
        groups = json.loads((self.state / "groups.json").read_text(encoding="utf-8"))
        for group in ("chatgpt", "advisor"):
            self.assertIn("kimi-code-cn/k3.1-pro:max", groups[group])
        settings = json.loads(
            (self.home / ".config/magpie/settings.json").read_text(encoding="utf-8"))
        for agent, picks in settings["pickedModels"].items():
            self.assertIn("kimi-code-cn/k3.1-pro", picks, agent)
            self.assertIn("kimi-code-cn/kimi-for-coding", picks, agent)
        visible = json.loads((self.state / "visible.json").read_text(encoding="utf-8"))
        for agent, names in visible.items():
            self.assertIn("kimi-code-cn", names.split(","), agent)
        specs = json.loads((self.state / "model-specs.json").read_text(encoding="utf-8"))
        self.assertIn("kimi-code-cn/k3.1-pro", specs)
        self.assertIn("kimi-code-cn/kimi-for-coding", specs)
        state = self.state_file().read_text(encoding="utf-8")
        self.assertIn("provider|kimi-code-cn|present", state)

    def test_the_shipped_switch_switches_kimi_off_and_is_idempotent(self):
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        commands = self.commands()
        self.assertIn("provider off kimi-code-cn", commands)
        self.assertNotIn("provider add kimi-code-cn", commands)
        self.assertNotIn("provider on kimi-code-cn", commands)
        self.assert_kimi_hidden()
        stored = json.loads(
            (self.home / ".config/magpie/providers.json").read_text(encoding="utf-8"))
        entry = next(item for item in stored["providers"] if item.get("id") == "kimi-code-cn")
        self.assertIs(entry.get("off"), True)
        marker = len(commands)
        second = self.apply()
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertFalse(any(command in ("provider off kimi-code-cn", "provider on kimi-code-cn")
                             for command in self.commands()[marker:]), self.commands()[marker:])
        self.healthy_client_wiring()
        status = self.run_command("status")
        self.assertEqual(status.returncode, 0, status.stdout + status.stderr)
        self.assertIn("provider|kimi-code-cn|disabled|switched off", status.stdout)
        providers = self.run_command("providers")
        self.assertEqual(providers.returncode, 0, providers.stderr)
        row = next(line for line in providers.stdout.splitlines()
                   if line.startswith("kimi-code-cn|"))
        self.assertEqual(row.split("|")[-1], "disabled")

    def test_flipping_the_one_field_switches_kimi_on_and_off(self):
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assert_kimi_hidden()
        marker = len(self.commands())

        self.set_kimi_enabled("yes")
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual([command for command in self.commands()[marker:]
                          if command in ("provider off kimi-code-cn", "provider on kimi-code-cn",
                                         "provider add kimi-code-cn")],
                         ["provider on kimi-code-cn"])
        self.assert_kimi_active()

        marker = len(self.commands())
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(any(command in ("provider off kimi-code-cn", "provider on kimi-code-cn")
                             for command in self.commands()[marker:]), self.commands()[marker:])
        self.healthy_client_wiring()
        status = self.run_command("status")
        self.assertEqual(status.returncode, 0, status.stdout + status.stderr)
        self.assertIn("provider|kimi-code-cn|present|credential owned", status.stdout)

        self.set_kimi_enabled("no")
        marker = len(self.commands())
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual([command for command in self.commands()[marker:]
                          if command in ("provider off kimi-code-cn", "provider on kimi-code-cn",
                                         "provider add kimi-code-cn")],
                         ["provider off kimi-code-cn"])
        groups = json.loads((self.state / "groups.json").read_text(encoding="utf-8"))
        for group, models in groups.items():
            self.assertNotIn("kimi-code-cn/", models, group)
        settings = json.loads(
            (self.home / ".config/magpie/settings.json").read_text(encoding="utf-8"))
        for agent, picks in settings["pickedModels"].items():
            self.assertFalse(any(pick.startswith("kimi-code-cn/") for pick in picks), agent)
        visible = json.loads((self.state / "visible.json").read_text(encoding="utf-8"))
        for agent, names in visible.items():
            self.assertNotIn("kimi-code-cn", names.split(","), agent)
        state = self.state_file().read_text(encoding="utf-8")
        self.assertIn("provider|kimi-code-cn|disabled", state)

    def assert_provider_hidden(self, role):
        groups = json.loads((self.state / "groups.json").read_text(encoding="utf-8"))
        for group, models in groups.items():
            self.assertNotIn(role + "/", models, group)
        settings = json.loads(
            (self.home / ".config/magpie/settings.json").read_text(encoding="utf-8"))
        for agent, picks in settings["pickedModels"].items():
            self.assertFalse(any(pick.startswith(role + "/") for pick in picks), agent)
        visible = json.loads((self.state / "visible.json").read_text(encoding="utf-8"))
        for agent, names in visible.items():
            self.assertNotIn(role, names.split(","), agent)
        if role == "zed":
            for agent, names in visible.items():
                self.assertNotIn("auto-gpt-6-luna", names.split(","), agent)
            for agent, picks in settings["pickedModels"].items():
                self.assertNotIn("auto/gpt-6-luna", picks, agent)
        state = self.state_file().read_text(encoding="utf-8")
        self.assertIn("provider|" + role + "|disabled", state)

    def assert_provider_visible(self, role, model):
        settings = json.loads(
            (self.home / ".config/magpie/settings.json").read_text(encoding="utf-8"))
        for agent, picks in settings["pickedModels"].items():
            self.assertIn(model, picks, agent)
        visible = json.loads((self.state / "visible.json").read_text(encoding="utf-8"))
        for agent, names in visible.items():
            self.assertIn(role, names.split(","), agent)
        if role == "zed":
            for agent, picks in settings["pickedModels"].items():
                self.assertIn("auto/gpt-6-luna", picks, agent)
            for agent, names in visible.items():
                self.assertIn("auto-gpt-6-luna", names.split(","), agent)
        specs = json.loads((self.state / "model-specs.json").read_text(encoding="utf-8"))
        self.assertIn(model, specs)
        state = self.state_file().read_text(encoding="utf-8")
        self.assertIn("provider|" + role + "|present", state)

    def test_the_shipped_switch_turns_zed_off_and_is_idempotent(self):
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        commands = self.commands()
        self.assertIn("provider off zed", commands)
        self.assertNotIn("provider add zed", commands)
        self.assertNotIn("provider on zed", commands)
        self.assert_provider_hidden("zed")
        stored = json.loads(
            (self.home / ".config/magpie/providers.json").read_text(encoding="utf-8"))
        entry = next(item for item in stored["providers"] if item.get("id") == "zed")
        self.assertIs(entry.get("off"), True)
        marker = len(commands)
        second = self.apply()
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertFalse(any(command in ("provider off zed", "provider on zed")
                             for command in self.commands()[marker:]), self.commands()[marker:])
        self.healthy_client_wiring()
        status = self.run_command("status")
        self.assertEqual(status.returncode, 0, status.stdout + status.stderr)
        self.assertIn("provider|zed|disabled|switched off", status.stdout)
        self.assertIn("route|auto-gpt-6-luna|disabled", status.stdout)
        self.assertNotIn("spec|zed/gpt-6-luna", status.stdout)
        providers = self.run_command("providers")
        self.assertEqual(providers.returncode, 0, providers.stderr)
        row = next(line for line in providers.stdout.splitlines()
                   if line.startswith("zed|"))
        self.assertEqual(row.split("|")[-1], "disabled")

    def test_flipping_the_one_field_switches_zed_on_and_off(self):
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assert_provider_hidden("zed")
        marker = len(self.commands())

        self.set_provider_enabled("zed", "yes")
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual([command for command in self.commands()[marker:]
                          if command in ("provider off zed", "provider on zed",
                                         "provider add zed")],
                         ["provider on zed"])
        self.assert_provider_visible("zed", "zed/gpt-6-luna")

        marker = len(self.commands())
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(any(command in ("provider off zed", "provider on zed")
                             for command in self.commands()[marker:]), self.commands()[marker:])
        self.healthy_client_wiring()
        status = self.run_command("status")
        self.assertEqual(status.returncode, 0, status.stdout + status.stderr)
        self.assertIn("provider|zed|present|credential owned", status.stdout)
        self.assertIn("route|auto-gpt-6-luna|auto/gpt-6-luna", status.stdout)

        self.set_provider_enabled("zed", "no")
        marker = len(self.commands())
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual([command for command in self.commands()[marker:]
                          if command in ("provider off zed", "provider on zed",
                                         "provider add zed")],
                         ["provider off zed"])
        self.assert_provider_hidden("zed")

    def test_switching_a_required_provider_off_and_on_uses_the_same_field(self):
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        marker = len(self.commands())

        self.set_provider_enabled("openai", "no")
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual([command for command in self.commands()[marker:]
                          if command in ("provider off openai", "provider on openai",
                                         "provider add openai")],
                         ["provider off openai"])
        self.assert_provider_hidden("openai")

        marker = len(self.commands())
        self.set_provider_enabled("openai", "yes")
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual([command for command in self.commands()[marker:]
                          if command in ("provider off openai", "provider on openai",
                                         "provider add openai")],
                         ["provider on openai"])
        self.assert_provider_visible("openai", "openai/gpt-6.3-astra")


class MagpieSwitchTests(unittest.TestCase):
    """The bootstrap switch decides whether the gateway is wired."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="dotfiles-magpie-switch-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.home = self.root / "device"
        self.chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        self.env = {key: value for key, value in os.environ.items()
                    if not key.startswith(("DOTFILES_", "XDG_", "PIXI_", "BUN_", "CARGO_", "RUSTUP_", "UV_",
                                           "NPM_", "ATUIN_", "KIMI_", "PI_", "OPENCODE_", "CODEX_", "CLAUDE_"))
                    and key not in ("GLM_API_TOKEN", "KIMI_API_KEY", "GLM_BASE_URL", "HTTP_PROXY_URL",
                                    "NODE_OPTIONS", "ENV", "BASH_ENV", "ANTHROPIC_AUTH_TOKEN", "CONTEXT7_TOKEN")}
        self.env.update(HOME=str(self.root / "original"), PATH="/usr/bin:/bin",
                        DOTFILES_SKILLS_DIR=str(SOURCE / "tests/fixtures/skill-library"))

    def plan(self, *arguments, environment=None):
        result = subprocess.run(["/bin/bash", str(SOURCE / "bootstrap.sh"), "--home", str(self.home),
                                 "--plan", *arguments], cwd=SOURCE, env=environment or self.env,
                                capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def test_the_macos_plan_wires_the_gateway(self):
        plan = self.plan("--platform", "macos")
        self.assertTrue(plan["magpie"])
        self.assertIn("magpie-apply", plan["actions"])
        self.assertLess(plan["actions"].index("magpie-apply"), plan["actions"].index("prepare-shell"))

    def test_the_switch_removes_the_step_and_says_why(self):
        for arguments, environment in ((["--no-magpie"], None), ([], dict(DOTFILES_MAGPIE="false"))):
            with self.subTest(arguments=arguments):
                plan = self.plan("--platform", "macos", *arguments,
                                 environment=dict(self.env, **(environment or {})))
                self.assertFalse(plan["magpie"])
                self.assertNotIn("magpie-apply", plan["actions"])
    def test_the_linux_and_wsl_plans_wire_the_gateway(self):
        for platform in ("linux", "wsl"):
            with self.subTest(platform=platform):
                plan = self.plan("--platform", platform)
                self.assertTrue(plan["magpie"])
                self.assertIn("magpie-apply", plan["actions"])
                self.assertLess(plan["actions"].index("magpie-apply"), plan["actions"].index("prepare-shell"))

    def test_the_switch_removes_the_step_on_a_headless_host(self):
        for arguments, environment in ((["--no-magpie"], None), ([], dict(DOTFILES_MAGPIE="false"))):
            with self.subTest(arguments=arguments):
                plan = self.plan("--platform", "linux", *arguments,
                                 environment=dict(self.env, **(environment or {})))
                self.assertFalse(plan["magpie"])
                self.assertNotIn("magpie-apply", plan["actions"])

    def test_the_windows_plan_reports_no_gateway_and_fails_nothing(self):
        plan = self.plan("--platform", "windows", "--arch", "x86_64")
        self.assertFalse(plan["magpie"])
        self.assertNotIn("magpie-apply", plan["actions"])

    def test_full_bootstrap_guard_preserves_client_settings_on_a_synthetic_home(self):
        # A full bootstrap with the gateway enabled probes the real account's
        # loopback port, so the guard refuses a synthetic home before creating
        # any state. This replaces the earlier failed-bootstrap snapshot-cleanup
        # scenario: a synthetic home can no longer reach the snapshot step, and
        # faking a bypass in production to keep that assertion is not allowed.
        # The snapshot-cleanup assertion is therefore retired, not weakened.
        settings = self.home / ".claude/settings.json"
        settings.parent.mkdir(parents=True)
        settings.write_text('{"model":"opus"}\n', encoding="utf-8")
        environment = dict(self.env, DOTFILES_PIXI_BIN="/usr/bin/false")
        result = subprocess.run(["/bin/bash", str(SOURCE / "bootstrap.sh"), "--source", str(SOURCE),
                                 "--home", str(self.home), "--platform", "macos"],
                                cwd=SOURCE, env=environment, capture_output=True, text=True, timeout=120)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("simulated or foreign home", result.stderr)
        self.assertIn("--no-magpie", result.stderr)
        # The guard fires before the snapshot and installer steps, so even a
        # failing pixi is never reached and the pre-existing client settings
        # survive byte-for-byte.
        self.assertNotIn("install-managers.pixi", result.stderr)
        self.assertEqual(settings.read_text(encoding="utf-8"), '{"model":"opus"}\n')
        # No target-home state means no temporary snapshot and no backups tree.
        self.assertEqual(list((self.home / ".cache/tmp").glob("magpie-clients.*")), [])
        self.assertFalse((self.home / ".local/state/dotfiles/magpie/backups").exists())
        self.assertEqual([path for path in self.home.rglob("*") if path.is_file()], [settings])

    def test_a_restricted_apply_says_why_the_gateway_is_skipped(self):
        if not self.chezmoi:
            self.skipTest("actual apply requires chezmoi")
        environment = dict(self.env, DOTFILES_CHEZMOI_BIN=self.chezmoi)
        result = subprocess.run(["/bin/bash", str(SOURCE / "bootstrap.sh"), "--source", str(SOURCE),
                                 "--home", str(self.home), "--platform", "linux", "--apply-only"],
                                cwd=SOURCE, env=environment, capture_output=True, text=True, timeout=300)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("dotfiles: magpie: skipped;", result.stdout)

    def test_restricted_modes_keep_the_compaction_step_out(self):
        # DSH compaction lives inside magpie-apply, so a restricted bootstrap
        # that skips the step cannot reach the compaction field.
        for arguments in (["--apply-only"], ["--agents-only"]):
            with self.subTest(arguments=arguments):
                plan = self.plan("--platform", "macos", *arguments)
                self.assertNotIn("magpie-apply", plan["actions"])


class MagpieCommandTests(MagpieApplyHarness, unittest.TestCase):
    """The managed command runs the same engine the deployment step runs.

    Shares the apply harness through MagpieApplyHarness (not through
    MagpieApplyTests): unittest collects inherited test methods, so
    subclassing the apply case class re-ran all 144 apply tests a second
    time under this class. Only the command-specific cases below run here.
    """

    def catalog_column(self, name, column):
        values = {}
        for line in (CATALOG / name).read_text(encoding="utf-8").splitlines():
            if not line or line.startswith("#"):
                continue
            fields = line.split("|")
            values[fields[0]] = fields[column]
        return values

    def healthy_gateway(self):
        """A gateway that answers with every provider, group, visibility and pick."""
        self.healthy_client_wiring()
        recorded = self.state_file()
        if not recorded.exists():
            recorded.parent.mkdir(parents=True, exist_ok=True)
            recorded.write_text("wiring|codex|group/advisor\n", encoding="utf-8")
        self.state.mkdir(parents=True, exist_ok=True)
        (self.state / "providers.json").write_text(
            json.dumps(["codex", "opencode-go", "kimi-code-cn", "minimax-cn", "openai", "zed"]),
            encoding="utf-8")
        specs = {}
        for model, context, reasoning in self.catalog_specs():
            entry = {"context": int(context), "custom": True}
            if reasoning:
                entry["reasoning"] = reasoning
            specs[model] = entry
        (self.state / "model-specs.json").write_text(json.dumps(specs), encoding="utf-8")
        enabled_providers = self.enabled_provider_presets()
        providers_path = self.home / ".config/magpie/providers.json"
        providers_path.parent.mkdir(parents=True, exist_ok=True)
        providers_path.write_text(json.dumps({
            "providers": [
                {"id": preset, "off": True}
                for preset, active in sorted(enabled_providers.items())
                if not active
            ] + [
                {"id": preset}
                for preset in ("codex", "opencode-go", "minimax-cn", "openai", "zed")
                if enabled_providers.get(preset, True)
            ],
            "groups": [{"id": group, "context": -1} for group in self.catalog_column("groups.tsv", 1)],
        }), encoding="utf-8")
        (self.state / "groups.json").write_text(json.dumps({
            "chatgpt": "openai/gpt-6.3-astra:medium,openai/gpt-6.1-sol:medium,openai/gpt-6.1-terra:high,codex/gpt-6.3-astra:medium,codex/gpt-6.1-sol:medium,codex/gpt-6.1-terra:high",
            "workhorse": "minimax-cn/DeepSeek-Flash:max,opencode-go/deepseek-v4.1-flash:max",
            "auto-gpt-6-astra": "codex/gpt-6.3-astra:medium,openai/gpt-6.3-astra:medium",
            "advisor": "minimax-cn/MiniMax-M4:max,codex/gpt-6.3-astra:medium,openai/gpt-6.3-astra:medium,codex/gpt-6.2-sol:medium",
        }), encoding="utf-8")
        (self.state / "visible.json").write_text(
            json.dumps({agent: self.effective_visible_names(names)
                        for agent, names in self.catalog_column("visible.tsv", 1).items()}),
            encoding="utf-8")
        settings = self.home / ".config/magpie/settings.json"
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text(json.dumps({
            "pickedModels": {
                agent: self.effective_picked_entries(picks).split(",")
                for agent, picks in self.catalog_column("picked.tsv", 1).items()
            },
        }), encoding="utf-8")
        spec = "@magpie-community/opencode-zed-auth@0.1.19"
        (self.state / "plugins.json").write_text(
            json.dumps({"loaded": [{"spec": spec}], "plugins": [{"spec": spec}]}), encoding="utf-8")
        (self.state / "proxy.txt").write_text(json.dumps("http://127.0.0.1:7897"), encoding="utf-8")
        (self.state / "dsh-compact.json").write_text(
            json.dumps({"value": "group/workhorse"}), encoding="utf-8")

    def test_every_catalog_reaches_the_managed_home(self):
        managed = SOURCE / "dot_config/dotfiles/magpie"
        for name in CATALOGS:
            with self.subTest(catalog=name):
                wrapper = managed / f"{name}.tmpl"
                self.assertTrue(wrapper.is_file(), wrapper)
                self.assertEqual(wrapper.read_text(encoding="utf-8").strip(),
                                 '{{ include "deployment/magpie/%s" }}' % name)

    def test_the_command_applies_the_same_engine(self):
        self.seed_home()
        result = self.run_command("apply")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("provider add codex", self.commands())
        self.assertFalse(any("sk-fixture" in command for command in self.commands()))
        self.assertTrue(self.state_file().is_file())

    def test_status_respects_the_last_dsh_exclusion(self):
        result = self.apply(shell=["DEPLOY_AGENTS=(claude pi)"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.healthy_gateway()
        settings = self.home / ".config/magpie/settings.json"
        data = json.loads(settings.read_text())
        data["pickedModels"]["dsh"] = ["device/model"]
        settings.write_text(json.dumps(data))
        (self.state / "dsh-compact.json").write_text(json.dumps({"value": "device/model"}))
        result = self.run_command("status")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("wiring|dsh|excluded", result.stdout)
        self.assertNotIn("dsh-compact|drift", result.stdout)
        self.assertNotIn("picked dsh", result.stderr)

    def test_status_reports_model_contexts_and_drift(self):
        self.assertEqual(self.apply().returncode, 0)
        self.healthy_client_wiring()
        status = self.run_command("status")
        self.assertEqual(status.returncode, 0, status.stdout + status.stderr)
        self.assertIn("spec|openai/gpt-6.3-astra|272000", status.stdout)
        self.assertIn("spec|minimax-cn/MiniMax-M4|1000000", status.stdout)
        self.assertIn("reasoning|minimax-cn/DeepSeek-Flash|max", status.stdout)
        self.assertIn("reasoning|openai/gpt-6.3-astra|low,high,max", status.stdout)
        self.assertIn("group-context|advisor|smallest", status.stdout)
        for agent in ("claude", "codex", "opencode", "pi", "dsh"):
            self.assertIn(f"effort|{agent}|max", status.stdout)
        self.assertIn("effort|minimax-code|client-default", status.stdout)
        self.assertIn("effort|dsh-tui|inherited", status.stdout)

        providers_path = self.home / ".config/magpie/providers.json"
        providers = json.loads(providers_path.read_text())
        group = next(group for group in providers["groups"] if group["id"] == "advisor")
        group["context"] = 0
        providers_path.write_text(json.dumps(providers))
        status = self.run_command("status")
        self.assertNotEqual(status.returncode, 0)
        self.assertIn("group-context|advisor|largest", status.stdout)
        self.assertIn("context of group advisor", status.stderr)

        path = self.state / "model-specs.json"
        specs = json.loads(path.read_text())
        specs["openai/gpt-6.3-astra"]["reasoning"] = "low"
        path.write_text(json.dumps(specs))
        status = self.run_command("status")
        self.assertNotEqual(status.returncode, 0)
        self.assertIn("reasoning|openai/gpt-6.3-astra|low", status.stdout)
        self.assertIn("spec openai/gpt-6.3-astra", status.stderr)

        specs = json.loads(path.read_text())
        specs["openai/gpt-6.3-astra"]["context"] = 922000
        path.write_text(json.dumps(specs))
        status = self.run_command("status")
        self.assertNotEqual(status.returncode, 0)
        self.assertIn("spec|openai/gpt-6.3-astra|922000", status.stdout)
        self.assertIn("spec openai/gpt-6.3-astra", status.stderr)

    def test_status_prints_a_long_vendor_reasoning_list_without_its_source(self):
        self.assertEqual(self.apply().returncode, 0)
        self.healthy_client_wiring()
        levels = "none,minimal,low,medium,high,xhigh,max"
        (self.state / "vendor-reasoning.json").write_text(json.dumps({
            "openai/gpt-6.3-astra": levels,
        }), encoding="utf-8")
        status = self.run_command("status")
        self.assertEqual(status.returncode, 0, status.stdout + status.stderr)
        self.assertIn(f"\nreasoning|openai/gpt-6.3-astra|{levels}\n", status.stdout)

    def test_status_reports_a_missing_gateway_without_crashing(self):
        self.seed_home()
        result = self.run_command("status", environment={"FAKE_MAGPIE_FAIL_STATUS": "1"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("gateway|http://127.0.0.1:3425|does not answer", result.stdout)
        self.assertNotIn("unbound variable", result.stderr)

    def test_the_status_exits_zero_on_a_healthy_gateway(self):
        self.seed_home()
        self.healthy_gateway()
        result = self.run_command("status")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("gateway|", result.stdout)
        self.assertIn("group|workhorse|", result.stdout)
        self.assertIn("wiring|pi|group/workhorse", result.stdout)

    def test_recovery_checks_a_changed_proxy_but_ignores_a_temporary_listener(self):
        self.seed_home()
        self.healthy_gateway()
        endpoint = "http://127.0.0.1:7890"
        env = {"MAGPIE_PROXY_URL": endpoint}
        drift = self.run_command("status", "--check-proxy", environment=env)
        self.assertNotEqual(drift.returncode, 0)
        self.assertIn("matching proxy", drift.stderr)
        env.update(DEPLOY_PROXY_PID="12345", DEPLOY_PROXY_URL=endpoint)
        temporary = self.run_command("status", "--check-proxy", environment=env)
        self.assertEqual(temporary.returncode, 0, temporary.stdout + temporary.stderr)
        self.assertIn("proxy|http://127.0.0.1:7897", temporary.stdout)

    def test_the_status_accepts_the_migrated_claude_policy_without_a_subagent_key(self):
        self.seed_home()
        self.healthy_gateway()
        settings = json.loads((self.home / ".claude/settings.json").read_text(encoding="utf-8"))
        env = settings["env"]
        for key in ("ANTHROPIC_DEFAULT_FABLE_MODEL", "ANTHROPIC_DEFAULT_OPUS_MODEL",
                    "ANTHROPIC_DEFAULT_SONNET_MODEL"):
            self.assertEqual(env[key], "group/workhorse", key)
        for key in ("ANTHROPIC_DEFAULT_HAIKU_MODEL", "ANTHROPIC_SMALL_FAST_MODEL",
                    "CLAUDE_CODE_AUTO_MODE_MODEL"):
            self.assertEqual(env[key], "group/workhorse", key)
        self.assertNotIn("CLAUDE_CODE_SUBAGENT_MODEL", env)
        result = self.run_command("status")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("wiring|claude|group/workhorse", result.stdout)
        self.assertNotIn("drift", result.stdout)
        self.assertNotIn("wiring claude", result.stderr)

    def test_the_status_preserves_an_explicit_device_subagent_override(self):
        self.seed_home()
        self.healthy_gateway()
        claude = self.home / ".claude/settings.json"
        settings = json.loads(claude.read_text(encoding="utf-8"))
        settings["env"]["CLAUDE_CODE_SUBAGENT_MODEL"] = "device/custom-model"
        claude.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
        result = self.run_command("status")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("drift", result.stdout)
        self.assertNotIn("wiring claude", result.stderr)
        # A device-owned key is neither deployment wiring nor drift: status is
        # read-only and leaves the explicit override exactly as it found it.
        after = json.loads(claude.read_text(encoding="utf-8"))
        self.assertEqual(after["env"]["CLAUDE_CODE_SUBAGENT_MODEL"], "device/custom-model")

    def test_the_status_reports_drift_for_a_wrong_background_alias(self):
        for key in ("ANTHROPIC_DEFAULT_HAIKU_MODEL", "ANTHROPIC_SMALL_FAST_MODEL"):
            with self.subTest(key=key):
                self.seed_home()
                self.healthy_gateway()
                claude = self.home / ".claude/settings.json"
                settings = json.loads(claude.read_text(encoding="utf-8"))
                # The conductor group is the old value; a background alias that
                # still points there is drift under the new policy.
                settings["env"][key] = "group/conductor"
                claude.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
                result = self.run_command("status")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("wiring|claude|drift (env.%s)" % key, result.stdout)
                self.assertIn("wiring claude", result.stderr)

    def test_the_status_reports_drift_for_a_wrong_classifier(self):
        self.seed_home()
        self.healthy_gateway()
        claude = self.home / ".claude/settings.json"
        settings = json.loads(claude.read_text(encoding="utf-8"))
        settings["env"]["CLAUDE_CODE_AUTO_MODE_MODEL"] = "group/conductor"
        claude.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
        result = self.run_command("status")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("wiring|claude|drift (env.CLAUDE_CODE_AUTO_MODE_MODEL)", result.stdout)
        self.assertIn("wiring claude", result.stderr)

    def test_the_status_names_the_drifted_client_wiring(self):
        self.seed_home()
        self.healthy_gateway()
        claude = self.home / ".claude/settings.json"
        settings = json.loads(claude.read_text(encoding="utf-8"))
        settings["env"]["ANTHROPIC_DEFAULT_SONNET_MODEL"] = "group/conductor"
        claude.write_text(json.dumps(settings), encoding="utf-8")
        pi = self.home / ".pi/agent/settings.json"
        settings = json.loads(pi.read_text(encoding="utf-8"))
        settings["defaultProvider"] = "other"
        pi.write_text(json.dumps(settings), encoding="utf-8")
        result = self.run_command("status")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("wiring|claude|drift (env.ANTHROPIC_DEFAULT_SONNET_MODEL)", result.stdout)
        self.assertIn("wiring|pi|drift (defaultProvider)", result.stdout)
        self.assertIn("wiring claude", result.stderr)
        self.assertIn("wiring pi", result.stderr)

    def test_the_status_names_a_missing_client_file_and_model_file(self):
        self.seed_home()
        self.healthy_gateway()
        (self.home / ".claude/settings.json").unlink()
        (self.home / ".pi/agent/models.json").unlink()
        result = self.run_command("status")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("wiring|claude|missing", result.stdout)
        self.assertIn("models|pi|missing", result.stdout)
        self.assertIn("wiring claude", result.stderr)
        self.assertIn("models pi", result.stderr)

    def test_the_status_reports_the_dsh_group_and_the_official_row(self):
        self.seed_home()
        self.healthy_gateway()
        result = self.run_command("status")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("wiring|dsh|group/workhorse", result.stdout)
        self.assertIn("dsh-official-row|default|present", result.stdout)
        self.assertIn("dsh-compact|group/workhorse", result.stdout)

    def test_the_status_reports_the_advisor_on(self):
        self.seed_home()
        self.healthy_gateway()
        result = self.run_command("status")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("advisor|minimax-code|on|custom_provider:magpie/group~advisor",
                      result.stdout)
        self.assertNotIn("device-owned-official-key", result.stdout)

    def test_the_status_reports_advisor_drift_with_key_paths_only(self):
        self.seed_home()
        self.healthy_gateway()
        config = self.minimax_config()
        config.write_text(config.read_text(encoding="utf-8").replace(
            "  mode: tool", "  mode: proactive").replace(
            "model: custom_provider:magpie/group~advisor",
            "model: custom_provider:magpie/group~workhorse"), encoding="utf-8")
        result = self.run_command("status")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("advisor|minimax-code|drift (advisor.mode,defaultAdvisor.model)",
                      result.stdout)
        self.assertIn("minimax-advisor", result.stderr)
        self.assertNotIn("group~workhorse", result.stdout)
        self.assertNotIn("device-owned-official-key", result.stdout)

    def test_the_status_reports_an_unreadable_advisor_configuration(self):
        self.seed_home()
        self.healthy_gateway()
        self.minimax_config().unlink()
        result = self.run_command("status")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("advisor|minimax-code|unreadable", result.stdout)
        self.assertIn("minimax-advisor", result.stderr)

    def test_the_status_prints_no_advisor_line_when_the_agent_is_excluded(self):
        result = self.apply(shell=["DEPLOY_AGENTS=(claude pi)"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.healthy_gateway()
        result = self.run_command("status")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("wiring|minimax-code|excluded", result.stdout)
        self.assertNotIn("advisor|minimax-code", result.stdout)

    def test_the_status_prints_no_advisor_line_when_the_row_is_not_magpie_owned(self):
        for row in ("minimax-code|group/workhorse|magpie|no|-",
                    "minimax-code|group/workhorse|repo|yes|-"):
            with self.subTest(row=row):
                self.seed_home()
                self.healthy_gateway()
                self.run_command("providers")
                catalog = self.home / ".config/dotfiles/magpie/wiring.tsv"
                catalog.write_text(catalog.read_text(encoding="utf-8").replace(
                    "minimax-code|group/workhorse|magpie|yes|-", row), encoding="utf-8")
                result = self.run_command("status")
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertNotIn("advisor|minimax-code", result.stdout)
                self.assertNotIn("minimax-advisor", result.stderr)

    def test_the_status_reports_a_matched_compaction_setting(self):
        # The live field, not the recorded intent, is the evidence of health.
        self.seed_home()
        self.healthy_gateway()
        result = self.run_command("status")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("dsh-compact|group/workhorse", result.stdout)
        self.assertNotIn("dsh-compact", result.stderr)

    def test_the_status_reports_a_drifted_compaction_setting(self):
        self.seed_home()
        self.healthy_gateway()
        (self.state / "dsh-compact.json").write_text(
            json.dumps({"value": "codex/gpt-6-luna"}), encoding="utf-8")
        result = self.run_command("status")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("dsh-compact|drift (codex/gpt-6-luna)", result.stdout)
        self.assertIn("dsh-compact", result.stderr)

    def test_recorded_compaction_intent_never_claims_health(self):
        # A state.tsv that says the route was applied is not health: an unset
        # live field is drift even when the recorded intent says otherwise.
        self.seed_home()
        self.healthy_gateway()
        (self.state / "dsh-compact.json").unlink()
        recorded = self.state_file()
        recorded.parent.mkdir(parents=True, exist_ok=True)
        recorded.write_text("dsh-compact|group/workhorse\ncodex-guard|unchanged\n", encoding="utf-8")
        result = self.run_command("status")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("dsh-compact|drift (default)", result.stdout)
        self.assertIn("dsh-compact", result.stderr)

    def test_the_status_reports_an_unreadable_compaction_setting(self):
        # A successful but malformed getter answer is not an absent field.
        self.seed_home()
        self.healthy_gateway()
        result = self.run_command("status", environment={
            "FAKE_MAGPIE_DSH_COMPACT_GET_OUTPUT": "garbage"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("dsh-compact|unreadable", result.stdout)
        self.assertIn("dsh-compact", result.stderr)

    def test_the_status_reports_the_four_visibility_rows(self):
        self.seed_home()
        self.healthy_gateway()
        result = self.run_command("status")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for agent in ("claude", "codex", "pi", "dsh"):
            names = self.effective_visible_names(self.catalog_column("visible.tsv", 1)[agent])
            self.assertIn("visible|" + agent + "|" + names, result.stdout)

    def test_route_aliases_use_the_actual_wiring_without_contacting_magpie(self):
        for client, alias in (("minimax", "mcode"), ("minimax", "minimax-code"), ("dsh", "dsh-tui")):
            result = self.run_command("routes", alias)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, self.run_command("routes", client).stdout)
        self.assertFalse(self.commands())

    def test_ask_previews_locally_and_sends_only_an_explicit_brief(self):
        self.seed_home()
        self.healthy_gateway()
        brief = "Synthetic fixture\nCheck the revised total of 42."
        for task, group in (("work", "workhorse"), ("plan", "advisor"),
                            ("verify", "advisor"), ("blocked", "advisor")):
            with self.subTest(task=task):
                before = list(self.server.completions)
                plan = self.run_command("ask", task, brief=brief)
                self.assertEqual(plan.returncode, 0, plan.stderr)
                self.assertIn("group/" + group, plan.stdout)
                self.assertNotIn(brief, plan.stdout)
                self.assertEqual(self.server.completions, before)
                sent = self.run_command("ask", task, "--send", brief=brief)
                self.assertEqual(sent.returncode, 0, sent.stderr)
                self.assertEqual(sent.stdout.strip(), "pong")
                self.assertEqual(self.server.completions, before + ["group/" + group])
                request = self.server.last_request
                self.assertNotIn("tools", request)
                self.assertEqual(len(request["messages"]), 2)
                self.assertEqual(request["messages"][1], {"role": "user", "content": brief})
                self.assertNotIn(brief, str(self.commands()))

    def test_ask_and_status_reject_a_stale_review_group_before_spending(self):
        self.seed_home()
        self.healthy_gateway()
        path = self.state / "groups.json"
        groups = json.loads(path.read_text())
        groups["advisor"] += ",openai/gpt-6.2-sol:medium"
        groups["workhorse"] = ",".join(reversed(groups["workhorse"].split(",")))
        path.write_text(json.dumps(groups))
        status = self.run_command("status")
        self.assertNotEqual(status.returncode, 0)
        for group in ("workhorse", "advisor"):
            self.assertIn("finding|group|" + group + "|routing drift", status.stdout)
        for task in ("plan", "work"):
            result = self.run_command("ask", task, "--send", brief="test")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("routing drift", result.stderr)
        self.assertEqual(self.server.completions, [])

    def test_ask_refuses_an_unpublished_group_or_nonlocal_gateway(self):
        self.seed_home()
        self.healthy_gateway()
        self.server.models = [model for model in MODELS if model != "group/advisor"]
        result = self.run_command("ask", "blocked", "--send", brief="test")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("routing drift", result.stderr)
        result = self.run_command("ask", "plan", "--send", brief="test",
                                  environment={"FAKE_MAGPIE_GATEWAY": "http://example.invalid:3425"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("loopback gateway", result.stderr)
        self.assertEqual(self.server.completions, [])

    def test_ask_rejects_bad_inputs_and_does_not_retry_or_echo_provider_errors(self):
        self.seed_home()
        self.healthy_gateway()
        for args, brief in [(("plan", "--send"), " "), (("verify", "--send"), "a" * 32769),
                            (("other", "--send"), "x"), (("work", "--unknown"), "x")]:
            result = self.run_command("ask", *args, brief=brief)
            self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.server.completions, [])
        self.server.reject_completions = True
        result = self.run_command("ask", "verify", "--send", brief="test")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.server.completions, ["group/advisor"])
        self.assertNotIn("private-fixture-value", result.stdout + result.stderr)

    def test_the_test_command_probes_a_role_through_its_first_live_candidate(self):
        self.seed_home()
        result = self.run_command("test", "conductor.deepseek")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("role|model|state|detail", result.stdout)
        self.assertIn("conductor.deepseek|opencode-go/deepseek-v4.1-flash|ok|", result.stdout)
        self.assertEqual(self.server.completions, ["opencode-go/deepseek-v4.1-flash"])
        # The provider-level probe tests a provider's own endpoints, not the
        # model the routers hold, so the command never runs it.
        self.assertFalse(any(command.startswith("provider test") for command in self.commands()))

    def test_the_test_command_probes_every_role_by_default(self):
        self.seed_home()
        result = self.run_command("test")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for role in ("chatgpt.sol", "chatgpt.terra", "openai.sol", "openai.terra",
                     "conductor.minimax", "conductor.deepseek",
                     "workhorse.minimax", "workhorse.minimax-deepseek"):
            self.assertIn(role + "|", result.stdout)
        self.assertNotIn("conductor.kimi|", result.stdout)
        self.assertNotIn("workhorse.zed|", result.stdout)

    def test_the_test_command_reports_an_error_and_fails(self):
        self.seed_home()
        self.server.reject_completions = True
        result = self.run_command("test", "workhorse.minimax")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("private-fixture-value", result.stdout + result.stderr)
        self.assertIn("workhorse.minimax|minimax-cn/MiniMax-M3.1-Flash|error|http 500",
                      result.stdout)

    def test_the_test_command_rejects_an_unknown_role(self):
        self.seed_home()
        result = self.run_command("test", "conductor.absent")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unknown model role: conductor.absent", result.stderr)
        self.assertEqual(self.server.completions, [])

    def test_the_test_command_fails_a_role_with_no_live_candidate(self):
        self.seed_home()
        # Install the managed command and its catalog copy before mutating the
        # fixture model row the command will read.
        self.run_command("providers")
        catalog = self.home / ".config/dotfiles/magpie"
        text = (catalog / "models.tsv").read_text(encoding="utf-8").replace(
            "workhorse.minimax|minimax-cn/MiniMax-M3.1-Flash|no",
            "workhorse.minimax|minimax-cn/MiniMax-M9.9|yes")
        (catalog / "models.tsv").write_text(text, encoding="utf-8")
        result = self.run_command("test", "workhorse.minimax")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("workhorse.minimax|-|error|no candidate the gateway serves", result.stdout)
        self.assertEqual(self.server.completions, [])

    def test_the_status_reports_the_plugin_state(self):
        self.seed_home()
        self.healthy_gateway()
        result = self.run_command("status")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("plugin|zed|loaded", result.stdout)

    def test_the_status_names_a_missing_piece_and_fails(self):
        self.seed_home()
        self.healthy_gateway()
        (self.state / "providers.json").write_text(json.dumps(["codex"]), encoding="utf-8")
        result = self.run_command("status")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("missing:", result.stderr)
        self.assertIn("opencode-go", result.stderr)
        self.assertNotIn("kimi-code-cn", result.stderr)

    def test_the_status_reports_a_group_the_gateway_does_not_publish(self):
        self.seed_home()
        self.healthy_gateway()
        self.server.models = [model for model in self.server.models if model != "group/advisor"]
        result = self.run_command("status")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("finding|group|advisor|not published as a model id", result.stdout)
        self.assertIn("published group advisor", result.stderr)

    def test_the_status_reports_a_group_that_holds_an_unserved_member(self):
        self.seed_home()
        self.healthy_gateway()
        groups = json.loads((self.state / "groups.json").read_text(encoding="utf-8"))
        groups["workhorse"] = groups["workhorse"] + ",zed/gpt-9-nova:max"
        (self.state / "groups.json").write_text(json.dumps(groups), encoding="utf-8")
        result = self.run_command("status")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("finding|group|workhorse|holds unserved members: zed/gpt-9-nova", result.stdout)
        self.assertIn("unserved members of group workhorse", result.stderr)

    def test_the_status_reports_a_route_the_gateway_does_not_publish(self):
        self.seed_home()
        self.healthy_gateway()
        self.server.models = [model for model in self.server.models if model != "auto/gpt-6.1-sol"]
        result = self.run_command("status")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("route|auto-gpt-6-1-sol|not published as auto/gpt-6.1-sol", result.stdout)
        self.assertIn("published route auto-gpt-6-1-sol", result.stderr)

    def test_the_status_reports_the_chatgpt_allowance(self):
        self.seed_home()
        self.healthy_gateway()
        result = self.run_command("status", environment={"FAKE_MAGPIE_ALLOWANCE": "0"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("allowance|chatgpt|none left|resets 2026-11-21T07:12:37+08:00", result.stdout)

    def test_the_status_reports_a_readable_allowance(self):
        self.seed_home()
        self.healthy_gateway()
        result = self.run_command("status", environment={"FAKE_MAGPIE_ALLOWANCE": "42"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("allowance|chatgpt|42% left|resets 2026-11-21T07:12:37+08:00", result.stdout)

    def test_the_apply_re_asserts_a_group_routing_and_stays(self):
        self.assertEqual(self.apply().returncode, 0)
        # The gateway's routing drifts after the group was created.
        (self.state / "routing.json").write_text(json.dumps({"advisor": "rotate"}), encoding="utf-8")
        (self.state / "stays.json").write_text(json.dumps({"advisor": "session"}), encoding="utf-8")
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("the group advisor routing is rotate and stays is session", result.stdout)
        recorded = " ".join(self.commands())
        self.assertIn("group set advisor", recorded)
        self.assertIn("routing=drain", recorded)
        self.assertIn("stays=auto", recorded)

    def test_the_apply_reports_the_chatgpt_allowance_before_it_wires(self):
        result = self.apply(environment={"FAKE_MAGPIE_ALLOWANCE": "0"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("the ChatGPT account has no allowance left; it resets at 2026-11-21T07:12:37+08:00",
                      result.stdout)
        self.assertIn("a group that drains the ChatGPT account will serve its next member", result.stdout)
        allowance = result.stdout.index("the ChatGPT account has no allowance left")
        wiring = result.stdout.index("the agent codex is wired to")
        self.assertLess(allowance, wiring)

    def test_no_subcommand_prints_a_credential(self):
        self.seed_home()
        self.healthy_gateway()
        for arguments in (("providers",), ("status",)):
            with self.subTest(arguments=arguments):
                result = self.run_command(*arguments)
                self.assertNotIn("sk-fixture", result.stdout)
                self.assertNotIn("sk-fixture", result.stderr)

    @unittest.skipUnless(os.name == "posix", "POSIX credential file modes")
    def test_providers_only_resolves_private_regular_files(self):
        self.seed_home()
        self.provision(["zed"])
        stores = [self.home / ".config/dotfiles/magpie.env", self.home / ".pi/agent/auth.json"]

        def check(state):
            result = self.run_command("providers")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("sk-fixture", result.stdout + result.stderr)
            for role in ("openai", "minimax-cn"):
                row = next(line for line in result.stdout.splitlines() if line.startswith(role + "|"))
                self.assertEqual(row.split("|")[-1], state)

        for path in stores:
            path.chmod(0o600)
        check("resolves")
        for path in stores:
            path.chmod(0o640)
        check("unsafe")
        for path in stores:
            path.chmod(0o600)
            moved = path.rename(path.with_suffix(".backup"))
            path.symlink_to(moved)
        check("unsafe")

    def test_status_omits_private_proxy_details(self):
        self.seed_home()
        self.healthy_gateway()
        (self.state / "proxy.txt").write_text(json.dumps("https://proxy.invalid/private-fixture-value"))
        result = self.run_command("status")
        self.assertIn("proxy|[redacted]", result.stdout)
        self.assertNotIn("private-fixture-value", result.stdout + result.stderr)

    def test_the_providers_report_names_the_source_and_never_the_value(self):
        self.seed_home(credentials=False)
        self.provision(["zed"])
        result = self.run_command("providers")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("env:KIMI_CODE_CN_API_KEY", result.stdout)
        self.assertIn("missing", result.stdout)
        self.assertNotIn("sk-fixture", result.stdout)

    def test_the_command_refuses_a_host_that_cannot_run_magpie(self):
        self.seed_home()
        result = self.run_command("status", environment={"DEPLOY_PLATFORM": "windows"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Magpie is not available on this platform", result.stderr)

    def test_start_adopts_a_running_macos_app_gateway_without_a_native_cli(self):
        self.seed_home()
        result = self.run_command("start")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("gateway answers", result.stdout)

    def test_the_launcher_reports_the_missing_app_with_the_cask_command(self):
        launcher = self.home / ".local/bin/magpie"
        launcher.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(SOURCE / "dot_local/bin/executable_magpie", launcher)
        launcher.chmod(0o755)
        result = subprocess.run([str(launcher), "--version"],
                                env={"HOME": str(self.home), "PATH": "/usr/bin:/bin",
                                     "MAGPIE_APP": str(self.root / "no-apps/magpie.app/Contents/MacOS/magpie")},
                                capture_output=True, text=True, timeout=60)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("brew install --cask magpie", result.stderr)

    def test_the_macos_launcher_falls_back_to_the_native_cli_when_the_app_is_missing(self):
        launcher = self.home / ".local/bin/magpie"
        launcher.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(SOURCE / "dot_local/bin/executable_magpie", launcher)
        launcher.chmod(0o755)
        cli = self.home / ".local/share/dotfiles/magpie/bin/magpie"
        cli.parent.mkdir(parents=True)
        cli.write_text("#!/bin/sh\nprintf 'native %s\\n' \"$*\"\n", encoding="utf-8")
        cli.chmod(0o755)
        result = subprocess.run([str(launcher), "--version"],
                                env={"HOME": str(self.home), "PATH": "/usr/bin:/bin",
                                     "DEPLOY_PLATFORM": "macos",
                                     "MAGPIE_APP": str(self.root / "missing-app")},
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "native --version\n")

    def test_the_launcher_runs_the_app_binary(self):
        launcher = self.home / ".local/bin/magpie"
        launcher.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(SOURCE / "dot_local/bin/executable_magpie", launcher)
        launcher.chmod(0o755)
        app = self.root / "magpie.app/Contents/MacOS/magpie"
        app.parent.mkdir(parents=True, exist_ok=True)
        app.write_text("#!/bin/sh\necho \"magpie 0.1.0\"\n", encoding="utf-8")
        app.chmod(0o755)
        cli = self.root / "native-cli"
        cli.write_text("#!/bin/sh\nprintf 'native cli\\n'\n", encoding="utf-8")
        cli.chmod(0o755)
        result = subprocess.run([str(launcher), "--version"],
                                env={"HOME": str(self.home), "PATH": "/usr/bin:/bin", "MAGPIE_APP": str(app),
                                     "MAGPIE_CLI": str(cli)},
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("magpie 0.1.0", result.stdout)


class MagpieClientSettingsTests(unittest.TestCase):
    """The client settings point at the Magpie gateway."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="dotfiles-magpie-settings-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.home = self.root / "device"
        self.chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        self.env = {key: value for key, value in os.environ.items()
                    if not key.startswith(("DOTFILES_", "XDG_", "PIXI_", "BUN_", "CARGO_", "RUSTUP_", "UV_",
                                           "NPM_", "ATUIN_", "KIMI_", "PI_", "OPENCODE_", "CODEX_", "CLAUDE_"))
                    and key not in ("GLM_API_TOKEN", "KIMI_API_KEY", "GLM_BASE_URL", "HTTP_PROXY_URL",
                                    "NODE_OPTIONS", "ENV", "BASH_ENV", "ANTHROPIC_AUTH_TOKEN", "CONTEXT7_TOKEN")}
        self.env.update(HOME=str(self.root / "original"), PATH="/usr/bin:/bin",
                        DOTFILES_SKILLS_DIR=str(SOURCE / "tests/fixtures/skill-library"))

    def test_the_claude_template_carries_the_magpie_wiring(self):
        template = (SOURCE / "deployment/client-settings/claude-settings.json.tmpl").read_text()
        self.assertIn('"ANTHROPIC_BASE_URL": "http://127.0.0.1:3425"', template)
        self.assertIn('"ANTHROPIC_AUTH_TOKEN": "magpie"', template)
        self.assertIn('"model": "opus"', template)
        self.assertNotIn('"ANTHROPIC_MODEL"', template)
        # Every tier runs the cheap executor group; the strong model
        # reviews through the native advisor instead of the main loop.
        for tier in ("ANTHROPIC_DEFAULT_FABLE_MODEL", "ANTHROPIC_DEFAULT_OPUS_MODEL",
                     "ANTHROPIC_DEFAULT_SONNET_MODEL"):
            self.assertIn(f'"{tier}": "group/workhorse"', template)
        for tier in ("ANTHROPIC_DEFAULT_HAIKU_MODEL", "ANTHROPIC_SMALL_FAST_MODEL",
                     "CLAUDE_CODE_AUTO_MODE_MODEL"):
            self.assertIn(f'"{tier}": "group/workhorse"', template)
        # Subagents inherit their parent's model natively; the deployment must
        # not pin a separate (potentially stronger) subagent model.
        self.assertNotIn("CLAUDE_CODE_SUBAGENT_MODEL", template)
        self.assertNotIn("glm", template)
        # The wiring renders only for the magpie step's migration merge; an
        # ordinary client-settings merge never carries it. The macOS
        # application and the native CLI both own a gateway, so the gate
        # names every platform that has one.
        self.assertIn('{{- if and (has .platform (list "macos" "linux" "wsl")) '
                      '(eq (env "DOTFILES_SETTINGS_MAGPIE") "true") }}', template)
        self.assertNotIn("{{- if eq .platform \"macos\" }}", template)

    def test_the_client_settings_policy_enforces_the_magpie_wiring(self):
        policies = json.loads((SOURCE / "deployment/client-settings/policies.json").read_text())
        self.assertEqual(policies["claude-settings"], [
            ["env", "ANTHROPIC_AUTH_TOKEN"],
            ["env", "ANTHROPIC_BASE_URL"],
            ["env", "ANTHROPIC_DEFAULT_FABLE_MODEL"],
            ["env", "ANTHROPIC_DEFAULT_HAIKU_MODEL"],
            ["env", "ANTHROPIC_DEFAULT_OPUS_MODEL"],
            ["env", "ANTHROPIC_DEFAULT_SONNET_MODEL"],
            ["env", "ANTHROPIC_SMALL_FAST_MODEL"],
            ["env", "CLAUDE_CODE_AUTO_MODE_MODEL"],
            ["env", "CLAUDE_CODE_EFFORT_LEVEL"],
            ["env", "DISABLE_AUTOUPDATER"],
            ["enabledPlugins", "serena@claude-plugins-official"],
        ])

    def test_no_template_carries_the_glm_data_anymore(self):
        config = (SOURCE / ".chezmoi.toml.tmpl").read_text()
        self.assertNotIn("glmBaseUrl", config)
        self.assertNotIn("glmToken", config)
        for path in (SOURCE / "deployment/client-settings").iterdir():
            if path.is_file():
                self.assertNotIn("glmBaseUrl", path.read_text(), path.name)
                self.assertNotIn("glmToken", path.read_text(), path.name)

    def test_an_apply_only_macos_apply_does_not_wire_the_clients(self):
        if not self.chezmoi:
            self.skipTest("actual source application requires chezmoi")
        environment = dict(self.env, DOTFILES_CHEZMOI_BIN=self.chezmoi)
        result = subprocess.run(["/bin/bash", str(SOURCE / "bootstrap.sh"), "--source", str(SOURCE),
                                 "--home", str(self.home), "--platform", "macos", "--apply-only"],
                                cwd=SOURCE, env=environment, capture_output=True, text=True, timeout=300)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("dotfiles: magpie: skipped; --apply-only applies files without the gateway", result.stdout)
        settings = json.loads((self.home / ".claude/settings.json").read_text())
        # The gateway migration belongs to the magpie step, which this mode
        # skips; the partial apply must not point Claude at a gateway.
        self.assertNotIn("ANTHROPIC_BASE_URL", settings["env"])
        self.assertNotIn("ANTHROPIC_AUTH_TOKEN", settings["env"])
        self.assertNotIn("model", settings)
        self.assertNotIn("glm", json.dumps(settings))
        opencode = json.loads((self.home / ".config/opencode/opencode.jsonc").read_text())
        self.assertNotIn("agent", opencode)
        self.assertNotIn("model", opencode)

    def test_an_enforced_path_missing_from_the_template_leaves_the_device_value(self):
        if not self.chezmoi:
            self.skipTest("actual source application requires chezmoi")
        settings_path = self.home / ".claude/settings.json"
        settings_path.parent.mkdir(parents=True, exist_ok=True)
        settings_path.write_text(json.dumps({
            "model": "device-model",
            "env": {"ANTHROPIC_BASE_URL": "https://device.example", "ANTHROPIC_AUTH_TOKEN": "device-token"},
        }), encoding="utf-8")
        environment = dict(self.env, DOTFILES_CHEZMOI_BIN=self.chezmoi)
        result = subprocess.run(["/bin/bash", str(SOURCE / "bootstrap.sh"), "--source", str(SOURCE),
                                 "--home", str(self.home), "--platform", "linux", "--apply-only"],
                                cwd=SOURCE, env=environment, capture_output=True, text=True, timeout=300)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        settings = json.loads(settings_path.read_text())
        self.assertEqual(settings["env"]["ANTHROPIC_BASE_URL"], "https://device.example")
        self.assertEqual(settings["env"]["ANTHROPIC_AUTH_TOKEN"], "device-token")
        self.assertEqual(settings["model"], "device-model")

    def test_a_linux_apply_keeps_both_clients_off_the_gateway(self):
        if not self.chezmoi:
            self.skipTest("actual source application requires chezmoi")
        environment = dict(self.env, DOTFILES_CHEZMOI_BIN=self.chezmoi)
        result = subprocess.run(["/bin/bash", str(SOURCE / "bootstrap.sh"), "--source", str(SOURCE),
                                 "--home", str(self.home), "--platform", "linux", "--apply-only"],
                                cwd=SOURCE, env=environment, capture_output=True, text=True, timeout=300)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        claude = json.loads((self.home / ".claude/settings.json").read_text())
        self.assertNotIn("ANTHROPIC_BASE_URL", claude["env"])
        self.assertNotIn("ANTHROPIC_AUTH_TOKEN", claude["env"])
        self.assertNotIn("model", claude)
        pi = json.loads((self.home / ".pi/agent/settings.json").read_text())
        self.assertNotIn("defaultProvider", pi)
        self.assertNotIn("defaultModel", pi)


class ClaudeSubagentInheritanceTests(unittest.TestCase):
    """The managed subagent model retires only when the baseline owns it.

    These exercise the public `deploy_client_settings` seam against the
    working tree, the same entry point `bootstrap.sh` and the gateway step
    call. The ordinary merge (no gateway wiring) runs first and replaces the
    baseline; the gateway merge (with wiring) runs second, so a migration has
    to happen while the prior baseline is still available.
    """

    VALUE = "group/conductor"

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="dotfiles-subagent-model-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.state = self.home / ".local/state"
        self.chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        self.env = {key: value for key, value in os.environ.items()
                    if not key.startswith(("DOTFILES_", "XDG_", "PIXI_", "BUN_", "CARGO_", "RUSTUP_", "UV_",
                                           "NPM_", "ATUIN_", "KIMI_", "PI_", "OPENCODE_", "CODEX_", "CLAUDE_"))
                    and key not in ("GLM_API_TOKEN", "KIMI_API_KEY", "GLM_BASE_URL", "HTTP_PROXY_URL",
                                    "NODE_OPTIONS", "ENV", "BASH_ENV", "ANTHROPIC_AUTH_TOKEN", "CONTEXT7_TOKEN")}
        self.settings = self.home / ".claude/settings.json"
        self.baseline = self.state / "dotfiles/client-settings/claude-settings.json"

    def write_chezmoi_config(self):
        config = self.home / ".config/chezmoi/chezmoi.toml"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text('[data]\n    platform = "macos"\n    role = "workstation"\n'
                          '    arch = "aarch64"\n    kimiApiKey = "REPLACE_ME"\n', encoding="utf-8")
        (self.home / ".cache/tmp").mkdir(parents=True, exist_ok=True)

    def write_settings(self, value, *, with_key=True):
        self.settings.parent.mkdir(parents=True, exist_ok=True)
        env = {}
        if with_key:
            env["CLAUDE_CODE_SUBAGENT_MODEL"] = value
        self.settings.write_text(json.dumps({"model": "opus", "env": env}, indent=2) + "\n", encoding="utf-8")

    def write_baseline(self, value, *, with_key=True):
        self.baseline.parent.mkdir(parents=True, exist_ok=True)
        env = {}
        if with_key:
            env["CLAUDE_CODE_SUBAGENT_MODEL"] = value
        self.baseline.write_text(json.dumps({"env": env}), encoding="utf-8")

    def merge(self, *, gateway=False):
        """Run `deploy_client_settings` for the Claude policy in a simulated home."""
        if not self.chezmoi:
            self.skipTest("client settings merge requires chezmoi")
        self.write_chezmoi_config()
        script = self.root / ("gateway-merge.sh" if gateway else "ordinary-merge.sh")
        script.write_text("\n".join([
            "export HOME=" + repr(str(self.home)),
            "export DEPLOY_SOURCE=" + repr(str(SOURCE)),
            "export DEPLOY_HOME=$HOME",
            "export DEPLOY_CHEZMOI=" + repr(str(self.chezmoi)),
            "export XDG_CONFIG_HOME=" + repr(str(self.home / ".config")),
            "export XDG_STATE_HOME=" + repr(str(self.state)),
            "export TMPDIR=" + repr(str(self.home / ".cache/tmp")),
            "fail() { printf 'dotfiles: %s\\n' \"$*\" >&2; exit 1; }",
            'source "$DEPLOY_SOURCE/deployment/payload.sh"',
            'source "$DEPLOY_SOURCE/deployment/client-settings.sh"',
            "deploy_client_settings 0 %s claude-settings" % (1 if gateway else 0),
        ]) + "\n", encoding="utf-8")
        environ = dict(self.env, HOME=str(self.home), PATH="/usr/bin:/bin",
                       XDG_CONFIG_HOME=str(self.home / ".config"),
                       XDG_STATE_HOME=str(self.state))
        return subprocess.run(["/bin/bash", str(script)], env=environ,
                              capture_output=True, text=True, timeout=120)

    def live(self):
        return json.loads(self.settings.read_text())["env"]

    def assert_merged(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_fresh_install_has_no_subagent_model(self):
        self.assert_merged(self.merge())
        self.assertNotIn("CLAUDE_CODE_SUBAGENT_MODEL", self.live())
        self.assert_merged(self.merge(gateway=True))
        self.assertNotIn("CLAUDE_CODE_SUBAGENT_MODEL", self.live())
        self.assertEqual(self.live()["ANTHROPIC_BASE_URL"], "http://127.0.0.1:3425")

    def test_matching_prior_managed_value_is_migrated_then_stays_gone(self):
        self.write_settings(self.VALUE)
        self.write_baseline(self.VALUE)
        self.assert_merged(self.merge())
        # The ordinary merge removed the key and replaced the baseline, so the
        # gateway merge that follows cannot undo the migration.
        self.assertNotIn("CLAUDE_CODE_SUBAGENT_MODEL", self.live())
        self.assertNotIn("CLAUDE_CODE_SUBAGENT_MODEL", json.loads(self.baseline.read_text())["env"])
        self.assert_merged(self.merge(gateway=True))
        self.assertNotIn("CLAUDE_CODE_SUBAGENT_MODEL", self.live())
        self.assertEqual(self.live()["ANTHROPIC_BASE_URL"], "http://127.0.0.1:3425")

    def test_the_advisor_field_survives_the_gateway_merge(self):
        # Magpie owns advisorModel and writes it after the merger; the next
        # apply merges these same files, so the merge must not take it back.
        self.settings.parent.mkdir(parents=True, exist_ok=True)
        self.settings.write_text(json.dumps({
            "model": "opus",
            "advisorModel": "group/advisor[1m]",
            "env": {"CLAUDE_CODE_ENABLE_EXPERIMENTAL_ADVISOR_TOOL": "1"},
        }, indent=2) + "\n", encoding="utf-8")
        self.assert_merged(self.merge(gateway=True))
        live = json.loads(self.settings.read_text())
        self.assertEqual(live["advisorModel"], "group/advisor[1m]")
        self.assertEqual(live["env"]["CLAUDE_CODE_ENABLE_EXPERIMENTAL_ADVISOR_TOOL"], "1")
        # A second merge is idempotent and keeps the field too.
        self.assert_merged(self.merge(gateway=True))
        self.assertEqual(json.loads(self.settings.read_text())["advisorModel"],
                         "group/advisor[1m]")

    def test_custom_device_value_survives_both_merges(self):
        self.write_settings("device/custom-model")
        self.write_baseline(self.VALUE)
        self.assert_merged(self.merge())
        self.assertEqual(self.live()["CLAUDE_CODE_SUBAGENT_MODEL"], "device/custom-model")
        self.assert_merged(self.merge(gateway=True))
        self.assertEqual(self.live()["CLAUDE_CODE_SUBAGENT_MODEL"], "device/custom-model")

    def test_no_baseline_preserves_an_unowned_value(self):
        self.write_settings(self.VALUE)
        self.assertFalse(self.baseline.exists())
        self.assert_merged(self.merge())
        self.assertEqual(self.live()["CLAUDE_CODE_SUBAGENT_MODEL"], self.VALUE)

    def test_conflicting_baseline_preserves_an_unowned_value(self):
        self.write_settings(self.VALUE)
        self.write_baseline("device/other-model")
        self.assert_merged(self.merge())
        self.assertEqual(self.live()["CLAUDE_CODE_SUBAGENT_MODEL"], self.VALUE)

    def test_gateway_merge_after_baseline_was_replaced_preserves_the_value(self):
        # The gateway merge sees a baseline the ordinary merge already rewrote.
        # Without the prior managed value there is no ownership proof, so the
        # value must be left alone even though it equals the old default.
        self.write_settings(self.VALUE)
        self.write_baseline(self.VALUE, with_key=False)
        self.assert_merged(self.merge(gateway=True))
        self.assertEqual(self.live()["CLAUDE_CODE_SUBAGENT_MODEL"], self.VALUE)

    def test_repeated_runs_are_idempotent(self):
        self.write_settings(self.VALUE)
        self.write_baseline(self.VALUE)
        self.assert_merged(self.merge())
        ordinary = self.settings.read_bytes()
        self.assert_merged(self.merge())
        self.assertEqual(self.settings.read_bytes(), ordinary)
        self.assertNotIn("CLAUDE_CODE_SUBAGENT_MODEL", self.live())
        self.assert_merged(self.merge(gateway=True))
        gateway = self.settings.read_bytes()
        self.assert_merged(self.merge(gateway=True))
        self.assertEqual(self.settings.read_bytes(), gateway)
        self.assertNotIn("CLAUDE_CODE_SUBAGENT_MODEL", self.live())


class MagpieCodexProfileModeTests(unittest.TestCase):
    """The profile guard reads the file mode on BSD and GNU stat."""

    def test_the_profile_mode_is_the_file_permission(self):
        with tempfile.TemporaryDirectory(prefix="dotfiles-codex-profile-mode-") as temporary:
            profile = Path(temporary) / "magpie.config.toml"
            profile.write_text('model_provider = "magpie"\n', encoding="utf-8")
            profile.chmod(0o600)
            script = ("source " + repr(str(ENGINE)) + "\n"
                      "magpie_codex_profile_mode " + repr(str(profile)) + "\n")
            result = subprocess.run(["/bin/bash", "-c", script],
                                    env={"HOME": temporary, "PATH": "/usr/bin:/bin"},
                                    capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), "600")


class CodexTomlBytesTests(unittest.TestCase):
    """An unchanged Codex configuration keeps its file and its mtime.

    These exercise the public `deploy_client_settings` seam against the
    working tree, the same entry point `bootstrap.sh` and the gateway step
    call, for the TOML target the Codex policy owns. The device file is
    device-owned: a merge that adds no value must not rewrite it.
    """

    # The device's own layout: a comment header, the tables in another order
    # than the defaults use, and a different indentation. The values are the
    # ones the deployment's defaults would fill in.
    SEED = '''# The device owns this file: the deployment only fills in what it owns.
model = "gpt-6-luna"
model_provider = "openai"
model_reasoning_effort = "medium"
forced_login_method = "chatgpt"
approvals_reviewer = "auto_review"
check_for_update_on_startup = false

[model_providers.omniroute]
name = "OmniRoute"
base_url = "http://localhost:20128/api/v1"
wire_api = "responses"
env_key = "OMNIROUTE_API_KEY"

[model_providers.deepseek]
name = "deepseek"
base_url = "https://api.deepseek.com/"
wire_api = "responses"
env_key = "DEEPSEEK_API_KEY"

[model_providers.custom]
name = "custom"
wire_api = "responses"
requires_openai_auth = true
base_url = "https://opencode.ai/zen/go/v1"

[features]
hooks = true
context_management = { experimental_mode = true }

[mcp_servers.codegraph]
command = "codegraph"
args = ["serve", "--mcp"]

[tui]
theme = "catppuccin-mocha"
resume_cwd = "session"
status_line = [
    "model-with-reasoning",
    "current-dir",
    "git-branch",
    "branch-changes",
    "run-state",
    "context-used",
    "context-window-size",
    "weekly-limit",
]
status_line_use_colors = true
'''

    # A modification time the merge cannot produce by accident.
    MTIME = 1600000000

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="dotfiles-codex-toml-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.state = self.home / ".local/state"
        self.chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        self.env = {key: value for key, value in os.environ.items()
                    if not key.startswith(("DOTFILES_", "XDG_", "PIXI_", "BUN_", "CARGO_", "RUSTUP_", "UV_",
                                           "NPM_", "ATUIN_", "KIMI_", "PI_", "OPENCODE_", "CODEX_", "CLAUDE_"))
                    and key not in ("GLM_API_TOKEN", "KIMI_API_KEY", "GLM_BASE_URL", "HTTP_PROXY_URL",
                                    "NODE_OPTIONS", "ENV", "BASH_ENV", "ANTHROPIC_AUTH_TOKEN", "CONTEXT7_TOKEN")}
        self.config = self.home / ".codex/config.toml"

    def write_chezmoi_config(self):
        config = self.home / ".config/chezmoi/chezmoi.toml"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text('[data]\n    platform = "macos"\n    role = "workstation"\n'
                          '    arch = "aarch64"\n    kimiApiKey = "REPLACE_ME"\n', encoding="utf-8")
        (self.home / ".cache/tmp").mkdir(parents=True, exist_ok=True)

    def write_config(self, text):
        """Seed the device's Codex configuration and give it a known mtime."""
        self.config.parent.mkdir(parents=True, exist_ok=True)
        self.config.write_text(text, encoding="utf-8")
        os.utime(self.config, (self.MTIME, self.MTIME))

    def merge(self):
        """Run `deploy_client_settings` for the Codex policy in a simulated home."""
        if not self.chezmoi:
            self.skipTest("client settings merge requires chezmoi")
        self.write_chezmoi_config()
        script = self.root / "codex-merge.sh"
        script.write_text("\n".join([
            "export HOME=" + repr(str(self.home)),
            "export DEPLOY_SOURCE=" + repr(str(SOURCE)),
            "export DEPLOY_HOME=$HOME",
            "export DEPLOY_CHEZMOI=" + repr(str(self.chezmoi)),
            "export XDG_CONFIG_HOME=" + repr(str(self.home / ".config")),
            "export XDG_STATE_HOME=" + repr(str(self.state)),
            "export TMPDIR=" + repr(str(self.home / ".cache/tmp")),
            "fail() { printf 'dotfiles: %s\\n' \"$*\" >&2; exit 1; }",
            'source "$DEPLOY_SOURCE/deployment/payload.sh"',
            'source "$DEPLOY_SOURCE/deployment/client-settings.sh"',
            "deploy_client_settings 0 0 codex",
        ]) + "\n", encoding="utf-8")
        environ = dict(self.env, HOME=str(self.home), PATH="/usr/bin:/bin",
                       XDG_CONFIG_HOME=str(self.home / ".config"),
                       XDG_STATE_HOME=str(self.state))
        return subprocess.run(["/bin/bash", str(script)], env=environ,
                              capture_output=True, text=True, timeout=120)

    def assert_merged(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_an_unchanged_codex_configuration_keeps_its_bytes_and_mtime(self):
        self.write_config(self.SEED)
        before = self.config.read_bytes()
        self.assert_merged(self.merge())
        # The merge changed nothing, so the device's file and its modification
        # time stay: the file must not look changed to the services that read it.
        self.assertEqual(self.config.read_bytes(), before)
        self.assertEqual(int(self.config.stat().st_mtime), self.MTIME)

    def test_a_changed_codex_configuration_is_written_with_the_managed_value(self):
        self.write_config(self.SEED.replace("check_for_update_on_startup = false\n", ""))
        before = self.config.read_bytes()
        self.assert_merged(self.merge())
        # The policy owns that value, so the file is written in the canonical
        # layout and carries the value the deployment manages.
        self.assertNotEqual(self.config.read_bytes(), before)
        self.assertNotEqual(int(self.config.stat().st_mtime), self.MTIME)
        text = self.config.read_text()
        self.assertIn("check_for_update_on_startup = false", text)
        if tomllib is not None:
            self.assertIs(tomllib.loads(text)["check_for_update_on_startup"], False)


class MagpiePiSettingsTests(unittest.TestCase):
    """Pi selects the Magpie provider and the workhorse group."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="dotfiles-magpie-pi-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.home = self.root / "device"
        self.chezmoi = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
        self.env = {key: value for key, value in os.environ.items()
                    if not key.startswith(("DOTFILES_", "XDG_", "PIXI_", "BUN_", "CARGO_", "RUSTUP_", "UV_",
                                           "NPM_", "ATUIN_", "KIMI_", "PI_", "OPENCODE_", "CODEX_", "CLAUDE_"))
                    and key not in ("GLM_API_TOKEN", "KIMI_API_KEY", "GLM_BASE_URL", "HTTP_PROXY_URL",
                                    "NODE_OPTIONS", "ENV", "BASH_ENV", "ANTHROPIC_AUTH_TOKEN", "CONTEXT7_TOKEN")}
        self.env.update(HOME=str(self.root / "original"), PATH="/usr/bin:/bin",
                        DOTFILES_SKILLS_DIR=str(SOURCE / "tests/fixtures/skill-library"))

    def test_the_pi_template_selects_the_magpie_provider(self):
        template = (SOURCE / "deployment/client-settings/pi-settings.json.tmpl").read_text()
        self.assertIn('"defaultProvider": "magpie"', template)
        self.assertIn('"defaultModel": "group/workhorse"', template)
        self.assertIn('"defaultThinkingLevel": "max"', template)
        self.assertIn("modelThinkingLevels", template)
        self.assertIn('"magpie/group/workhorse": "max"', template)
        self.assertNotIn("enabledModels", template)
        self.assertNotIn("minimax-cn", template)

    def test_the_models_file_is_left_to_magpie(self):
        ignore = (SOURCE / ".chezmoiignore").read_text()
        self.assertIn(".pi/agent/models.json", ignore)
        self.assertFalse((SOURCE / "dot_pi").exists())

    def test_an_apply_only_macos_apply_leaves_pi_off_the_gateway(self):
        if not self.chezmoi:
            self.skipTest("actual source application requires chezmoi")
        environment = dict(self.env, DOTFILES_CHEZMOI_BIN=self.chezmoi)
        result = subprocess.run(["/bin/bash", str(SOURCE / "bootstrap.sh"), "--source", str(SOURCE),
                                 "--home", str(self.home), "--platform", "macos", "--apply-only"],
                                cwd=SOURCE, env=environment, capture_output=True, text=True, timeout=300)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        settings = json.loads((self.home / ".pi/agent/settings.json").read_text())
        self.assertNotIn("defaultProvider", settings)
        self.assertNotIn("defaultModel", settings)
        self.assertNotIn("defaultThinkingLevel", settings)
        self.assertNotIn("modelThinkingLevels", settings)
        self.assertNotIn("enabledModels", settings)
        self.assertFalse((self.home / ".pi/agent/models.json").exists())

    def test_the_pi_template_gates_the_wiring_on_the_migration_flag(self):
        template = (SOURCE / "deployment/client-settings/pi-settings.json.tmpl").read_text()
        self.assertIn('{{- if and (has .platform (list "macos" "linux" "wsl")) '
                      '(eq (env "DOTFILES_SETTINGS_MAGPIE") "true") }}', template)
        self.assertNotIn("{{- if eq .platform \"macos\" }}", template)


class CodexContentDigestTests(unittest.TestCase):
    """The guard compares the content of a configuration, not its bytes.

    These exercise the digest helper in a shell of its own, so the
    interpreter resolution and the fallback are visible without a deployment
    around them.
    """

    # The shape of the incident: the same configuration in another layout.
    LAYOUT_A = ('[marketplaces.openai-bundled]\nsource_type = "local"\n'
                'source = "/tmp/openai-bundled"\n'
                '[marketplaces.openai-primary-runtime]\nsource_type = "local"\n'
                'source = "/tmp/openai-primary-runtime"\n')

    LAYOUT_B = ('  [marketplaces.openai-primary-runtime]\n'
                '    source = "/tmp/openai-primary-runtime"\n'
                '    source_type = "local"\n'
                '\n'
                '  [marketplaces.openai-bundled]\n'
                '    source = "/tmp/openai-bundled"\n'
                '    source_type = "local"\n')

    # A real change: the same configuration with one other value.
    CHANGED = ('[marketplaces.openai-bundled]\nsource_type = "local"\n'
               'source = "/tmp/openai-bundled"\n'
               '[marketplaces.openai-primary-runtime]\nsource_type = "local"\n'
               'source = "/tmp/openai-primary-runtime-elsewhere"\n')

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="dotfiles-content-digest-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        # A PATH with the digest's own tools and no python3, so the resolver
        # cannot find an interpreter and the fallback is exercised.
        self.bin = self.root / "bin"
        self.bin.mkdir()
        for tool in ("shasum", "sha256sum", "awk"):
            found = shutil.which(tool)
            if found:
                (self.bin / tool).symlink_to(found)
        self.script = self.root / "digest.sh"
        self.script.write_text(
            'source "$DEPLOY_SOURCE/deployment/magpie.sh"\n'
            'magpie_content_digest "$1" toml\n', encoding="utf-8")

    def digest(self, name, text, environment=None):
        """The digest of one file, computed in a shell of its own."""
        path = self.root / name
        path.write_text(text, encoding="utf-8")
        env = {
            "HOME": str(self.root),
            "PATH": str(self.bin),
            "DOTFILES_COMMON_BIN": str(self.root / "empty"),
            "PIXI_HOME": str(self.root / "empty"),
            "DEPLOY_SOURCE": str(SOURCE),
        }
        env.update(environment or {})
        return subprocess.run(["/bin/bash", str(self.script), str(path)],
                              env=env, capture_output=True, text=True, timeout=60)

    def test_the_same_configuration_in_another_layout_has_the_same_digest(self):
        if not HAS_TOMLLIB:
            self.skipTest("the content digest needs a python3 with the standard library's tomllib")
        first = self.digest("a.toml", self.LAYOUT_A,
                             environment={"MAGPIE_PYTHON": sys.executable})
        second = self.digest("b.toml", self.LAYOUT_B,
                              environment={"MAGPIE_PYTHON": sys.executable})
        changed = self.digest("c.toml", self.CHANGED,
                               environment={"MAGPIE_PYTHON": sys.executable})
        self.assertTrue(first.stdout.startswith("c:"), first.stdout + first.stderr)
        self.assertEqual(first.stdout, second.stdout)
        self.assertNotEqual(first.stdout, changed.stdout)

    def test_a_date_and_the_string_that_spells_it_are_two_configurations(self):
        if not HAS_TOMLLIB:
            self.skipTest("the content digest needs a python3 with the standard library's tomllib")
        as_date = self.digest("date.toml", 'when = 2024-01-02\n',
                              environment={"MAGPIE_PYTHON": sys.executable})
        as_string = self.digest("string.toml", 'when = "2024-01-02"\n',
                                environment={"MAGPIE_PYTHON": sys.executable})
        self.assertTrue(as_date.stdout.startswith("c:"), as_date.stdout + as_date.stderr)
        self.assertNotEqual(as_date.stdout, as_string.stdout)

    def test_a_date_a_time_and_a_datetime_are_three_configurations(self):
        if not HAS_TOMLLIB:
            self.skipTest("the content digest needs a python3 with the standard library's tomllib")
        digests = set()
        for name, text in (("d.toml", 'when = 2024-01-02\n'),
                           ("t.toml", 'when = 12:30:00\n'),
                           ("dt.toml", 'when = 2024-01-02T12:30:00\n')):
            result = self.digest(name, text, environment={"MAGPIE_PYTHON": sys.executable})
            self.assertTrue(result.stdout.startswith("c:"), result.stdout + result.stderr)
            digests.add(result.stdout)
        self.assertEqual(len(digests), 3)

    def test_the_type_survives_a_nested_path(self):
        if not HAS_TOMLLIB:
            self.skipTest("the content digest needs a python3 with the standard library's tomllib")
        nested_date = self.digest("nested.toml", '[tool.thing]\nwhen = 2024-01-02\n',
                                  environment={"MAGPIE_PYTHON": sys.executable})
        nested_string = self.digest("nested-string.toml", '[tool.thing]\nwhen = "2024-01-02"\n',
                                    environment={"MAGPIE_PYTHON": sys.executable})
        self.assertNotEqual(nested_date.stdout, nested_string.stdout)
        array_date = self.digest("array.toml", '[[tool.thing]]\nwhen = 2024-01-02\n',
                                 environment={"MAGPIE_PYTHON": sys.executable})
        array_string = self.digest("array-string.toml", '[[tool.thing]]\nwhen = "2024-01-02"\n',
                                   environment={"MAGPIE_PYTHON": sys.executable})
        self.assertNotEqual(array_date.stdout, array_string.stdout)
        self.assertNotEqual(nested_date.stdout, array_date.stdout)

    def test_an_ordinary_table_cannot_impersonate_a_tagged_value(self):
        if not HAS_TOMLLIB:
            self.skipTest("the content digest needs a python3 with the standard library's tomllib")
        as_date = self.digest("tagged.toml", 'when = 2024-01-02\n',
                              environment={"MAGPIE_PYTHON": sys.executable})
        as_table = self.digest("table.toml",
                                'when = { tag = "d", value = "2024-01-02" }\n',
                                environment={"MAGPIE_PYTHON": sys.executable})
        self.assertNotEqual(as_date.stdout, as_table.stdout)

    def test_without_a_parser_the_digest_is_the_bytes(self):
        result = self.digest("a.toml", self.LAYOUT_A)
        self.assertTrue(result.stdout.startswith("b:"), result.stdout + result.stderr)
        self.assertEqual(result.stdout, "b:" + hashlib.sha256(
            self.LAYOUT_A.encode("utf-8")).hexdigest())

