#!/usr/bin/env python3
"""QA-1 / QA-2 real-HTTP verification against the running Docker stack (through the nginx gateway).

Requires the demo seed (scripts/seed-demo.py). Each run creates one NEW disposable class
(QAE2E-<timestamp>) so it never edits the demo dataset's quizzes; the extra rows are listed in
docs/deployment-and-demo-guide.md. This is real HTTP only - it is NOT a browser test.
"""
import importlib.util, json, os, sys, time, hashlib

here = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("sd", os.path.join(here, "seed-demo.py"))
sd = importlib.util.module_from_spec(spec); spec.loader.exec_module(sd)
http, LMS, items, mcq = sd.http, sd.LMS, sd.items, sd.mcq

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail and not cond else ""))


def status(method, path, tok=None, **kw):
    return http(method, LMS + path, tok, ok=None, **kw)


def main():
    uid, tok = {}, {}
    for k, *_ in sd.USERS:
        tok[k], uid[k] = sd.login(k)
    t1, t2, s1, s2, s3, s4, s5, adm = (tok[x] for x in ("tutor1", "tutor2", "student1", "student2", "student3", "student4", "student5", "admin1"))

    # ---------------- QA-1: integrated journey (new disposable class)
    code = "QAE2E-" + time.strftime("%m%d%H%M%S")
    st, c = status("POST", "/classes", t1, body={"class_code": code, "title": "QA E2E class", "description": "disposable", "max_capacity": 20, "enrollment_policy": "OPEN"})
    check("tutor creates class", st == 201, st); cid = c["class_id"]
    ch = sd.ensure_chapter(t1, cid, "QA chapter", 1)
    ls = sd.ensure_lesson(t1, cid, ch, "QA lesson", 1)
    pdf = sd.make_pdf("QA PDF", ["checksum me"])
    sd.ensure_material(t1, cid, ls, "QA pdf", "DOCUMENT", 1, pdf=pdf)
    mat = [m for m in sd.lesson_node(t1, cid, ls)["materials"] if m["title"] == "QA pdf"][0]
    check("PDF material stored with file_url", mat["file_url"] and mat["file_url"].endswith(".pdf"), mat)

    # Quiz via production API: HIDDEN draft with NO questions, then CRUD, then publish.
    st, act = status("POST", f"/lessons/{ls}/activities", t1, body={"activity_type": "QUIZ", "title": "QA quiz", "description": "d", "sequence_order": 5, "status": "HIDDEN",
                     "quiz": {"time_limit_minutes": 20, "attempts_allowed": 2, "grading_method": "HIGHEST", "opening_time": None, "deadline": sd.future(), "required_score": 50}})
    check("tutor creates HIDDEN quiz (no initial questions) via POST /lessons/{id}/activities", st == 201, f"{st} {act}"); aid = act["activity_id"]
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

    # Student journey
    st, _ = status("POST", f"/classes/{cid}/membership", s1)
    check("student joins OPEN class", st in (200, 201), st)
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
    st, r = status("GET", f"/quiz-attempts/{att['attempt_id']}/result", s1)
    check("student result readable", st == 200, st)
    st, ta = status("GET", f"/quizzes/{qid}/attempts", t1)
    check("tutor views attempts", st == 200 and len(items(ta)) == 1, ta)

    # Post-attempt restrictions
    st, e = status("POST", f"/activities/{aid}/questions", t1, body=mcq(9, "late add", ["a", "b"], [0]))
    check("add question after attempt -> 409", st == 409, f"{st} {e}")
    st, e = status("DELETE", f"/questions/{q1['question_id']}", t1)
    check("delete question after attempt -> 409", st == 409, f"{st} {e}")
    st, e = status("PATCH", f"/questions/{q1['question_id']}", t1, body={"question_type": "MCQ_MULTIPLE"})
    check("change question type after attempt -> 409", st == 409, f"{st} {e}")

    # Protected files
    url = sd.ORIGIN + "/lms" + mat["file_url"]
    st, _ = http("GET", url, None, ok=None)
    check("material file without token -> 401", st == 401, st)
    import urllib.request
    def raw(u, token):
        rq = urllib.request.Request(u, headers={"Authorization": "Bearer " + token} if token else {})
        try:
            with urllib.request.urlopen(rq, timeout=30) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()
    st, body = raw(url, s1)
    check("member downloads PDF byte-identical", st == 200 and hashlib.sha256(body).hexdigest() == hashlib.sha256(pdf).hexdigest(), f"{st} {len(body)}")
    st, _ = raw(url, s3)
    check("non-member cannot download PDF", st in (403, 404), st)

    # ---------------- QA-2 on seeded demo data
    _, pg = http("GET", f"{LMS}/tutor/classes?size=50", t1)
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
    # cross-student IDOR on attempts / submissions
    _, outline = http("GET", f"{LMS}/classes/{demo['DEMO101']}/outline", t1)
    quiz_act = [a for chp in outline["chapters"] for l in chp["lessons"] for a in l.get("activities", []) if a["title"].startswith("Quiz 1")][0]
    dq = http("GET", f"{LMS}/activities/{quiz_act['activity_id']}/quiz", t1)[1]
    dattempts = items(http("GET", f"{LMS}/quizzes/{dq['quiz_id']}/attempts", t1)[1])
    other = [a for a in dattempts if uid["student2"] in json.dumps(a)][0]
    st, _ = status("GET", f"/quiz-attempts/{other['attempt_id']}", s1)
    check("student cannot read another student's attempt (IDOR)", st in (403, 404), st)
    asg_act = [a for chp in outline["chapters"] for l in chp["lessons"] for a in l.get("activities", []) if a["title"].startswith("Assignment")][0]
    asg = http("GET", f"{LMS}/activities/{asg_act['activity_id']}/assignment", t1)[1]
    subs = items(http("GET", f"{LMS}/assignments/{asg['assignment_id']}/submissions", t1)[1])
    s2sub = [s for s in subs if uid["student2"] in json.dumps(s)][0]
    st, _ = status("GET", f"/submissions/{s2sub['submission_id']}", s1)
    check("student cannot read another student's submission (IDOR)", st in (403, 404), st)
    st, b = raw(f"{LMS}/submissions/{s2sub['submission_id']}/file", t1)
    check("owning tutor downloads submission PDF", st == 200 and b[:4] == b"%PDF", st)
    st, _ = raw(f"{LMS}/submissions/{s2sub['submission_id']}/file", s1)
    check("student cannot download another's submission file", st in (403, 404), st)
    st, _ = raw(f"{LMS}/submissions/{s2sub['submission_id']}/file", None)
    check("submission file without token -> 401", st == 401, st)

    # progress / adaptive / notifications / admin
    st, _ = status("PUT", f"/classes/{demo['DEMO101']}/lessons/{outline['chapters'][0]['lessons'][0]['lesson_id']}/completion", s1)
    check("student marks lesson complete", st in (200, 204), st)
    st, pr = status("GET", f"/classes/{demo['DEMO101']}/progress", s1)
    check("student progress readable", st == 200, st)
    st, rec = status("GET", f"/classes/{demo['DEMO101']}/recommended-activities", s2)
    check("recommendations endpoint OK", st == 200, st)
    check("recommendations body non-empty", st == 200 and json.dumps(rec) not in ("[]", "{}", "null"), rec)
    first_member = http("GET", f"{LMS}/classes/{demo['DEMO101']}/members", t1)[1]["items"][0]["class_member_id"]
    st, _ = status("GET", f"/tutor/classes/{demo['DEMO101']}/members/{first_member}/mastery", t1)
    check("tutor reads member mastery", st == 200, st)
    st, nt = status("GET", "/notifications", s1)
    check("student notifications readable", st == 200, st)
    for p in ("/admin/users", "/admin/audit-logs", "/admin/content-reports", "/admin/reports/enrollment", "/admin/reports/completion", "/admin/reports/assessment"):
        st, _ = status("GET", p, adm)
        check(f"admin GET {p}", st == 200, st)

    fails = [r for r in results if not r[1]]
    json.dump([{"check": n, "pass": p, "detail": str(d)[:200]} for n, p, d in results], open(os.path.join(here, "..", "verify-e2e-last.json"), "w"), indent=1)
    print(f"\n{len(results) - len(fails)}/{len(results)} checks passed")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
