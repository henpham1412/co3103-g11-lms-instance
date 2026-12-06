# DEP-3A staging deployment runbook

Staging remains on hold until separately authorized. Use the clean LMS checkout recorded in the owner-approved v4 release lock. The `deploy/dep2` directory name is retained for compatibility. Keep the accepted `docker-compose.yml` as the first file. The overlays replace source builds with image references, apply the reviewed 4 GiB profile, and make a dedicated HTTPS proxy the only published service.

## Prepare the v4 release lock

Build the owner-approved `g11-staging-release-v4` lock using the [replacement and derivative release procedure](RELEASE_SECURITY.md). Bind exact published linux/amd64 image references, OCI index, platform manifest and config digests, source revisions and independent security evidence. Use the same approved PostgreSQL 18.7 image digest for both database services (`server_version_num = 180007`) and the approved unprivileged nginx digest. Keep `release-evidence/` next to the lock, the owner's separately recorded SHA-256 available, and `images.env` populated from the exact approved references. Preserve previous release records separately. [Docker build metadata](https://docs.docker.com/reference/cli/docker/buildx/build/)

The frontend must be built after choosing the deployment hostname. The accepted Vite bundle uses relative API paths and an exact static OAuth redirect equal to `https://<hostname>/`. Changing the hostname requires rebuilding the frontend, issuing new TLS material, registering the new redirect and aligning the Identity issuer and LMS origin. Use a different frontend digest for the temporary benchmark hostname if it differs from production. The same backend digest can be used for both.

## Initialize the host

Use an approved amd64 Ubuntu host with cgroup v2, Docker Engine and a Compose version supporting `!reset`. Install prebuilt images. Allocate 4 GiB host swap, use conservative swappiness, and leave the approximately 1,664 MiB outside the six container caps for Ubuntu, Docker and monitoring. Use an encrypted initial 30 GiB gp3 volume and size additional storage from actual data and rollback-retention needs. Restrict inbound HTTPS to the approved audience while validating and administer the host through the approved access path. Keep the Docker socket private.

```bash
# Run only in a separately authorized release window. Set LMS to the clean release checkout.
# RUNTIME is a fresh owner-controlled absolute path. LOCK is the approved v4 JSON path.
# APPROVAL is the independently supplied SHA-256 of that lock, separate from its contents.
set -e
: "${LOCK:?Set the approved v4 release lock path}" "${APPROVAL:?Set the owner-approved lock SHA-256}"
python3 "$LMS/deploy/dep2/init_release.py" "$LMS" "$RUNTIME" "$HOSTNAME_FOR_RELEASE"
# Put the exact approved digest references in $RUNTIME/images.env.
# Install a matching fullchain.pem and privkey.pem under $RUNTIME/tls/.
DEPLOY="$LMS/deploy/dep2"
PROJECT=g11-release
dc() {
  docker compose --project-directory "$LMS" -p "$PROJECT" \
    --env-file "$RUNTIME/deployment.env" --env-file "$RUNTIME/images.env" \
    --env-file "$DEPLOY/budget-4.env" -f "$LMS/docker-compose.yml" \
    -f "$DEPLOY/compose.prebuilt.yml" -f "$DEPLOY/compose.low-memory.yml" -f "$DEPLOY/compose.https.yml" "$@"
}
release_check() {
  python3 "$DEPLOY/check_release.py" --lms "$LMS" --runtime "$RUNTIME/deployment.env" \
    --images "$RUNTIME/images.env" --project "$PROJECT" \
    --release-lock "$LOCK" --approval-sha256 "$APPROVAL" "$@"
}
release_check
dc pull
release_check --inspect-pulled
dc up -d --no-build --pull never --wait --wait-timeout 150
for service in central-identity-db lms-db; do
  version=$(dc exec -T "$service" sh -ec \
    'psql -XAt -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SHOW server_version_num"')
  test "$version" = 180007
done
```

Keep the environment and TLS/signing-key parent directories owner-only. Allow just the fixed unprivileged container UID to read the individually mounted TLS files, for example via group ownership and mode 0640. Never place those files in a Docker build context or release archive. Use the private host configuration for SMTP if the release calls for password recovery email. A file mount picks up content according to bind-mount semantics, so recreate the edge container after replacing certificate files. Confirm expiry and renewal separately.

