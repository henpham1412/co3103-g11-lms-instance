"""Bounded, low-frequency native Linux telemetry and continuous Docker lifecycle events."""
import argparse
import json
import os
from pathlib import Path
import platform
import re
import signal
import struct
import subprocess
import threading
import time
import uuid

if __package__:
    from .driver import machine_marker
else:
    from driver import machine_marker

LIFECYCLE = {"create", "start", "die", "oom", "kill", "stop", "destroy", "restart",
             "health_status: healthy", "health_status: unhealthy", "health_status: starting"}
CGROUP = ("cpu.stat", "cpu.max", "cpu.pressure", "cpuset.cpus.effective", "memory.current",
          "memory.peak", "memory.max", "memory.stat", "memory.events", "memory.swap.current",
          "memory.swap.max", "memory.swap.events", "memory.pressure", "io.stat")
PG = """SELECT json_build_object(
'max_connections', current_setting('max_connections'),
'client_backends', (SELECT count(*) FROM pg_stat_activity WHERE backend_type='client backend'
  AND pid<>pg_backend_pid()),
'states_and_waits', (SELECT coalesce(json_agg(row_to_json(t)), '[]') FROM
  (SELECT state, wait_event_type, count(*) FROM pg_stat_activity WHERE backend_type='client backend'
   AND pid<>pg_backend_pid() GROUP BY state, wait_event_type) t),
'temp_bytes', (SELECT temp_bytes FROM pg_stat_database WHERE datname=current_database()));"""


def write(stream, kind, **fields):
    stream.write(json.dumps({"type": kind, "utc_epoch_s": time.time(), **fields}, separators=(",", ":"))+"\n")
    stream.flush()


def text(path):
    try:
        return path.read_text().strip()
    except OSError:
        return None


def command(argv, sql=None):
    proc = subprocess.run(argv, input=sql, text=True, capture_output=True, timeout=8,
                          env={**os.environ, "MSYS_NO_PATHCONV": "1"})
    if proc.returncode:
        raise RuntimeError(argv[1] + " failed")
    return proc.stdout


def java_counters(pid):
    root = Path(f"/proc/{pid}/root/tmp")
    for file in root.glob(f"hsperfdata_*/1"):
        try:
            raw = file.read_bytes()
            endian = "<" if raw[4] else ">"
            offset, count = struct.unpack_from(endian+"ii", raw, 24)
            output = {}
            for _ in range(count):
                length, name, vector, kind, _, _, _, data = struct.unpack_from(endian+"iiiBBBBi", raw, offset)
                if length < 20 or offset+length > len(raw):
                    break
                key = raw[offset+name:offset+length].split(b"\0",1)[0].decode()
                if (key.startswith(("sun.gc.", "sun.os.hrt.", "java.threads."))
                        and not vector and kind == ord("J")):
                    output[key] = struct.unpack_from(endian+"q", raw, offset+data)[0]
                offset += length
            return output or None
        except (OSError, ValueError, IndexError, struct.error):
            continue
    return None


def record_state(project, pg):
    ids = command(["docker", "ps", "-aq", "--filter", f"label=com.docker.compose.project={project}"]).split()
    if not ids:
        return {}
    template = ('{{.Id}}|{{index .Config.Labels "com.docker.compose.service"}}|'
                '{{index .Config.Labels "com.docker.compose.oneoff"}}|'
                '{{.State.Pid}}|{{.State.Status}}|{{.State.OOMKilled}}|'
                '{{.RestartCount}}|{{if .State.Health}}{{.State.Health.Status}}{{end}}')
    lines = command(["docker", "inspect", "--format", template, *ids]).splitlines()
    result = {}
    for line in lines:
        cid, service, oneoff, pid, state, oom, restarts, health = line.split("|")
        if oneoff.lower() == "true":
            continue
        item = dict(id=cid, pid=int(pid), state=state, oom=oom=="true",
                    restarts=int(restarts), health=health, missing=[])
        result[service] = item
        if state != "running":
            continue
        proc = Path("/proc") / pid
        cgroup = text(proc / "cgroup")
        location = next((row.split(":",2)[2] for row in (cgroup or "").splitlines() if row.startswith("0::")), None)
        if location:
            directory = Path("/sys/fs/cgroup") / location.lstrip("/")
            item["cgroup"] = {key:text(directory/key) for key in CGROUP}
            item["missing"] += [key for key, value in item["cgroup"].items() if value is None]
        else:
            item["missing"].append("cgroup_v2")
        status = text(proc / "status") or ""
        item["process_memory"] = [v for v in status.splitlines() if v.startswith(("VmRSS:", "RssAnon:", "VmSwap:", "Threads:"))]
        if service in ("central-identity", "lms-instance"):
            item["hotspot"] = java_counters(pid)
            if item["hotspot"] is None:
                item["missing"].append("hotspot_perfdata")
        if pg and service in ("central-identity-db", "lms-db"):
            try:
                item["postgres"] = json.loads(command([
                    "docker", "exec", "-i", cid, "sh", "-c", 'PGOPTIONS="-c default_transaction_read_only=on" '
                    'psql -XAt -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"',
                ], PG))
            except (ValueError, RuntimeError, subprocess.TimeoutExpired):
                item["missing"].append("postgres")
    return result


