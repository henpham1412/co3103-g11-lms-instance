"""Evaluate cold startup and continuous native host evidence for declared stages."""
import argparse
import json
import math
from pathlib import Path

SERVICES = frozenset(("central-identity-db", "lms-db", "central-identity", "lms-instance", "frontend", "edge"))
JVM = frozenset(("central-identity", "lms-instance"))
DATABASES = frozenset(("central-identity-db", "lms-db"))
HOST_FIELDS = ("/proc/meminfo", "/proc/vmstat", "/proc/diskstats", "/proc/pressure/memory",
               "/proc/pressure/cpu", "/proc/pressure/io")
CGROUP_FIELDS = ("memory.current", "memory.events", "memory.swap.current", "cpu.stat", "io.stat",
                 "cpuset.cpus.effective")


def records(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def integers(text):
    values = {}
    for row in (text or "").splitlines():
        fields = row.split()
        if len(fields) > 1 and fields[1].isdigit():
            values[fields[0].rstrip(":")] = int(fields[1])
    return values


def covered(rows, start, finish, interval, gap):
    """Require time coverage, enough distinct samples, and no long internal gap."""
    stamps = sorted({row["utc_epoch_s"] for row in rows if start <= row["utc_epoch_s"] <= finish})
    if len(stamps) < max(2, math.ceil((finish - start) / interval * .8)):
        return False
    return max(b - a for a, b in zip([start, *stamps], [*stamps, finish])) <= gap


def native_host(metadata, samples):
    kernel = str(metadata.get("kernel", "")).lower()
    if (metadata.get("system") != "Linux" or metadata.get("architecture") != "x86_64"
            or metadata.get("logical_cpus") != 2 or not kernel
            or "microsoft" in kernel or "wsl" in kernel):
        return False
    vm = integers(samples[0]["host"].get("/proc/meminfo")) if samples else {}
    return (3584 * 1024 <= vm.get("MemTotal", 0) <= 4352 * 1024
            and 3840 * 1024 <= vm.get("SwapTotal", 0) <= 4352 * 1024)


def stage_coverage(name, selected, start, finish, expected_ids, missing, failures):
    if not covered(selected, start, finish, 5, 12):
        missing.add(f"{name}: resource coverage")
    if any(set(row["services"]) != SERVICES or
           any(value.get("state") != "running" or value.get("health") != "healthy"
               or (expected_ids and value.get("id") != expected_ids.get(service))
               for service, value in row["services"].items()) for row in selected):
        failures.add(f"{name}: required service absent, unhealthy or replaced")
    for key in HOST_FIELDS:
        if any(row["host"].get(key) is None for row in selected):
            missing.add(f"{name}: {key}")
    for service in SERVICES:
        states = [(row, row["services"].get(service, {})) for row in selected]
        accounted = [row for row, item in states
                     if all(item.get("cgroup", {}).get(key) is not None for key in CGROUP_FIELDS)]
        if not covered(accounted, start, finish, 5, 12):
            missing.add(f"{name}: {service} cgroup coverage")
        if service in JVM:
            gc = [row for row, item in states
                  if {"sun.gc.collector.0.invocations", "sun.gc.collector.0.time", "sun.os.hrt.frequency"}
                  <= (item.get("hotspot") or {}).keys()]
            if not covered(gc, start, finish, 5, 12):
                missing.add(f"{name}: {service} JVM coverage")
        if service in DATABASES:
            postgres = [row for row, item in states if
                        {"client_backends", "states_and_waits", "max_connections", "temp_bytes"}
                        <= (item.get("postgres") or {}).keys()]
            if not covered(postgres, start, finish, 15, 32):
                missing.add(f"{name}: {service} PostgreSQL coverage")


def evaluate(directory, start, finish, criteria, windows=None, expected_ids=None):
    if not math.isfinite(start) or not math.isfinite(finish) or finish <= start:
        raise ValueError("Measurement interval must be positive and finite")
    rows = records(directory / "resources.jsonl")
    events = records(directory / "events.jsonl")
    failures, missing = set(), set()
    metadata = rows[0] if rows else {}
    samples = [row for row in rows if row["type"] == "sample" and start <= row["utc_epoch_s"] <= finish]
    if (metadata.get("type") != "monitor_start" or metadata.get("interval_s") != 5
            or metadata.get("pg_interval_s") != 15 or metadata.get("utc_epoch_s", math.inf) > start
            or not rows or rows[-1]["type"] != "monitor_end" or rows[-1]["utc_epoch_s"] < finish):
        missing.add("bounded monitor coverage at the declared cadence")
    if not covered(samples, start, finish, 5, 12):
        missing.add("measurement-window coverage")
    if not native_host(metadata, samples):
        missing.add("native two-CPU, 4 GiB RAM and 4 GiB swap host evidence")
    if any(a["utc_epoch_s"] >= b["utc_epoch_s"] for a, b in zip(samples, samples[1:])):
        failures.add("resource timestamps are duplicated or out of order")
    ready = next((row["utc_epoch_s"] for row in rows if row["type"] == "all_healthy"
                  and start <= row["utc_epoch_s"] <= finish and row.get("services") == len(SERVICES)), None)
    if ready is None or ready - start > criteria["ready_s_max"]:
        failures.add("cold readiness unavailable or exceeded its budget")
    if not windows or not {"usage", "burst", "recovery"} <= {window["name"] for window in windows}:
        missing.add("declared usage, burst and recovery windows")
    last = start
    for window in sorted(windows or (), key=lambda item: item["start"]):
        name, begin, end = window["name"], window["start"], window["finish"]
        if not (start <= begin < end <= finish and last <= begin and (ready is None or ready <= begin)):
            failures.add(f"{name}: invalid, overlapping or pre-readiness window")
            continue
        last = end
        selected = [row for row in samples if begin <= row["utc_epoch_s"] <= end]
        stage_coverage(name, selected, begin, end, expected_ids, missing, failures)

    event_start = [row for row in events if row["type"] == "event_capture_started"]
    event_end = [row for row in events if row["type"] == "event_capture_ended"]
    event_id = metadata.get("capture_id")
    if (len(event_start) != 1 or len(event_end) != 1 or event_start[0]["utc_epoch_s"] > start
            or event_end[0]["utc_epoch_s"] < finish or events[0] != event_start[0]
            or events[-1] != event_end[0] or not event_id
            or any(row.get("capture_id") != event_id for row in events)
            or any(not row.get("events_live") for row in samples)
            or not rows[-1].get("events_live") or any(row["type"] == "event_parse_error" for row in events)):
        missing.add("continuous Docker lifecycle capture")
    if expected_ids and ready is not None:
        observed_starts = {row.get("id") for row in events if row.get("action") == "start"
                           and start <= (row.get("docker_time_ns") or 0) / 1e9 <= ready}
        if not set(expected_ids.values()) <= observed_starts:
            missing.add("cold start events for all six service containers")
    if any(row.get("action") in ("die", "oom", "restart", "stop", "destroy", "health_status: unhealthy")
           and start <= (row.get("docker_time_ns") or 0) / 1e9 <= finish for row in events):
        failures.add("unexpected Docker lifecycle event")
    if any(row["type"] == "sample_error" and start <= row["utc_epoch_s"] <= finish for row in rows):
        missing.add("host sampling errors")

    previous = None
    streak = 0
    available = []
    for row in samples:
        stamp = row["utc_epoch_s"]
        memory = integers(row["host"].get("/proc/meminfo"))
        vm = integers(row["host"].get("/proc/vmstat"))
        if "MemAvailable" in memory:
            available.append(memory["MemAvailable"])
        if not {"pswpin", "pswpout"} <= vm.keys():
            missing.add("Linux paging counters")
            previous, streak = None, 0
        else:
            if previous and stamp > previous[0]:
                limit = criteria["swap_in_and_out_pages_per_second"]
                paging = all((vm[k] - previous[1][k]) / (stamp - previous[0]) >= limit for k in ("pswpin", "pswpout"))
                streak = streak + 1 if paging else 0
                if streak >= criteria["consecutive_swap_pressure_samples"]:
                    failures.add("sustained swap paging")
            previous = (stamp, vm)
        for item in row["services"].values():
            if (item.get("oom") or item.get("restarts")
                    or integers((item.get("cgroup") or {}).get("memory.events")).get("oom_kill", 0)):
                failures.add("container restart or cgroup OOM kill")
    return {"ready_observed_s": round(ready - start, 3) if ready is not None else None,
            "samples": len(samples), "min_host_mem_available_kib": min(available, default=None),
            "failures": sorted(failures), "missing": sorted(missing),
            "verdict": "failed" if failures else "insufficient" if missing else "host_pass"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("start", type=float)
    parser.add_argument("finish", type=float)
    parser.add_argument("--windows", required=True, type=Path, help="JSON array of named start/finish epochs")
    args = parser.parse_args()
    policy = json.loads(Path(__file__).with_name("criteria-native.json").read_text())
    result = evaluate(args.directory, args.start, args.finish, policy, json.loads(args.windows.read_text()))
    print(json.dumps(result, indent=2))
    raise SystemExit(result["verdict"] != "host_pass")
