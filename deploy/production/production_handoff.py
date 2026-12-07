"""Owner-approved production receipt and immutable image selection."""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urlsplit

OWNER = "henpham1412"
REPOSITORY = OWNER + "/co3103-g11-lms-instance"
STAGING_ORIGIN = "https://staging.g11lms.app"
STAGING_FRONTEND = "sha256:3d2c841733a09e27e18183b733d82c97d55c2eb9b9d1078a8d4cdf385a30b7ac"
STAGING_POSTGRES = "sha256:89327ec099bd510571c0aade07850b82a717f1d0a306ef1cd334df36dc107f78"
BINDINGS = {
    "central-identity": ("DEP1_CI_IMAGE", "co3103-g11-central-identity"),
    "lms-instance": ("DEP1_LMS_IMAGE", "co3103-g11-lms-instance"),
    "frontend": ("DEP1_FRONTEND_IMAGE", "co3103-g11-frontend"),
    "edge": ("DEP2_EDGE_IMAGE", "co3103-g11-lms-instance-edge"),
    "central-identity-db": ("DEP1_CI_DB_IMAGE", "co3103-g11-lms-instance-postgres"),
    "lms-db": ("DEP1_LMS_DB_IMAGE", "co3103-g11-lms-instance-postgres"),
}

def require(condition, reason):
    if not condition:
        raise ValueError(reason)

def valid(text,pattern):
    return isinstance(text,str) and re.fullmatch(pattern,text) is not None

def sha256(data):
    return hashlib.sha256(data).hexdigest()

def production_origin(value):
    require(isinstance(value,str),"An approved production HTTPS origin is required")
    u=urlsplit(value)
    host=u.hostname or ""
    label=r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    require(u.scheme=="https" and value=="https://"+host and valid(host,rf"{label}(?:\.{label})+") and
            value!=STAGING_ORIGIN,"Expected a distinct, canonical owner-approved HTTPS production hostname")
    return value

def workflow_inputs(env):
    require(env["GITHUB_REPOSITORY"]==REPOSITORY and env["GITHUB_REF"]=="refs/heads/main",
            "Production handoff is restricted to the LMS main branch")
    require(env["GITHUB_ACTOR"]==OWNER and env["GITHUB_TRIGGERING_ACTOR"]==OWNER,
            "Only the designated owner can start the production handoff")
    req={"version":env["RELEASE_VERSION"],"origin":production_origin(env["RELEASE_ORIGIN"]),
         "deployment_sha":env["RELEASE_SOURCE_SHA"],"record_sha256":env["RELEASE_RECORD_SHA256"],
         "native_evidence_sha256":env["RELEASE_NATIVE_SHA256"]}
    require(valid(req["version"],r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][A-Za-z0-9.-]+)?"),"Record the exact release version")
    require(valid(req["deployment_sha"],r"[a-f0-9]{40}") and req["deployment_sha"]==env["GITHUB_SHA"],
            "Reviewed deployment SHA does not match this main checkout")
    for key in ("record_sha256","native_evidence_sha256"):
        require(valid(req[key],r"[a-f0-9]{64}"),"Supply the exact approved "+key)
    return req

def verify_production_environment(env):
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"dep2"))
    from check_release_environment import read_json, validate_environment
    require(env["GITHUB_API_URL"]=="https://api.github.com","Use the approved GitHub environment API")
    url=f"https://api.github.com/repos/{REPOSITORY}/environments/production"
    metadata=read_json(url)
    require(metadata.get("name")=="production","The protected production environment must already exist")
    try:
        validate_environment(metadata,read_json(url+"/deployment-branch-policies?per_page=100"))
    except ValueError as exc:
        raise ValueError(str(exc).replace("ghcr-release","production")) from exc

def load_bound(path,digest,label):
    raw=path.read_bytes()
    require(valid(digest,r"[a-f0-9]{64}") and sha256(raw)==digest,f"{label} does not match the separately approved digest")
    return json.loads(raw)