def stream_events(process, path, capture_id=None):
    with path.open("x", encoding="utf-8") as output:
        write(output, "event_capture_started", capture_id=capture_id)
        for line in process.stdout:
            try:
                event = json.loads(line)
                actor = event.get("Actor", {})
                oneoff = actor.get("Attributes", {}).get("com.docker.compose.oneoff", "")
                if event.get("Action") in LIFECYCLE and str(oneoff).lower() != "true":
                    write(output, "docker_event", capture_id=capture_id, action=event["Action"], docker_time_ns=event.get("timeNano"),
                          id=actor.get("ID"))
            except json.JSONDecodeError:
                write(output, "event_parse_error", capture_id=capture_id)
        write(output, "event_capture_ended", capture_id=capture_id)


def monitor(args):
    args.out.mkdir()
    stop = threading.Event()
    capture_id = uuid.uuid4().hex
    for key in (signal.SIGINT, signal.SIGTERM):
        signal.signal(key, lambda *_: stop.set())
    process = subprocess.Popen(["docker", "events", "--since", str(int(time.time())), "--filter", "type=container",
                                "--filter", f"label=com.docker.compose.project={args.project}",
                                "--format", "{{json .}}"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               text=True)
    worker = threading.Thread(target=stream_events, args=(process, args.out/"events.jsonl", capture_id))
    worker.start()
    end, next_pg = time.monotonic()+args.seconds, 0
    event_error = False
    readiness = False
    try:
        with (args.out/"resources.jsonl").open("x", encoding="utf-8") as output:
            write(output, "monitor_start", project=args.project, interval_s=args.interval, pg_interval_s=15,
                  capture_id=capture_id, system=platform.system(), kernel=platform.release(),
                  architecture=platform.machine(), host_marker=machine_marker(),
                  logical_cpus=os.cpu_count(), page_size=os.sysconf("SC_PAGE_SIZE"))
            while not stop.is_set() and time.monotonic() < end:
                begin = time.monotonic()
                event_error |= process.poll() is not None
                host_paths = ("/proc/meminfo", "/proc/vmstat", "/proc/diskstats",
                              "/proc/pressure/memory", "/proc/pressure/cpu", "/proc/pressure/io")
                host = {file:text(Path(file)) for file in host_paths}
                if host["/proc/vmstat"]:
                    host["/proc/vmstat"] = "\n".join(v for v in host["/proc/vmstat"].splitlines()
                                                      if v.split(" ",1)[0] in ("pswpin","pswpout","pgmajfault","oom_kill"))
                try:
                    services = record_state(args.project, begin >= next_pg)
                    if begin >= next_pg and services:
                        next_pg = begin+15
                    write(output, "sample", host=host, services=services, events_live=not event_error)
                    if len(services) >= args.services and all(v["health"]=="healthy" for v in services.values()) and not readiness:
                        write(output, "all_healthy", services=len(services))
                        readiness = True
                except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired) as error:
                    write(output, "sample_error", error=type(error).__name__, events_live=not event_error)
                stop.wait(max(0, args.interval-(time.monotonic()-begin)))
            write(output, "monitor_end", events_live=not event_error and process.poll() is None)
    finally:
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=10)
        worker.join(10)
    return int(event_error)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("project")
    parser.add_argument("out",type=Path)
    parser.add_argument("--seconds",type=int,default=14400)
    parser.add_argument("--interval",type=int,default=5)
    parser.add_argument("--services",type=int,choices=(5,6),default=6)
    args = parser.parse_args()
    if not (Path("/sys/fs/cgroup/cgroup.controllers").exists() and
            re.fullmatch(r"dep2-bench-[a-z0-9][a-z0-9-]{3,48}",args.project)
            and 1<=args.seconds<=14400 and 3<=args.interval<=30):
        parser.error("Native cgroup v2 Linux, a disposable project and bounded timing are required")
    raise SystemExit(monitor(args))
