#!/usr/bin/env python3
"""Opt-in, idempotent demo seeder for the CO3103 G11 Docker stack (DEMO ONLY).

Business records (classes, chapters, lessons, materials, quizzes, questions, attempts,
assignments, submissions, grades, skill topics, lesson completions, discussions, reports)
are created through the real HTTP APIs behind the nginx gateway. Quizzes use
POST /lessons/{id}/activities with an embedded `quiz` object; there is no direct SQL for
any business record.

Only two operator provisioning steps use parameterized psql calls, because the approved
LMS-2 policy has no user-provisioning API (a valid token never auto-creates local access):
  1. Central Identity: INSERT the LMS OAuth client (`lms_clients`).
  2. LMS: INSERT `lms_user_access` rows as STUDENT/ACTIVE for demo accounts. Roles are then
     raised (TUTOR, second ADMINISTRATOR) or SUSPENDED via the Administrator PATCH API.
The first Administrator is created by the documented one-time bootstrap CLI.

Safety safeguards (cannot accidentally seed production):
  - Refuses to run without --confirm-demo-seed (or DEMO_SEED_ENABLED=true).
  - Safely parses .env.docker (allowlisted keys only; never executes shell code) so custom
    local ports (e.g. PUBLIC_ORIGIN=http://localhost:3001) and LMS_CLIENT_ID stay aligned.
  - Verifies that PUBLIC_ORIGIN is local (localhost/127.0.0.1) unless --allow-non-local-demo
    is passed, AND verifies that the HTTP gateway JWKS matches the local Compose
    central-identity container's JWKS (proving API target == DB target).
  - Refuses to proceed if existing non-demo accounts (outside @demo.lms.test) exist in
    either database.
"""
import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV_FILE = os.path.join(ROOT, ".env.docker")
ENV_ALLOWLIST = {"PUBLIC_ORIGIN", "LMS_CLIENT_ID", "FRONTEND_PORT", "CI_DB_NAME", "LMS_DB_NAME"}


def load_docker_env(path=ENV_FILE):
    """Safely parse allowlisted KEY=VALUE entries from .env.docker without shell execution."""
    parsed = {}
    if not os.path.isfile(path):
        return parsed
    with open(path, encoding="utf-8") as fh:
        for raw in fh:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            if key not in ENV_ALLOWLIST:
                continue
            val = val.strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
                val = val[1:-1]
            parsed[key] = val
    return parsed


_DOCKER_ENV = load_docker_env()
ORIGIN = (os.environ.get("PUBLIC_ORIGIN") or _DOCKER_ENV.get("PUBLIC_ORIGIN") or "http://localhost:3000").rstrip("/")
CI = ORIGIN + "/identity/api/v1"
LMS = ORIGIN + "/lms/api/v1"
CLIENT_ID = os.environ.get("LMS_CLIENT_ID") or _DOCKER_ENV.get("LMS_CLIENT_ID") or "g11-lms"
REDIRECT = ORIGIN + "/"
PASSWORD = os.environ.get("DEMO_PASSWORD", "Demo@12345")
COMPOSE = ["docker", "compose", "--env-file", ENV_FILE, "-f", os.path.join(ROOT, "docker-compose.yml")]
DOMAIN = "demo.lms.test"

USERS = [  # key, full name, final role, final status
    ("admin1", "Demo Admin One", "ADMINISTRATOR", "ACTIVE"),
    ("admin2", "Demo Admin Two", "ADMINISTRATOR", "ACTIVE"),
    ("tutor1", "Tutor Alice Nguyen", "TUTOR", "ACTIVE"),
    ("tutor2", "Tutor Bob Tran", "TUTOR", "ACTIVE"),
    ("student1", "Student Ann Le", "STUDENT", "ACTIVE"),
    ("student2", "Student Binh Pham", "STUDENT", "ACTIVE"),
    ("student3", "Student Chi Vo (fresh journey)", "STUDENT", "ACTIVE"),
    ("student4", "Student Dung Hoang", "STUDENT", "ACTIVE"),
    ("student5", "Student Em Suspended", "STUDENT", "SUSPENDED"),
]
email = lambda k: f"{k}@{DOMAIN}"


class ApiError(Exception):
    pass


