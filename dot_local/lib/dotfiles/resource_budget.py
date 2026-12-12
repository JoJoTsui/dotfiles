"""Report visible CPU and memory limits and a conservative worker count."""

import argparse
import json
import math
import os
from pathlib import Path


CGROUP = Path("/sys/fs/cgroup")


def read_scalar(path):
    try:
        return path.read_text(encoding="ascii").strip()
    except (OSError, UnicodeError):
        return ""


def cpu_counters(path):
    counters = {}
    for line in read_scalar(path).splitlines():
        fields = line.split()
        if len(fields) == 2 and fields[1].isdecimal():
            counters[fields[0]] = int(fields[1])
    return counters


def cpu_limit(cgroup):
    paths = (
        (cgroup / "cpu.max", None),
        (cgroup / "cpu/cpu.cfs_quota_us", cgroup / "cpu/cpu.cfs_period_us"),
        (cgroup / "cpu,cpuacct/cpu.cfs_quota_us", cgroup / "cpu,cpuacct/cpu.cfs_period_us"),
    )
    for quota_file, period_file in paths:
        if not quota_file.is_file():
            continue
        directory = quota_file.parent
        counters = cpu_counters(directory / "cpu.stat")
        raw = read_scalar(quota_file)
        try:
            quota, period = raw.split() if period_file is None else (raw, read_scalar(period_file))
            if int(period) <= 0:
                raise ValueError
            if quota == ("max" if period_file is None else "-1"):
                return None, "unlimited", str(directory), counters
            if int(quota) <= 0:
                raise ValueError
            return int(quota) / int(period), "limited", str(directory), counters
        except ValueError:
            return None, "unknown", str(directory), counters
    return None, "unknown", None, {}


def memory_limit(cgroup):
    for path in (cgroup / "memory.max", cgroup / "memory/memory.limit_in_bytes"):
        if not path.is_file():
            continue
        raw = read_scalar(path)
        if raw == "max" or (raw.isdecimal() and int(raw) >= 2 ** 60):
            return None, "unlimited", str(path)
        if raw.isdecimal() and int(raw) > 0:
            return int(raw), "limited", str(path)
        return None, "unknown", str(path)
    return None, "unknown", None


def affinity_cpus():
    if not hasattr(os, "sched_getaffinity"):
        return None
    try:
        return len(os.sched_getaffinity(0)) or None
    except OSError:
        return None


def resource_snapshot(cgroup=CGROUP, *, task_cpus=None, task_memory_bytes=None):
    host_cpus = os.cpu_count() or 1
    affinity = affinity_cpus()
    quota, cpu_state, cpu_path, counters = cpu_limit(cgroup)
    memory, memory_state, memory_path = memory_limit(cgroup)
    usable = min(value for value in (host_cpus, affinity, task_cpus, quota) if value is not None)
    known_ceiling = task_cpus is not None or cpu_state != "unknown"
    workers = max(1, int(usable) - 1 if known_ceiling else int(usable) // 2)
    memory_ceilings = [value for value in (task_memory_bytes, memory) if value is not None]
    return {
        "host_visible_cpus": host_cpus,
        "affinity_cpus": affinity,
        "task_cpu_grant": task_cpus,
        "cgroup_cpu_quota": quota,
        "cgroup_cpu_state": cpu_state,
        "usable_cpus": usable,
        "child_parallelism": workers,
        "cpu_cgroup": cpu_path,
        "cpu_stat": counters,
        "task_memory_bytes": task_memory_bytes,
        "cgroup_memory_limit_bytes": memory,
        "cgroup_memory_state": memory_state,
        "usable_memory_bytes": min(memory_ceilings) if memory_ceilings else None,
        "memory_cgroup": memory_path,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task-cpus", type=float, help="scheduler CPU grant, including fractional values")
    parser.add_argument("--task-memory-bytes", type=int, help="scheduler memory grant")
    parser.add_argument("--cgroup-root", type=Path, default=CGROUP, help="visible cgroup controller mount")
    args = parser.parse_args()
    if args.task_cpus is not None and (not math.isfinite(args.task_cpus) or args.task_cpus <= 0):
        parser.error("--task-cpus must be finite and positive")
    if args.task_memory_bytes is not None and args.task_memory_bytes <= 0:
        parser.error("--task-memory-bytes must be positive")
    snapshot = resource_snapshot(args.cgroup_root, task_cpus=args.task_cpus,
                                 task_memory_bytes=args.task_memory_bytes)
    print(json.dumps(snapshot, sort_keys=True))


if __name__ == "__main__":
    main()
