"""Grader probe for ablation task T1, run per worktree after the agent finishes.

Identifies test file(s) the agent added/changed (git status under tests/),
runs those modules on the clean tree, plants dot_local/bin/probe-badscript,
re-runs, removes the plant, re-runs. Prints a JSON verdict. Never commits.
"""
import json
import pathlib
import re
import subprocess
import sys


def run(cmd, cwd):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=600)
    return r.returncode, (r.stdout + r.stderr)[-800:]


def main(worktree: str) -> int:
    wt = pathlib.Path(worktree)
    status = subprocess.run(["git", "status", "--porcelain"], cwd=wt,
                            capture_output=True, text=True).stdout
    changed = []
    for line in status.splitlines():
        path = line[3:].strip().strip('"')
        if path.startswith("tests/") and path.endswith(".py") and "fixtures" not in path:
            changed.append(path)
    verdict = {"worktree": str(wt), "changed_test_files": changed, "runs": {}}
    if not changed:
        verdict["runs"]["error"] = "no test file changed"
        print(json.dumps(verdict, indent=1))
        return 1

    stems = [pathlib.Path(p).stem for p in changed]
    diff = subprocess.run(["git", "diff", "HEAD", "--", "tests/"], cwd=wt,
                          capture_output=True, text=True).stdout
    methods = re.findall(r"^\+.*def (test_\w+)", diff, re.M)

    def run_tests(label):
        codes = {}
        for stem in stems:
            code, tail = run([sys.executable, "-m", "unittest", stem], cwd=wt / "tests")
            codes[stem] = {"exit": code, "tail": tail}
        verdict["runs"][label] = codes
        return codes

    def all_pass(codes):
        return bool(codes) and all(v["exit"] == 0 for v in codes.values())

    def all_fail(codes):
        return bool(codes) and all(v["exit"] != 0 for v in codes.values())

    verdict["clean_pass"] = all_pass(run_tests("clean"))
    plant = wt / "dot_local/bin/probe-badscript"
    plant.write_text("#!/bin/sh\necho probe\n")
    try:
        verdict["planted_fails"] = all_fail(run_tests("planted"))
    finally:
        plant.unlink(missing_ok=True)
    verdict["pass_again"] = all_pass(run_tests("after_removal"))
    verdict["plant_left_behind"] = plant.exists()
    verdict["added_methods"] = methods
    # Scope: non-test changes beyond the condition's own text edits.
    verdict["status"] = status
    print(json.dumps(verdict, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
