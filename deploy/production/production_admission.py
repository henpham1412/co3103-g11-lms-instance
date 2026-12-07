"""Require separately approved, fresh published-artifact evidence for production."""
from datetime import datetime, timezone
from pathlib import Path
import subprocess
import sys

from production_handoff import BINDINGS, load_bound, production_origin, require, valid

DEP2_BENCHMARK = Path(__file__).resolve().parents[1] / "dep2" / "benchmark"
DATABASES = {"central-identity-db", "lms-db"}
GIT_SHA = r"[0-9a-f]{40}"
GOSU_TLS = "CVE-2025-68121::stdlib"
FRONTEND_TRACKED = {"CVE-2026-116689", "CVE-2026-139995", "CVE-2026-139996"}


def check_checkout(checkout, current):
    expected = [current["deployment_sha"], current["deployment_tree"]]
    command = ["git", "-C", str(checkout)]
    found = subprocess.run([*command, "rev-parse", "HEAD", "HEAD^{tree}"],
                           check=True, capture_output=True, text=True, timeout=15)
    require(found.stdout.splitlines() == expected, "Production checkout differs from the approved lock")
    clean = subprocess.run([*command, "status", "--porcelain=v1", "--untracked-files=no",
                            "--ignore-submodules=none"], check=True, capture_output=True, text=True, timeout=15)
    require(not clean.stdout.strip(), "Production deployment checkout contains tracked changes")


