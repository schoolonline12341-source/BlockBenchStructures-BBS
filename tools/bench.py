#!/usr/bin/env python3
"""Repeatable maintainer benchmarks for Bedrock Forge (Phase 6).

Benchmarks generation, editing, import (load), export (dump), and batch
execution on fixed seeds/sizes, with time and memory budgets. Writes
``benchmarks/results.json`` and prints a table. Exit 1 if any budget is
exceeded (regression gate for CI/maintainers).

Usage: python3 tools/bench.py [--json] [--out benchmarks/results.json]
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import sys
import tempfile
import time
from pathlib import Path

try:  # POSIX only — Windows has no `resource` module
    import resource
except ImportError:  # pragma: no cover - Windows
    resource = None


def _mem_mib_windows() -> float | None:
    """Peak RSS in MiB on Windows via GetProcessMemoryInfo (ctypes, no deps).

    Returns None off-Windows (or on any failure) so the caller can fall back.
    """
    try:
        import ctypes
        from ctypes import wintypes
        size_t = getattr(wintypes, "SIZE_T", ctypes.c_size_t)

        class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                        ("PeakWorkingSetSize", size_t), ("WorkingSetSize", size_t),
                        ("QuotaPeakPagedPoolUsage", size_t), ("QuotaPagedPoolUsage", size_t),
                        ("QuotaPeakNonPagedPoolUsage", size_t), ("QuotaNonPagedPoolUsage", size_t),
                        ("PagefileUsage", size_t), ("PeakPagefileUsage", size_t)]

        pmc = PROCESS_MEMORY_COUNTERS()
        pmc.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
        proc = ctypes.windll.kernel32.GetCurrentProcess()
        if not ctypes.windll.psapi.GetProcessMemoryInfo(proc, ctypes.byref(pmc), pmc.cb):
            return None
        return pmc.PeakWorkingSetSize / (1024.0 ** 2)
    except Exception:  # noqa: BLE001 - not Windows / call failed -> fall back
        return None

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from bedrock_forge import mcstructure  # noqa: E402
from bedrock_forge.session import Session  # noqa: E402
from bedrock_forge.generators import generate  # noqa: E402
from bedrock_forge.score import score_build  # noqa: E402

# Documented budgets (seconds / MiB). Generous headroom over observed times;
# tightening them is a regression signal, not a functional failure.
BUDGETS = {
    "generate_medieval_house_46x38x3": {"time_s": 5.0, "mem_mib": 512},
    "generate_barn_256": {"time_s": 20.0, "mem_mib": 1024},
    "edit_batch_1000_ops": {"time_s": 10.0, "mem_mib": 512},
    "import_export_46x38_roundtrip": {"time_s": 5.0, "mem_mib": 512},
    "score_full_46x38": {"time_s": 10.0, "mem_mib": 512},
}


def _mem_mib() -> float | None:
    """Peak RSS in MiB on every platform.

    Linux reports ru_maxrss in KiB, macOS in bytes; Windows has no
    `resource` module, so we use GetProcessMemoryInfo via ctypes there
    (falls back to tracemalloc's Python-heap peak, then None).
    """
    if resource is not None:
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        if platform.system() == "Darwin":
            return peak / (1024.0 ** 2)  # macOS: bytes
        return peak / 1024.0  # Linux: KiB
    if platform.system() == "Windows":
        m = _mem_mib_windows()
        if m is not None:
            return m
        import tracemalloc
        if not tracemalloc.is_tracing():
            tracemalloc.start()
        return tracemalloc.get_traced_memory()[1] / (1024.0 ** 2)
    return None


def _bench(fn, repeats: int = 3):
    times = []
    for _ in range(repeats):
        t0 = time.perf_counter()
        out = fn()
        times.append(time.perf_counter() - t0)
    return statistics.median(times), out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--out", default=str((REPO / "benchmarks" / "results.json").resolve()))
    ap.add_argument("--repeats", type=int, default=3)
    args = ap.parse_args()

    results = {}
    # Proper temporary workspace: run inside a tempdir so safe_join confines
    # all file IO there and nothing is left in the repo.
    workdir = tempfile.TemporaryDirectory(prefix="bf-bench-")
    work = Path(workdir.name)
    prev_cwd = os.getcwd()
    os.chdir(work)

    # 1. generation: default house
    t, g = _bench(lambda: generate("medieval-house", width=46, depth=38, stories=3, seed=42),
                  args.repeats)
    results["generate_medieval_house_46x38x3"] = {"median_s": round(t, 4), "size": list(g.size)}

    # 2. generation: max-size barn (256x256) — scale test
    t, gbig = _bench(lambda: generate("barn", width=256, depth=256, seed=1), 1)
    r = score_build(gbig)
    results["generate_barn_256"] = {"median_s": round(t, 4), "size": list(gbig.size),
                                    "floats": r["metrics"]["floating_clusters"], "pass": r["pass"]}

    # 3. batch editing: 1000 ops atomically
    sess = Session(grid=generate("timber-frame", width=46, depth=38, seed=7))
    sy, sz = sess.grid.size[1], sess.grid.size[2]
    ops = [{"op": "set", "x": i % 40, "y": 2 + (i % max(1, sy - 4)), "z": (i * 7) % max(1, sz - 4),
            "block": "minecraft:stone"} for i in range(1000)]
    t, _ = _bench(lambda: sess.apply_batch(ops), args.repeats)
    results["edit_batch_1000_ops"] = {"median_s": round(t, 4), "ops": len(ops)}

    # 4. import/export round-trip
    p = work / "bench.mcstructure"
    mcstructure.dump(g, str(p), format_version=2, compression=1)

    def _roundtrip():
        g2 = mcstructure.load(str(p))
        return mcstructure.dumps(g2, 2, 1)
    t, blob = _bench(_roundtrip, args.repeats)
    results["import_export_46x38_roundtrip"] = {"median_s": round(t, 4), "bytes": len(blob)}

    # 5. full structural score
    t, rep = _bench(lambda: score_build(g), args.repeats)
    results["score_full_46x38"] = {"median_s": round(t, 4), "score": rep["score"], "pass": rep["pass"]}

    mem = _mem_mib()
    for k, v in results.items():
        v["mem_mib"] = round(mem, 1) if mem is not None else None
        b = BUDGETS[k]
        v["budget"] = b
        v["ok"] = v["median_s"] <= b["time_s"] and (mem is None or mem <= b["mem_mib"])

    out = {"tool": "bedrock_forge", "date": time.strftime("%Y-%m-%d"),
           "python": sys.version.split()[0], "results": results}
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out, indent=2) + "\n")

    if args.json:
        print(json.dumps(out, indent=2))
    else:
        print(f"{'benchmark':38s} {'median_s':>9s} {'budget_s':>8s} {'mem_MiB':>8s} {'budget_MiB':>10s}  ok")
        for k, v in results.items():
            mem_s = f"{v['mem_mib']:.1f}" if v["mem_mib"] is not None else "n/a"
            print(f"{k:38s} {v['median_s']:9.4f} {v['budget']['time_s']:8.1f} "
                  f"{mem_s:>8s} {v['budget']['mem_mib']:10d}  {'OK' if v['ok'] else 'OVER'}")
        print(f"results -> {args.out}")
    os.chdir(prev_cwd)
    workdir.cleanup()
    bad = [k for k, v in results.items() if not v["ok"]]
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
