"""Prepare fresh synthetic fixtures only in a verified disposable Compose project."""
import argparse
import contextlib
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import time
from urllib.parse import urlsplit

from driver import Client, canonical_digest, machine_marker, pdf

ORDER = ("student1", "tutor1", "student3", "admin1", "student5", "student2",
         "tutor2", "student4", "student6", "student7")


def compose_run(command, *extra):
    proc = subprocess.run([*command, *extra], capture_output=True, check=False, timeout=45)
    if proc.returncode:
        raise RuntimeError(f"Compose {extra[0]} failed with exit {proc.returncode}")
    return proc.stdout


def seed_module(args):
    script = args.lms / "scripts" / "seed-demo.py"
    spec = importlib.util.spec_from_file_location("accepted_seed", script)
    seed = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(seed)
    compose = ["docker", "compose", "-p", args.project, "--project-directory", str(args.lms)]
    for path in args.env_file:
        compose.extend(["--env-file", str(path)])
    for path in args.compose_file or (args.lms / "docker-compose.yml",):
        compose.extend(["-f", str(path)])
    if not re.fullmatch(r"dep2-bench-[a-z0-9][a-z0-9-]{3,48}", args.project):
        raise ValueError("Fixture operations require a new dep2-bench-* project")
    config = json.loads(compose_run(compose, "config", "--format", "json"))
    if (config["name"] != args.project or not config["volumes"] or
            any(not v["name"].startswith(args.project+"_") or v.get("external")
                for v in config["volumes"].values())):
        raise ValueError("Disposable project and volume isolation failed")
    raw = config["services"]["central-identity"]["environment"]
    issuer = raw["JWT_ISSUER"]
    url = urlsplit(args.origin)
    local = url.scheme == "http" and url.hostname == "127.0.0.1" and 38000 <= (url.port or 0) < 39000
    if issuer != args.origin+"/identity" or not (local or url.scheme == "https"):
        raise ValueError("Fixture origin must equal the validated stack's public issuer origin")
    if any(config["services"][name].get("ports") for name in
           ("central-identity", "lms-instance", "central-identity-db", "lms-db")):
        raise ValueError("Database and application ports must stay private")
    seed.ENV_FILE = str(args.env_file[0])
    seed.COMPOSE = compose
    seed.ORIGIN = args.origin
    seed.CI = args.origin+"/identity/api/v1"
    seed.LMS = args.origin+"/lms/api/v1"
    seed.CLIENT_ID = "g11-lms"
    seed.REDIRECT = args.origin+"/"
    seed.PASSWORD = "D2!" + secrets.token_hex(16)
    seed.USERS = [("admin1", "DEP2 administrator", "ADMINISTRATOR", "ACTIVE")]
    seed.USERS += [(f"tutor{i}", f"DEP2 tutor {i}", "TUTOR", "ACTIVE") for i in (1, 2)]
    seed.USERS += [(f"student{i}", f"DEP2 student {i}", "STUDENT", "ACTIVE") for i in range(1, 8)]
    seed.deployment_config = config
    return seed


