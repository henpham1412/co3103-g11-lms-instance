"""Create new runtime configuration outside the source checkout, without overwriting keys."""
import argparse
import base64
import ipaddress
import os
from pathlib import Path
import re
import secrets
import subprocess

LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"


def validate_host(host):
    if len(host) > 253 or not re.fullmatch(rf"(?:{LABEL}\.)+{LABEL}", host):
        raise ValueError("Use a lowercase DNS hostname")
    return host


def exclusive(path, data, mode):
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode), "wb") as stream:
        stream.write(data)


def initialize(lms_root, runtime, host, subnet):
    validate_host(host)
    network = ipaddress.IPv4Network(subnet)
    if not network.is_private or network.prefixlen != 24:
        raise ValueError("Use an unused private /24 for the deployment")
    if not (lms_root / "docker-compose.yml").is_file() or not runtime.is_absolute():
        raise ValueError("Supply an LMS release root and an absolute runtime path")
    if runtime.resolve().is_relative_to(lms_root.resolve()):
        raise ValueError("Keep runtime secret configuration outside the source checkout")
    secret_dir = lms_root / "secrets"  # The unchanged base Compose resolves its secret files here.
    if runtime.exists() or secret_dir.exists():
        raise FileExistsError("Runtime or Compose keys already exist. Reuse the current deployment files.")
    if not re.fullmatch(r"[/A-Za-z0-9_.-]+", str(runtime)):
        raise ValueError("Use a Linux runtime path without spaces or shell metacharacters")
    origin = "https://" + host
    gateway, edge = (str(network.network_address + n) for n in (10, 11))
    template = Path(__file__).with_name("edge.conf.in").read_text(encoding="utf-8")
    private = subprocess.run(
        ["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048"],
        check=True, capture_output=True,
    ).stdout
    public = subprocess.run(["openssl", "pkey", "-pubout"], input=private, check=True, capture_output=True).stdout
    runtime.mkdir(mode=0o700)
    (runtime / "tls").mkdir(mode=0o700)
    secret_dir.mkdir(mode=0o700)
    env = {
        "PUBLIC_ORIGIN": origin, "APP_RESET_PASSWORD_BASE_URL": origin + "/reset-password",
        "LMS_CLIENT_ID": "g11-lms", "DOCKER_SUBNET": str(network),
        "DEP2_RUNTIME_DIR": str(runtime), "DEP2_GATEWAY_IP": gateway, "DEP2_EDGE_IP": edge,
        "CI_DB_PASSWORD": secrets.token_hex(24), "LMS_DB_PASSWORD": secrets.token_hex(24),
    }
    exclusive(runtime / "deployment.env", "".join(f"{k}={v}\n" for k, v in env.items()).encode(), 0o600)
    exclusive(runtime / "edge.conf", template.replace("@HOST@", host).encode(), 0o644)
    exclusive(runtime / "gateway-realip.conf",
              f"set_real_ip_from {edge}/32;\nreal_ip_header X-Real-IP;\nreal_ip_recursive off;\n".encode(), 0o644)
    # Individual bind mounts must be readable by the fixed non-root container UID.
    # The host directory restricts traversal.
    exclusive(secret_dir / "jwt-private.pem", private, 0o644)
    exclusive(secret_dir / "jwt-public.pem", public, 0o644)
    exclusive(secret_dir / "recovery-token.key", base64.b64encode(secrets.token_bytes(32)), 0o644)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("lms_root", type=Path)
    parser.add_argument("runtime", type=Path)
    parser.add_argument("hostname")
    parser.add_argument("--subnet", default="172.31.246.0/24")
    args = parser.parse_args()
    if os.name != "posix":
        parser.error("Use Linux for host file mode enforcement")
    initialize(args.lms_root.resolve(), args.runtime, args.hostname, args.subnet)
