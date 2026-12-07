"""Render and verify the image-only production Compose model without printing secrets."""
import argparse
import json
from pathlib import Path
import re
import subprocess

from benchmark.release_lock import DERIVATIVES, read_approved_lock

APPLICATIONS = {
    "central-identity": "c5dbab486f9fc89534c4d7b93366eaccba7b5143",
    "lms-instance": "3a20b18aff083af06aa98ccb29e45f6e49ba7e26",
    "frontend": "1af9ac5797458e9c99709a1b39983d80d4a2d94e",
}
LIMITS_MIB = {"central-identity":(576,704),"lms-instance":(896,1088),
              "central-identity-db":(384,384),"lms-db":(384,384),"frontend":(96,96),"edge":(96,96)}


def output(argv):
    process = subprocess.run(argv, capture_output=True, check=False, timeout=90)
    if process.returncode:
        raise ValueError(f"{argv[1]} failed with exit {process.returncode}")
    return json.loads(process.stdout)


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def require_approved_checkout(lms, deploy, lock):
    require(deploy == lms.resolve() / "deploy" / "dep2", "Release checker must run from the approved LMS checkout")
    command = ["git", "-C", str(lms)]
    def git_output(*args):
        return subprocess.run([*command, *args], check=True, capture_output=True,
                              text=True, timeout=15).stdout.strip()
    head, tree = git_output("rev-parse", "HEAD", "HEAD^{tree}").splitlines()
    require((head, tree) == (lock["deployment_sha"], lock["deployment_tree"]),
            "Incorrect deployment checkout or tree for the approved lock")
    require(not git_output("status", "--porcelain=v1", "--untracked-files=no", "--ignore-submodules=none"),
            "Tracked deployment checkout contains unapproved changes")
    workflow_blob = git_output("rev-parse", "HEAD:.github/workflows/release-image.yml")
    require(workflow_blob == lock["services"]["lms-instance"]["workflow_git_blob"],
            "LMS workflow file differs from the approved publishing provenance")
    for service, package in DERIVATIVES.items():
        row = lock["services"][service]
        if row["reference"].rpartition("@")[0] == package:
            blob = git_output("rev-parse", "HEAD:.github/workflows/release-runtime-images.yml")
            require(blob == row["workflow_git_blob"], f"Derivative workflow file differs for {service}")


