# CO3103 G11 — Docker Deployment & Demo Guide

## 1. Architecture Overview

The integrated stack is defined in [`docker-compose.yml`](../docker-compose.yml) (project name `co3103-g11`) and runs five services on a private Docker bridge network (`172.31.250.0/24`):

| Service | Image / Build | Internal Port | Host Port | Persistent State |
| :--- | :--- | :--- | :--- | :--- |
| `frontend` | `co3103-g11-frontend` (Node 24 build -> `nginxinc/nginx-unprivileged:1.28-alpine`) | `8080` | `${FRONTEND_BIND:-127.0.0.1}:${FRONTEND_PORT:-3000}` | Stateless |
| `central-identity` | `co3103-g11-central-identity` (Temurin JDK 25 -> JRE 25) | `8080` | None (internal only) | Mounted secrets (`./secrets/`) |
| `lms-instance` | `co3103-g11-lms-instance` (Temurin JDK 25 -> JRE 25 + `ffmpeg`/`ffprobe`) | `8081` | None (internal only) | `lms-files`, `lms-class-thumbnails`, `lms-assignment-files` |
| `central-identity-db` | `postgres:18.6` | `5432` | None (internal only) | `central-identity-db-data` (`PGDATA=/var/lib/postgresql/18/docker`) |
| `lms-db` | `postgres:18.6` | `5432` | None (internal only) | `lms-db-data` (`PGDATA=/var/lib/postgresql/18/docker`) |

### Same-Origin Reverse Proxy, Security Headers & Internal JWKS Routing
- Only `frontend` (Nginx) publishes a host port. Databases and backend services are **not** exposed to the host by default.
- Nginx serves the SPA at `/` (with `try_files $uri $uri/ /index.html` for deep routes), sets `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, and `Referrer-Policy: strict-origin-when-cross-origin` across `/`, `/assets/`, and proxied routes, and forwards `$scheme` for `X-Forwarded-Proto` (never blindly trusting client-supplied `X-Forwarded-Proto`).
- Nginx proxies `/identity/` to `http://central-identity:8080/` and `/lms/` to `http://lms-instance:8081/` using Docker's embedded DNS (`resolver 127.0.0.11 valid=10s ipv6=off`) with variable-based `proxy_pass`, so recreating backend containers does not break routing.
- **Healthchecks:** `central-identity` checks `GET /.well-known/jwks.json` (`200`); `lms-instance` checks `GET /api/v1/classes` returns exact HTTP `401` with successful transport (5xx/transport errors fail healthchecks); `frontend` checks `GET /healthz` (`200`); both databases run `pg_isready`.
- **JWT Issuer vs. Internal JWKS:**
  - `central-identity` signs tokens with `JWT_ISSUER=${PUBLIC_ORIGIN}/identity`.
  - `lms-instance` validates `iss` against `CENTRAL_IDENTITY_ISSUER_URI=${PUBLIC_ORIGIN}/identity` while fetching keys internally via `CENTRAL_IDENTITY_JWKS_URI=http://central-identity:8080/.well-known/jwks.json`.
- **Signing & Recovery Keys:** Stored on the host under `./secrets/` (`jwt-private.pem`, `jwt-public.pem`, `recovery-token.key`), gitignored, excluded from Docker build contexts (`.dockerignore`), and mounted as Docker secrets. Existing tokens and password-recovery links survive restarts and container recreations.

## 2. Prerequisites & Compatible Revisions

