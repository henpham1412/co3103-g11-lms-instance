#!/usr/bin/env bash
# Creates .env.docker and secrets/ (idempotent: never overwrites existing values).
set -euo pipefail
export MSYS_NO_PATHCONV=1
cd "$(dirname "$0")/.."
rand() { openssl rand -hex 24; }
mkdir -p secrets
if [ ! -f .env.docker ]; then
  # Strip any stray CR bytes so .env.docker is always LF even if the template had CRLF.
  tr -d '\r' < .env.docker.example | sed -e "s/^CI_DB_PASSWORD=.*/CI_DB_PASSWORD=$(rand)/" \
      -e "s/^LMS_DB_PASSWORD=.*/LMS_DB_PASSWORD=$(rand)/" > .env.docker
  echo "created .env.docker"
fi
if [ ! -f secrets/jwt-private.pem ]; then
  openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 -out secrets/jwt-private.pem 2>/dev/null
  openssl pkey -in secrets/jwt-private.pem -pubout -out secrets/jwt-public.pem
  echo "created JWT key pair"
fi
if [ ! -f secrets/recovery-token.key ]; then
  openssl rand -base64 32 | tr -d '\r\n' > secrets/recovery-token.key
  echo "created recovery token key"
fi
# Files are 0644 so the non-root container user (UID 10001) can read bind-mounted secrets;
# the 0700 directory restricts host access on POSIX systems (harmless no-op on Windows NTFS).
chmod 700 secrets 2>/dev/null || true
chmod 644 secrets/* 2>/dev/null || true
chmod 600 .env.docker 2>/dev/null || true
echo "Back up secrets/ together with the database volumes; losing it invalidates tokens and recovery links."
