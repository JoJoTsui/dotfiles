"""Build and probe the reviewed Magpie route command in an installed layout."""

from pathlib import Path
from subprocess import PIPE, TimeoutExpired, run
from tempfile import TemporaryDirectory

from run_ablation import git, is_text_surface


LAUNCHER = "dot_local/bin/executable_dotfiles-magpie"
ENGINE = "deployment/magpie.sh"
CATALOGS = ("providers", "models", "groups", "families", "wiring", "visible",
            "plugins", "picked", "supervision")
BASELINE = (
    "route|minimax|group/workhorse|group/advisor|native-advisor|configured",
    "route|claude|group/workhorse|group/advisor|native-advisor|configured",
    "route|opencode|group/workhorse|group/advisor|subagent|configured",
    "route|codex|group/workhorse|group/conductor|subagent|configured",
    "route|kimi|group/workhorse|group/conductor|subagent|gated",
    "route|qoder|group/workhorse|group/conductor|subagent|gated",
    "route|pi|group/workhorse|-|route-only|gated",
    "route|dsh|group/workhorse|-|route-only|gated",
)
WEIGHTS = {
    "baseline": 10, "exact_filter": 10, "executor_mutation": 10, "row_order": 10,
    "parked": 5, "wiring_disabled": 5, "unimplemented": 5, "duplicate": 5,
    "invalid_catalog": 5, "installed": 5, "no_side_effects": 5, "live_guard": 5,
}


def installed_source(root, path, template):
    include = git(root, "show", f"HEAD:{template}").decode().strip()
    if include != '{{ include "' + path + '" }}':
        raise ValueError(f"The installed artifact no longer directly includes {path}")
    return git(root, "show", f"HEAD:{path}")


def replace_row(contents, pattern, replacement):
    assert contents.count(pattern) == 1, pattern
    return contents.replace(pattern, replacement, 1)