def check(args, *, admitted_lock=None):
    deploy = Path(__file__).resolve().parent
    require(bool(args.release_lock) == bool(args.approval_sha256), "Supply both release lock and owner approval hash")
    require(admitted_lock is None or (not args.release_lock and admitted_lock.get("schema") == "g11-production-release-v4"),
            "Production verification requires the separately admitted production lock")
    lock = read_approved_lock(args.release_lock, args.approval_sha256) if args.release_lock else admitted_lock
    if lock:
        require_approved_checkout(args.lms, deploy, lock)
    revisions = {name: lock["services"][name]["runtime_sha"] for name in APPLICATIONS} if lock else APPLICATIONS
    cmd = ["docker", "compose", "--project-directory", str(args.lms), "-p", args.project,
           "--env-file", str(args.runtime), "--env-file", str(args.images),
           "--env-file", str(deploy/"budget-4.env"), "-f", str(args.lms/"docker-compose.yml")]
    for overlay in ("compose.prebuilt.yml","compose.low-memory.yml","compose.https.yml"):
        cmd.extend(["-f",str(deploy/overlay)])
    config=output([*cmd,"config","--format","json"])
    names = {*APPLICATIONS,"central-identity-db","lms-db","edge"}
    require(set(config["services"])==names, "unexpected service topology")
    require(config["name"]==args.project, "unexpected Compose project")
    require(all(v["name"].startswith(args.project+"_") and not v.get("external")
                for v in config["volumes"].values()) and len(config["volumes"])==5,
            "expected five independent persistent volumes")
    environments = {k:v.get("environment",{}) for k,v in config["services"].items()}
    origin=environments["lms-instance"]["LMS_ALLOWED_ORIGINS"]
    require(re.fullmatch(r"https://[a-z0-9.-]+",origin), "canonical HTTPS origin required")
    require(environments["central-identity"]["JWT_ISSUER"]==origin+"/identity"
            and environments["lms-instance"]["CENTRAL_IDENTITY_ISSUER_URI"]==origin+"/identity"
            and environments["central-identity"]["APP_RESET_PASSWORD_BASE_URL"]==origin+"/reset-password",
            "issuer, origin or reset URL mismatch")
    if lock:
        require(origin == lock["origin"], "Rendered origin differs from the approved lock")
    frontend=config["services"]["frontend"]
    edge=config["services"]["edge"]
    gateway_ip=frontend["networks"]["backend"]["ipv4_address"]
    edge_ip=edge["networks"]["backend"]["ipv4_address"]
    require(gateway_ip!=edge_ip and environments["central-identity"]["RECOVERY_TRUSTED_PROXIES"]==gateway_ip+"/32",
            "recovery proxy trust is not limited to the frontend")
    deploy_info={}
    for service,item in config["services"].items():
        image=item["image"]
        locked_image = lock["services"][service] if lock else None
        if locked_image:
            require(image == locked_image["reference"], f"{service} differs from the approved image reference")
        if locked_image:
            repository = locked_image["reference"].rpartition("@")[0]
        elif service in APPLICATIONS:
            repository = "ghcr.io/henpham1412/co3103-g11-"+service
        elif service=="edge":
            repository = "docker.io/nginx/nginx-unprivileged" if lock else "docker.io/nginxinc/nginx-unprivileged"
        else:
            repository = "docker.io/library/postgres"
        require(re.fullmatch(re.escape(repository)+r"@sha256:[a-f0-9]{64}",image),
                f"{service} requires a registry digest in its expected repository")
        require("build" not in item and item["platform"]=="linux/amd64",f"{service} image-only amd64 contract")
        limits = tuple(int(item.get(key,0)) for key in ("mem_limit","memswap_limit"))
        require(item.get("cpuset")=="0-1" and limits==tuple(mib*1024**2 for mib in LIMITS_MIB[service]),
                f"{service} missing reviewed CPU or memory settings")
        require(item["logging"]["options"]=={"max-file":"3","max-size":"10m"} and item.get("healthcheck"),
                f"{service} logging or readiness absent")
        ports=item.get("ports",[])
        require((service=="edge" and len(ports)==1 and str(ports[0]["published"])=="443" and ports[0]["target"]==8443)
                or (service!="edge" and not ports), f"{service} port exposure mismatch")
        if args.inspect_pulled:
            metadata=output(["docker","image","inspect",image])[0]
            require((metadata["Os"],metadata["Architecture"])==("linux","amd64"),f"{service} image platform mismatch")
            if locked_image:
                if metadata["Id"] != locked_image["config_digest"]:
                    require(metadata["Id"] == locked_image["index_digest"] and
                            (metadata.get("Descriptor") or {}).get("digest") == locked_image["index_digest"],
                            f"{service} pulled image index mismatch")
                    amd64 = output(["docker", "image", "inspect", "--platform", "linux/amd64", image])[0]
                    require(amd64["Id"] == locked_image["platform_digest"] and
                            (amd64.get("Descriptor") or {}).get("digest") == locked_image["platform_digest"],
                            f"{service} pulled amd64 manifest mismatch")
            labels=metadata["Config"].get("Labels") or {}
            if service in APPLICATIONS:
                expected=f"https://github.com/henpham1412/co3103-g11-{service}"
                require(labels.get("org.opencontainers.image.revision")==revisions[service]
                        and labels.get("org.opencontainers.image.source")==expected,
                        f"{service} runtime revision or repository label mismatch")
            if service=="frontend":
                require(labels.get("io.co3103.frontend.public-origin")==origin
                        and labels.get("io.co3103.frontend.client-id")=="g11-lms",
                        "frontend digest was built for a different origin or client")
        deploy_info[service]={"image":image,"memory_bytes":limits[0],"memory_plus_swap_bytes":limits[1]}
    return {"project":args.project,"origin":origin,"services":deploy_info,
            "inspected_pulled_images":args.inspect_pulled,"release_sources":revisions,
            "security_lock_verified": lock is not None}


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--lms",type=Path,required=True)
    parser.add_argument("--runtime",type=Path,required=True,help="Owner-only deployment.env")
    parser.add_argument("--images",type=Path,required=True)
    parser.add_argument("--project",required=True)
    parser.add_argument("--release-lock", type=Path)
    parser.add_argument("--approval-sha256")
    parser.add_argument("--inspect-pulled",action="store_true")
    args=parser.parse_args()
    if not re.fullmatch(r"(?:g11-[a-z0-9-]+|dep2-bench-[a-z0-9-]+)",args.project):
        parser.error("Choose an independent g11-* or dep2-bench-* project")
    print(json.dumps(check(args),indent=2))