def render(manifest_path,receipt_path,owner_manifest_sha,owner_receipt_sha,now):
    plan=load_bound(manifest_path,owner_manifest_sha,"Production record")
    receipt=load_bound(receipt_path,owner_receipt_sha,"Protected Actions receipt")
    require(plan["schema"]=="g11-production-handoff-v1" and plan["scope"]=="production","An admitted production record is required")
    origin=production_origin(plan["origin"])
    native=plan["native"]
    security=plan["production_security"]
    source=plan["deployment"]
    require(receipt["schema"]=="g11-production-approval-receipt-v1" and receipt["environment"]=="production" and
            receipt["repository"]==REPOSITORY and receipt["actor"]==OWNER,"Invalid production approval receipt")
    require(receipt["record_sha256"]==owner_manifest_sha and receipt["version"]==plan["version"] and
            receipt["origin"]==origin and receipt["deployment_sha"]==source["commit"] and
            receipt["native_evidence_sha256"]==native["evidence_sha256"],"Approval receipt binds a different release")
    require(native["verdict"]=="release_gate_pass" and valid(native["evidence_sha256"],r"[a-f0-9]{64}") and
            valid(native["production_impact_review"],r"[A-Za-z0-9_.-]{5,120}"),
            "Passing reviewed native evidence and production impact review are required")
    require(security["verdict"]=="passed" and security["scope"]=="production" and security["exceptions"]==[] and
            valid(security["independent_review_id"],r"[A-Za-z0-9_.-]{5,120}") and
            valid(security["evidence_sha256"],r"[a-f0-9]{64}"),"Production security admission without exceptions is required")
    reviewed=datetime.fromisoformat(security["reviewed_utc"])
    earliest=datetime.fromisoformat(security["earliest_evidence_expiry_utc"])
    require(reviewed.tzinfo is not None and earliest.tzinfo is not None and
            reviewed<=now<earliest<=reviewed+timedelta(hours=168),"Production evidence timestamps are missing or stale")
    require(valid(source["commit"],r"[a-f0-9]{40}") and valid(source["tree"],r"[a-f0-9]{40}"),
            "Exact production source and tree are required")
    images=plan["images"]
    require(set(images)==set(BINDINGS),"Expected exactly six service bindings")
    lines=[]
    for service,(variable,package) in BINDINGS.items():
        value=images[service]
        require(valid(value,rf"ghcr\.io/{OWNER}/{package}@sha256:[a-f0-9]{{64}}"),"Expected an immutable package: "+service)
        lines.append(f"{variable}={value}\n")
    require(images["central-identity-db"]==images["lms-db"] and not images["lms-db"].endswith("@"+STAGING_POSTGRES) and
            not images["frontend"].endswith("@"+STAGING_FRONTEND),"Production-specific PostgreSQL and frontend artifacts are required")
    gosu=security["gosu"]
    require(gosu["status"]=="fixed" and gosu["image_reference"]==images["lms-db"] and
            valid(gosu["binary_sha256"],r"[a-f0-9]{64}"),"The exact PostgreSQL gosu remediation was not verified")
    require(plan["frontend_build_origin"]==origin and plan["oauth_redirect"]==origin+"/",
            "Production frontend and OAuth redirect differ from the approved origin")
    return "".join(lines)

def main(argv=None):
    parser=argparse.ArgumentParser()
    mode=parser.add_subparsers(dest="mode",required=True)
    mode.add_parser("verify-policy")
    rec=mode.add_parser("receipt")
    rec.add_argument("output",type=Path)
    release=mode.add_parser("render")
    release.add_argument("manifest",type=Path)
    release.add_argument("receipt",type=Path)
    release.add_argument("output",type=Path)
    release.add_argument("--owner-manifest-sha256",required=True)
    release.add_argument("--owner-receipt-sha256",required=True)
    release.add_argument("--production-lock",type=Path,required=True)
    release.add_argument("--owner-production-lock-sha256",required=True)
    release.add_argument("--checkout",type=Path,required=True)
    args=parser.parse_args(argv)
    if args.mode in ("verify-policy","receipt"):
        inputs=workflow_inputs(os.environ)
        verify_production_environment(os.environ)
        if args.mode=="verify-policy":
            return 0
        inputs.update(schema="g11-production-approval-receipt-v1",environment="production",repository=REPOSITORY,
                      actor=OWNER,run_id=os.environ["GITHUB_RUN_ID"],run_attempt=os.environ["GITHUB_RUN_ATTEMPT"])
        result=json.dumps(inputs,indent=2,sort_keys=True)+"\n"
    else:
        result=render(args.manifest,args.receipt,args.owner_manifest_sha256,args.owner_receipt_sha256,datetime.now(timezone.utc))
        from production_admission import check_production_lock
        plan=load_bound(args.manifest,args.owner_manifest_sha256,"Production record")
        check_production_lock(args.production_lock,args.owner_production_lock_sha256,plan,args.checkout)
    with args.output.open("x",encoding="utf-8",newline="\n") as stream:
        stream.write(result)
    return 0

if __name__=="__main__":
    try:
        raise SystemExit(main())
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as error:
        print(f"Handoff blocked: {error}",file=sys.stderr)
        raise SystemExit(1) from None