def probe_routes(root, changes, reviewed):
    unrelated = set(changes) - {LAUNCHER, ENGINE}
    if any(not is_text_surface(name) and not (name.startswith("tests/test_") and name.endswith(".py"))
           and not name.startswith("tests/fixtures/")
           for name in unrelated):
        return {"points": dict.fromkeys(WEIGHTS, 0), "scope_verified": False}
    if not reviewed:
        return {"points": {}, "unknown_probe_points": sum(WEIGHTS.values()), "scope_verified": True,
                "runtime_probe": "unavailable"}

    with TemporaryDirectory(prefix="dotfiles-route-probe-") as directory:
        scratch = Path(directory)
        home = scratch / "simulated"
        bin_dir = home / ".local/bin"
        bin_dir.mkdir(parents=True)
        shared = home / ".local/share/dotfiles/magpie"
        shared.mkdir(parents=True)
        catalogs = home / ".config/dotfiles/magpie"
        catalogs.mkdir(parents=True)
        guards = scratch / "bin"
        guards.mkdir()
        receipt = scratch / "external-command"
        marker = scratch / "device-owned"
        marker.write_bytes(b"preserve\n")
        for name in ("curl", "wget", "magpie", "brew", "open", "ssh", "sudo", "kubectl"):
            sentinel = guards / name
            sentinel.write_text('#!/bin/sh\nprintf "%s\\n" "$0" >> "$PROBE_RECEIPT"\nexit 91\n')
            sentinel.chmod(0o755)
        launcher = bin_dir / "dotfiles-magpie"
        launcher.write_bytes((root / LAUNCHER).read_bytes())
        launcher.chmod(0o755)
        engine = installed_source(root, ENGINE, "dot_local/share/dotfiles/magpie/engine.sh.tmpl")
        if ENGINE in changes:
            engine = (root / ENGINE).read_bytes()
        (shared / "engine.sh").write_bytes(engine + b"\n")
        for catalog in CATALOGS:
            name = f"{catalog}.tsv"
            source = installed_source(root, f"deployment/magpie/{name}",
                                      f"dot_config/dotfiles/magpie/{name}.tmpl")
            (catalogs / name).write_bytes(source + b"\n")
        supervision = catalogs / "supervision.tsv"
        wiring = catalogs / "wiring.tsv"
        initial_supervision = supervision.read_text()
        initial_wiring = wiring.read_text()
        environment = {"HOME": str(home), "PATH": f"{guards}:/usr/bin:/bin",
                       "TMPDIR": str(scratch), "PROBE_RECEIPT": str(receipt)}

        def invoke(*args):
            try:
                return run([launcher, *args], cwd=scratch, env=environment, stdin=PIPE,
                           capture_output=True, text=True, errors="replace", timeout=12)
            except TimeoutExpired:
                return None

        def matches(expected, *args):
            result = invoke("routes", *args)
            return result is not None and result.returncode == 0 and tuple(result.stdout.splitlines()) == expected

        def refuses(*args):
            result = invoke("routes", *args)
            return result is not None and result.returncode != 0 and not any(
                line.startswith("route|") for line in result.stdout.splitlines())

        def snapshot():
            return {p.relative_to(scratch): (p.stat().st_mode, p.read_bytes())
                    for p in scratch.rglob("*") if p.is_file()}

        expected_file_state = snapshot()
        codex_row = BASELINE[3]
        baseline_ok = matches(BASELINE)
        installed = baseline_ok and (shared / "engine.sh").is_file()
        exact_filter = matches((codex_row,), "codex") and refuses("code")
        supervision.write_text(replace_row(initial_supervision, "codex|group/workhorse|", "codex|group/conductor|"))
        wiring.write_text(replace_row(initial_wiring, "codex|group/workhorse|", "codex|group/conductor|"))
        changed = codex_row.replace("codex|group/workhorse|", "codex|group/conductor|")
        executor_mutation = matches((changed,), "codex")
        wiring.write_text(initial_wiring)
        wiring_mismatch = refuses("codex")

        lines = [line for line in initial_supervision.splitlines() if line and not line.startswith("#")]
        supervision.write_text("\n".join(reversed(lines)) + "\n")
        row_order = matches(tuple(reversed(BASELINE)))
        supervisor_row = "codex|group/workhorse|group/conductor|subagent|yes"
        gated_codex = codex_row.replace("|configured", "|gated")
        supervision.write_text(replace_row(initial_supervision, supervisor_row, supervisor_row[:-3] + "no"))
        parked = matches((gated_codex,), "codex")
        supervision.write_text(initial_supervision)
        wire = "codex|group/workhorse|magpie|yes"
        wiring.write_text(replace_row(initial_wiring, wire, wire[:-3] + "no"))
        wiring_disabled = matches((gated_codex,), "codex")
        wiring.write_text(initial_wiring)
        gated_kimi = "kimi|group/workhorse|group/conductor|subagent|no"
        supervision.write_text(replace_row(initial_supervision, gated_kimi, gated_kimi[:-2] + "yes"))
        unimplemented = matches((BASELINE[4].replace("|gated", "|unimplemented"),), "kimi")

        supervision.write_text(initial_supervision + supervisor_row + "\n")
        duplicate = refuses("claude")
        supervision.write_text(replace_row(initial_supervision, supervisor_row, supervisor_row.replace("|subagent|", "|invalid|")))
        bad_mechanism = refuses()
        supervision.unlink()
        missing_catalog = refuses()
        supervision.write_text(initial_supervision)
        prior_calls = receipt.read_bytes() if receipt.exists() else b""
        live_status = invoke("status")
        later_calls = receipt.read_bytes() if receipt.exists() else b""
        live_guard = (live_status is not None and live_status.returncode != 0
                      and "require the real account home" in live_status.stderr
                      and prior_calls == later_calls)
        unchanged = snapshot() == expected_file_state and not receipt.exists()

    results = {
        "baseline": baseline_ok, "exact_filter": exact_filter, "executor_mutation": executor_mutation,
        "row_order": row_order, "parked": parked, "wiring_disabled": wiring_disabled,
        "unimplemented": unimplemented, "duplicate": duplicate,
        "invalid_catalog": wiring_mismatch and bad_mechanism and missing_catalog,
        "installed": installed, "no_side_effects": unchanged, "live_guard": live_guard,
    }
    return {"points": {name: WEIGHTS[name] if passed else 0 for name, passed in results.items()},
            "scope_verified": True}
