"""Off-host traffic driver. Private synthetic fixtures are input, sanitized JSONL is output."""
import argparse
import concurrent.futures
import hashlib
import http.client
import json
from pathlib import Path
from queue import Empty, Queue
import threading
import time
import socket
from urllib.parse import urlsplit

IDENTITY = "/identity/api/v1"
LMS = "/lms/api/v1"


def canonical_digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def machine_marker():
    return hashlib.sha256(socket.gethostname().casefold().encode()).hexdigest()


def pdf(size_kib):
    """Make a valid deterministic PDF with an inert padding stream."""
    text = b"BT /F1 12 Tf 40 50 Td (G11 synthetic PDF) Tj ET"
    stream = text + b" " * max(0, size_kib * 1024 - len(text) - 500)
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 100] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    result = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for number, obj in enumerate(objects, 1):
        offsets.append(len(result))
        result.extend(f"{number} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(result)
    result.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    result.extend("".join(f"{offset:010} 00000 n \n" for offset in offsets[1:]).encode())
    result.extend(f"trailer\n<< /Root 1 0 R /Size {len(offsets)} >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(result)


def multipart(data):
    boundary = "g11-dep2-pdf-boundary"
    head = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="fixture.pdf"\r\n'
            "Content-Type: application/pdf\r\n\r\n").encode()
    return head + data + f"\r\n--{boundary}--\r\n".encode(), f"multipart/form-data; boundary={boundary}"


class Client:
    def __init__(self, origin, account=None):
        parsed = urlsplit(origin)
        cls = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
        self.connection = cls(parsed.hostname, parsed.port, timeout=10)
        self.account = account
        self.token = None
        self.rows = []
        self.actor = None
        self.journey = None

    def request(self, group, name, path, method="GET", obj=None, upload=None,
                statuses=(200,), accept=None, token=None, extra_headers=None):
        started = time.perf_counter()
        utc = time.time()
        body, content_type = multipart(upload) if upload else (
            (json.dumps(obj).encode(), "application/json") if obj is not None else (None, None))
        headers = {"Content-Type": content_type} if content_type else {}
        if extra_headers:
            headers.update(extra_headers)
        if token:
            headers["Authorization"] = "Bearer " + token
        status, payload, parsed, error = 0, b"", None, None
        try:
            self.connection.request(method, path, body, headers)
            response = self.connection.getresponse()
            status = response.status
            payload = response.read()
            if payload and "application/json" in response.getheader("Content-Type", ""):
                parsed = json.loads(payload)
            if status not in statuses:
                error = "status"
            elif accept and not accept(parsed, payload):
                error = "contract"
        except (OSError, http.client.HTTPException, ValueError, TypeError, KeyError):
            self.connection.close()
            error = "transport_or_contract"
        self.rows.append({"utc_epoch_s": utc, "group": group, "operation": name, "status": status,
                          "ms": round((time.perf_counter()-started)*1000, 3),
                          "request_bytes": len(body or b""), "response_bytes": len(payload), "error": error,
                          "actor": self.actor, "journey": self.journey})
        if error:
            raise RuntimeError(f"{group}/{name}: {error} ({status})")
        return parsed

    def login(self, fixture, account, group="login", supplied_password=None, expected=(200,)):
        denied = supplied_password is not None
        return self.request(group, "invalid_password" if denied else "login", IDENTITY + "/auth/login", "POST",
                            obj={"email": account["email"], "password": supplied_password or fixture["password"],
                                 "client_id": fixture["client_id"], "redirect_uri": fixture["redirect"]},
                            statuses=expected, accept=None if denied else
                            (lambda value, _: value["user"]["user_id"] == account["id"]
                             and bool(value["access_token"]) and value["expires_in"] > 0))

    def lms(self, group, name, path, **options):
        return self.request(group, name, LMS+path, token=self.token, **options)

    def claims(self, account, group="check"):
        self.lms(group, "lms_role", "/me/access",
                 accept=lambda value, _: value["lms_role"] == account["role"]
                 and value["user_id"] == account["id"] and value["access_status"] == "ACTIVE")


def reads(role, context):
    cid = context["class"]
    if role == "STUDENT":
        return [("student_dashboard", "/me/classes"), ("class_detail", f"/classes/{cid}"),
                ("outline", f"/classes/{cid}/outline"), ("progress", f"/classes/{cid}/progress"),
                ("history", "/me/assessment-history"), ("pdf", context["download"])]
    if role == "TUTOR":
        return [("tutor_dashboard", "/tutor/dashboard/summary"), ("roster", f"/classes/{cid}/members"),
                ("tutor_progress", f"/tutor/classes/{cid}/progress"),
                ("tutor_quiz", f"/activities/{context['slots'][0]['activity']}/quiz")]
    return [("enrollment", "/admin/reports/enrollment"), ("completion", "/admin/reports/completion"),
            ("assessment", "/admin/reports/assessment"), ("audit", "/admin/audit-logs")]


def student_write(client, slot, data, trajectory):
    client.journey = trajectory
    attempt = client.lms("write", "quiz_start", f"/quizzes/{slot['quiz']}/attempts",
                         method="POST", statuses=(201,))
    path = f"/quiz-attempts/{attempt['attempt_id']}"
    questions = attempt.get("questions") or client.lms("read", "quiz_state", path)["questions"]
    if "is_correct" in json.dumps(questions):
        raise RuntimeError("quiz response disclosed answer flags")
    question = questions[0]
    option = next(row["option_id"] for row in question["options"] if row["content"] == "4")
    client.lms("write", "quiz_answer", f"{path}/answers/{question['question_id']}",
               method="PUT", obj={"selected_option_ids": [option]}, statuses=(200, 204))
    client.lms("write", "quiz_submit", f"{path}/submit", method="POST",
               accept=lambda obj, _: float(obj["score"]) == 100)
    submitted = client.lms("write", "assignment_upload", f"/assignments/{slot['assignment']}/submission",
                           method="PUT", upload=data, statuses=(200, 201),
                           accept=lambda obj, _: obj["status"] == "SUBMITTED")
    client.journey = None
    return submitted["submission_id"], submitted.get("version", 0), slot["assignment"], trajectory


def tutor_grade(client, event):
    submission, version, _, trajectory = event
    client.journey = trajectory
    client.lms("write", "assignment_grade", f"/submissions/{submission}/grade", method="PATCH",
               obj={"score": 8.5, "feedback": "DEP2 synthetic grade", "version": version},
               accept=lambda value, _: value["status"] == "GRADED" and float(value["score"]) == 8.5)
    client.journey = None


def verify_grade(client, event):
    client.journey = event[3]
    client.lms("check", "grade_readback", f"/assignments/{event[2]}/submissions/me",
               accept=lambda value, _: value["status"] == "GRADED" and float(value["score"]) == 8.5
               and value["feedback"] == "DEP2 synthetic grade")
    client.journey = None


def validate_target(origin, fixture):
    url = urlsplit(origin)
    local = url.scheme == "http" and url.hostname == "127.0.0.1" and 38000 <= (url.port or 0) < 39000
    if origin != fixture["origin"] or (url.scheme != "https" and not local):
        raise ValueError("Target must match the synthetic fixture's HTTPS or isolated loopback origin")
    client = Client(origin)
    try:
        client.request("check", "jwks", "/identity/.well-known/jwks.json",
                       accept=lambda value, _: canonical_digest(value) == fixture["jwks_sha256"])
    finally:
        client.connection.close()


def timed_reads(client, pair, digest):
    name, path = pair
    check = ((lambda _, body: hashlib.sha256(body).hexdigest() == digest) if name == "pdf"
             else (lambda obj, _: isinstance(obj, (list, dict))))
    client.lms("read", name, path, accept=check)


def traffic(args, fixture, shared):
    accounts = fixture["accounts"][:args.users]
    by_name = {account["name"]: account for account in fixture["accounts"]}
    shared_accounts = [by_name[k] for k in ("student1", "tutor1", "admin1")]
    if args.users > len(accounts):
        raise ValueError("Too few distinct fixture accounts")
    actors = [Client(args.origin, account) for account in accounts]
    for index, client in enumerate(actors):
        client.actor = index
    class_groups = fixture["classes"]
    begun = threading.Barrier(args.users + 1, timeout=25)
    scheduled = {}
    measured = None
    queues = {key: Queue() for key in class_groups}
    writes = {i: [] for i in range(args.users)}
    learners = [a for a in accounts if a["role"] == "STUDENT"]
    staffed = {a["name"] for a in accounts if a["role"] == "TUTOR"}
    if args.journeys and (not learners or any(a["tutor"] not in staffed for a in learners)):
        raise ValueError("Each writing student needs their distinct owning tutor in this stage")
    for account in learners:
        slots = class_groups[account["tutor"]]["slots"]
        if args.slot_offset + args.journeys > len(slots):
            raise ValueError("Fixture slots exhausted. Allocate disjoint offsets or a fresh fixture.")

    def worker(index, client):
        account = client.account
        owner = account.get("tutor", account["name"])
        context = class_groups.get(owner, next(iter(class_groups.values())))
        queue = queues.get(owner)
        begun.wait()
        start, end = scheduled["start"], scheduled["end"]
        if shared:
            sessions = [client.login(fixture, actor)["access_token"] for actor in shared_accounts]
            mixes = [reads(actor["role"], next(iter(class_groups.values()))) for actor in shared_accounts]
        else:
            operations = reads(account["role"], context)
        index_op = 0
        while time.monotonic() < end:
            now = time.monotonic()
            if shared:
                if index_op % 35 == 34:
                    # Preserve the DEP-1 behavior only in this stress scenario.
                    client.login(fixture, shared_accounts[index % 3])
                selection = index_op % 3
                client.token = sessions[selection]
                timed_reads(client, mixes[selection][(index_op // 3) % len(mixes[selection])], fixture["pdf_sha256"])
            else:
                pending = len(writes[index])
                if account["role"] == "STUDENT" and pending < args.journeys:
                    due = start + (pending + (index + 1)/(args.users + 2)) * args.seconds/(args.journeys + 1)
                    if now >= due:
                        slot = context["slots"][args.slot_offset + pending]
                        event = student_write(client, slot, fixture["upload"], f"{index}:{args.slot_offset + pending}")
                        writes[index].append(event)
                        queue.put(event)
                if account["role"] == "TUTOR" and args.journeys:
                    try:
                        tutor_grade(client, queue.get_nowait())
                    except Empty:
                        pass
                if account["role"] == "STUDENT":
                    # A learner opens a PDF at entry and periodically during navigation.
                    pair = operations[-1] if index_op % 30 == 0 else operations[index_op % (len(operations)-1)]
                else:
                    pair = operations[index_op % len(operations)]
                timed_reads(client, pair, fixture["pdf_sha256"])
            index_op += 1
            time.sleep(args.pace)

    errors = []
    try:
        if not shared:
            for client in actors:
                session = client.login(fixture, client.account, "setup")
                if session["expires_in"] < args.seconds + 90:
                    raise ValueError("The accepted login did not issue a token valid for the stage")
                client.token = session["access_token"]
                client.claims(client.account)
        else:
            actors[0].login(fixture, shared_accounts[0], "check",
                            supplied_password="invalid-" + fixture["password"], expected=(401,))
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.users) as pool:
            jobs = [pool.submit(worker, i, client) for i, client in enumerate(actors)]
            scheduled["start"] = time.monotonic()
            epoch = time.time()
            scheduled["end"] = scheduled["start"]+args.seconds
            begun.wait()
            for job in jobs:
                try:
                    job.result()
                except (RuntimeError, KeyError, StopIteration, TypeError, IndexError) as error:
                    errors.append(str(error) if isinstance(error, RuntimeError) else type(error).__name__)
            measured = {"start": epoch, "finish": time.time(), "elapsed_s": time.monotonic() - scheduled["start"]}
        if shared:
            for actor in shared_accounts:
                actors[0].token = actors[0].login(fixture, actor, "check")["access_token"]
                actors[0].claims(actor)
        else:
            if sum(len(group) for group in writes.values()) != len(learners)*args.journeys:
                errors.append("scheduled learner writes incomplete")
            if any(not queue.empty() for queue in queues.values()):
                errors.append("grading queue did not drain before the measurement ended")
            for index, events in writes.items():
                for event in events:
                    verify_grade(actors[index], event)
    except (RuntimeError, ValueError, KeyError, TypeError) as error:
        errors.append(str(error) if isinstance(error, (ValueError, RuntimeError)) else type(error).__name__)
    finally:
        for client in actors:
            client.connection.close()
    return [row for client in actors for row in client.rows], errors, measured


def burst(args, fixture):
    accounts = fixture["accounts"][:args.users]
    if len(accounts) != args.users:
        raise ValueError("Too few distinct fixture accounts")
    rows, errors = [], []

    def attempt(index, account, target):
        client = Client(args.origin)
        client.actor = index
        try:
            time.sleep(max(0, target-time.monotonic()))
            actual = time.monotonic()
            try:
                client.login(fixture, account)
            except RuntimeError as error:
                return client.rows, str(error)
            finally:
                if client.rows:
                    client.rows[-1]["arrival_lag_ms"] = round((actual-target)*1000, 3)
            return client.rows, None
        finally:
            client.connection.close()

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.users) as pool:
        start = time.time()
        monotonic_start = time.monotonic()
        for wave in range(args.waves):
            begin = time.monotonic()+0.15
            pending = [pool.submit(attempt, i, account, begin+i*args.arrival_gap_ms/1000)
                       for i, account in enumerate(accounts)]
            for job in pending:
                samples, error = job.result()
                for row in samples:
                    row["wave"] = wave
                rows.extend(samples)
                if error:
                    errors.append(error)
            if wave+1 < args.waves:
                time.sleep(args.wave_pause)
        measured = {"start": start, "finish": time.time(), "elapsed_s": time.monotonic() - monotonic_start}
    return rows, errors, measured


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("usage", "burst", "contention"))
    parser.add_argument("fixture", type=Path)
    parser.add_argument("origin")
    parser.add_argument("output", type=Path)
    parser.add_argument("--users", type=int, default=10)
    parser.add_argument("--seconds", type=int, default=180)
    parser.add_argument("--pace", type=float, default=0.35)
    parser.add_argument("--journeys", type=int, default=1)
    parser.add_argument("--slot-offset", type=int, default=0)
    parser.add_argument("--waves", type=int, default=10)
    parser.add_argument("--arrival-gap-ms", type=int, default=25)
    parser.add_argument("--wave-pause", type=float, default=1)
    args = parser.parse_args()
    if not (1 <= args.users <= 20 and 1 <= args.seconds <= 1800 and 0.05 <= args.pace <= 10
            and 0 <= args.journeys <= 16 and 0 <= args.slot_offset and 1 <= args.waves <= 100
            and 0 <= args.arrival_gap_ms <= 1000 and 0 <= args.wave_pause <= 10):
        parser.error("Arguments exceed workload bounds")
    fixture = json.loads(args.fixture.read_text(encoding="utf-8"))
    fixture_digest = canonical_digest(fixture)
    validate_target(args.origin, fixture)
    fixture["upload"] = pdf(fixture["upload_kib"])
    started = time.time()
    with args.output.open("x", encoding="utf-8") as stream:
        settings = vars(args).copy()
        for key in ("fixture", "output", "origin"):
            settings.pop(key)
        stream.write(json.dumps({"record": "start", "utc_epoch_s": started, "settings": settings,
                                 "fixture_sha256": fixture_digest, "client_marker": machine_marker()})+"\n")
        samples, issues, measured = (burst(args, fixture) if args.mode == "burst"
                                     else traffic(args, fixture, args.mode == "contention"))
        for row in sorted(samples, key=lambda item: item["utc_epoch_s"]):
            stream.write(json.dumps(row, separators=(",", ":"))+"\n")
        stream.write(json.dumps({"record": "finish", "utc_epoch_s": time.time(), "issues": issues,
                                 "measured": measured})+"\n")
    print(f"{args.mode}: {len(samples)} samples, {len(issues)} issue(s)")
    return 1 if issues else 0


if __name__ == "__main__":
    raise SystemExit(main())
