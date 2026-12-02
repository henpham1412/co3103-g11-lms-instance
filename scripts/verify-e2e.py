#!/usr/bin/env python3
"""QA-1 / QA-2 real-HTTP verification against the running Docker stack (through the nginx gateway).

Requires the demo seed (scripts/seed-demo.py). Safeguards verify the target is the local demo
stack (matching JWKS, no non-demo accounts) before making state-changing requests.
All write operations stay isolated in a disposable QAE2E-<timestamp> class (and a disposable
@demo.lms.test registration account that is cleaned up after testing LMS-2 rejection), so
DEMO101 / FRESH201 / ARCH001 remain untouched for manual acceptance testing.

This is real HTTP only - browser UI flows are verified separately with Playwright.
"""
import argparse
import base64
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

here = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("sd", os.path.join(here, "seed-demo.py"))
sd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sd)
http, CI, LMS, items, mcq = sd.http, sd.CI, sd.LMS, sd.items, sd.mcq

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail and not cond else ""))


def status(method, path, tok=None, **kw):
    return http(method, LMS + path, tok, ok=None, **kw)


def raw_get(url, token):
    rq = urllib.request.Request(url, headers={"Authorization": "Bearer " + token} if token else {})
    try:
        with urllib.request.urlopen(rq, timeout=30) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def decode_jwt_payload(token: str) -> dict:
    part = token.split(".")[1]
    pad = "=" * (-len(part) % 4)
    return json.loads(base64.urlsafe_b64decode(part + pad))