def prepare(seed, args):
    if (seed.psql("central-identity-db", "SELECT count(*) FROM users;") != "0"
            or seed.psql("lms-db", "SELECT count(*) FROM lms_user_access;") != "0"
            or seed.psql("lms-db", "SELECT count(*) FROM class;") != "0"):
        raise ValueError("Fixture preparation requires empty application tables")
    ids = seed.provision()
    accounts = {name: {"name": name, "id": ids[name], "email": seed.email(name), "role": role}
                for name, _, role, _ in seed.USERS}
    for n in range(1, 8):
        accounts[f"student{n}"]["tutor"] = "tutor1" if n % 2 else "tutor2"
    tokens = {key: seed.login(key)[0] for key in accounts if key != "admin1"}
    artifact = pdf(args.download_kib)
    classes = {}
    for index in (1, 2):
        tutor = f"tutor{index}"
        token = tokens[tutor]
        cid = seed.ensure_class(token, f"DEP2-{index}", title=f"DEP2 core class {index}",
                                description="Synthetic launch benchmark", max_capacity=40,
                                enrollment_policy="OPEN")
        ch = seed.ensure_chapter(token, cid, f"DEP2 chapter {index}", 1)
        lesson = seed.ensure_lesson(token, cid, ch, f"DEP2 lesson {index}", 1)
        for account in accounts.values():
            if account.get("tutor") == tutor:
                if seed.join(tokens[account["name"]], cid, "OPEN") not in (200, 201):
                    raise RuntimeError("synthetic enrollment failed")
        for item in range(args.background_classes // 2):
            spare = seed.ensure_class(token, f"DEP2-B{index}-{item}", title=f"DEP2 extra class {item}",
                                      description="Synthetic reporting background", max_capacity=40,
                                      enrollment_policy="OPEN")
            chapter = seed.ensure_chapter(token, spare, "Context chapter", 1)
            seed.ensure_lesson(token, spare, chapter, "Context lesson", 1)
            for account in accounts.values():
                if account.get("tutor") == tutor:
                    if seed.join(tokens[account["name"]], spare, "OPEN") not in (200, 201):
                        raise RuntimeError("background enrollment failed")
        slots = []
        attachment_path = None
        for n in range(args.slots):
            aid = seed.ensure_quiz(token, cid, lesson, f"DEP2 quiz {n}", 2*n+1,
                                   [seed.mcq(1, "2+2?", ["3", "4"], [1])], True)
            quiz = seed.quiz_id(token, aid)
            _, activity = seed.http("POST", f"{seed.LMS}/lessons/{lesson}/activities", token, body={
                "activity_type": "ASSIGNMENT", "title": f"DEP2 assignment {n}", "description": "Synthetic PDF",
                "sequence_order": 2*n+2, "status": "PUBLISHED", "assignment": {
                    "opening_time": None, "deadline": seed.future(), "allow_late": True,
                    "allowed_file_types": ["pdf"], "max_file_size_mb": 10,
                },
            })
            _, assignment = seed.http("GET", f"{seed.LMS}/activities/{activity['activity_id']}/assignment", token)
            assignment_id = assignment["assignment_id"]
            if n == 0:
                body, content_type = seed.multipart([("file", "fixture.pdf", "application/pdf", artifact)])
                _, response = seed.http("POST", f"{seed.LMS}/assignments/{assignment_id}/attachments", token,
                                        raw=body, ctype=content_type)
                attachment_path = f"/assignments/{assignment_id}/attachments/{response['attachments'][0]['attachment_id']}/file"
            slots.append({"activity": aid, "quiz": quiz, "assignment": assignment_id})
        classes[tutor] = {"class": cid, "slots": slots, "download": attachment_path}
    client = Client(args.origin)
    try:
        jwks = client.request("check", "jwks", "/identity/.well-known/jwks.json")
    finally:
        client.connection.close()
    return {"origin": args.origin, "client_id": seed.CLIENT_ID, "redirect": seed.REDIRECT,
            "password": seed.PASSWORD, "accounts": [accounts[key] for key in ORDER], "classes": classes,
            "jwks_sha256": canonical_digest(jwks), "pdf_sha256": hashlib.sha256(artifact).hexdigest(),
            "upload_kib": args.upload_kib, "download_bytes": len(artifact)}


def account_snapshot(seed, fixture):
    rows = json.loads(seed.psql("central-identity-db", """
SELECT json_build_object(
  'accounts', count(*),
  'active', count(*) FILTER (WHERE status='ACTIVE'),
  'pending_lockouts', count(*) FILTER (WHERE locked_until IS NOT NULL),
  'failed_attempts_total', coalesce(sum(failed_login_attempts),0))
FROM users;"""))
    user_count = len(fixture["accounts"])
    if rows != {"accounts": user_count, "active": user_count, "pending_lockouts": 0,
                "failed_attempts_total": 0}:
        raise RuntimeError("synthetic accounts failed post-contention state assertions")
    return rows


def docker_json(*args):
    proc = subprocess.run(["docker", *args], capture_output=True, check=True, timeout=20,
                          env={**os.environ, "MSYS_NO_PATHCONV": "1"})
    return json.loads(proc.stdout)


def provenance(seed, args, fixture):
    """Bind the freshly seeded fixture to its running containers and immutable refs."""
    ids = compose_run(seed.COMPOSE, "ps", "-q").decode().split()
    template = '{{.Id}}|{{index .Config.Labels "com.docker.compose.service"}}|{{.Image}}|{{.Config.Image}}'
    result = subprocess.run(["docker", "inspect", "--format", template, *ids], capture_output=True,
                            check=True, timeout=20)
    images = {}
    for line in result.stdout.decode().splitlines():
        container = dict(zip(("id", "name", "local_image_id", "ref"), line.split("|"), strict=True))
        if not re.fullmatch(r"[^\s]+@sha256:[a-f0-9]{64}", container["ref"]):
            raise ValueError("Native image provenance requires a digest-bound running container")
        descriptor = docker_json("image", "inspect", container["ref"])[0]
        if descriptor["Id"] != container["local_image_id"] or container["ref"] not in (descriptor["RepoDigests"] or []):
            # Docker may normalize docker.io/library/ to its familiar repository name.
            matching = [ref for ref in (descriptor.get("RepoDigests") or [])
                        if ref.removeprefix("docker.io/").removeprefix("library/")
                        == container["ref"].removeprefix("docker.io/").removeprefix("library/")]
            if descriptor["Id"] != container["local_image_id"] or not matching:
                raise ValueError("Running image ID and pulled digest metadata disagree")
        labels = descriptor["Config"].get("Labels") or {}
        images[container["name"]] = {
            "container_id": container["id"], "local_image_id": container["local_image_id"],
            "ref": container["ref"], "platform": descriptor["Os"]+"/"+descriptor["Architecture"],
            "running_platform_manifest": (docker_json("inspect", container["id"])[0]
                                          .get("ImageManifestDescriptor") or {}).get("digest"),
            "source": labels.get("org.opencontainers.image.source"),
            "revision": labels.get("org.opencontainers.image.revision"),
            "frontend_origin": labels.get("io.co3103.frontend.public-origin"),
            "frontend_client": labels.get("io.co3103.frontend.client-id"),
        }
    volumes = [volume["name"] for volume in seed.deployment_config["volumes"].values()]
    volumes = docker_json("volume", "inspect", *volumes)
    return {
        "project": args.project, "origin": args.origin, "host_marker": machine_marker(),
        "fixture_sha256": canonical_digest(fixture), "jwks_sha256": fixture["jwks_sha256"],
        "captured_epoch_s": time.time(), "empty_users_and_classes_before_seed": True,
        "fixture_shape": {"roles": [row["role"] for row in fixture["accounts"]],
                          "slots_per_tutor": args.slots, "background_classes": args.background_classes,
                          "download_bytes": fixture["download_bytes"], "upload_kib": args.upload_kib,
                          "pdf_sha256": fixture["pdf_sha256"]},
        "postgres_server_versions": {
            db: int(compose_run(seed.COMPOSE, "exec", "-T", db, "sh", "-c",
                                'psql -XAt -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SHOW server_version_num"'))
            for db in ("central-identity-db", "lms-db")
        },
        "images": images, "volumes": [{"name": volume["Name"], "created_at": volume["CreatedAt"]}
                                       for volume in sorted(volumes, key=lambda item: item["Name"])],
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("prepare", "account-check"))
    parser.add_argument("--lms", type=Path, required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("--origin", required=True)
    parser.add_argument("--env-file", type=Path, action="append", required=True)
    parser.add_argument("--compose-file", type=Path, action="append")
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--provenance", type=Path, help="Write sanitized native capture during prepare")
    parser.add_argument("--slots", type=int, default=15)
    parser.add_argument("--background-classes", type=int, default=12)
    parser.add_argument("--download-kib", type=int, default=2048)
    parser.add_argument("--upload-kib", type=int, default=256)
    args = parser.parse_args()
    if not (1 <= args.slots <= 24 and 0 <= args.background_classes <= 24
            and args.background_classes % 2 == 0 and 4 <= args.download_kib <= 4096
            and 4 <= args.upload_kib <= 4096):
        parser.error("Fixture size outside benchmark bounds")
    seed = seed_module(args)
    try:
        seed.verify_demo_target(allow_non_local=args.origin.startswith("https://"))
        if args.mode == "account-check":
            fixture = json.loads(args.fixture.read_text(encoding="utf-8"))
            print(json.dumps({"time": time.time(), "fixture_sha256": canonical_digest(fixture),
                              "accounts": account_snapshot(seed, fixture)}))
        else:
            if args.fixture.exists():
                raise ValueError("Choose a new private fixture destination")
            with open(os.devnull, "w") as sink, contextlib.redirect_stdout(sink):
                fixture = prepare(seed, args)
            with os.fdopen(os.open(args.fixture, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600),
                           "w", encoding="utf-8") as output:
                json.dump(fixture, output)
            if args.provenance:
                with args.provenance.open("x", encoding="utf-8") as output:
                    json.dump(provenance(seed, args, fixture), output, indent=2)
            print(f"Prepared {len(fixture['accounts'])} synthetic accounts and {args.slots} slots per class")
    except seed.ApiError:
        raise SystemExit("Accepted seed failed an isolated API/SQL check") from None


if __name__ == "__main__":
    main()
