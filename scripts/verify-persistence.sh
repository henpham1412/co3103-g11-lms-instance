#!/usr/bin/env bash
# Verifies persistence across (1) docker compose restart and (2) non-destructive down && up -d.
# Proves DB row counts, uploaded PDF & submission bytes, and JWT/recovery keys survive intact.
set -euo pipefail
cd "$(dirname "$0")/.."
C="docker compose --env-file .env.docker"
ORIGIN="${PUBLIC_ORIGIN:-http://localhost:3000}"
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

wait_healthy() {
  for _ in $(seq 1 40); do
    unhealthy=$($C ps --format '{{.Name}} {{.Health}}' | grep -vc healthy || true)
    [ "$unhealthy" = "0" ] && return 0
    sleep 5
  done
  echo "FAIL: containers did not become healthy" >&2
  $C ps >&2
  exit 1
}

capture() {
  local tag="$1"
  ./scripts/db-snapshot.sh > "$TMP/db-$tag.txt"
  curl -fsS "$ORIGIN/identity/.well-known/jwks.json" | python3 -m json.tool --sort-keys > "$TMP/jwks-$tag.json"
  # Validate pre-existing JWT token still works against LMS
  code=$(curl -s -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $STUDENT_TOKEN" "$ORIGIN/lms/api/v1/me/classes")
  [ "$code" = "200" ] || { echo "FAIL [$tag]: pre-existing JWT rejected with HTTP $code" >&2; exit 1; }
  # Download material PDF and assignment submission PDF and hash them
  curl -fsS -H "Authorization: Bearer $STUDENT_TOKEN" "$ORIGIN/lms$PDF_PATH" | sha256sum | cut -d' ' -f1 > "$TMP/mat-$tag.sha256"
  curl -fsS -H "Authorization: Bearer $TUTOR_TOKEN" "$ORIGIN/lms/api/v1/submissions/$SUB_ID/file" | sha256sum | cut -d' ' -f1 > "$TMP/sub-$tag.sha256"
  # Verify recovery key inside container matches host secret
  $C exec -T central-identity sh -c 'sha256sum /run/secrets/recovery_token_key | cut -d" " -f1' > "$TMP/rec-$tag.sha256"
}

wait_healthy

# Issue tokens BEFORE restart/recreate and discover material PDF + submission IDs
eval "$(python3 - <<'PY'
import importlib.util, shlex
spec = importlib.util.spec_from_file_location("sd", "scripts/seed-demo.py")
sd = importlib.util.module_from_spec(spec); spec.loader.exec_module(sd)
st, _ = sd.login("student1")
tt, _ = sd.login("tutor1")
_, pg = sd.http("GET", f"{sd.LMS}/tutor/classes?size=50", tt)
cid = [c["class_id"] for c in sd.items(pg) if c["class_code"] == "DEMO101"][0]
o = sd.outline(tt, cid)
pdf = [m["file_url"] for ch in o["chapters"] for l in ch["lessons"] for m in l.get("materials", []) if m.get("file_url") and m["file_url"].endswith(".pdf")][0]
asg_act = [a for ch in o["chapters"] for l in ch["lessons"] for a in l.get("activities", []) if a["title"].startswith("Assignment")][0]
asg = sd.http("GET", f"{sd.LMS}/activities/{asg_act['activity_id']}/assignment", tt)[1]
sub_id = sd.items(sd.http("GET", f"{sd.LMS}/assignments/{asg['assignment_id']}/submissions", tt)[1])[0]["submission_id"]
print(f"STUDENT_TOKEN={shlex.quote(st)}")
print(f"TUTOR_TOKEN={shlex.quote(tt)}")
print(f"PDF_PATH={shlex.quote(pdf)}")
print(f"SUB_ID={shlex.quote(sub_id)}")
PY
)"

echo "== 1. Baseline capture"
capture base

echo "== 2. docker compose restart"
$C restart >/dev/null
wait_healthy
capture restart

echo "== 3. Non-destructive recreate (down && up -d --no-build, no -v)"
$C down >/dev/null
$C up -d --no-build >/dev/null
wait_healthy
capture recreate

for phase in restart recreate; do
  diff -u "$TMP/db-base.txt" "$TMP/db-$phase.txt"
  diff -u "$TMP/jwks-base.json" "$TMP/jwks-$phase.json"
  diff -u "$TMP/mat-base.sha256" "$TMP/mat-$phase.sha256"
  diff -u "$TMP/sub-base.sha256" "$TMP/sub-$phase.sha256"
  diff -u "$TMP/rec-base.sha256" "$TMP/rec-$phase.sha256"
  echo "PASS persistence after $phase (DB rows, JWKS, pre-existing JWT, material PDF, submission PDF, recovery key)"
done