The edge terminates HTTPS and overwrites the address header. The frontend accepts it only from the edge network IP, and Identity accepts the resulting forwarded address only from the frontend IP. The accepted gateway derives its upstream scheme from its own HTTP connection. Configure application-facing origin and issuer explicitly as above. Use the accepted administrator bootstrap runbook and an approved exact `g11-lms` client redirect for the live system. The benchmark fixture script is exclusively for a disposable deployment. [NGINX trusted real-IP module](https://nginx.org/en/docs/http/ngx_http_realip_module.html)

## Issuance, renewal and HTTPS acceptance

The owner selects the exact hostname and controls its DNS. Use Let's Encrypt **DNS-01**, so the target only needs inbound TCP 443 from the approved clients during native validation. Allow SSH only from approved management addresses if SSH is required, or use the approved private management path. Leave inbound TCP 80, DNS 53, backend ports, PostgreSQL and the Docker API closed. The issuing operator needs outbound HTTPS to ACME and the DNS provider. The host needs its approved DNS resolver and outbound HTTPS for updates and registry pulls. Certificate validation uses the public authoritative TXT record. [Let's Encrypt challenge types](https://letsencrypt.org/docs/challenge-types/)

1. On an approved issuance machine, with a hostname chosen by the owner, run `certbot certonly --manual --preferred-challenges dns -d "$HOSTNAME_FOR_RELEASE"`. Add the requested TXT value at `_acme-challenge.$HOSTNAME_FOR_RELEASE`, check it at authoritative DNS, and let issuance complete. Remove the challenge TXT after successful validation. Keep cert/key material out of source and evidence. Validate the SAN, expiry, certificate/key match and the approved edge image's effective UID/GID. For unattended operation, use the provider's supported DNS plugin or reviewed authentication/cleanup hooks with write access limited to the challenge record. The manual mode requires operator action at renewal. [Certbot guide](https://eff-certbot.readthedocs.io/en/stable/using.html)
2. Put the resulting `fullchain.pem` and `privkey.pem` in the protected runtime TLS directory using staging files and mode 0640 readable by the pinned unprivileged edge group. Keep the prior pair in private recovery storage. Check `openssl x509 -in fullchain.pem -noout -checkhost "$HOSTNAME_FOR_RELEASE" -checkend 604800` on the candidate pair. Compare the certificate's public key from `openssl x509 -in fullchain.pem -pubkey -noout` with `openssl pkey -in privkey.pem -pubout`. To check nginx syntax without binding the live edge address, run the pinned edge image with `docker run --rm --network none --add-host frontend:127.0.0.1`, mount the edge configuration and candidate pair at their normal container paths, and run `nginx -t`.
3. Before expiry, renew with the same chosen DNS-01 method. For a configured DNS plugin or hooks, use `certbot renew --dry-run` and the successful-renewal deploy hook. Copy the verified pair into the runtime directory by replacing staging files. Recreate just the edge with `dc up -d --no-deps --no-build --pull never --force-recreate --wait edge`. Individual file bind mounts can retain the old inode after an atomic replacement, so recreating the service is the supported reload path for this manifest. Check from an approved off-host client that the served SAN, new expiry, chain and public routes match. If validation fails, restore the previous pair and recreate edge again. Plan for a brief ingress interruption.
4. Native acceptance requires the client-side HTTPS probe and the target-side read-only recovery admission check in `NATIVE_VALIDATION.md`. They cover trusted certificate/SNI, a correctly issued session with the exact registered redirect, rejection of an unregistered redirect, actual client address, ignored forwarded-header canaries, and per-IP recovery throttling. Run these checks only in the new disposable deployment. Local `nginx -t` is a syntax check.

## GHCR access and workflow protections

At review, the three repositories were public and the repository-owner account reported GitHub Pro. GitHub supports required environment reviewers for these public repositories. Use `ghcr-release` with an explicit `main`-only branch policy, mandatory manual approval by `henpham1412` and administrator bypass disabled. The [solo-maintainer decision](RELEASE_SECURITY.md#solo-maintainer-governance) allows the owner to dispatch and approve the same run after independent technical review. A private/internal repository changes the feature matrix. GitHub Free does not configure environments for private repositories. GitHub Pro and Team can configure private environments and branch policies, and their required-reviewer rule is limited to public repositories. Confirm the exact plan, repository visibility and available protection rules again if visibility changes. If required protection becomes unavailable, keep publication blocked pending a reviewed alternative. [GitHub deployment environment availability](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments)

Repository visibility and package visibility are separate. Check the intended package visibility and grant the publishing repository the necessary package access if an existing package is already owned elsewhere. The publishing workflow uses its repository's `GITHUB_TOKEN` with `packages: write`. Public GHCR images support anonymous pulls. For approved private packages pulled from EC2, use a dedicated allowed identity with read access only to the necessary packages and a short-lived classic PAT scoped to `read:packages` only. Do not grant `repo`, `write:packages` or `delete:packages` to the pull host. If applicable, authorize that token for the organization's SSO. Supply it via a protected secret store and `docker login ghcr.io --username "$GHCR_PULL_USER" --password-stdin`, with token bytes streamed from the store. Use an approved Docker credential helper or an owner-only temporary `DOCKER_CONFIG` and log out after the digest-pinned pull. Do not place registry credentials in Compose env files, shell history, CI inputs or evidence. [GHCR authentication](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry) · [Package visibility and access](https://docs.github.com/en/packages/learn-github-packages/configuring-a-packages-access-control-and-visibility)

## Backup, update and rollback

1. Before a release window, save the current image lock, deployment version, recommended CPU/swap state and database migration history. Confirm free disk headroom and verify a recent restoration onto separate volumes.
2. Take a consistent backup during a maintenance window. With `umask 077`, stop edge, frontend, Identity and LMS writers in the selected project. Leave both databases running. Use `dc exec -T central-identity-db sh -c 'exec pg_dump -Fc -U "$POSTGRES_USER" "$POSTGRES_DB"'` and the equivalent LMS command to stream private logical backups to an owner-only backup directory. Record stable dump checksums. Use `dc cp` to copy `/data/lms-files`, `/data/class-thumbnails` and `/data/assignment-files` from the stopped LMS container. Preserve file ownership and verify expected files and checksums. Store signing/recovery keys and runtime configuration separately in encrypted backup storage. Keep approved certificate and external credential recovery procedures distinct. Audit data remains in the database backups.
3. Set `LOCK`, `APPROVAL` and `images.env` to the new approved v4 release. Run `release_check` before `dc pull`, then `release_check --inspect-pulled` before recreating services. Run the reviewed compatibility and smoke checks, verify both PostgreSQL version values, and resume write traffic only after confirming readiness and migration success. Retain the previous images, backups and environment during the rollback window. Log rotation bounds container stdout/stderr. The database audit rows use their normal persistence policy.
4. For an image-only rollback, use a current owner-approved v4 lock for the previous digest set and repeat both release checks with the same project and volumes. Confirm database schema and data compatibility with the old application before recreating any service. Flyway does not automatically undo newer migrations. If an incompatible migration ran, stop writers, preserve the failed state, and restore the coordinated pre-update databases and LMS files into **new volumes** with the old digest set. Restore the matching keys and client configuration. Validate before switching traffic. This recovery can lose writes accepted after the backup, so agree the recovery point and reconcile affected writes before reopening.
5. To restore, use the same PostgreSQL major version and recreated role/database metadata. Restore both custom dumps with `pg_restore --exit-on-error` into fresh databases. Restore file volumes before opening the app and set expected UID/GID 10001 for LMS paths. Check Flyway history, authentication, audit rows, grades and PDF checksums. Keep source backups and failed volumes until retention and sign-off allow disposal.

## Historical DEP-2

The original DEP-2 review used PostgreSQL 18.6 and could render a diagnostic Compose model without a release lock. Those instructions are retained in Git history for interpreting historical evidence. DEP-3A staging admission requires PostgreSQL 18.7, the approved v4 lock and its independent owner approval hash.