def http(method, url, token=None, body=None, raw=None, ctype=None, ok=(200, 201, 204)):
    headers = {"Accept": "application/json"}
    data = None
    if token:
        headers["Authorization"] = "Bearer " + token
    if body is not None:
        data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
    if raw is not None:
        data, headers["Content-Type"] = raw, ctype
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            status, payload = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, payload = e.code, e.read()
    try:
        parsed = json.loads(payload) if payload else None
    except ValueError:
        parsed = payload
    if ok and status not in ok:
        raise ApiError(f"{method} {url} -> {status} {str(parsed)[:400]}")
    return status, parsed


def multipart(parts):
    """parts: list of (name, filename|None, content_type, bytes)."""
    boundary = "----seed" + uuid.uuid4().hex
    out = b""
    for name, fname, ctype, content in parts:
        disp = f'form-data; name="{name}"' + (f'; filename="{fname}"' if fname else "")
        out += f"--{boundary}\r\nContent-Disposition: {disp}\r\nContent-Type: {ctype}\r\n\r\n".encode() + content + b"\r\n"
    return out + f"--{boundary}--\r\n".encode(), f"multipart/form-data; boundary={boundary}"


def make_pdf(title, lines):
    """Build a small but fully valid PDF (correct xref offsets)."""
    text = "BT /F1 18 Tf 72 740 Td (" + title.replace("(", "[").replace(")", "]") + ") Tj ET\n"
    y = 710
    for ln in lines:
        text += f"BT /F1 12 Tf 72 {y} Td ({ln.replace('(', '[').replace(')', ']')}) Tj ET\n"
        y -= 20
    objs = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(text)} >>\nstream\n{text}endstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    pdf, offsets = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(pdf))
        pdf += f"{i} 0 obj\n{o}\nendobj\n".encode()
    xref = len(pdf)
    pdf += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        pdf += f"{off:010d} 00000 n \n".encode()
    pdf += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return pdf


def _compose_env():
    env = os.environ.copy()
    env["MSYS_NO_PATHCONV"] = "1"
    return env


def psql(service, sql, params=None):
    """Execute SQL inside a Compose PostgreSQL container using safe psql -v variable quoting."""
    exec_args = ["exec", "-T"]
    var_flags = []
    if params:
        for idx, (k, v) in enumerate(params.items()):
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k):
                raise ValueError(f"Invalid SQL parameter name: {k}")
            env_name = f"PSQL_P_{idx}"
            exec_args.extend(["-e", f"{env_name}={v}"])
            var_flags.append(f'-v {k}="${env_name}"')
    var_str = " ".join(var_flags)
    cmd = COMPOSE + exec_args + [
        service,
        "sh",
        "-c",
        f'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 {var_str} -At',
    ]
    r = subprocess.run(cmd, input=sql, text=True, capture_output=True, env=_compose_env())
    if r.returncode:
        raise ApiError("psql failed: " + r.stderr[:300])
    return r.stdout.strip()


def validate_client_config():
    if not CLIENT_ID or len(CLIENT_ID) > 100 or any(c.isspace() or ord(c) < 32 for c in CLIENT_ID):
        raise ApiError(f"Invalid LMS_CLIENT_ID: {CLIENT_ID!r}")
    parsed = urllib.parse.urlparse(REDIRECT)
    if parsed.scheme not in ("http", "https") or not parsed.netloc or any(c.isspace() or ord(c) < 32 for c in REDIRECT):
        raise ApiError(f"Invalid PUBLIC_ORIGIN/REDIRECT: {REDIRECT!r}")
    return parsed


