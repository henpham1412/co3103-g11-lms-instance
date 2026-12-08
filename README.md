<p align="center"><img src="docs/images/g11-lms-logo.svg" alt="" width="54" height="54"></p>
<h1 align="center">G11 LMS · LMS Instance</h1>
<p align="center">A self-hosted learning platform from CO3103 Group 11</p>
<p align="center">
  <a href="https://github.com/henpham1412/co3103-g11-lms-instance/actions/workflows/ci.yml"><img src="https://github.com/henpham1412/co3103-g11-lms-instance/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI on main"></a>
  <img src="https://img.shields.io/badge/Java-25-374151" alt="Java 25">
  <a href="https://github.com/henpham1412/co3103-g11-lms-instance/releases/tag/v1.0.0"><img src="https://img.shields.io/badge/G11_LMS-v1.0.0-226962" alt="G11 LMS release v1.0.0"></a>
</p>

<p align="center">
  <a href="https://github.com/henpham1412/co3103-g11-central-identity">Central Identity</a> ·
  <a href="https://github.com/henpham1412/co3103-g11-lms-instance">LMS Instance</a> ·
  <a href="https://github.com/henpham1412/co3103-g11-frontend">Frontend</a>
</p>

The LMS Instance is the learning backend and the **main documentation entry point** for the three repositories. The accepted production deployment is [G11 LMS v1.0.0](https://github.com/henpham1412/co3103-g11-lms-instance/releases/tag/v1.0.0) at [g11lms.app](https://g11lms.app). It uses digest-pinned Linux/amd64 images. The owner controls HTTPS access for demonstrations.

## What you can do

- **Students** join classes, learn from chapters and lessons, take quizzes, upload assignments, and review progress and feedback.
- **Tutors** manage class content and enrollment, grade submissions, and inspect student progress and topic mastery.
- **Administrators** manage local access, content reports, operational reports, and audit records.
- **Adaptive Learning** uses quiz evidence, persisted topic mastery, and skill prerequisites. Java Fundamentals demonstrates next-activity advice for a strong learner and additional practice for a learner with weak skills. [Ranking and test cases](docs/lms9-recommendation-engine.md) · [Mastery computation](docs/lms9-mastery-persistence.md)

## Synthetic demo in production

### Adaptive Learning

Both students completed three Java Fundamentals lessons. An scored 100% and sees the next quiz in the course sequence. Binh scored 0% and sees targeted practice for weak prerequisite topics.

| An · next activity | Binh · additional practice |
| --- | --- |
| <img src="docs/images/demo-adaptive-next.png" alt="An sees Quiz 2 - Objects as the next learning activity"> | <img src="docs/images/demo-adaptive-practice.png" alt="Binh sees Quiz 1 - Types and Loops as additional practice for weak topics"> |

### Student Dashboard

An's dashboard shows enrolled classes, assessment history counts and completed Java Fundamentals progress.

![Synthetic student dashboard with two classes, two assessment records and 100 percent Java Fundamentals progress](docs/images/demo-student-dashboard.png)

### Administrator Reports

Operational Reports filtered to the synthetic Java Fundamentals class show enrollment, lesson completion and assessment activity.

![Administrator Operational Reports scoped to the synthetic Java Fundamentals class](docs/images/demo-administrator-reports.jpg)


## Architecture

```mermaid
flowchart LR
    accTitle: G11 LMS production architecture
    accDescr: The Nginx edge serves the frontend gateway. The gateway routes identity and LMS traffic to separate services and databases.
    U["Browser"] -->|HTTPS| E["Nginx edge"]
    E --> W["Frontend and same-origin gateway"]
    W -->|"/identity"| I["Central Identity"]
    W -->|"/lms"| L["LMS Instance"]
    L -->|"JWKS on private network"| I
    I --> IDB[("Identity PostgreSQL")]
    L --> LDB[("LMS PostgreSQL")]
    L --> F[("LMS file volumes")]
```

Central Identity establishes global identity and signs access tokens. The LMS validates the token and separately enforces local role, access status, class membership and resource permissions. The Frontend provides the Student, Tutor and Administrator workspaces. [Authorization contract](docs/security-contract.md)

| Layer | Local stack | Accepted production |
| --- | --- | --- |
| Java services | Java 25, Spring Boot 4.1.3, Maven Wrapper and Flyway | Java 25 runtime and the same Spring Boot line, with independently admitted image digests |
| Data and files | Separate PostgreSQL 18.6 services, host-local Docker volumes | Separate PostgreSQL 18.7 services and persistent volumes for materials, thumbnails and assignment files |
| Browser delivery | React 19, TypeScript, Vite 8 and Ant Design, served through the local HTTP gateway | Built Frontend image behind the trusted HTTPS Nginx edge on the reviewed 4 GiB host |

## Docker Quick Start

From an empty parent directory, install Git, Docker with Compose v2, Bash, OpenSSL and Python 3.10 or later. The demo seeder uses the Python standard library. On Windows use Docker Desktop and Git Bash. The sibling names are the default build contexts.

```bash
git clone --branch main https://github.com/henpham1412/co3103-g11-central-identity.git
git clone --branch main https://github.com/henpham1412/co3103-g11-lms-instance.git
git clone --branch main https://github.com/henpham1412/co3103-g11-frontend.git
cd co3103-g11-lms-instance

bash scripts/init-docker-env.sh
docker compose --env-file .env.docker config --quiet
docker compose --env-file .env.docker build central-identity
docker compose --env-file .env.docker build lms-instance
docker compose --env-file .env.docker build frontend
docker compose --env-file .env.docker up -d --no-build --wait --wait-timeout 240
docker compose --env-file .env.docker ps
```

Open [http://localhost:3000](http://localhost:3000). The initializer writes local credentials and signing material. The default stack starts five services. Keep generated credentials in local owner-controlled storage.

### Populate the local demo

Run this in the LMS repository after the stack is healthy. Use a fresh, dedicated local demo stack and choose a strong password used only for this demo. Use `python3` in the command if that is your installed Python executable.

```bash
(
  if ! read -rsp 'Demo-only password: ' DEMO_PASSWORD || [ -z "$DEMO_PASSWORD" ]; then
    printf '\nA demo-only password is required.\n' >&2
    exit 1
  fi
  printf '\n'
  DEMO_PASSWORD="$DEMO_PASSWORD" python scripts/seed-demo.py --confirm-demo-seed
)
```

The seeder checks the local gateway and refuses to write to databases containing non-demo accounts. It provisions the demo identities, including the initial Administrator, and seeds Java Fundamentals (`DEMO101`), the fresh Web journey (`FRESH201`) and the archived workshop (`ARCH001`). Use the seeder on the dedicated local stack only.

Sign in at [localhost:3000/login](http://localhost:3000/login) with an account below and the demo password entered above.

| Local account | What to open |
| --- | --- |
| `admin1@demo.lms.test` | Administrator → Operational Reports for enrollment, completion and assessment |
| `tutor1@demo.lms.test` | Java Fundamentals and the archived workshop |
| `tutor2@demo.lms.test` | Fresh Web class and pending enrollment requests |
| `student1@demo.lms.test` | Java progress and the next-activity recommendation |
| `student2@demo.lms.test` | Java progress and the additional-practice recommendation |
| `student3@demo.lms.test` | The fresh Web enrollment journey |

[Local deployment and health checks](docs/deployment-and-demo-guide.md#3-fresh-local-deployment) · [Full demo walkthrough and account list (Vietnamese)](docs/manual-acceptance-runbook-vi.md#4-tài-khoản-và-dữ-liệu-demo) · [Bootstrap a non-demo Administrator](docs/administrator-bootstrap.md)

## Documentation and evidence

| Topic | Reference |
| --- | --- |
| Local environment, migrations, files and test commands | [LMS development and API guide](docs/lms-development.md) |
| Quiz, assignment and local administration contracts | [Quiz creation](docs/quiz-creation-contract.md) · [Assignment integration](docs/lms9-api-integration.md) · [User administration](docs/admin-user-management.md) |
| Deployment, backup and rollback | [Local deployment guide](docs/deployment-and-demo-guide.md) · [Production runbook](deploy/production/RUNBOOK.md) |
| Exact-main hosted CI | [LMS Instance CI](https://github.com/henpham1412/co3103-g11-lms-instance/actions/runs/47836454234) |
| Native acceptance, published images, security admission and production checks | [Release notes](https://github.com/henpham1412/co3103-g11-lms-instance/releases/tag/v1.0.0) · [Sanitized acceptance archive](https://github.com/henpham1412/co3103-g11-lms-instance/releases/download/v1.0.0/PRODUCTION_FINAL_ACCEPTANCE_20261208.zip) · [Protected production handoff](https://github.com/henpham1412/co3103-g11-lms-instance/actions/runs/47963954653/attempts/2) |

The acceptance evidence covers two independent native trials and a 1,800-second soak on the declared 4 GiB configuration. Production admission used the exact published digests with zero security exceptions. The release operates on a single host for academic use. Production SMTP delivery is outside the verified acceptance scope, and LMS access requires explicit local provisioning. [Deployment limits](docs/deployment-and-demo-guide.md#7-known-mvp-limitations)