- Sibling checkouts of all three repositories under the same parent directory:
  - `co3103-g11-central-identity` (branch `feat/ops-1-docker-integration`, PR #11)
  - `co3103-g11-frontend` (branch `feat/ops-1-docker-integration`, PR #28)
  - `co3103-g11-lms-instance` (branch `feat/ops-1-docker-integration`, PR #44)
- Docker Engine with Compose v2 (`docker compose`) — or Docker Desktop for Windows (WSL 2 backend).
- Bash + `openssl` (Linux/macOS shell, or Git Bash / WSL 2 on Windows).
- Python 3.10+ on `PATH` (`python3` or `python`; standard library only, no `pip` packages needed).
- `.gitattributes` enforces LF line endings on `*.sh`, `*.py`, and `.env.docker.example` to prevent Windows `core.autocrlf` breakage.

## 3. Environment Initialization & Startup

From `co3103-g11-lms-instance/`:

```bash
./scripts/init-docker-env.sh
docker compose --env-file .env.docker up -d --build
docker compose --env-file .env.docker ps
```

`init-docker-env.sh` is idempotent: it creates `.env.docker` from `.env.docker.example` (stripping any CR bytes) with random database passwords and generates an RSA-2048 JWT key pair plus a 32-byte base64 `recovery-token.key` in `./secrets/`. It never overwrites existing files.

### Non-Default Local Port or Client ID
If port `3000` is occupied locally, edit `.env.docker` before building/seeding (for example `FRONTEND_PORT=3001`, `PUBLIC_ORIGIN=http://localhost:3001`, `APP_RESET_PASSWORD_BASE_URL=http://localhost:3001/reset-password`, or custom `LMS_CLIENT_ID`), then rebuild `frontend` (`docker compose --env-file .env.docker up -d --build frontend`). All helper scripts (`seed-demo.py`, `verify-e2e.py`, `verify-persistence.sh`) safely parse allowlisted keys from `.env.docker` (without executing `.env.docker` as shell code) so they stay aligned automatically.

### Optional Maven Mirror Configuration
By default, `MVNW_REPOURL` and `MAVEN_MIRROR_URL` in `.env.docker.example` are empty (standard Maven Central). If your build environment hits Maven Central HTTP 429 rate limits, set both in `.env.docker` before building:

```dotenv
MVNW_REPOURL=https://maven-central.storage-download.googleapis.com/maven2
MAVEN_MIRROR_URL=https://maven-central.storage-download.googleapis.com/maven2
```

- The Maven Wrapper distribution (`apache-maven-3.9.12-bin.tar.gz`) is verified against a pinned SHA-256 (`distributionSha256Sum`) in both Java Dockerfiles regardless of mirror.
- Maven dependency downloads run with `--strict-checksums` over HTTPS.

## 4. Adapting to Server / Production Deployment

> **Verification boundary:** Linux Docker Engine execution has been verified in the cloud VM; production server TLS termination and clean Windows Docker Desktop acceptance testing have **not** yet been executed by the agent and require operator validation in the target environment.

1. Edit `.env.docker`:
   - Set `PUBLIC_ORIGIN=https://lms.example.edu` (no trailing slash).
   - Set `APP_RESET_PASSWORD_BASE_URL=https://lms.example.edu/reset-password`.
   - Keep `FRONTEND_BIND=127.0.0.1` when placing an outer TLS reverse proxy (Caddy/Nginx/Traefik) on the same host, or set `FRONTEND_BIND=0.0.0.0` behind a cloud load balancer.
   - Configure `MAIL_*` SMTP credentials if password-recovery e-mail is enabled.
2. Rebuild `frontend` whenever `PUBLIC_ORIGIN` or `LMS_CLIENT_ID` changes (Vite embeds `VITE_LMS_REDIRECT_URI` at build time):
   ```bash
   docker compose --env-file .env.docker build frontend
   docker compose --env-file .env.docker up -d --no-build
   ```
3. **Never run `scripts/seed-demo.py` in production.** Demo seeding requires `--confirm-demo-seed`, rejects non-local `PUBLIC_ORIGIN` by default, cross-checks HTTP gateway JWKS against the local Compose container, and aborts if any non-demo accounts exist in either database.
4. **Provisioning in production (LMS-2 policy):**
   - Register the LMS OAuth client in `central-identity-db` (`lms_clients` table) with the exact `redirect_uris` (`{PUBLIC_ORIGIN}/`).
   - Register the first administrator account in Central Identity, then run the official one-time bootstrap CLI (see [`docs/administrator-bootstrap.md`](./administrator-bootstrap.md)):
     ```bash
     docker compose --env-file .env.docker run --rm --no-deps -T lms-instance \
       --spring.main.web-application-type=none \
       --lms.bootstrap.admin.enabled=true \
       --lms.bootstrap.admin.user-id=<USER_UUID> \
       "--lms.bootstrap.admin.full-name=<FULL_NAME>" \
       --lms.bootstrap.admin.email=<EMAIL>
     ```
   - Local LMS access is **never** auto-created on JWT login (LMS-2 contract). Additional users require an explicit operator provisioning insert into `lms_user_access` (initially `STUDENT` / `ACTIVE`), after which an `ADMINISTRATOR` manages role and status changes via `PATCH /api/v1/admin/users/{userId}`.

## 5. Opt-In Demo Seeding & Verification Scripts

All scripts run against the live Docker stack through the Nginx gateway (`PUBLIC_ORIGIN` loaded safely from `.env.docker` or env):

| Script | Purpose | Safety / Side Effects |
| :--- | :--- | :--- |
| `scripts/seed-demo.py --confirm-demo-seed` | Provisions demo client, 9 accounts (2 Admins, 2 Tutors, 4 active Students, 1 Suspended Student), Ready-to-Demo (`DEMO101`), Fresh Journey (`FRESH201`), Archived (`ARCH001`), PDFs, Quizzes (via `POST /api/v1/lessons/{id}/activities`), Assignment + submissions + grade, Skill topics + prerequisites, FE-9 lesson completions for `student1`/`student2`, Discussions, Content Reports. | Opt-in only; refuses non-local targets, JWKS mismatch, or non-demo DB accounts; **idempotent** (0 DB row diffs and 0 business-value diffs across reruns). |
| `scripts/seed-demo.py --fingerprint` | Read-only canonical JSON snapshot of persisted demo business values (classes, quiz scores, assignment grades/feedback, resume targets, Adaptive Learning recommendations, roles/statuses, reports). | Read-only. |
| `scripts/db-snapshot.sh` | Prints row counts of all tables in both PostgreSQL databases. | Read-only. |
| `scripts/verify-e2e.py` | Runs 67 real-HTTP QA-1/QA-2 checks (Central Identity registration + LMS-2 rejection, Quiz & Assignment/grading lifecycle, answer-key secrecy, post-attempt lock, expired RS256 JWT + valid-token control, IDOR, RBAC, suspended user, protected PDF downloads, semantic Adaptive Learning & mastery assertions, admin APIs). | Enforces demo-target safeguards; isolates all writes in disposable `QAE2E-<timestamp>` class (`DEMO101`/`FRESH201`/`ARCH001` untouched). |
| `scripts/verify-persistence.sh` | Verifies DB row counts, canonical persisted business values (`--fingerprint`), JWKS, pre-existing JWT validity, uploaded PDF/submission checksums, and recovery key across `docker compose restart` and non-destructive `down && up -d`. | Non-destructive (no `-v`); enforces demo-target safeguards; auto-detects `python3`/`python`. |

### SQL Provisioning Transparency in `seed-demo.py`
All business entities (classes, chapters, lessons, materials, PDFs, quizzes, questions, attempts, assignments, submissions, grades, skill topics, lesson completions, discussions, reports) are created through real HTTP APIs. Only two operator provisioning operations use parameterized `psql -v` calls:
1. `INSERT INTO lms_clients` in `central-identity-db` (no public client-registration API exists).
2. `INSERT INTO lms_user_access(..., 'STUDENT', 'ACTIVE')` in `lms-db` for non-bootstrap demo accounts (required by LMS-2 no-auto-provisioning policy). Promotions to `TUTOR`/`ADMINISTRATOR` and suspension of `student5` are performed via `PATCH /api/v1/admin/users/{userId}` with audit logging.

## 6. Known MVP Limitations

1. **Admin Class Management (DOC-01 UC7.2) deferred:** MVP Admin workspace covers User Access Management, Content Report Moderation, Operational Reports, and Audit Logs. Global admin class listing/management is deferred as documented in the FE-12 design decisions.
2. **Manual local user onboarding (LMS-2):** Because valid Central Identity JWTs intentionally never auto-provision local LMS access, onboarding new non-demo users requires an operator insert into `lms_user_access` before an Administrator manages their role/status in `/admin/users`.
3. **Password recovery e-mail delivery disabled by default:** `MAIL_USERNAME` and `MAIL_PASSWORD` are empty in `.env.docker.example`; real SMTP delivery requires configuring valid SMTP credentials.
4. **TLS termination external to Compose:** The bundled Nginx container serves plain HTTP on `127.0.0.1:${FRONTEND_PORT:-3000}`. Production deployments must terminate HTTPS in an outer reverse proxy or load balancer.
5. **FE-9 Adaptive Learning UI display condition:** Per FE-9 contract, `RecommendedActivityCard` renders on `/classes/:classId/progress` when `resume_target.target_type === "CLASS_OUTLINE"` (all eligible lessons completed); while lessons remain unfinished, the UI prioritizes resuming the next incomplete lesson.

## 7. Backup, Shutdown & Clean Reset

- **Safe stop (preserves all data & keys):**
  ```bash
  docker compose --env-file .env.docker down
  ```
- **Backup:** Back up `./secrets/`, `.env.docker`, PostgreSQL dumps (`pg_dump` from `central-identity-db` and `lms-db`), and the three LMS file volumes (`lms-files`, `lms-class-thumbnails`, `lms-assignment-files`) together. Losing `./secrets/` invalidates active JWTs and recovery links.
- **Full destructive reset (demo only — deletes all DBs and uploaded files):**
  ```bash
  docker compose --env-file .env.docker down -v
  ```