def verify_demo_target(allow_non_local=False):
    """Verify target is the local disposable demo stack and contains no non-demo accounts."""
    parsed = validate_client_config()
    host = (parsed.hostname or "").lower()
    if not allow_non_local and host not in ("localhost", "127.0.0.1"):
        raise ApiError(
            f"Refusing to run against non-local PUBLIC_ORIGIN ({ORIGIN}). "
            "Demo scripts target local stacks only (pass --allow-non-local-demo to override)."
        )
    if not os.path.isfile(ENV_FILE):
        raise ApiError(f"Missing {ENV_FILE}; run scripts/init-docker-env.sh first.")

    # 1. Confirm Compose services exist and are healthy
    ps = subprocess.run(
        COMPOSE + ["ps", "--format", "{{.Service}}|{{.Health}}"],
        text=True, capture_output=True, env=_compose_env(),
    )
    if ps.returncode != 0:
        raise ApiError("docker compose ps failed: " + ps.stderr[:300])
    health = dict(line.split("|", 1) for line in ps.stdout.strip().splitlines() if "|" in line)
    required = ("central-identity-db", "lms-db", "central-identity", "lms-instance", "frontend")
    unhealthy = [s for s in required if health.get(s) != "healthy"]
    if unhealthy:
        raise ApiError(f"Compose stack is not healthy for services: {unhealthy}")

    # 2. Prove HTTP gateway target and Compose central-identity container share the exact same JWKS
    _, ext_jwks = http("GET", f"{ORIGIN}/identity/.well-known/jwks.json")
    int_res = subprocess.run(
        COMPOSE + ["exec", "-T", "central-identity", "curl", "-fsS", "http://127.0.0.1:8080/.well-known/jwks.json"],
        text=True, capture_output=True, env=_compose_env(),
    )
    if int_res.returncode != 0:
        raise ApiError("Failed to read internal JWKS from central-identity container: " + int_res.stderr[:200])
    int_jwks = json.loads(int_res.stdout)
    if json.dumps(ext_jwks, sort_keys=True) != json.dumps(int_jwks, sort_keys=True):
        raise ApiError(
            f"Safety abort: PUBLIC_ORIGIN ({ORIGIN}) JWKS does not match local Compose central-identity container. "
            "Refusing to mix API and DB targets."
        )

    # 3. Refuse if non-demo accounts exist in either database (prevents accidental production mutation)
    pattern = f"%@{DOMAIN}"
    non_demo_ci = int(psql("central-identity-db", "SELECT count(*) FROM users WHERE email NOT LIKE :'pat';", {"pat": pattern}) or 0)
    non_demo_lms = int(psql("lms-db", "SELECT count(*) FROM lms_user_access WHERE email NOT LIKE :'pat';", {"pat": pattern}) or 0)
    if non_demo_ci > 0 or non_demo_lms > 0:
        raise ApiError(
            f"Safety abort: detected existing non-demo accounts (central-identity={non_demo_ci}, lms={non_demo_lms}). "
            "Refusing to run demo scripts against a database with non-demo users."
        )


# ---------------------------------------------------------------- provisioning
def provision():
    print("== provisioning")
    psql(
        "central-identity-db",
        "INSERT INTO lms_clients(client_id,client_name,redirect_uris,is_active) "
        "VALUES (:'cid','G11 LMS',ARRAY[:'redir'],true) "
        "ON CONFLICT (client_id) DO UPDATE "
        "SET redirect_uris = CASE WHEN :'redir' = ANY(lms_clients.redirect_uris) "
        "THEN lms_clients.redirect_uris ELSE array_append(lms_clients.redirect_uris, :'redir') END;",
        {"cid": CLIENT_ID, "redir": REDIRECT},
    )
    tokens, ids = {}, {}
    for key, name, _, _ in USERS:
        st, _ = http("POST", CI + "/auth/register", body={"email": email(key), "password": PASSWORD, "full_name": name}, ok=None)
        if st not in (200, 201, 409):
            raise ApiError(f"register {key} -> {st}")
    for key, *_ in USERS:
        tokens[key], ids[key] = login(key)
    # Administrator bootstrap CLI (one-time; refuses when an administrator already exists).
    count = psql("lms-db", "SELECT count(*) FROM lms_user_access WHERE lms_role='ADMINISTRATOR';")
    if count == "0":
        print("   running one-time administrator bootstrap CLI for admin1")
        r = subprocess.run(
            COMPOSE + [
                "run", "--rm", "--no-deps", "-T", "lms-instance",
                "--spring.main.web-application-type=none",
                "--lms.bootstrap.admin.enabled=true",
                f"--lms.bootstrap.admin.user-id={ids['admin1']}",
                "--lms.bootstrap.admin.full-name=" + USERS[0][1],
                f"--lms.bootstrap.admin.email={email('admin1')}",
            ],
            capture_output=True, text=True, env=_compose_env(),
        )
        if r.returncode:
            raise ApiError("bootstrap failed: " + r.stdout[-400:])
    # Safe parameterized SQL provisioning: local access as STUDENT/ACTIVE for every other demo account.
    for k, n, _, _ in USERS:
        if k == "admin1":
            continue
        psql(
            "lms-db",
            "INSERT INTO lms_user_access(user_id,full_name,email,lms_role,access_status) "
            "VALUES (:'uid'::uuid, :'fname', :'mail', 'STUDENT', 'ACTIVE') ON CONFLICT (user_id) DO NOTHING;",
            {"uid": ids[k], "fname": n, "mail": email(k)},
        )
    # Role/status changes use the supported Administrator API (produces audit logs).
    admin = tokens["admin1"]
    for key, _, role, status in USERS:
        if key == "admin1":
            continue
        body = {}
        _, cur = http("GET", f"{LMS}/admin/users/{ids[key]}", admin)
        if cur["lms_role"] != role:
            body["lms_role"] = role
        if cur["access_status"] != status:
            body["access_status"] = status
        if body:
            http("PATCH", f"{LMS}/admin/users/{ids[key]}", admin, body)
    return {k: v for k, v in ids.items()}


