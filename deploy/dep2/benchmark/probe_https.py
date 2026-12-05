"""Bounded HTTPS and recovery admission acceptance for a disposable native fixture."""
import argparse
import base64
import hashlib
import ipaddress
import json
from pathlib import Path
import re
import secrets
import time

from driver import Client, canonical_digest, machine_marker, validate_target
from fixtures import seed_module


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def write(path, data):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2)


def address_probe(fixture, origin):
    client = Client(origin)
    nonce = secrets.token_hex(8)
    emails = [f"dep2-{nonce}-{index}@demo.lms.test" for index in range(21)]
    try:
        client.request("check", "homepage", "/", accept=lambda _, data: bool(data))
        actor = fixture["accounts"][0]
        session = client.login(fixture, actor, "check")
        claims = session["access_token"].split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(claims+"="*(-len(claims)%4)))
        require(claims["iss"] == origin + "/identity" and fixture["redirect"] == origin + "/",
                "public token issuer and exact redirect do not agree")
        client.token = session["access_token"]
        client.claims(actor)
        client.request("check", "reject_unregistered_redirect", "/identity/api/v1/auth/login", "POST",
                       obj={"email":actor["email"], "password":fixture["password"], "client_id":fixture["client_id"],
                            "redirect_uri":"https://unregistered-redirect.example.test/"}, statuses=(400,))
        started = time.monotonic()
        for index, address in enumerate(emails):
            statuses = (200,) if index < 20 else (429,)
            client.request("check", "recovery_admission", "/identity/api/v1/auth/forgot-password", "POST",
                           obj={"email": address}, statuses=statuses,
                           extra_headers=({"X-Forwarded-For":"192.0.2.57", "X-Real-IP":"192.0.2.57"}
                                          if index % 2 else None),
                           accept=(lambda value, _: value.get("code") == "RECOVERY_RATE_LIMITED")
                                  if index == 20 else None)
            require(time.monotonic() - started < 45, "probe exceeded its recovery observation window")
    finally:
        client.connection.close()
    hashes = [hashlib.sha256(email.encode()).hexdigest() for email in emails]
    return {"fixture_sha256":canonical_digest(fixture), "origin":origin, "probe_time":time.time(),
            "admitted":hashes[:20], "canary_admitted":hashes[1:20:2], "throttled":hashes[20]}


def confirm(seed, fixture, client_result, expected_ip):
    require(client_result["fixture_sha256"] == canonical_digest(fixture)
            and client_result["origin"] == fixture["origin"]
            and 0 <= time.time() - client_result["probe_time"] <= 180,
            "stale or mismatched client attestation")
    admitted = client_result["admitted"]
    canaries = client_result["canary_admitted"]
    throttled = client_result["throttled"]
    require(len(set(admitted)) == len(admitted) == 20 and len(canaries) == 10
            and canaries == admitted[1::2] and throttled not in admitted
            and all(re.fullmatch(r"[a-f0-9]{64}", key) for key in [*admitted, throttled]),
            "invalid bounded admission proof")
    totals = json.loads(seed.psql("central-identity-db", """
        SELECT json_build_object(
            'admitted', count(*) FILTER (WHERE email_hash=ANY(string_to_array(:'admitted', ','))),
            'correct_ip', count(*) FILTER (WHERE email_hash=ANY(string_to_array(:'admitted', ','))
                                             AND client_ip=CAST(:'ip' AS inet)),
            'canaries_correct', count(*) FILTER (WHERE email_hash=ANY(string_to_array(:'canaries', ','))
                                                    AND client_ip=CAST(:'ip' AS inet)),
            'rejected_writes', count(*) FILTER (WHERE email_hash=:'rejected'))
        FROM recovery_admissions
        WHERE email_hash=ANY(string_to_array(:'all', ','));""", {
            "admitted":",".join(admitted), "canaries":",".join(canaries), "rejected":throttled,
            "all":",".join([*admitted, throttled]), "ip":str(expected_ip),
        }))
    require(totals == {"admitted":20,"correct_ip":20,"canaries_correct":10,"rejected_writes":0},
            "observed recovery client address, canary rejection or rate admission did not match")
    return {"fixture_sha256":canonical_digest(fixture), "origin":fixture["origin"], "time":time.time(),
            "host_marker":machine_marker(), "checks": {key:True for key in
                ("valid_certificate","public_origin_and_redirect","real_client_ip",
                 "forged_headers_ignored","recovery_throttled")}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("client", "server"))
    parser.add_argument("--fixture", required=True, type=Path)
    parser.add_argument("--origin", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--lms", type=Path)
    parser.add_argument("--project")
    parser.add_argument("--env-file", action="append", type=Path)
    parser.add_argument("--compose-file", action="append", type=Path)
    parser.add_argument("--handoff", type=Path)
    parser.add_argument("--client-egress-ip", type=ipaddress.ip_address)
    args = parser.parse_args()
    require(args.origin.startswith("https://"), "public HTTPS is required for the native probe")
    fixture = json.loads(args.fixture.read_text(encoding="utf-8"))
    validate_target(args.origin, fixture)
    if args.mode == "client":
        write(args.output, address_probe(fixture, args.origin))
    else:
        require(all((args.lms,args.project,args.env_file,args.handoff,args.client_egress_ip)),
                "server mode needs the disposable project, handoff and independently known egress address")
        seed = seed_module(args)
        seed.verify_demo_target(allow_non_local=True)
        write(args.output, confirm(seed,fixture,json.loads(args.handoff.read_text()),args.client_egress_ip))
