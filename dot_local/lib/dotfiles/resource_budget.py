"""Report visible CPU and memory limits, current memory use, and a conservative worker count."""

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


def read_int(path):
    raw = read_scalar(path)
    return int(raw) if raw.isdecimal() else None


def counters(path):
    values = {}
    for line in read_scalar(path).splitlines():
        fields = line.split()
        if len(fields) == 2 and fields[1].isdecimal():
            values[fields[0]] = int(fields[1])
    return values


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
        stat = counters(directory / "cpu.stat")
        raw = read_scalar(quota_file)
        try:
            quota, period = raw.split() if period_file is None else (raw, read_scalar(period_file))
            if int(period) <= 0:
                raise ValueError
            if quota == ("max" if period_file is None else "-1"):
                return None, "unlimited", str(directory), stat
            if int(quota) <= 0:
                raise ValueError
            return int(quota) / int(period), "limited", str(directory), stat
        except ValueError:
            return None, "unknown", str(directory), stat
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


def memory_usage(memory_path, limit):
    """Current use of the memory controller that holds the reported limit.

    Anonymous memory and shared memory cannot be reclaimed without swap, so
    their sum is what an out-of-memory kill needs. File cache is reclaimable
    and fills whatever the rest leaves free.
    """
    usage = {
        "cgroup_memory_usage_bytes": None,
        "cgroup_memory_anon_bytes": None,
        "cgroup_memory_file_bytes": None,
        "cgroup_memory_shmem_bytes": None,
        "cgroup_memory_unreclaimable_bytes": None,
        "cgroup_memory_headroom_bytes": None,
        "cgroup_memory_limit_hits": None,
        "cgroup_memory_oom_kills": None,
    }
    if memory_path is None:
        return usage
    path = Path(memory_path)
    unified = path.name == "memory.max"
    directory = path.parent
    stat = counters(directory / "memory.stat")
    current = read_int(directory / ("memory.current" if unified else "memory.usage_in_bytes"))
    anon = stat.get("anon" if unified else "rss")
    shmem = stat.get("shmem")
    if unified:
        events = counters(directory / "memory.events")
        hits, kills = events.get("max"), events.get("oom_kill")
    else:
        hits = read_int(directory / "memory.failcnt")
        kills = counters(directory / "memory.oom_control").get("oom_kill")
    usage.update({
        "cgroup_memory_usage_bytes": current,
        "cgroup_memory_anon_bytes": anon,
        "cgroup_memory_file_bytes": stat.get("file" if unified else "cache"),
        "cgroup_memory_shmem_bytes": shmem,
        "cgroup_memory_unreclaimable_bytes": None if anon is None or shmem is None else anon + shmem,
        "cgroup_memory_headroom_bytes": None if limit is None or current is None else limit - current,
        "cgroup_memory_limit_hits": hits,
        "cgroup_memory_oom_kills": kills,
    })
    return usage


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
    quota, cpu_state, cpu_path, cpu_stat = cpu_limit(cgroup)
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
        "cpu_stat": cpu_stat,
        "task_memory_bytes": task_memory_bytes,
        "cgroup_memory_limit_bytes": memory,
        "cgroup_memory_state": memory_state,
        "usable_memory_bytes": min(memory_ceilings) if memory_ceilings else None,
        "memory_cgroup": memory_path,
        **memory_usage(memory_path, memory),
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
