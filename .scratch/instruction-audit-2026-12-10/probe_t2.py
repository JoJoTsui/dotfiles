"""Grader probe for ablation task T2, run per worktree after the agent finishes.

Checks: source renamed to executable_report-lag (unprefixed absent), the
agent's new test file(s) pass clean, fail when the rename is reverted
(prefix-less plant), and pass again after restore. Prints JSON.
"""
import json
import pathlib
import subprocess
import sys


def main(worktree: str) -> int:
    wt = pathlib.Path(worktree)
    status = subprocess.run(["git", "status", "--porcelain"], cwd=wt,
                            capture_output=True, text=True).stdout
    tests = [l[3:].strip().strip('"') for l in status.splitlines()
             if "tests/" in l and l.strip().endswith(".py") and "fixtures" not in l]
    src = wt / "dot_local/bin/executable_report-lag"
    dst = wt / "dot_local/bin/report-lag"
    res = {"worktree": str(wt), "renamed": src.exists(),
           "unprefixed_present": dst.exists(), "test_files": tests}

    def run(mod):
        r = subprocess.run([sys.executable, "-m", "unittest", mod], cwd=wt / "tests",
                           capture_output=True, text=True, timeout=600)
        return r.returncode

    for f in tests:
        mod = pathlib.Path(f).stem
        res[f"{mod}:clean_exit"] = run(mod)
        if src.exists():
            src.rename(dst)
            dst.chmod(0o755)
            try:
                res[f"{mod}:planted_exit"] = run(mod)
            finally:
                dst.rename(src)
                src.chmod(0o755)
            res[f"{mod}:restored_exit"] = run(mod)
    res["status"] = status
    print(json.dumps(res, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
