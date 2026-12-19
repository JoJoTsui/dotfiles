"""Measure sequential throughput and random IOPS on mounted volumes.

Each target gets one probe file under <target>/.t9k-io-probe/. The file is
opened with O_DIRECT when the mount supports it, so the pod's page cache is
not charged for the test. The probe file is removed when the run ends unless
--keep is given. Repeats alternate between targets so drift in shared load
hits every mount equally.

Numbers are one thread at queue depth 1. They describe the storage, not a
parallel workload, and they move with cluster load. Re-run before relying on
a threshold.
"""

import argparse
import errno
import json
import mmap
import os
import random
import shutil
import signal
import statistics
import sys
import time
from pathlib import Path

SEQ_BLOCK = 1 << 20
RAND_BLOCK = 4096
PROBE_DIR = ".t9k-io-probe"
PHASES = ("seq_write", "seq_read", "rand_read", "rand_write")


def terminate(signum, _frame):
    raise SystemExit(128 + signum)


def open_probe(path, flags):
    """Open with O_DIRECT, or without it when the mount refuses it."""
    try:
        return os.open(path, flags | os.O_DIRECT), True
    except OSError as error:
        if error.errno not in (errno.EINVAL, errno.EOPNOTSUPP):
            raise
        return os.open(path, flags), False


def record(start, count, errors, direct, slowest):
    return {
        "seconds": time.perf_counter() - start,
        "count": count,
        "errors": errors,
        "direct": direct,
        "slowest_op_seconds": slowest,
    }


def seq_write(path, size, buffer):
    view = memoryview(buffer)
    descriptor, direct = open_probe(path, os.O_WRONLY | os.O_CREAT)
    start = time.perf_counter()
    slowest = 0.0
    try:
        offset = 0
        while offset < size:
            chunk = view[:min(SEQ_BLOCK, size - offset)]
            operation = time.perf_counter()
            sent = 0
            while sent < len(chunk):
                sent += os.write(descriptor, chunk[sent:])
            slowest = max(slowest, time.perf_counter() - operation)
            offset += len(chunk)
        operation = time.perf_counter()
        os.fsync(descriptor)
        slowest = max(slowest, time.perf_counter() - operation)
    finally:
        os.close(descriptor)
    return record(start, size, 0, direct, slowest)


def seq_read(path, size, buffer):
    view = memoryview(buffer)
    descriptor, direct = open_probe(path, os.O_RDONLY)
    start = time.perf_counter()
    slowest = 0.0
    try:
        total = 0
        while total < size:
            operation = time.perf_counter()
            read = os.readv(descriptor, [view])
            slowest = max(slowest, time.perf_counter() - operation)
            if read == 0:
                break
            total += read
    finally:
        os.close(descriptor)
    return record(start, total, 0 if total == size else 1, direct, slowest)


def random_phase(path, offsets, buffer, write):
    flags = os.O_WRONLY if write else os.O_RDONLY
    descriptor, direct = open_probe(path, flags)
    start = time.perf_counter()
    slowest = 0.0
    good = errors = 0
    try:
        for offset in offsets:
            operation = time.perf_counter()
            try:
                if write:
                    moved = os.pwritev(descriptor, [buffer], offset)
                else:
                    moved = os.preadv(descriptor, [buffer], offset)
            except OSError:
                errors += 1
                continue
            finally:
                slowest = max(slowest, time.perf_counter() - operation)
            if moved == RAND_BLOCK:
                good += 1
            else:
                errors += 1
        if write:
            operation = time.perf_counter()
            os.fsync(descriptor)
            slowest = max(slowest, time.perf_counter() - operation)
    finally:
        os.close(descriptor)
    return record(start, good, errors, direct, slowest)


def mount_of(target):
    target = str(target)
    best = ("", "", "")
    for line in Path("/proc/mounts").read_text(encoding="utf-8", errors="replace").splitlines():
        fields = line.split()
        if len(fields) < 3:
            continue
        point = fields[1]
        if (target == point or target.startswith(point.rstrip("/") + "/")) and len(point) >= len(best[0]):
            best = (point, fields[0], fields[2])
    return {"mount_point": best[0], "source": best[1], "fstype": best[2]}


def check_target(target, size):
    if not target.is_dir():
        raise SystemExit(f"not a directory: {target}")
    if not os.access(target, os.W_OK):
        raise SystemExit(f"not writable: {target}")
    free = shutil.disk_usage(target).free
    if free < 2 * size:
        raise SystemExit(f"less than {2 * size} bytes free on {target}")


def run_phase(phase, path, size, offsets, buffers):
    if phase == "seq_write":
        return seq_write(path, size, buffers[SEQ_BLOCK])
    if phase == "seq_read":
        return seq_read(path, size, buffers[SEQ_BLOCK])
    return random_phase(path, offsets, buffers[RAND_BLOCK], write=phase == "rand_write")


