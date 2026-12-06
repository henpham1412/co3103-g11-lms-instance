"""Validate the exact owner-approved staging lock before a remediated release."""
import hashlib
import hmac
import json
import re

if __package__:
    from .release_security import SHA, validate_security, validate_workflow
else:
    from release_security import SHA, validate_security, validate_workflow

APPLICATIONS = {"central-identity", "lms-instance", "frontend"}
DATABASES = {"central-identity-db", "lms-db"}
REPOSITORIES = {**{name: f"ghcr.io/henpham1412/co3103-g11-{name}" for name in APPLICATIONS},
                **dict.fromkeys(DATABASES, "docker.io/library/postgres"),
                "edge": "docker.io/nginx/nginx-unprivileged"}
DERIVATIVES = {**dict.fromkeys(DATABASES, "ghcr.io/henpham1412/co3103-g11-lms-instance-postgres"),
               "edge": "ghcr.io/henpham1412/co3103-g11-lms-instance-edge"}
WORKFLOW_REPOSITORY = "https://github.com/henpham1412/co3103-g11-"
GIT_SHA = re.compile(r"[0-9a-f]{40}")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_approved_lock(path, approval_sha256):
    raw = path.read_bytes()
    require(re.fullmatch(r"[0-9a-f]{64}", approval_sha256 or "") and
            hmac.compare_digest(hashlib.sha256(raw).hexdigest(), approval_sha256),
            "Release lock bytes do not match the separately recorded owner approval")
    lock = json.loads(raw)
    require(lock.get("schema") == "g11-staging-release-v4" and
            lock.get("deployment_approval") == "owner-approved-after-independent-review" and
            lock.get("security_admission") == "passed" and
            lock.get("origin") == "https://staging.g11lms.app" and
            lock.get("postgres_server_version_num") == 180007,
            "Only a complete, security-cleared and owner-approved staging lock may be used")
    require(set(lock["services"]) == set(REPOSITORIES) and
            GIT_SHA.fullmatch(lock.get("deployment_sha") or "") and
            GIT_SHA.fullmatch(lock.get("deployment_tree") or ""), "Incomplete release lock")
    security = lock["security_review"]
    require(security.get("independent_review_id") and security.get("owner_approval_id") and
            type(security.get("unresolved_actionable")) is int and security["unresolved_actionable"] == 0 and
            set(security["images"]) == set(REPOSITORIES), "Incomplete independent security decisions")
    evidence_root = path.parent / "release-evidence"
    require(security["images"]["central-identity-db"] == security["images"]["lms-db"],
            "Both database services must share the same security review")
    for service, repository in REPOSITORIES.items():
        row = lock["services"][service]
        require(all(SHA.fullmatch(row.get(key) or "") for key in ("index_digest", "platform_digest", "config_digest"))
                and row["reference"].rpartition("@")[2] == row["index_digest"]
                and row["reference"].rpartition("@")[0] in {repository, DERIVATIVES.get(service)}
                and row["platform"] == "linux/amd64", f"Invalid immutable release lock entry for {service}")
        derivative = row["reference"].rpartition("@")[0] == DERIVATIVES.get(service)
        role = "postgres" if service in DATABASES else service
        published_at = None
        if service in APPLICATIONS or derivative:
            workflow_repo = service if service in APPLICATIONS else "lms-instance"
            require(GIT_SHA.fullmatch(row.get("runtime_sha") or "") and GIT_SHA.fullmatch(row.get("runtime_tree") or "")
                    and row.get("workflow_sha") == row["runtime_sha"] and
                    GIT_SHA.fullmatch(row.get("workflow_git_blob") or "")
                    and SHA.fullmatch(row.get("workflow_evidence_sha256") or "")
                    and type(row.get("run_id")) is int and row["run_id"] > 0
                    and row.get("run_url") == f"{WORKFLOW_REPOSITORY}{workflow_repo}/actions/runs/{row['run_id']}",
                    f"Incomplete publishing provenance for {service}")
            workflow = ".github/workflows/release-runtime-images.yml" if derivative else ".github/workflows/release-image.yml"
            published_at = validate_workflow(evidence_root, role, row, workflow)

        if derivative:
            require(row["runtime_sha"] == lock["deployment_sha"] and row["runtime_tree"] == lock["deployment_tree"],
                    f"Derivative {service} was built from a different LMS checkout")
        validate_security(evidence_root, role, row, security, security["images"][service], published_at)
    require(lock["services"]["lms-instance"]["runtime_sha"] == lock["deployment_sha"] and
            lock["services"]["lms-instance"]["runtime_tree"] == lock["deployment_tree"],
            "LMS deployment checkout and publishing source revision differ")
    require(lock["services"]["central-identity-db"] == lock["services"]["lms-db"],
            "Both databases must use the same reviewed PostgreSQL image")
    return lock
