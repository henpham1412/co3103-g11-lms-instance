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

## 2. Verified application baseline

These exact revisions came from `main`. Later documentation-only commits carry the release runbook. The table identifies the application trees used for verification.

| Repository directory | Verified application revision | Exact-head CI |
| --- | --- | --- |
| `co3103-g11-central-identity` | `c5dbab486f9fc89534c4d7b93366eaccba7b5143` | [Central Identity CI](https://github.com/henpham1412/co3103-g11-central-identity/actions/runs/46788747839) |
| `co3103-g11-lms-instance` | `3a20b18aff083af06aa98ccb29e45f6e49ba7e26` | [LMS main CI after PR #46](https://github.com/henpham1412/co3103-g11-lms-instance/actions/runs/47266047303) |
| `co3103-g11-frontend` | `1af9ac5797458e9c99709a1b39983d80d4a2d94e` | [Frontend main CI after PR #29](https://github.com/henpham1412/co3103-g11-frontend/actions/runs/47290039364) |

## 3. Fresh local deployment

### Prerequisites and sibling checkouts

Install Git, Docker Engine with the `docker compose` plugin, Bash with OpenSSL, and Python 3.10 or later. On Windows, use Docker Desktop with its WSL 2 backend and run the Bash snippets in Git Bash. The build images supply Java 25 and Node 24. Python scripts use the standard library.

Run from an empty parent directory. Keep the three sibling directory names for the default Compose build contexts. The detached checkouts reproduce the baseline after `main` advances.

```bash
git clone --branch main https://github.com/henpham1412/co3103-g11-central-identity.git
git clone --branch main https://github.com/henpham1412/co3103-g11-lms-instance.git
git clone --branch main https://github.com/henpham1412/co3103-g11-frontend.git
git -C co3103-g11-central-identity switch --detach c5dbab486f9fc89534c4d7b93366eaccba7b5143
git -C co3103-g11-lms-instance switch --detach 3a20b18aff083af06aa98ccb29e45f6e49ba7e26
git -C co3103-g11-frontend switch --detach 1af9ac5797458e9c99709a1b39983d80d4a2d94e
cd co3103-g11-lms-instance
```

### Generate configuration and start

From the LMS checkout, generate local configuration from the [environment example](../.env.docker.example). The initializer creates distinct database passwords, an RSA-2048 key pair and a recovery key. It preserves existing files. Keep `.env.docker` and `secrets/` local and back them up with the database and file volumes.

```bash
bash scripts/init-docker-env.sh
```

For a second local stack, export a distinct `COMPOSE_PROJECT_NAME` in the same shell used for all Compose and demo commands. Set a free `FRONTEND_PORT` and a non-overlapping `DOCKER_SUBNET` in the new `.env.docker`. Use that port in `PUBLIC_ORIGIN` and `APP_RESET_PASSWORD_BASE_URL`. Keep the default project and port for a single stack.

Build the application services sequentially to limit peak memory use on Windows. Compose starts the separate PostgreSQL databases, waits for their health, then starts Central Identity, LMS and the Frontend in dependency order. Spring Boot runs each application's Flyway migrations against its own database.

```bash
docker compose --env-file .env.docker config --quiet
docker compose --env-file .env.docker build central-identity
docker compose --env-file .env.docker build lms-instance
docker compose --env-file .env.docker build frontend
docker compose --env-file .env.docker up -d --no-build --wait --wait-timeout 240
docker compose --env-file .env.docker ps
docker compose --env-file .env.docker logs central-identity lms-instance
```

Check for successful Flyway startup and five healthy services. LMS stores materials, thumbnails and assignment files in three dedicated volumes mounted at `/data/lms-files`, `/data/class-thumbnails` and `/data/assignment-files`.

```bash
curl -fsS http://localhost:3000/healthz
curl -fsS http://localhost:3000/identity/.well-known/jwks.json
curl -sS -o /dev/null -w '%{http_code}\n' http://localhost:3000/lms/api/v1/classes
```

Expect `ok`, a public JWKS and HTTP `401` for the unauthenticated LMS request. Use your configured origin if it differs from the default.

### Provision a local demo

Choose a strong demo-only password and enter it privately. Use this shell for the demo scripts, which share `DEMO_PASSWORD`. Use `python3` if that is the installed Python command.

```bash
read -rsp 'Demo-only password: ' DEMO_PASSWORD
printf '\n'
export DEMO_PASSWORD
python scripts/seed-demo.py --confirm-demo-seed
```

The seeder checks that the gateway matches the local Compose Identity instance and that the databases contain only demo identities. It provisions the LMS client, nine identities, the initial Administrator through the one-time bootstrap, and the sample learning data. Use the [Windows demo walkthrough](./manual-acceptance-runbook-vi.md) after provisioning.

### Optional Maven mirror configuration

`MVNW_REPOURL` and `MAVEN_MIRROR_URL` default to Maven Central. If downloads are rate-limited, configure an approved HTTPS mirror for both in the local `.env.docker`. The Java builds retain the pinned Maven Wrapper distribution checksum and Maven strict checks. [LMS Dockerfile](../Dockerfile) · [Central Identity Dockerfile at the verified revision](https://github.com/henpham1412/co3103-g11-central-identity/blob/c5dbab486f9fc89534c4d7b93366eaccba7b5143/Dockerfile)

## 4. Non-destructive update of an existing deployment

1. Check `git status --porcelain=v1` and verify the origin of all three repositories. Preserve local work before switching. Keep the existing Compose project, configuration, keys and all five storage volumes. Back up the two databases and three LMS file volumes with the configuration and keys.
2. Run `git fetch origin main` in the LMS and Frontend repositories. Use `git merge-base --is-ancestor <target-sha> origin/main` to verify the selected revision, and verify that both the current `HEAD` and local `main` are ancestors of that target. Run `git switch main` and `git merge --ff-only <target-sha>` using the corresponding revision in section 2. Confirm the resulting `git rev-parse HEAD` for each. If a checkout has already advanced, review its differences from the pinned release before proceeding. Retain Central Identity at the compatible revision for this update.
3. From the LMS checkout, use the same Compose project and configuration as the running stack. Wait for each step to succeed before continuing. On a Flyway validation error, stop the update and review the existing migration history.

```bash
docker compose --env-file .env.docker up -d --build --no-deps --wait --wait-timeout 240 lms-instance
docker compose --env-file .env.docker up -d --build --no-deps --wait --wait-timeout 240 frontend
docker compose --env-file .env.docker ps
```

4. Repeat the gateway, JWKS and unauthenticated LMS checks above. Use the read-only Student, Tutor and Administrator paths in the [Windows demo walkthrough](./manual-acceptance-runbook-vi.md). Keep demo seeding, registration, opening active lessons (which records the last visit), assessment writes and restart/recreate testing on a separate demo environment.

## 5. Server deployment and Administrator bootstrap

The bundled Nginx serves local HTTP. Use an external proxy or load balancer for production HTTPS and verify that deployment separately. Windows clean setup and the exact-merged Windows update are documented in the release evidence below.

1. Edit `.env.docker`:
   - Set `PUBLIC_ORIGIN=https://lms.example.edu` (no trailing slash).
   - Set `APP_RESET_PASSWORD_BASE_URL=https://lms.example.edu/reset-password`.
   - Keep `FRONTEND_BIND=127.0.0.1` for an outer TLS proxy on the same host. Restrict gateway exposure to the trusted proxy or load balancer.
   - Configure `MAIL_*` SMTP credentials if password-recovery e-mail is enabled.
2. Coordinate any origin change with Central Identity and LMS before deployment. Align the JWT issuer, allowed origins, password reset URL, the client's registered callback and the Frontend build. `VITE_LMS_REDIRECT_URI` and the client ID are set at build time.
3. **Never run `scripts/seed-demo.py` in production.** Demo seeding requires `--confirm-demo-seed`, rejects non-local `PUBLIC_ORIGIN` by default, cross-checks HTTP gateway JWKS against the local Compose container, and aborts if any non-demo accounts exist in either database.
4. **Provisioning in production (LMS-2 policy):**
   - Register the LMS OAuth client in `central-identity-db` (`lms_clients` table) with the exact `redirect_uris` (`{PUBLIC_ORIGIN}/`).
   - Register the first administrator account in Central Identity, then run the official one-time bootstrap CLI (see [`docs/administrator-bootstrap.md`](./administrator-bootstrap.md)):
     ```bash
     docker compose --env-file .env.docker run --rm --no-deps -T lms-instance \
       --spring.main.web-application-type=none \
       --lms.bootstrap.admin.enabled=true \
       --lms.bootstrap.admin.user-id=123e4567-e89b-12d3-a456-426614174000 \
       '--lms.bootstrap.admin.full-name=Initial Administrator' \
       --lms.bootstrap.admin.email=administrator@example.com
     ```
   - Replace the example account details with the active, verified Central Identity account and run with the LMS database available. LMS-2 requires explicit local access provisioning. Additional users require an explicit operator provisioning insert into `lms_user_access` (initially `STUDENT` / `ACTIVE`), after which an `ADMINISTRATOR` manages role and status changes via `PATCH /api/v1/admin/users/{userId}`.

## 6. Demo verification and release evidence

The HTTP scripts use the configured Nginx gateway and read supported keys from `.env.docker` or the environment. The storage checks also query the local Compose services.

| Script | Purpose | Safety / Side Effects |
| :--- | :--- | :--- |
| `scripts/seed-demo.py --confirm-demo-seed` | Provisions demo client, 9 accounts (2 Admins, 2 Tutors, 4 active Students, 1 Suspended Student), Ready-to-Demo (`DEMO101`), Fresh Journey (`FRESH201`), Archived (`ARCH001`), PDFs, Quizzes (via `POST /api/v1/lessons/{id}/activities`), Assignment + submissions + grade, Skill topics + prerequisites, FE-9 lesson completions for `student1`/`student2`, Discussions, Content Reports. | Opt-in only; refuses non-local targets, JWKS mismatch, or non-demo DB accounts; historical seed idempotency passed. Run on a designated demo stack. |
| `scripts/seed-demo.py --fingerprint` | Read-only canonical JSON snapshot of persisted demo business values (classes, quiz scores, assignment grades/feedback, resume targets, Adaptive Learning recommendations, roles/statuses, reports). | Read-only. |
| `scripts/db-snapshot.sh` | Prints row counts of all tables in both PostgreSQL databases. | Read-only. |
| `scripts/verify-e2e.py` | Covers real HTTP registration, LMS authorization, quiz and assignment workflows, file permissions, Adaptive Learning and admin APIs. | Enforces demo-target safeguards. Registers a demo identity and exercises writes in a disposable `QAE2E-<timestamp>` class. Use a separate demo stack. |
| `scripts/verify-persistence.sh` | Verifies DB row counts, canonical persisted business values (`--fingerprint`), JWKS, pre-existing JWT validity, uploaded PDF/submission checksums, and recovery key across `docker compose restart` and non-destructive `down && up -d`. | Non-destructive (no `-v`); enforces demo-target safeguards; auto-detects `python3`/`python`. |

### SQL Provisioning Transparency in `seed-demo.py`
All business entities (classes, chapters, lessons, materials, PDFs, quizzes, questions, attempts, assignments, submissions, grades, skill topics, lesson completions, discussions, reports) are created through real HTTP APIs. Only two operator provisioning operations use parameterized `psql -v` calls:
1. `INSERT INTO lms_clients` in `central-identity-db` (no public client-registration API exists).
2. `INSERT INTO lms_user_access(..., 'STUDENT', 'ACTIVE')` in `lms-db` for non-bootstrap demo accounts (required by LMS-2 no-auto-provisioning policy). Promotions to `TUTOR`/`ADMINISTRATOR` and suspension of `student5` are performed via `PATCH /api/v1/admin/users/{userId}` with audit logging.

### Recorded Windows results

| Evidence | Result | Scope |
| --- | --- | --- |
| Historical clean setup | Pass | Fresh databases, Flyway, five healthy services and sample provisioning on the then-current revisions. |
| Historical HTTP E2E | 67/67 | Real HTTP against the Windows gateway, including authorization, the core learning journey and Adaptive Learning. |
| Historical seed idempotency and restart/recreate persistence | Pass | Sample and persistence checks executed on the Windows baseline. |
| Final release-gate current-candidate observations | 77/77 | Browser and API evidence after equivalent retests. Write scenarios used an isolated stack. |
| Exact merged Windows smoke | 19/19 | In-place deployment of the pinned LMS and Frontend main revisions, reusing Central Identity. Live Chrome and APIs covered health, role paths, archived restrictions, suspended access, mobile navigation and logout. |

The historical clean setup and exact-merged in-place smoke cover distinct scenarios. The post-merge check matched every recorded LMS row count, 17 of 18 table/projection digests and all eight stored files. The matching digests cover learning records, grades, submissions and the roles/access statuses of all nine local access records. The full-row `lms_user_access` digest differed after authenticated testing. Field-level attribution and complete database equality remain unverified. This guide publishes sanitized evidence and public CI links. [REL-1 acceptance criteria](https://github.com/henpham1412/co3103-g11-lms-instance/issues/24)

## 7. Known MVP limitations

1. **Admin Class Management (DOC-01 UC7.2) deferred:** MVP Admin workspace covers User Access Management, Content Report Moderation, Operational Reports, and Audit Logs. Global admin class listing/management is deferred as documented in the FE-12 design decisions.
2. **Manual local user onboarding (LMS-2):** Because valid Central Identity JWTs intentionally never auto-provision local LMS access, onboarding new non-demo users requires an operator insert into `lms_user_access` before an Administrator manages their role/status in `/admin/users`.
3. **Password recovery e-mail delivery disabled by default:** `MAIL_USERNAME` and `MAIL_PASSWORD` are empty in `.env.docker.example`; real SMTP delivery requires configuring valid SMTP credentials.
4. **TLS termination external to Compose:** The bundled Nginx container serves plain HTTP on `127.0.0.1:${FRONTEND_PORT:-3000}`. Production deployments must terminate HTTPS in an outer reverse proxy or load balancer.
5. **FE-9 Adaptive Learning UI display condition:** Per FE-9 contract, `RecommendedActivityCard` renders on `/classes/:classId/progress` when `resume_target.target_type === "CLASS_OUTLINE"` (all eligible lessons completed); while lessons remain unfinished, the UI prioritizes resuming the next incomplete lesson.

6. **Archived assessment history:** LMS-8 permits retained summaries for eligible students. Archived quiz per-question drill-down returns HTTP `409`.
7. **Verification boundaries:** Live recovery email, external production TLS and custom gateway settings were outside the exact-merged smoke. The retained Central Identity image has no embedded Git revision label. Compatibility was verified through JWKS and real sign-in.

## 8. Stop and backup

- **Safe stop (preserves all data & keys):**
  ```bash
  docker compose --env-file .env.docker stop
  ```
- **Backup:** Back up `./secrets/`, `.env.docker`, PostgreSQL dumps (`pg_dump` from `central-identity-db` and `lms-db`), and the three LMS file volumes (`lms-files`, `lms-class-thumbnails`, `lms-assignment-files`) together. Losing `./secrets/` invalidates active JWTs and recovery links.
