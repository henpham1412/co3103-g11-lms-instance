"""Verify independent registry and security evidence for an owner-approved release."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
import re

SHA = re.compile(r"sha256:[0-9a-f]{64}")
TRACKED_MEDIA = "CVE-2026-40962::ffprobe-runtime"
TRACKED_GOSU = "CVE-2026-39824::golang.org/x/sys"
IDENTITY = ("reference", "index_digest", "platform_digest", "config_digest")
SEVERITIES = {"UNKNOWN", "LOW", "MEDIUM", "HIGH", "CRITICAL"}
# A weekly review window limits the age of vulnerability intelligence at admission.
MAX_SECURITY_EVIDENCE_AGE = timedelta(days=7)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def utc(text):
    require(isinstance(text, str) and text.endswith("Z"), "Release timestamps must be UTC")
    return datetime.fromisoformat(text[:-1] + "+00:00")


def evidence(path, expected):
    require(isinstance(expected, str) and SHA.fullmatch(expected), "Missing release evidence SHA-256")
    raw = path.read_bytes()
    require("sha256:" + hashlib.sha256(raw).hexdigest() == expected, f"Release evidence hash mismatch for {path.name}")
    return json.loads(raw)


def bind_image(report, row):
    require(all(report.get(field) == row[field] for field in IDENTITY), "Evidence is for a different OCI artifact")


def validate_workflow(root, role, row, workflow_file):
    proof = evidence(root / f"{role}-workflow.json", row.get("workflow_evidence_sha256"))
    bind_image(proof, row)
    fields = ("run_id", "run_url", "runtime_sha", "runtime_tree", "workflow_sha", "workflow_git_blob", "published_utc")
    require(all(proof.get(field) == row[field] for field in fields)
            and proof.get("workflow_path") == workflow_file
            and proof.get("run_conclusion") == "success" and proof.get("ref") == "refs/heads/main"
            and proof.get("event") == "workflow_dispatch", "Bad publishing workflow evidence")
    return utc(row["published_utc"])


def finding_key(finding):
    identifier, package = finding["id"], finding["package"]
    require(isinstance(identifier,str) and identifier and isinstance(package,str) and package
            and "::" not in identifier and "::" not in package, "Invalid scanner finding identity")
    return f"{identifier}::{package}"


def validate_security(root, role, row, review, decision, published_at):
    report = evidence(root / f"{role}-scan.json", decision.get("sanitized_scan_sha256"))
    bind_image(report, row)
    require(report.get("schema") == "g11-registry-scan-v1" and report.get("source") == "published-registry"
            and report.get("scanner_version") and SHA.fullmatch(report.get("scanner_db_sha256") or "")
            and report.get("complete_vulnerability_scan") is True and report.get("complete_secret_scan") is True
            and report.get("secret_findings") == [], "Published OCI scan is incomplete or a secret finding remains")
    verified, scanned, reviewed = (utc(value) for value in (report["verified_registry_utc"], report["scanned_utc"], review["reviewed_utc"]))
    now = datetime.now(timezone.utc)
    require((published_at is None or published_at <= verified) and verified <= scanned <= reviewed <= now,
            "Registry scan freshness does not match publication and independent review")
    for label, timestamp in (("Security review", reviewed), ("Registry scan", scanned),
                             ("Registry verification", verified)):
        require(now - timestamp <= MAX_SECURITY_EVIDENCE_AGE,
                f"{label} exceeds the {MAX_SECURITY_EVIDENCE_AGE.days}-day evidence age limit for {role}")
    findings = {}
    required = set()
    for finding in report["findings"]:
        key = finding_key(finding)
        require(key not in findings and finding["severity"] in SEVERITIES
                and type(finding.get("actionable")) is bool, "Duplicate or invalid scanner finding")
        findings[key] = finding
        if finding["actionable"] or finding["severity"] in {"CRITICAL", "HIGH"}:
            required.add(key)
    if role == "lms-instance":
        required.add(TRACKED_MEDIA)
        probe = report.get("runtime_components", {}).get("ffprobe", {})
        require(probe.get("path") == "/opt/lms-ffprobe/bin/ffprobe" and probe.get("version")
                and SHA.fullmatch(probe.get("binary_sha256") or "")
                and SHA.fullmatch(probe.get("source_sha256") or "")
                and probe.get("tested_platform_digest") == row["platform_digest"],
                "Missing exact LMS ffprobe provenance or runtime validation")
    if role == "postgres":
        required.add(TRACKED_GOSU)

    records = decision["findings"]
    require(required.issubset(records), "Missing disposition for a tracked or actionable finding")
    for key, record in records.items():
        require(key in findings or key in required, "Security decision uses an unrecognized finding key")
        require(record.get("review_record") and SHA.fullmatch(record.get("evidence_sha256") or "")
                and record.get("rationale"), f"Finding {key} needs traceable independent review")
        status = record.get("status")
        if status == "fixed":
            ref = key.split("::",1)[0]
            require(key not in findings and (key != TRACKED_MEDIA or not any(name.startswith(ref+"::") for name in findings)),
                    f"Finding {key} still appears in the published image scan")
        elif status == "not_affected":
            require(key != TRACKED_MEDIA and record.get("applicability_reviewed") is True,
                    f"Finding {key} requires remediation or reviewed applicability")
        elif status == "approved_exception":
            require(key != TRACKED_MEDIA and record.get("approval_id") and record.get("scope_reference") == row["reference"]
                    and utc(record["expires_utc"]) > now, f"Finding {key} has no current scoped owner exception")
        else:
            raise ValueError(f"Unresolved security finding {key}")