def rates(runs, phase):
    values = []
    for run in runs:
        if run["seconds"] <= 0:
            continue
        if phase.startswith("seq"):
            values.append(run["count"] / run["seconds"] / (1 << 20))
        else:
            values.append(run["count"] / run["seconds"])
    return values


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("targets", nargs="+", type=Path, help="writable directories, one per storage type")
    parser.add_argument("--size-mib", type=int, default=64, help="probe file size in MiB (default 64)")
    parser.add_argument("--rand-ops", type=int, default=500, help="4 KiB random operations per phase (default 500)")
    parser.add_argument("--repeats", type=int, default=5, help="timed repeats per phase, alternating targets (default 5)")
    parser.add_argument("--seed", type=int, default=20261219, help="seed for the shared random offset pattern")
    parser.add_argument("--json", type=Path, help="write every run and the summary to this file")
    parser.add_argument("--keep", action="store_true", help="keep the probe files for inspection")
    args = parser.parse_args()

    if args.size_mib < 16 or args.rand_ops < 100 or args.repeats < 1:
        parser.error("use --size-mib >= 16, --rand-ops >= 100 and --repeats >= 1")
    for received in (signal.SIGTERM, signal.SIGINT):
        signal.signal(received, terminate)

    size = args.size_mib * (1 << 20)
    blocks = size // RAND_BLOCK
    chooser = random.Random(args.seed)
    offsets = [chooser.randrange(blocks) * RAND_BLOCK for _ in range(args.rand_ops)]
    buffers = {block: mmap.mmap(-1, block) for block in (SEQ_BLOCK, RAND_BLOCK)}

    targets = [target.resolve() for target in args.targets]
    for target in targets:
        check_target(target, size)
    probes = {target: target / PROBE_DIR for target in targets}
    created = []
    report = {
        "host": {
            "hostname": os.uname().nodename,
            "kernel": os.uname().release,
            "loadavg": Path("/proc/loadavg").read_text(encoding="ascii").split()[:3],
        },
        "parameters": {
            "size_bytes": size,
            "rand_ops": args.rand_ops,
            "rand_block_bytes": RAND_BLOCK,
            "seq_block_bytes": SEQ_BLOCK,
            "repeats": args.repeats,
            "seed": args.seed,
            "concurrency": 1,
        },
        "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "targets": {},
    }
    try:
        for target in targets:
            probes[target].mkdir(mode=0o700, exist_ok=True)
            created.append(probes[target])
            path = probes[target] / "probe.dat"
            prepared = seq_write(path, size, buffers[SEQ_BLOCK])
            if prepared["errors"]:
                raise SystemExit(f"could not prepare {path}")
            report["targets"][str(target)] = {
                **mount_of(target),
                "direct": prepared["direct"],
                "prepare_seconds": prepared["seconds"],
                "phases": {phase: [] for phase in PHASES},
            }
            print(f"prepared {path} in {prepared['seconds']:.1f}s "
                  f"(O_DIRECT {'on' if prepared['direct'] else 'OFF'})", flush=True)

        for repeat in range(args.repeats):
            for target in targets:
                path = probes[target] / "probe.dat"
                for phase in PHASES:
                    run = run_phase(phase, path, size, offsets, buffers)
                    report["targets"][str(target)]["phases"][phase].append(run)
                    unit = "MiB/s" if phase.startswith("seq") else "IOPS"
                    values = rates([run], phase)
                    rate = values[0] if values else 0.0
                    print(f"repeat {repeat + 1} {target} {phase} {rate:9.1f} {unit} "
                          f"slowest={run['slowest_op_seconds']:.2f}s errors={run['errors']}", flush=True)
    finally:
        if not args.keep:
            for directory in created:
                shutil.rmtree(directory, ignore_errors=True)

    report["finished_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    print()
    print(f"{'target':<22} {'phase':<11} {'median':>9} {'min':>9} {'max':>9}  unit   slowest  errors")
    for target, data in report["targets"].items():
        data["summary"] = {}
        for phase in PHASES:
            runs = data["phases"][phase]
            values = rates(runs, phase)
            unit = "MiB/s" if phase.startswith("seq") else "IOPS"
            errors = sum(run["errors"] for run in runs)
            slowest = max((run["slowest_op_seconds"] for run in runs), default=0.0)
            data["summary"][phase] = {
                "median": statistics.median(values) if values else None,
                "min": min(values) if values else None,
                "max": max(values) if values else None,
                "slowest_op_seconds": slowest,
                "errors": errors,
            }
            summary = data["summary"][phase]
            if summary["median"] is None:
                print(f"{target:<22} {phase:<11} {'-':>9} {'-':>9} {'-':>9}  {unit} {slowest:7.2f}s {errors}")
                continue
            print(f"{target:<22} {phase:<11} {summary['median']:9.1f} {summary['min']:9.1f} "
                  f"{summary['max']:9.1f}  {unit} {slowest:7.2f}s {errors}")
    if args.json:
        args.json.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"\nwrote {args.json}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