def login(key):
    _, d = http("POST", CI + "/auth/login", body={"email": email(key), "password": PASSWORD, "client_id": CLIENT_ID, "redirect_uri": REDIRECT})
    return d["access_token"], d["user"]["user_id"]


# ---------------------------------------------------------------- helpers
def future(days=365):
    return (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def items(page):
    if isinstance(page, list):
        return page
    for k in ("items", "content", "data"):
        if k in page:
            return page[k]
    return []


def ensure_class(tok, code, **fields):
    _, page = http("GET", f"{LMS}/tutor/classes?size=100", tok)
    for c in items(page):
        if c["class_code"] == code:
            return c["class_id"]
    _, c = http("POST", f"{LMS}/classes", tok, {"class_code": code, **fields})
    return c["class_id"]


def outline(tok, cid):
    return http("GET", f"{LMS}/classes/{cid}/outline", tok)[1]


def ensure_chapter(tok, cid, title, order):
    for ch in outline(tok, cid)["chapters"]:
        if ch["title"] == title:
            return ch["chapter_id"]
    return http("POST", f"{LMS}/classes/{cid}/chapters", tok, {"title": title, "description": title, "sequence_order": order, "status": "PUBLISHED"})[1]["chapter_id"]


def ensure_lesson(tok, cid, chid, title, order):
    for ch in outline(tok, cid)["chapters"]:
        for ls in ch.get("lessons", []):
            if ls["title"] == title:
                return ls["lesson_id"]
    return http("POST", f"{LMS}/chapters/{chid}/lessons", tok, {"title": title, "description": title, "sequence_order": order, "status": "PUBLISHED", "estimated_duration": 20})[1]["lesson_id"]


def lesson_node(tok, cid, lid):
    for ch in outline(tok, cid)["chapters"]:
        for ls in ch.get("lessons", []):
            if ls["lesson_id"] == lid:
                return ls
    raise ApiError("lesson missing from outline")


def ensure_material(tok, cid, lid, title, kind, order, content=None, url=None, pdf=None):
    if any(m["title"] == title for m in lesson_node(tok, cid, lid).get("materials", [])):
        return
    meta = {"title": title, "material_type": kind, "sequence_order": order, "status": "PUBLISHED"}
    if pdf is not None:
        body, ct = multipart([
            ("metadata", None, "application/json", json.dumps({**meta, "file_url": None, "content": None}).encode()),
            ("file", title.replace(" ", "_") + ".pdf", "application/pdf", pdf),
        ])
        http("POST", f"{LMS}/lessons/{lid}/materials", tok, raw=body, ctype=ct)
    else:
        if content:
            meta["content"] = content
        if url:
            meta["file_url"] = url
        http("POST", f"{LMS}/lessons/{lid}/materials", tok, meta)


def find_activity(tok, cid, lid, title):
    for a in lesson_node(tok, cid, lid).get("activities", []):
        if a["title"] == title:
            return a
    return None


def mcq(order, text, options, correct, multi=False, topics=None):
    q = {
        "question_type": "MCQ_MULTIPLE" if multi else "MCQ_SINGLE",
        "content": text,
        "points_awarded": 1,
        "points_deducted": 0,
        "order_index": order,
        "options": [{"content": o, "is_correct": i in correct, "order_index": i + 1} for i, o in enumerate(options)],
    }
    if topics:
        q["skill_topic_ids"] = topics
    return q


def ensure_quiz(tok, cid, lid, title, order, questions, publish, settings=None):
    """HIDDEN draft first (empty), questions via the question API, then optional publish."""
    act = find_activity(tok, cid, lid, title)
    cfg = {
        "time_limit_minutes": 30,
        "attempts_allowed": 3,
        "grading_method": "HIGHEST",
        "opening_time": None,
        "deadline": future(),
        "required_score": 50,
        **(settings or {}),
    }
    if not act:
        act = http(
            "POST", f"{LMS}/lessons/{lid}/activities", tok,
            {"activity_type": "QUIZ", "title": title, "description": title, "sequence_order": order, "status": "HIDDEN", "quiz": cfg},
        )[1]
        aid = act["activity_id"]
        for q in questions:
            http("POST", f"{LMS}/activities/{aid}/questions", tok, q)
        if publish:
            http("PATCH", f"{LMS}/activities/{aid}", tok, {"status": "PUBLISHED"})
    return find_activity(tok, cid, lid, title)["activity_id"]


def join(tok, cid, policy):
    st, _ = http("POST", f"{LMS}/classes/{cid}/" + ("membership" if policy == "OPEN" else "join-requests"), tok, ok=None)
    return st


def rejected_count(cid):
    """Rejected memberships are not listed by the tutor API, so idempotency reads the LMS table."""
    return int(
        psql(
            "lms-db",
            "SELECT count(*) FROM class_member WHERE class_id = :'cid'::uuid AND status NOT IN ('ACTIVE','PENDING');",
            {"cid": cid},
        ) or 0
    )


def quiz_id(tok, aid):
    return http("GET", f"{LMS}/activities/{aid}/quiz", tok)[1]["quiz_id"]


def attempt(tok, tutor_tok, uid, qid, picks):
    """picks: option indexes (0-based) per question, in order; None = skip.
    Students cannot list attempts (403), so idempotency is checked with the tutor's view."""
    existing = items(http("GET", f"{LMS}/quizzes/{qid}/attempts", tutor_tok)[1])
    if any(uid in json.dumps(a) for a in existing):
        return
    att = http("POST", f"{LMS}/quizzes/{qid}/attempts", tok)[1]
    full = http("GET", f"{LMS}/quiz-attempts/{att['attempt_id']}", tok)[1]
    for q, pick in zip(full["questions"], picks):
        if pick is None:
            continue
        sel = [q["options"][i]["option_id"] for i in (pick if isinstance(pick, list) else [pick])]
        http("PUT", f"{LMS}/quiz-attempts/{att['attempt_id']}/answers/{q['question_id']}", tok, {"selected_option_ids": sel})
    http("POST", f"{LMS}/quiz-attempts/{att['attempt_id']}/submit", tok)


def seed(ids):
    t = {k: login(k)[0] for k, *_ in USERS}
    admin = t["admin1"]
    print("== classes & content")
    java = ensure_class(t["tutor1"], "DEMO101", title="Ready-to-Demo: Java Fundamentals", description="Fully populated class for the demo.",
                        prerequisites_description="None", max_capacity=50, enrollment_policy="OPEN")
    web = ensure_class(t["tutor2"], "FRESH201", title="Fresh Journey: Web Basics", description="Empty-progress class for the new-student journey.",
                       prerequisites_description="None", max_capacity=30, enrollment_policy="APPROVAL_REQUIRED")
    arch = ensure_class(t["tutor1"], "ARCH001", title="Archived: Legacy Course", description="Archived class.", max_capacity=10, enrollment_policy="OPEN")

    t1 = t["tutor1"]
    ch1 = ensure_chapter(t1, java, "Chapter 1 - Basics", 1)
    ch2 = ensure_chapter(t1, java, "Chapter 2 - Object-Oriented Programming", 2)
    l11 = ensure_lesson(t1, java, ch1, "Variables and Types", 1)
    l12 = ensure_lesson(t1, java, ch1, "Control Flow", 2)
    l21 = ensure_lesson(t1, java, ch2, "Classes and Objects", 1)
    ensure_material(t1, java, l11, "Variables - reading", "TEXT", 1, content="Java is statically typed. Primitive types: int, long, double, boolean, char.")
    ensure_material(t1, java, l11, "Variables - slides (PDF)", "DOCUMENT", 2, pdf=make_pdf("Java Variables and Types", ["int count = 3;", "double price = 9.99;", "boolean ok = true;"]))
    ensure_material(t1, java, l11, "Official Java tutorial", "URL", 3, url="https://docs.oracle.com/javase/tutorial/")
    ensure_material(t1, java, l12, "Control flow - handout (PDF)", "DOCUMENT", 1, pdf=make_pdf("Control Flow", ["if / else", "for and while loops", "switch expressions"]))
    ensure_material(t1, java, l21, "OOP - reading", "TEXT", 1, content="A class defines state and behaviour; an object is an instance of a class.")

    print("== skill topics")
    def topic(cid, tok, name, diff):
        _, page = http("GET", f"{LMS}/classes/{cid}/skill-topics", tok)
        for s in items(page):
            if s["name"] == name:
                return s["skill_topic_id"]
        return http("POST", f"{LMS}/classes/{cid}/skill-topics", tok, {"name": name, "description": name, "difficulty_level": diff})[1]["skill_topic_id"]
    sk_var = topic(java, t1, "Variables and Types", "EASY")
    sk_flow = topic(java, t1, "Control Flow", "MEDIUM")
    sk_oop = topic(java, t1, "Object-Oriented Design", "HARD")
    http("PUT", f"{LMS}/skill-topics/{sk_flow}/prerequisites", t1, {"prerequisite_skill_topic_ids": [sk_var]})
    http("PUT", f"{LMS}/skill-topics/{sk_oop}/prerequisites", t1, {"prerequisite_skill_topic_ids": [sk_flow]})
    http("PUT", f"{LMS}/lessons/{l11}/skill-topics", t1, {"skill_topic_ids": [sk_var]})
    http("PUT", f"{LMS}/lessons/{l12}/skill-topics", t1, {"skill_topic_ids": [sk_flow]})
    http("PUT", f"{LMS}/lessons/{l21}/skill-topics", t1, {"skill_topic_ids": [sk_oop]})

    print("== quizzes (created through POST /lessons/{id}/activities)")
    qs1 = [mcq(1, "Which type stores whole numbers?", ["int", "double", "boolean"], [0], topics=[sk_var]),
           mcq(2, "Select all primitive types.", ["int", "String", "char", "List"], [0, 2], multi=True, topics=[sk_var]),
           mcq(3, "Which loop runs at least once?", ["for", "while", "do-while"], [2], topics=[sk_flow])]
    quiz_a = ensure_quiz(t1, java, l11, "Quiz 1 - Types (published, has attempts)", 10, qs1, True)
    qs2 = [mcq(1, "What does `new` do?", ["Creates an object", "Deletes an object", "Imports a class"], [0], topics=[sk_oop])]
    ensure_quiz(t1, java, l21, "Quiz 2 - Objects (published, no attempts)", 10, qs2, True)
    ensure_quiz(t1, java, l12, "Quiz 3 - Draft (hidden, empty)", 10, [], False)

    print("== membership")
    for s in ("student1", "student2"):
        join(t[s], java, "OPEN")
    join(t["student4"], web, "APPROVAL_REQUIRED")      # stays PENDING
    def pending_s2():
        _, mem = http("GET", f"{LMS}/classes/{web}/members?status=PENDING&size=100", t["tutor2"])
        return [m for m in items(mem) if m["student_id"] == ids["student2"]]
    if not pending_s2() and rejected_count(web) == 0:
        join(t["student2"], web, "APPROVAL_REQUIRED")
    for m in pending_s2():                              # student2 ends REJECTED, student4 stays PENDING
        http("POST", f"{LMS}/classes/{web}/members/{m['class_member_id']}/reject", t["tutor2"])

    print("== quiz attempts & lesson completions (FE-9 CLASS_OUTLINE recommendation readiness)")
    qid = quiz_id(t1, quiz_a)
    attempt(t["student1"], t1, ids["student1"], qid, [0, [0, 2], 2])    # all correct -> NORMAL_SEQUENCE (Quiz 2)
    attempt(t["student2"], t1, ids["student2"], qid, [1, [1], 0])       # all wrong -> ADDITIONAL_PRACTICE (Quiz 1, WEAK)
    # Per FE-9 contract, RecommendedActivityCard renders when resume_target is CLASS_OUTLINE
    # (all eligible lessons completed). Mark all 3 lessons complete via legitimate API calls.
    for student_key in ("student1", "student2"):
        for lid in (l11, l12, l21):
            http("PUT", f"{LMS}/classes/{java}/lessons/{lid}/completion", t[student_key])

    print("== assignment")
    if not find_activity(t1, java, l12, "Assignment 1 - Loops"):
        http("POST", f"{LMS}/lessons/{l12}/activities", t1, {
            "activity_type": "ASSIGNMENT", "title": "Assignment 1 - Loops", "description": "Write loops.",
            "sequence_order": 20, "status": "PUBLISHED",
            "assignment": {"opening_time": None, "deadline": future(), "allow_late": True, "allowed_file_types": ["pdf"], "max_file_size_mb": 10},
        })
    act = find_activity(t1, java, l12, "Assignment 1 - Loops")
    asg = http("GET", f"{LMS}/activities/{act['activity_id']}/assignment", t1)[1]
    aid = asg["assignment_id"]
    if not asg.get("attachments"):
        body, ct = multipart([("file", "assignment-brief.pdf", "application/pdf", make_pdf("Assignment 1", ["Write a loop that sums 1..100."]))])
        http("POST", f"{LMS}/assignments/{aid}/attachments", t1, raw=body, ctype=ct)
    _, subs = http("GET", f"{LMS}/assignments/{aid}/submissions", t1)
    have = {s.get("student_id") or s.get("user_id") for s in items(subs)}
    if ids["student1"] not in have:
        body, ct = multipart([("file", "ann-solution.pdf", "application/pdf", make_pdf("Ann solution", ["sum = 5050"]))])
        http("PUT", f"{LMS}/assignments/{aid}/submission", t["student1"], raw=body, ctype=ct)
    if ids["student2"] not in have:
        body, ct = multipart([("file", "binh-solution.pdf", "application/pdf", make_pdf("Binh solution", ["TODO"]))])
        http("PUT", f"{LMS}/assignments/{aid}/submission", t["student2"], raw=body, ctype=ct)
    for s in items(http("GET", f"{LMS}/assignments/{aid}/submissions", t1)[1]):
        if s.get("status") == "SUBMITTED" and (s.get("student_id") or s.get("user_id")) == ids["student1"]:
            http("PATCH", f"{LMS}/submissions/{s['submission_id']}/grade", t1, {"score": 9, "feedback": "Great work!", "version": s.get("version", 0)})

    print("== discussions, replies, reports")
    _, page = http("GET", f"{LMS}/classes/{java}/discussions?size=50", t["student1"])
    titles = {d["title"] for d in items(page)}
    if "How do I choose between for and while?" not in titles:
        d = http("POST", f"{LMS}/classes/{java}/discussions", t["student1"], {"title": "How do I choose between for and while?", "content": "I keep mixing them up.", "lesson_id": l12})[1]
        http("POST", f"{LMS}/discussions/{d['discussion_id']}/replies", t1, {"content": "Use for when you know the iteration count."})
    if "Buy cheap watches here!!!" not in titles:
        spam = http("POST", f"{LMS}/classes/{java}/discussions", t["student2"], {"title": "Buy cheap watches here!!!", "content": "spam spam spam"})[1]
        http("POST", f"{LMS}/content-reports", t["student1"], {"content_type": "DISCUSSION", "content_id": spam["discussion_id"], "reason": "SPAM", "description": "Advertising"})
        http("POST", f"{LMS}/content-reports", t["student2"], {"content_type": "DISCUSSION", "content_id": spam["discussion_id"], "reason": "OTHER", "description": "Off topic"}, ok=(200, 201, 409))
        _, reps = http("GET", f"{LMS}/admin/content-reports", admin)
        first = items(reps)[-1]
        http("PATCH", f"{LMS}/admin/content-reports/{first['report_id']}", admin, {"status": "RESOLVED"}, ok=(200, 204, 400, 409))

    print("== archive class")
    http("PATCH", f"{LMS}/classes/{arch}", t1, {"status": "ARCHIVED"}, ok=(200, 409))
    print("seed complete")


def capture_demo_fingerprint():
    """Return canonical business-value snapshot of DEMO101/FRESH201/ARCH001 (beyond row counts)."""
    t1, _ = login("tutor1")
    adm, _ = login("admin1")
    s1, u1 = login("student1")
    s2, u2 = login("student2")
    _, pg = http("GET", f"{LMS}/tutor/classes?size=100", t1)
    classes = {c["class_code"]: {"title": c["title"], "status": c["status"]} for c in items(pg) if c["class_code"] in ("DEMO101", "ARCH001")}
    cid = [c["class_id"] for c in items(pg) if c["class_code"] == "DEMO101"][0]
    o = outline(t1, cid)
    acts = {a["title"]: a["activity_id"] for ch in o["chapters"] for l in ch["lessons"] for a in l.get("activities", [])}
    q1 = http("GET", f"{LMS}/activities/{acts['Quiz 1 - Types (published, has attempts)']}/quiz", t1)[1]
    q1_atts = items(http("GET", f"{LMS}/quizzes/{q1['quiz_id']}/attempts", t1)[1])
    scores = {}
    for a in q1_atts:
        if u1 in json.dumps(a):
            scores["student1"] = float(a["score"])
        elif u2 in json.dumps(a):
            scores["student2"] = float(a["score"])
    asg = http("GET", f"{LMS}/activities/{acts['Assignment 1 - Loops']}/assignment", t1)[1]
    subs = items(http("GET", f"{LMS}/assignments/{asg['assignment_id']}/submissions", t1)[1])
    sub_state = {}
    for s in subs:
        who = "student1" if (s.get("student_id") or s.get("user_id")) == u1 else ("student2" if (s.get("student_id") or s.get("user_id")) == u2 else None)
        if who:
            sub_state[who] = {"status": s.get("status"), "score": None if s.get("score") is None else float(s["score"]), "feedback": s.get("feedback")}
    rec1 = http("GET", f"{LMS}/classes/{cid}/recommended-activities", s1)[1]
    rec2 = http("GET", f"{LMS}/classes/{cid}/recommended-activities", s2)[1]
    prog1 = http("GET", f"{LMS}/classes/{cid}/progress", s1)[1]
    prog2 = http("GET", f"{LMS}/classes/{cid}/progress", s2)[1]
    users_page = items(http("GET", f"{LMS}/admin/users?size=100", adm)[1])
    user_roles = {u["email"]: {"role": u["lms_role"], "status": u["access_status"]} for u in users_page if u["email"].endswith("@" + DOMAIN)}
    reports = sorted((r.get("reason"), r.get("status")) for r in items(http("GET", f"{LMS}/admin/content-reports?size=50", adm)[1]))
    return {
        "classes": classes,
        "quiz1_scores": scores,
        "assignment1_submissions": sub_state,
        "student1_resume_type": prog1.get("resume_target", {}).get("target_type"),
        "student2_resume_type": prog2.get("resume_target", {}).get("target_type"),
        "student1_recommendation": rec1.get("recommendation"),
        "student2_recommendation": rec2.get("recommendation"),
        "demo_users": user_roles,
        "content_reports": reports,
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--confirm-demo-seed", action="store_true", help="required: acknowledges this writes DEMO data")
    ap.add_argument("--allow-non-local-demo", action="store_true", help="allow non-localhost PUBLIC_ORIGIN (still enforces JWKS & non-demo user checks)")
    ap.add_argument("--fingerprint", action="store_true", help="read-only: print canonical JSON of persisted demo business values")
    a = ap.parse_args()
    if a.fingerprint:
        print(json.dumps(capture_demo_fingerprint(), sort_keys=True, indent=2))
        return
    if not (a.confirm_demo_seed or os.environ.get("DEMO_SEED_ENABLED") == "true"):
        sys.exit("Refusing to seed: pass --confirm-demo-seed (demo environments only).")
    verify_demo_target(allow_non_local=a.allow_non_local_demo)
    seed(provision())


if __name__ == "__main__":
    main()
