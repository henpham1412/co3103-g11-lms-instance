#!/usr/bin/env bash
# Verifies persistence across (1) docker compose restart and (2) non-destructive down && up -d.
# Proves DB row counts, canonical business-record values (grades, quiz scores, mastery/recommendations,
# roles/statuses, reports), uploaded PDF & submission bytes, and JWT/recovery keys survive intact.
set -euo pipefail
export MSYS_NO_PATHCONV=1
cd "$(dirname "$0")/.."
C="docker compose --env-file .env.docker"

# Detect working Python 3.10+ (handles Windows where 'python' is Python 3 and 'python3' may be a Store stub).
PYTHON=""
for cand in python3 python; do
  if command -v "$cand" >/dev/null 2>&1 && "$cand" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; then
    PYTHON="$cand"
    break
  fi
done
[ -n "$PYTHON" ] || { echo "FAIL: Python 3.10+ not found on PATH (tried python3, python)" >&2; exit 1; }

# Safely extract PUBLIC_ORIGIN from .env.docker (never sources .env.docker as shell code).
read_env_key() {
  local key="$1"
  [ -f .env.docker ] || return 0
  "$PYTHON" -c '
import sys
key, path = sys.argv[1], sys.argv[2]
with open(path, encoding="utf-8") as fh:
    for raw in fh:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        if k.strip() == key:
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in ("\x27", "\""):
                v = v[1:-1]
            print(v)
            break
' "$key" .env.docker
}

ORIGIN="${PUBLIC_ORIGIN:-$(read_env_key PUBLIC_ORIGIN | tr -d '\r')}"
ORIGIN="${ORIGIN:-http://localhost:3000}"
ORIGIN="${ORIGIN%/}"

# Native Windows/MinGW curl cannot write to /dev/null when MSYS_NO_PATHCONV=1 is active.
case "$(uname -s 2>/dev/null || true)" in
  MINGW*|MSYS*) CURL_NULL="NUL" ;;
  *) CURL_NULL="/dev/null" ;;
esac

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
  "$PYTHON" scripts/seed-demo.py --fingerprint > "$TMP/biz-$tag.json"
  curl -fsS "$ORIGIN/identity/.well-known/jwks.json" | "$PYTHON" -m json.tool --sort-keys > "$TMP/jwks-$tag.json"
  # Validate pre-existing JWT token still works against LMS
  code=$(curl -sS -o "$CURL_NULL" -w '%{http_code}' -H "Authorization: Bearer $STUDENT_TOKEN" "$ORIGIN/lms/api/v1/me/classes")
  [ "$code" = "200" ] || { echo "FAIL [$tag]: pre-existing JWT rejected with HTTP $code" >&2; exit 1; }
  # Download material PDF and assignment submission PDF and hash them
  curl -fsS -H "Authorization: Bearer $STUDENT_TOKEN" "$ORIGIN/lms$PDF_PATH" | sha256sum | cut -d' ' -f1 > "$TMP/mat-$tag.sha256"
  curl -fsS -H "Authorization: Bearer $TUTOR_TOKEN" "$ORIGIN/lms/api/v1/submissions/$SUB_ID/file" | sha256sum | cut -d' ' -f1 > "$TMP/sub-$tag.sha256"
  # Verify recovery key inside container matches host secret
  $C exec -T central-identity sh -c 'sha256sum /run/secrets/recovery_token_key | cut -d" " -f1' > "$TMP/rec-$tag.sha256"
}

wait_healthy

# Safeguard: ensure target is the verified demo stack before bouncing containers
"$PYTHON" -c '
import importlib.util
spec = importlib.util.spec_from_file_location("sd", "scripts/seed-demo.py")
sd = importlib.util.module_from_spec(spec); spec.loader.exec_module(sd)
sd.verify_demo_target()
'

# Issue tokens BEFORE restart/recreate and discover material PDF + submission IDs
eval "$("$PYTHON" - <<'PY' | tr -d '\r'
import importlib.util, shlex
spec = importlib.util.spec_from_file_location("sd", "scripts/seed-demo.py")
sd = importlib.util.module_from_spec(spec); spec.loader.exec_module(sd)
st, _ = sd.login("student1")
tt, _ = sd.login("tutor1")
_, pg = sd.http("GET", f"{sd.LMS}/tutor/classes?size=100", tt)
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

echo "== 1. Baseline capture ($ORIGIN)"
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
  diff -u "$TMP/biz-base.json" "$TMP/biz-$phase.json"
  diff -u "$TMP/jwks-base.json" "$TMP/jwks-$phase.json"
  diff -u "$TMP/mat-base.sha256" "$TMP/mat-$phase.sha256"
  diff -u "$TMP/sub-base.sha256" "$TMP/sub-$phase.sha256"
  diff -u "$TMP/rec-base.sha256" "$TMP/rec-$phase.sha256"
  echo "PASS persistence after $phase (DB rows, persisted business values, JWKS, pre-existing JWT, material PDF, submission PDF, recovery key)"
done
