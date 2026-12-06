"""Recompute the native gate from sealed evidence. Stage summaries alone cannot approve a release."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
import re

from evaluate_host import SERVICES, evaluate, records
from summarize import summarize
from release_lock import read_approved_lock

KEY = re.compile(r"[a-f0-9]{64}")
SECRET = re.compile(rb"-----BEGIN (?:[A-Z ]+ )?PRIVATE KEY-----|eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]{20,}", re.I)
REVISIONS = {
    "central-identity": "c5dbab486f9fc89534c4d7b93366eaccba7b5143",
    "lms-instance": "3a20b18aff083af06aa98ccb29e45f6e49ba7e26",
    "frontend": "1af9ac5797458e9c99709a1b39983d80d4a2d94e",
}
ROLE_SET = Counter({"STUDENT": 7, "TUTOR": 2, "ADMINISTRATOR": 1})
WRITE_OPS = {"quiz_start", "quiz_answer", "quiz_submit", "assignment_upload", "assignment_grade"}
TLS_CHECKS = {"valid_certificate", "public_origin_and_redirect", "real_client_ip",
              "forged_headers_ignored", "recovery_throttled"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def exact_files():
    normal = {"provenance.json", "window.json", "host/resources.jsonl", "host/events.jsonl",
              "usage-10.jsonl", "burst.jsonl", "https.json"}
    return {f"trial-{number}/{path}" for number in (1, 2) for path in normal} | {
        "trial-2/soak.jsonl", "trial-2/contention.jsonl", "trial-2/account-state.json",
    }


def evidence_index(root):
    expected = exact_files()
    files = list(root.rglob("*"))
    require(not any(path.is_symlink() for path in files), "evidence contains a symlink")
    found = {path.relative_to(root).as_posix() for path in files if path.is_file()}
    require(found - {"evidence-sha256.json"} == expected, "evidence file set is incomplete or contains extraneous files")
    checksums = {}
    for name in sorted(expected):
        data = (root / name).read_bytes()
        require(data and 0 < len(data) <= 100_000_000 and not SECRET.search(data),
                f"{name}: empty, oversized or contains key material/JWT")
        require(not re.search(rb'"(?:password|access_token|refresh_token|authorization|email|client_ip)"\s*:', data, re.I),
                f"{name}: contains credential or personal-data fields")
        checksums[name] = hashlib.sha256(data).hexdigest()
    return checksums


def measured_stage(path, policy, provenance, mode, minimum):
    data = records(path)
    require(len(data) >= 3 and data[0].get("record") == "start" and data[-1].get("record") == "finish",
            f"{path.name}: incomplete stage")
    start, end = data[0], data[-1]
    settings = start["settings"]
    require(settings["mode"] == mode and settings["users"] == 10,
            f"{path.name}: expected the declared 10-user workload")
    require(start.get("fixture_sha256") == provenance["fixture_sha256"]
            and KEY.fullmatch(start.get("client_marker", "")) and start["client_marker"] != provenance["host_marker"],
            f"{path.name}: fixture mismatch or load client is the target host")
    clock = end.get("measured") or {}
    begin, finish, duration = (clock.get(key, math.nan) for key in ("start", "finish", "elapsed_s"))
    require(all(math.isfinite(value) for value in (begin, finish, duration))
            and minimum <= duration <= minimum + (600 if mode == "burst" else 20)
            and abs(finish - begin - duration) <= 2
            and start["utc_epoch_s"] <= begin < finish <= end["utc_epoch_s"],
            f"{path.name}: insufficient or inconsistent measured duration")
    requests = data[1:-1]
    require(all("group" in row and 0 <= row["ms"] <= 30_000 and math.isfinite(row["utc_epoch_s"])
                and start["utc_epoch_s"] <= row["utc_epoch_s"] <= end["utc_epoch_s"]
                and row["actor"] in range(10) for row in requests), f"{path.name}: invalid request trace")
    measured = [row for row in requests if row["group"] in {"read", "login", "write"}]
    stamps = sorted(row["utc_epoch_s"] for row in measured)
    require(stamps and begin <= stamps[0] <= begin + 12 and finish - 12 <= stamps[-1] <= finish
            and max((b - a for a, b in zip(stamps, stamps[1:])), default=math.inf) <= 15,
            f"{path.name}: requests do not cover the measured stage")
    result = summarize(path, policy)
    required_verdict = "security_only" if mode == "contention" else "latency_pass"
    require(result["verdict"] == required_verdict, f"{path.name}: {result['failures'] or result['insufficient_evidence']}")
    return {"name": mode, "start": begin, "finish": finish}, settings, requests


def verify_usage(path, policy, provenance, minimum, journeys, offset):
    window, settings, rows = measured_stage(path, policy, provenance, "usage", minimum)
    require((settings["seconds"], settings["journeys"], settings["slot_offset"], settings["pace"])
            == (minimum, journeys, offset, .35), f"{path.name}: incorrect duration, write count, slots or pacing")
    roles = provenance["fixture_shape"]["roles"]
    students = {index for index, role in enumerate(roles) if role == "STUDENT"}
    require({row["actor"] for row in rows if row["group"] == "read"} == set(range(10))
            and Counter(row["actor"] for row in rows if row["group"] == "setup" and row["operation"] == "login")
                == Counter(range(10))
            and not any(row["group"] == "login" for row in rows), f"{path.name}: invalid steady sessions")
    expected = {f"{actor}:{index}" for actor in students for index in range(offset, offset + journeys)}
    ledger = defaultdict(Counter)
    for row in rows:
        if row["group"] == "write" or (row["group"], row["operation"]) == ("check", "grade_readback"):
            item = row["journey"]
            operation = row["operation"]
            require(item in expected, f"{path.name}: write/grade without a scheduled journey")
            owner = int(item.split(":")[0])
            require(roles[row["actor"]] == "TUTOR" if operation == "assignment_grade" else row["actor"] == owner,
                    f"{path.name}: write/grade actor mismatch")
            ledger[item][operation] += 1
    require(set(ledger) == expected and all(item == Counter(WRITE_OPS | {"grade_readback"}) for item in ledger.values()),
            f"{path.name}: incomplete write journeys or grade readbacks")
    return window


def verify_burst(path, policy, provenance):
    window, settings, rows = measured_stage(path, policy, provenance, "burst", 99)
    require((settings["waves"], settings["arrival_gap_ms"], settings["wave_pause"]) == (100, 25, 1),
            "burst: wrong wave schedule")
    waves = defaultdict(list)
    for row in rows:
        require(row["group"] == row["operation"] == "login" and 0 <= row["arrival_lag_ms"] <= 1000,
                "burst: login or arrival metadata invalid")
        waves[row["wave"]].append(row)
    require(set(waves) == set(range(100))
            and all(Counter(row["actor"] for row in group) == Counter(range(10)) for group in waves.values()),
            "burst: missing distinct-account wave samples")
    for number in range(99):
        last = max(row["utc_epoch_s"] + row["ms"] / 1000 for row in waves[number])
        first = min(row["utc_epoch_s"] for row in waves[number + 1])
        require(first - last >= .95, "burst: expected inter-wave quiet interval")
    return window


def verify_provenance(info, lock=None):
    if lock:
        require(info["origin"] == lock["origin"] and info["postgres_server_versions"] ==
                dict.fromkeys(("central-identity-db", "lms-db"), lock["postgres_server_version_num"]),
                "Native origin or PostgreSQL server versions differ from the approved release")
    revisions = {name: lock["services"][name]["runtime_sha"] for name in REVISIONS} if lock else REVISIONS
    for key in ("jwks_sha256", "fixture_sha256", "host_marker"):
        require(KEY.fullmatch(info[key]), f"invalid provenance {key}")
    require(re.fullmatch(r"dep2-bench-[a-z0-9][a-z0-9-]{3,48}", info["project"])
            and re.fullmatch(r"https://[a-z0-9.-]+", info["origin"]) and info["empty_users_and_classes_before_seed"] is True,
            "fresh synthetic HTTPS target required")
    shape = info["fixture_shape"]
    require(Counter(shape["roles"]) == ROLE_SET and shape["slots_per_tutor"] >= 11 and shape["background_classes"] >= 12
            and shape["download_bytes"] >= 2*1024**2-1024 and shape["upload_kib"] >= 256
            and KEY.fullmatch(shape["pdf_sha256"]), "fixture shape is below the declared dataset or file sizes")
    require(set(info["images"]) == SERVICES, "incomplete running image provenance")
    for service, image in info["images"].items():
        repo = (f"ghcr.io/henpham1412/co3103-g11-{service}" if service in REVISIONS else
                ("docker.io/nginx/nginx-unprivileged" if lock else "docker.io/nginxinc/nginx-unprivileged")
                if service == "edge" else "docker.io/library/postgres")
        if lock:
            repo = lock["services"][service]["reference"].rpartition("@")[0]
        require(re.fullmatch(re.escape(repo) + r"@sha256:[a-f0-9]{64}", image["ref"]) and
                re.fullmatch(r"sha256:[a-f0-9]{64}", image["local_image_id"]) and
                KEY.fullmatch(image["container_id"]) and image["platform"] == "linux/amd64",
                f"invalid image digest or platform for {service}")
        if lock:
            expected = lock["services"][service]
            engine_id = image["local_image_id"]
            verified = engine_id == expected["config_digest"] or (
                engine_id in (expected["index_digest"], expected["platform_digest"]) and
                image.get("running_platform_manifest") == expected["platform_digest"]
            )
            require(image["ref"] == expected["reference"] and verified,
                    f"{service} did not run the owner-approved image")
        if service in REVISIONS:
            require(image["revision"] == revisions[service]
                    and image["source"] == f"https://github.com/henpham1412/co3103-g11-{service}",
                    f"source revision mismatch for {service}")
    frontend = info["images"]["frontend"]
    require(frontend["frontend_origin"] == info["origin"] and frontend["frontend_client"] == "g11-lms",
            "frontend OAuth origin or client mismatch")
    names = {volume["name"] for volume in info["volumes"]}
    require(len(info["volumes"]) == len(names) == 5
            and all(name.startswith(info["project"]+"_") for name in names)
            and all(volume["created_at"] for volume in info["volumes"]), "fresh volume provenance incomplete")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def verify_trial(path, policy, extended, lock=None):
    info = read(path / "provenance.json")
    verify_provenance(info, lock)
    capture = read(path / "window.json")
    start, finish = capture["start"], capture["finish"]
    windows = [verify_usage(path / "usage-10.jsonl", policy, info, 240, 3, 0),
               verify_burst(path / "burst.jsonl", policy, info)]
    if extended:
        soak = verify_usage(path / "soak.jsonl", policy, info, policy["soak_seconds"], 8, 3)
        soak["name"] = "soak"
        contention, _, rows = measured_stage(path / "contention.jsonl", policy, info, "contention", 60)
        require(sum(row["group"] == "login" for row in rows) >= 30
                and sum(row["group"] == "check" and row["operation"] == "lms_role" for row in rows) == 3
                and sum(row["operation"] == "invalid_password" and row["status"] == 401 for row in rows) == 1,
                "contention security assertions incomplete")
        accounts = read(path / "account-state.json")
        require(accounts["fixture_sha256"] == info["fixture_sha256"] and contention["finish"] <= accounts["time"] <= finish
                and accounts["accounts"] == {"accounts": 10, "active": 10, "pending_lockouts": 0,
                                             "failed_attempts_total": 0}, "post-contention account state did not pass")
        windows.extend((soak, contention))
    recovery = capture["recovery"]
    require(recovery["finish"] == finish and recovery["finish"] - recovery["start"] >= 60
            and recovery["start"] >= max(window["finish"] for window in windows), "recovery window incomplete")
    windows.append({"name": "recovery", **recovery})
    tls = read(path / "https.json")
    require(tls["fixture_sha256"] == info["fixture_sha256"] and tls["origin"] == info["origin"]
            and tls["host_marker"] == info["host_marker"]
            and info["captured_epoch_s"] <= tls["time"] <= min(window["start"] for window in windows)
            and set(tls["checks"]) == TLS_CHECKS and all(value is True for value in tls["checks"].values()),
            "native HTTPS and recovery admission evidence did not pass")
    require(start <= info["captured_epoch_s"] <= min(window["start"] for window in windows), "provenance timestamp mismatch")
    host = path / "host"
    raw_host = records(host / "resources.jsonl")[0]
    require(raw_host["project"] == info["project"] and raw_host["host_marker"] == info["host_marker"], "host provenance mismatch")
    result = evaluate(host, start, finish, policy, windows, {k: v["container_id"] for k, v in info["images"].items()})
    require(result["verdict"] == "host_pass", f"host verdict {result['verdict']}: {result['failures'] + result['missing']}")
    return info, finish, start


def evaluate_release(root, policy, lock=None):
    require(lock is not None, "Native admission requires the owner-approved v4 security lock")
    require(read(root / "evidence-sha256.json") == evidence_index(root), "sealed evidence digest mismatch")
    first, first_end, _ = verify_trial(root / "trial-1", policy, False, lock)
    second, _, second_start = verify_trial(root / "trial-2", policy, True, lock)
    require(first_end <= second_start and all(first[field] != second[field] for field in
            ("project", "fixture_sha256", "jwks_sha256")), "trials are not independently fresh")
    require(not ({v["name"] for v in first["volumes"]} & {v["name"] for v in second["volumes"]})
            and not ({v["container_id"] for v in first["images"].values()} &
                     {v["container_id"] for v in second["images"].values()}), "trials reused deployment state")
    require(first["fixture_shape"] == second["fixture_shape"] and first["origin"] == second["origin"]
            and all(first["images"][s]["ref"] == second["images"][s]["ref"]
                    and first["images"][s]["local_image_id"] == second["images"][s]["local_image_id"]
                    for s in SERVICES), "trial fixtures or immutable image references changed")
    return {"verdict": "release_gate_pass", "trials": [first["project"], second["project"]]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--seal", action="store_true", help="Write checksums only. This does not evaluate evidence.")
    parser.add_argument("--release-lock", type=Path)
    parser.add_argument("--approval-sha256")
    args = parser.parse_args()
    criteria = read(Path(__file__).with_name("criteria-native.json"))
    try:
        require(bool(args.release_lock) == bool(args.approval_sha256), "Supply both release lock and owner approval hash")
        lock = read_approved_lock(args.release_lock, args.approval_sha256) if args.release_lock else None
        if args.seal:
            checksums = evidence_index(args.evidence)
            with (args.evidence / "evidence-sha256.json").open("x", encoding="utf-8") as output:
                json.dump(checksums, output, indent=2)
            print("Evidence checksums written. Release gate not evaluated.")
        else:
            print(json.dumps(evaluate_release(args.evidence, criteria, lock), indent=2))
    except (KeyError, IndexError, TypeError, ValueError, OSError) as error:
        reason = str(error) if isinstance(error, ValueError) and not isinstance(error, json.JSONDecodeError) else type(error).__name__
        print(json.dumps({"verdict": "release_gate_blocked", "reason": reason}, indent=2))
        raise SystemExit(1) from None
