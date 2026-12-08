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

<p align="center">
  <img src="docs/images/production-assignment-feedback.png" width="850" alt="Synthetic learner viewing a graded PDF assignment and tutor feedback"><br>
  <em>Graded PDF and tutor feedback from a synthetic production acceptance account.</em>
</p>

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

From an empty parent directory, install Git, Docker with Compose v2, Bash and OpenSSL. On Windows use Docker Desktop and Git Bash. The sibling names are the default build contexts.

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

Open [http://localhost:3000](http://localhost:3000). The initializer writes local credentials and signing material. The default stack starts five services. Follow the [deployment and demo guide](docs/deployment-and-demo-guide.md#3-fresh-local-deployment) for exact historical baseline checkouts, local demo data and health checks. Use the [administrator bootstrap guide](docs/administrator-bootstrap.md) when initializing an administrator on a new database. Keep generated credentials in local owner-controlled storage.

## Documentation and evidence

| Topic | Reference |
| --- | --- |
| Local environment, migrations, files and test commands | [LMS development and API guide](docs/lms-development.md) |
| Quiz, assignment and local administration contracts | [Quiz creation](docs/quiz-creation-contract.md) · [Assignment integration](docs/lms9-api-integration.md) · [User administration](docs/admin-user-management.md) |
| Deployment, backup and rollback | [Local deployment guide](docs/deployment-and-demo-guide.md) · [Production runbook](deploy/production/RUNBOOK.md) |
| Exact-main hosted CI | [LMS Instance CI](https://github.com/henpham1412/co3103-g11-lms-instance/actions/runs/47836454234) |
| Native acceptance, published images, security admission and production checks | [Release notes](https://github.com/henpham1412/co3103-g11-lms-instance/releases/tag/v1.0.0) · [Sanitized acceptance archive](https://github.com/henpham1412/co3103-g11-lms-instance/releases/download/v1.0.0/PRODUCTION_FINAL_ACCEPTANCE_20261208.zip) · [Protected production handoff](https://github.com/henpham1412/co3103-g11-lms-instance/actions/runs/47963954653/attempts/2) |

The acceptance evidence covers two independent native trials and a 1,800-second soak on the declared 4 GiB configuration. Production admission used the exact published digests with zero security exceptions. The release operates on a single host for academic use. Production SMTP delivery is outside the verified acceptance scope, and LMS access requires explicit local provisioning. [Deployment limits](docs/deployment-and-demo-guide.md#7-known-mvp-limitations)