def sign_rs256_jwt(header: dict, payload: dict, priv_key_path: str) -> str:
    """Sign a real RS256 JWT using openssl and the stack's private key (no external Python deps)."""
    signing_input = f"{b64url(json.dumps(header, separators=(',', ':')).encode())}.{b64url(json.dumps(payload, separators=(',', ':')).encode())}"
    with tempfile.NamedTemporaryFile(delete=False) as tf:
        tf.write(signing_input.encode("ascii"))
        tmp_path = tf.name
    try:
        r = subprocess.run(
            ["openssl", "dgst", "-sha256", "-sign", priv_key_path, tmp_path],
            capture_output=True,
        )
        if r.returncode != 0:
            raise RuntimeError("openssl sign failed: " + r.stderr.decode("utf-8", "replace"))
        sig = b64url(r.stdout)
    finally:
        os.unlink(tmp_path)
    return f"{signing_input}.{sig}"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--allow-non-local-demo", action="store_true", help="allow non-localhost PUBLIC_ORIGIN (still checks JWKS & non-demo users)")
    args = ap.parse_args()

    # Safety safeguard: prove target is the intended local demo stack before any writes.
    sd.verify_demo_target(allow_non_local=args.allow_non_local_demo)

    uid, tok = {}, {}
    for k, *_ in sd.USERS:
        tok[k], uid[k] = sd.login(k)
    t1, t2, s1, s2, s3, s4, s5, adm = (tok[x] for x in ("tutor1", "tutor2", "student1", "student2", "student3", "student4", "student5", "admin1"))

    # ---------------- QA-1: Central Identity registration + LMS-2 no-auto-provisioning
    ts = time.strftime("%m%d%H%M%S")
    reg_email = f"qae2e-reg-{ts}@{sd.DOMAIN}"
    st, reg = http("POST", CI + "/auth/register", body={"email": reg_email, "password": sd.PASSWORD, "full_name": "QA Registration Probe"}, ok=None)
    check("Central Identity registers new user (201)", st in (200, 201) and bool(reg and reg.get("user_id")), f"{st} {reg}")
    st, dup = http("POST", CI + "/auth/register", body={"email": reg_email, "password": sd.PASSWORD, "full_name": "QA Registration Probe"}, ok=None)
    check("Central Identity rejects duplicate email registration (409)", st == 409, f"{st} {dup}")
    st, reg_login = http("POST", CI + "/auth/login", body={"email": reg_email, "password": sd.PASSWORD, "client_id": sd.CLIENT_ID, "redirect_uri": sd.REDIRECT}, ok=None)
    check("newly registered user authenticates via Central Identity", st == 200 and bool(reg_login and reg_login.get("access_token")), st)
    if reg_login and reg_login.get("access_token"):
        st, _ = status("GET", "/me/classes", reg_login["access_token"])
        check("LMS-2 rejects unprovisioned Central Identity user (403, no auto-provision)", st == 403, st)
    # Clean up disposable registration probe so manual demo account count remains exactly 9
    sd.psql("central-identity-db", "DELETE FROM users WHERE email = :'mail';", {"mail": reg_email})

    # ---------------- QA-1: integrated journey in disposable QAE2E class (DEMO101 stays untouched)
    code = "QAE2E-" + ts
    st, c = status("POST", "/classes", t1, body={"class_code": code, "title": "QA E2E class", "description": "disposable", "max_capacity": 20, "enrollment_policy": "OPEN"})
    check("tutor creates class", st == 201, st)
    cid = c["class_id"]
    ch = sd.ensure_chapter(t1, cid, "QA chapter", 1)
    ls = sd.ensure_lesson(t1, cid, ch, "QA lesson", 1)
    pdf = sd.make_pdf("QA PDF", ["checksum me"])
    sd.ensure_material(t1, cid, ls, "QA pdf", "DOCUMENT", 1, pdf=pdf)
    mat = [m for m in sd.lesson_node(t1, cid, ls)["materials"] if m["title"] == "QA pdf"][0]
    check("PDF material stored with file_url", mat["file_url"] and mat["file_url"].endswith(".pdf"), mat)

    # Quiz via production API: HIDDEN draft with NO questions, then CRUD, then publish.
    st, act = status("POST", f"/lessons/{ls}/activities", t1, body={
        "activity_type": "QUIZ", "title": "QA quiz", "description": "d", "sequence_order": 5, "status": "HIDDEN",
        "quiz": {"time_limit_minutes": 20, "attempts_allowed": 2, "grading_method": "HIGHEST", "opening_time": None, "deadline": sd.future(), "required_score": 50},
    })
    check("tutor creates HIDDEN quiz (no initial questions) via POST /lessons/{id}/activities", st == 201, f"{st} {act}")
    aid = act["activity_id"]
    st, _ = status("PATCH", f"/activities/{aid}", t1, body={"status": "PUBLISHED"})
    check("publishing quiz with zero questions is rejected", st in (400, 409, 422), st)
    st, q1 = status("POST", f"/activities/{aid}/questions", t1, body=mcq(1, "2+2?", ["3", "4"], [1]))
    check("tutor adds question", st == 201, f"{st} {q1}")
    st, q2 = status("POST", f"/activities/{aid}/questions", t1, body=mcq(2, "tmp", ["a", "b"], [0]))
    st, q = status("PATCH", f"/questions/{q2['question_id']}", t1, body={"content": "tmp edited"})
    check("tutor edits question", st == 200 and q["content"] == "tmp edited", st)
    st, _ = status("DELETE", f"/questions/{q2['question_id']}", t1)
    check("tutor deletes question (no attempts yet)", st in (200, 204), st)
    st, bad = status("POST", f"/activities/{aid}/questions", t1, body=mcq(3, "no correct", ["x", "y"], []))
    check("question without a correct option -> 400", st == 400, f"{st} {bad}")
    st, d = status("GET", f"/activities/{aid}/quiz", t1)
    check("tutor reload quiz details has questions array", st == 200 and isinstance(d.get("questions"), list) and len(d["questions"]) == 1, d)
    qid = d["quiz_id"]
    st, _ = status("PATCH", f"/activities/{aid}", t1, body={"status": "PUBLISHED"})
    check("tutor publishes valid quiz", st in (200, 204), st)

    # Assignment creation, reference attachment, student submission, tutor grading & persistence
    st, asg_act = status("POST", f"/lessons/{ls}/activities", t1, body={
        "activity_type": "ASSIGNMENT", "title": "QA assignment", "description": "Upload PDF", "sequence_order": 10, "status": "PUBLISHED",
        "assignment": {"opening_time": None, "deadline": sd.future(), "allow_late": True, "allowed_file_types": ["pdf"], "max_file_size_mb": 10},
    })
    check("tutor creates PUBLISHED assignment via POST /lessons/{id}/activities", st == 201, f"{st} {asg_act}")
    asg_cfg = status("GET", f"/activities/{asg_act['activity_id']}/assignment", t1)[1]
    asg_id = asg_cfg["assignment_id"]
    ref_pdf = sd.make_pdf("QA Assignment Brief", ["Solve problem 1"])
    body, ct = sd.multipart([("file", "qa-brief.pdf", "application/pdf", ref_pdf)])
    st, asg_with_att = status("POST", f"/assignments/{asg_id}/attachments", t1, raw=body, ctype=ct)
    check("tutor uploads assignment reference PDF attachment", st in (200, 201) and bool(asg_with_att and asg_with_att.get("attachments")), f"{st} {asg_with_att}")
    att_id = asg_with_att["attachments"][0]["attachment_id"]

    # Student journey in disposable QAE2E class
    st, _ = status("POST", f"/classes/{cid}/membership", s1)
    check("student joins OPEN class", st in (200, 201), st)
    st, ref_dl = raw_get(f"{LMS}/assignments/{asg_id}/attachments/{att_id}/file", s1)
    check("student downloads assignment reference PDF byte-identical", st == 200 and hashlib.sha256(ref_dl).hexdigest() == hashlib.sha256(ref_pdf).hexdigest(), st)

    sub_pdf = sd.make_pdf("QA Student Solution", ["Answer = 42"])
    body, ct = sd.multipart([("file", "qa-solution.pdf", "application/pdf", sub_pdf)])
    st, sub = status("PUT", f"/assignments/{asg_id}/submission", s1, raw=body, ctype=ct)
    check("student submits assignment PDF", st in (200, 201) and sub.get("status") == "SUBMITTED", f"{st} {sub}")
    st, my_sub = status("GET", f"/assignments/{asg_id}/submissions/me", s1)
    check("student reads own SUBMITTED assignment", st == 200 and my_sub.get("submission_id") == sub["submission_id"] and my_sub.get("status") == "SUBMITTED", f"{st} {my_sub}")
    st, graded = status("PATCH", f"/submissions/{sub['submission_id']}/grade", t1, body={"score": 8.5, "feedback": "E2E verified", "version": sub.get("version", 0)})
    check("tutor grades student submission", st == 200 and graded.get("status") == "GRADED" and float(graded.get("score", -1)) == 8.5, f"{st} {graded}")
    st, my_graded = status("GET", f"/assignments/{asg_id}/submissions/me", s1)
    check("persisted assignment grade & feedback visible to student", st == 200 and my_graded.get("status") == "GRADED" and float(my_graded.get("score", -1)) == 8.5 and my_graded.get("feedback") == "E2E verified", f"{st} {my_graded}")

    # Student Quiz journey
    st, sq = status("GET", f"/activities/{aid}/quiz", s1)
    check("student quiz view has no questions/answer key", st == 200 and not sq.get("questions") and "is_correct" not in json.dumps(sq), sq)
    st, att = status("POST", f"/quizzes/{qid}/attempts", s1)
    check("student starts attempt", st == 201, f"{st} {att}")
    check("attempt payload hides is_correct", "is_correct" not in json.dumps(att), "leak")
    quest = att.get("questions") or status("GET", f"/quiz-attempts/{att['attempt_id']}", s1)[1]["questions"]
    opt = [o["option_id"] for o in quest[0]["options"]][1]
    st, _ = status("PUT", f"/quiz-attempts/{att['attempt_id']}/answers/{quest[0]['question_id']}", s1, body={"selected_option_ids": [opt]})
    check("student saves answer", st in (200, 204), st)
    st, res = status("POST", f"/quiz-attempts/{att['attempt_id']}/submit", s1)
    check("student submits and is auto-graded", st == 200 and float(res.get("score", -1)) == 100.0, f"{st} {res}")
    st, _ = status("GET", f"/quiz-attempts/{att['attempt_id']}/result", s1)
    check("student result readable", st == 200, st)
    st, ta = status("GET", f"/quizzes/{qid}/attempts", t1)
    check("tutor views attempts", st == 200 and len(items(ta)) == 1, ta)

    # Lesson completion & progress in disposable class (DEMO101 untouched)
    st, _ = status("PUT", f"/classes/{cid}/lessons/{ls}/completion", s1)
    check("student marks lesson complete in QAE2E class", st in (200, 204), st)
    st, pr = status("GET", f"/classes/{cid}/progress", s1)
    check("student progress reflects 1/1 completed lesson", st == 200 and pr.get("completed_lessons") == 1 and pr.get("eligible_lessons") == 1, pr)

    # Post-attempt restrictions
    st, e = status("POST", f"/activities/{aid}/questions", t1, body=mcq(9, "late add", ["a", "b"], [0]))
    check("add question after attempt -> 409", st == 409, f"{st} {e}")
    st, e = status("DELETE", f"/questions/{q1['question_id']}", t1)
    check("delete question after attempt -> 409", st == 409, f"{st} {e}")
    st, e = status("PATCH", f"/questions/{q1['question_id']}", t1, body={"question_type": "MCQ_MULTIPLE"})
    check("change question type after attempt -> 409", st == 409, f"{st} {e}")

    # Protected material files
    url = sd.ORIGIN + "/lms" + mat["file_url"]
    st, _ = http("GET", url, None, ok=None)
    check("material file without token -> 401", st == 401, st)
    st, dl_body = raw_get(url, s1)
    check("member downloads PDF byte-identical", st == 200 and hashlib.sha256(dl_body).hexdigest() == hashlib.sha256(pdf).hexdigest(), f"{st} {len(dl_body)}")
    st, _ = raw_get(url, s3)
    check("non-member cannot download PDF", st in (403, 404), st)

    # ---------------- QA-2: Expired RS256 JWT + valid-token control (QA-2 #23)
    st, _ = status("GET", "/me/classes", s1)
    check("valid Central Identity JWT accepted (200 control)", st == 200, st)
    priv_key = os.path.join(sd.ROOT, "secrets", "jwt-private.pem")
    _, jwks = http("GET", f"{sd.ORIGIN}/identity/.well-known/jwks.json")
    kid = jwks["keys"][0]["kid"]
    base_claims = decode_jwt_payload(s1)
    now = int(time.time())
    valid_ctrl = sign_rs256_jwt({"alg": "RS256", "kid": kid}, {**base_claims, "iat": now - 10, "exp": now + 300}, priv_key)
    st, _ = status("GET", "/me/classes", valid_ctrl)
    check("freshly signed RS256 control JWT accepted (200)", st == 200, st)
    expired_jwt = sign_rs256_jwt({"alg": "RS256", "kid": kid}, {**base_claims, "iat": now - 7200, "exp": now - 3600}, priv_key)
    st, _ = status("GET", "/me/classes", expired_jwt)
    check("properly signed EXPIRED RS256 JWT rejected (401)", st == 401, st)

    # ---------------- QA-2: RBAC, IDOR, validation, archived & suspended on seeded demo data (read-only)
    _, pg = http("GET", f"{LMS}/tutor/classes?size=100", t1)
    demo = {x["class_code"]: x["class_id"] for x in items(pg)}
    arch = demo["ARCH001"]
    st, _ = status("POST", f"/classes/{arch}/chapters", t1, body={"title": "x", "sequence_order": 1, "status": "PUBLISHED"})
    check("write to ARCHIVED class -> 409", st == 409, st)
    for name, m, p, tk, want in [
        ("no token on /classes", "GET", "/classes", None, 401),
        ("garbage token", "GET", "/classes", "abc.def.ghi", 401),
        ("student cannot create class", "POST", "/classes", s1, 403),
        ("student cannot list admin users", "GET", "/admin/users", s1, 403),
        ("tutor cannot list admin users", "GET", "/admin/users", t1, 403),
        ("student cannot read tutor progress", "GET", f"/tutor/classes/{demo['DEMO101']}/progress", s1, 403),
        ("other tutor cannot read class progress (IDOR)", "GET", f"/tutor/classes/{demo['DEMO101']}/progress", t2, (403, 404)),
        ("suspended student gets 403 on LMS", "GET", "/me/classes", s5, 403),
    ]:
        kw = {"body": {"title": "Valid title", "class_code": "STU-DENY", "enrollment_policy": "OPEN"}} if m == "POST" else {}
        st, _ = status(m, p, tk, **kw)
        check(name, st in (want if isinstance(want, tuple) else (want,)), st)
    st, _ = status("POST", "/classes", t1, body={"title": "", "class_code": "BAD", "enrollment_policy": "OPEN"})
    check("blank class title -> 400", st == 400, st)
    st, _ = status("PATCH", f"/classes/{demo['DEMO101']}", t2, body={"title": "hijack"})
    check("other tutor cannot edit class (IDOR)", st in (403, 404), st)

    # Cross-student IDOR on attempts / submissions in DEMO101
    _, demo_outline = http("GET", f"{LMS}/classes/{demo['DEMO101']}/outline", t1)
    demo_acts = {a["title"]: a["activity_id"] for chp in demo_outline["chapters"] for l in chp["lessons"] for a in l.get("activities", [])}
    quiz1_act_id = demo_acts["Quiz 1 - Types (published, has attempts)"]
    quiz2_act_id = demo_acts["Quiz 2 - Objects (published, no attempts)"]
    asg1_act_id = demo_acts["Assignment 1 - Loops"]

    dq = http("GET", f"{LMS}/activities/{quiz1_act_id}/quiz", t1)[1]
    dattempts = items(http("GET", f"{LMS}/quizzes/{dq['quiz_id']}/attempts", t1)[1])
    other = [a for a in dattempts if uid["student2"] in json.dumps(a)][0]
    st, _ = status("GET", f"/quiz-attempts/{other['attempt_id']}", s1)
    check("student cannot read another student's attempt (IDOR)", st in (403, 404), st)

    asg = http("GET", f"{LMS}/activities/{asg1_act_id}/assignment", t1)[1]
    subs = items(http("GET", f"{LMS}/assignments/{asg['assignment_id']}/submissions", t1)[1])
    s2sub = [s for s in subs if uid["student2"] in json.dumps(s)][0]
    st, _ = status("GET", f"/submissions/{s2sub['submission_id']}", s1)
    check("student cannot read another student's submission (IDOR)", st in (403, 404), st)
    st, b = raw_get(f"{LMS}/submissions/{s2sub['submission_id']}/file", t1)
    check("owning tutor downloads submission PDF", st == 200 and b[:4] == b"%PDF", st)
    st, _ = raw_get(f"{LMS}/submissions/{s2sub['submission_id']}/file", s1)
    check("student cannot download another's submission file", st in (403, 404), st)
    st, _ = raw_get(f"{LMS}/submissions/{s2sub['submission_id']}/file", None)
    check("submission file without token -> 401", st == 401, st)

    # ---------------- Adaptive Learning semantic assertions (NOT just HTTP 200)
    st, rec2 = status("GET", f"/classes/{demo['DEMO101']}/recommended-activities", s2)
    r2 = (rec2 or {}).get("recommendation") if isinstance(rec2, dict) else None
    r2_topics = {tp["name"]: tp["mastery_level"] for tp in (r2 or {}).get("skill_topics", [])}
    check(
        "adaptive student2 -> ADDITIONAL_PRACTICE on Quiz 1 with WEAK topics",
        st == 200 and r2 is not None and r2.get("activity_id") == quiz1_act_id
        and r2.get("reason") == "ADDITIONAL_PRACTICE"
        and r2_topics.get("Variables and Types") == "WEAK" and r2_topics.get("Control Flow") == "WEAK",
        rec2,
    )

    st, rec1 = status("GET", f"/classes/{demo['DEMO101']}/recommended-activities", s1)
    r1 = (rec1 or {}).get("recommendation") if isinstance(rec1, dict) else None
    r1_topics = {tp["name"]: tp["mastery_level"] for tp in (r1 or {}).get("skill_topics", [])}
    check(
        "adaptive student1 -> NORMAL_SEQUENCE on Quiz 2 (Object-Oriented Design)",
        st == 200 and r1 is not None and r1.get("activity_id") == quiz2_act_id
        and r1.get("reason") == "NORMAL_SEQUENCE"
        and "Object-Oriented Design" in r1_topics and r1_topics["Object-Oriented Design"] is None,
        rec1,
    )

    mems = {m["student_id"]: m["class_member_id"] for m in items(http("GET", f"{LMS}/classes/{demo['DEMO101']}/members?size=50", t1)[1])}
    st, m2 = status("GET", f"/tutor/classes/{demo['DEMO101']}/members/{mems[uid['student2']]}/mastery", t1)
    m2_map = {x["name"]: x for x in (m2 or {}).get("items", [])}
    check(
        "tutor mastery for student2 shows WEAK evidence on Variables & Control Flow",
        st == 200 and m2_map.get("Variables and Types", {}).get("mastery_level") == "WEAK"
        and m2_map.get("Control Flow", {}).get("mastery_level") == "WEAK",
        m2,
    )
    st, m1 = status("GET", f"/tutor/classes/{demo['DEMO101']}/members/{mems[uid['student1']]}/mastery", t1)
    m1_map = {x["name"]: x for x in (m1 or {}).get("items", [])}
    check(
        "tutor mastery for student1 shows SUFFICIENT evidence on Variables & Control Flow",
        st == 200 and m1_map.get("Variables and Types", {}).get("mastery_level") == "SUFFICIENT"
        and m1_map.get("Control Flow", {}).get("mastery_level") == "SUFFICIENT",
        m1,
    )

    # Notifications & Admin endpoints
    st, _ = status("GET", "/notifications", s1)
    check("student notifications readable", st == 200, st)
    for p in ("/admin/users", "/admin/audit-logs", "/admin/content-reports", "/admin/reports/enrollment", "/admin/reports/completion", "/admin/reports/assessment"):
        st, _ = status("GET", p, adm)
        check(f"admin GET {p}", st == 200, st)

    fails = [r for r in results if not r[1]]
    with open(os.path.join(here, "..", "verify-e2e-last.json"), "w", encoding="utf-8") as fh:
        json.dump([{"check": n, "pass": p, "detail": str(d)[:200]} for n, p, d in results], fh, indent=1)
    print(f"\n{len(results) - len(fails)}/{len(results)} checks passed")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
