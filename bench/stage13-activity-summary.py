#!/usr/bin/env python3
"""Summarize a solo Stage 13 CUPTI trace, clipping activity to measured request phases."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import subprocess


def joined(intervals):
    merged = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return merged


def duration(intervals):
    return sum(end - start for start, end in intervals)


def overlap(first, second):
    a = b = total = 0
    while a < len(first) and b < len(second):
        lo = max(first[a][0], second[b][0])
        hi = min(first[a][1], second[b][1])
        total += max(0, hi - lo)
        if first[a][1] <= second[b][1]:
            a += 1
        else:
            b += 1
    return total


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("agent_dir", type=Path)
    args = p.parse_args()
    req = json.loads((args.agent_dir / "request.json").read_text())
    first = round(req["first_abs"] * 1e9)
    begin = first - round(req["ttft_s"] * 1e9)
    finish = round(req["end_abs"] * 1e9)
    phases = {"prefill": (begin, first), "decode": (first, finish)}
    rows = {phase: defaultdict(lambda: [0, 0, 0]) for phase in phases}
    intervals = {phase: defaultdict(list) for phase in phases}
    status = None
    shift = None
    drift = None
    unknown_timestamps = 0
    with (args.agent_dir / "activity.tsv").open() as source:
        for line in source:
            kind, *fields = line.rstrip("\n").split("\t")
            if kind == "clock-start":
                shift = int(fields[1]) - int(fields[0])
            elif kind == "clock-end":
                drift = (int(fields[1]) - int(fields[0])) - shift
            elif kind == "status":
                status = list(map(int, fields))
            elif kind in ("kernel", "copy"):
                assert shift is not None
                start, end = map(int, fields[:2])
                if not start or end <= start:
                    unknown_timestamps += 1
                    continue
                start += shift
                end += shift
                if kind == "kernel":
                    key = ("kernel", fields[7], fields[4], fields[5])
                    amount = 0
                else:
                    key = ("copy", fields[4], "", "")
                    amount = int(fields[5])
                for phase, (left, right) in phases.items():
                    lo, hi = max(start, left), min(end, right)
                    if lo >= hi:
                        continue
                    row = rows[phase][key]
                    row[0] += 1
                    row[1] += hi - lo
                    row[2] += amount
                    intervals[phase][kind if kind == "kernel" else "copy-" + fields[4]].append((lo, hi))
                    if kind == "kernel" and not any(wait in fields[7] for wait in (
                        "wait_flag_ge_kernel", "wait_copy_i32_kernel"
                    )):
                        intervals[phase]["kernel_excl_wait"].append((lo, hi))

    assert status and len(status) == 4 and status[1:] == [0, 1, 0], (status, drift)
    names = sorted({key[1] for tally in rows.values() for key in tally if key[0] == "kernel"})
    demangled = subprocess.check_output(["c++filt"], input="\n".join(names) + "\n", text=True).splitlines()
    pretty = dict(zip(names, demangled, strict=True))
    result = {"status": status, "clock_drift_ns": drift, "unusable_timestamps": unknown_timestamps, "phases": {}}
    for phase, tally in rows.items():
        kernel = joined(intervals[phase]["kernel"])
        kernel_excl_wait = joined(intervals[phase]["kernel_excl_wait"])
        h2d = joined(intervals[phase]["copy-1"])
        detail = [{"kind": kind, "name": pretty.get(name, name), "grid": grid, "block": block,
                   "calls": n, "activity_ms": elapsed / 1e6, "bytes": volume}
                  for (kind, name, grid, block), (n, elapsed, volume) in tally.items()]
        stats = {"window_ms": (phases[phase][1] - phases[phase][0]) / 1e6,
                 "kernel_union_ms": duration(kernel) / 1e6, "h2d_union_ms": duration(h2d) / 1e6,
                 "kernel_h2d_overlap_ms": overlap(kernel, h2d) / 1e6,
                 "kernel_excl_wait_union_ms": duration(kernel_excl_wait) / 1e6,
                 "kernel_excl_wait_h2d_overlap_ms": overlap(kernel_excl_wait, h2d) / 1e6,
                 "activity": sorted(detail, key=lambda x: x["activity_ms"], reverse=True)}
        result["phases"][phase] = stats
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