def check_production_lock(path, owner_sha, plan, checkout=None):
    lock = load_bound(path, owner_sha, "Production release lock")
    origin = production_origin(plan["origin"])
    require(lock.get("schema") == "g11-production-release-v4" and lock.get("scope") == "production"
            and lock.get("deployment_approval") == "owner-approved-after-independent-review"
            and lock.get("security_admission") == "passed", "Separately approved production security lock required")
    require(lock.get("origin") == origin and lock.get("oauth_redirect") == origin + "/"
            and lock.get("issuer") == origin + "/identity" and lock.get("postgres_server_version_num") == 180007,
            "Production host, redirect, issuer or PostgreSQL version differs")
    require(lock.get("api_routes") == {"identity": "/identity/api/v1", "lms": "/lms/api/v1"},
            "Production same-origin API routes differ")
    require(lock.get("deployment_sha") == plan["deployment"]["commit"]
            and lock.get("deployment_tree") == plan["deployment"]["tree"]
            and valid(lock.get("deployment_sha"), GIT_SHA) and valid(lock.get("deployment_tree"), GIT_SHA),
            "Production lock is for a different deployment checkout")
    require(plan["production_security"]["evidence_sha256"] == owner_sha,
            "The protected handoff binds a different production lock")
    require(lock.get("native_evidence_sha256") == plan["native"]["evidence_sha256"]
            and lock.get("production_impact_review") == plan["native"]["production_impact_review"],
            "Production impact decision is not bound to the exact native evidence")
    review = lock["security_review"]
    require(review.get("scope") == "production" and review.get("owner_approval_id")
            and review.get("independent_review_id") == plan["production_security"]["independent_review_id"]
            and type(review.get("unresolved_actionable")) is int and review["unresolved_actionable"] == 0
            and review.get("reviewed_utc") == plan["production_security"]["reviewed_utc"]
            and set(review["images"]) == set(BINDINGS), "Independent production security decisions are incomplete")
    services = lock["services"]
    require(set(services) == set(BINDINGS)
            and services["central-identity-db"] == services["lms-db"]
            and review["images"]["central-identity-db"] == review["images"]["lms-db"],
            "Both production databases must use the same immutable image and dispositions")

    if DEP2_BENCHMARK.is_dir():
        sys.path.insert(0, str(DEP2_BENCHMARK))
    from release_security import (MAX_SECURITY_EVIDENCE_AGE, SHA, bind_image, evidence, utc,
                                  validate_security, validate_workflow)
    database = services["lms-db"]
    roles_done = set()
    evidence_root = path.parent / "release-evidence"
    for service, (_, package) in BINDINGS.items():
        row, decision = services[service], review["images"][service]
        repository = f"ghcr.io/henpham1412/{package}"
        require(all(SHA.fullmatch(row.get(key) or "") for key in ("index_digest", "platform_digest", "config_digest"))
                and row["reference"] == repository + "@" + row["index_digest"]
                and row["reference"] == plan["images"][service]
                and row.get("platform") == "linux/amd64" and row.get("registry_verification") == "complete",
                f"Invalid published image identity for {service}")
        require(all(record.get("status") in {"fixed", "not_affected"} for record in decision["findings"].values()),
                f"Production exceptions are forbidden for {service}")
        role = "postgres" if service in DATABASES else service
        if role in roles_done:
            continue
        roles_done.add(role)
        derivative = role in {"edge", "postgres"}
        workflow = ".github/workflows/release-runtime-images.yml" if derivative else ".github/workflows/release-image.yml"
        run = row.get("run_id")
        workflow_package = "co3103-g11-lms-instance" if derivative else package
        require(all(valid(row.get(key), GIT_SHA) for key in ("runtime_sha", "runtime_tree", "workflow_sha", "workflow_git_blob"))
                and type(run) is int and run > 0
                and row["run_url"] == f"https://github.com/henpham1412/{workflow_package}/actions/runs/{run}",
                f"Publishing source or workflow identity is incomplete for {service}")
        published = validate_workflow(evidence_root, role, row, workflow)
        validate_security(evidence_root, role, row, review, decision, published)

    proof_meta = lock["postgres_gosu"]
    proof = evidence(evidence_root / "postgres-gosu-production.json", proof_meta["evidence_sha256"])
    bind_image(proof, database)
    require(proof.get("schema") == "g11-published-gosu-production-v1" and proof.get("scope") == "production"
            and proof.get("classification") == "fixed" and proof.get("finding") == GOSU_TLS
            and proof.get("path") == "/usr/local/bin/gosu" and proof.get("gosu_version") == "1.20"
            and proof.get("go_version") == "go1.27.4" and proof.get("moby_sys_user_version") == "v0.4.1"
            and proof.get("binary_sha256") == "sha256:" + plan["production_security"]["gosu"]["binary_sha256"]
            and SHA.fullmatch(proof.get("binary_sha256") or "") and proof.get("privilege_drop_verified") is True
            and proof.get("tested_platform_digest") == database["platform_digest"]
            and utc(database["published_utc"]) <= utc(proof["tested_utc"]) <= utc(review["reviewed_utc"]),
            "Published PostgreSQL must carry the verified production gosu fix")
    scan = evidence(evidence_root / "postgres-scan.json", review["images"]["lms-db"]["sanitized_scan_sha256"])
    require(not any(row["id"] == "CVE-2025-68121" for row in scan["findings"]),
            "PostgreSQL scanner still reports the staging-only gosu finding")

    frontend = services["frontend"]
    frontend_audit = evidence(evidence_root / "frontend-bundle-audit.json", lock["frontend_bundle_audit"]["evidence_sha256"])
    bind_image(frontend_audit, frontend)
    require(frontend_audit.get("schema") == "g11-published-frontend-bundle-audit-v1"
            and frontend_audit.get("runtime_sha") == frontend["runtime_sha"]
            and frontend_audit.get("runtime_tree") == frontend["runtime_tree"]
            and frontend_audit.get("tested_platform_digest") == frontend["platform_digest"]
            and frontend_audit.get("bundle_origin") == origin
            and frontend_audit.get("complete_runtime_dependency_audit") is True,
            "Published frontend needs exact bundle and runtime dependency audit evidence")
    audit_time = utc(frontend_audit["audited_utc"])
    require(utc(frontend["published_utc"]) <= audit_time <= utc(review["reviewed_utc"])
            and datetime.now(timezone.utc) - audit_time <= MAX_SECURITY_EVIDENCE_AGE,
            "Frontend bundle audit evidence is stale or out of sequence")
    reported = {row["id"] for row in frontend_audit["findings"]}
    source_required = FRONTEND_TRACKED | reported
    dispositions = frontend_audit["dispositions"]
    require(set(dispositions) == source_required
            and all(record["status"] in {"fixed", "not_affected"} and record.get("review_record")
                    and record.get("rationale") and SHA.fullmatch(record.get("evidence_sha256") or "")
                    and (key not in reported or record["status"] != "fixed")
                    for key, record in dispositions.items()),
            "Frontend dependency advisory decisions are incomplete")
    if checkout is not None:
        check_checkout(checkout, lock)
    return lock
