#!/usr/bin/env bash
# Run on the owner-authorized production target during the approved maintenance window.
set -euo pipefail
umask 077
if [[ $# -ne 6 || $1 != --owner-authorized-backup ]]; then
    printf '%s\n' 'Usage: backup_production.sh --owner-authorized-backup LMS RUNTIME CURRENT_IMAGES_ENV PROJECT NEW_BACKUP_DIRECTORY' >&2
    exit 2
fi
lms=$(realpath -e -- "$2")
runtime=$(realpath -e -- "$3")
images=$(realpath -e -- "$4")
project=$5
backup=$6
[[ $project =~ ^g11-prod-[a-z0-9][a-z0-9-]{2,40}$ && $backup == /* && ! -e $backup ]]
deploy="$lms/deploy/dep2"
dc() {
    docker compose --project-directory "$lms" -p "$project" \
        --env-file "$runtime/deployment.env" --env-file "$images" --env-file "$deploy/budget-4.env" \
        -f "$lms/docker-compose.yml" -f "$deploy/compose.prebuilt.yml" \
        -f "$deploy/compose.low-memory.yml" -f "$deploy/compose.https.yml" "$@"
}
expected=$(printf '%s\n' central-identity central-identity-db edge frontend lms-db lms-instance)
[[ $(dc config --services | LC_ALL=C sort) == "$expected" ]]
for service in central-identity-db lms-db; do
    id=$(dc ps -q "$service")
    [[ $id =~ ^[a-f0-9]{12,64}$ && $(docker inspect --format '{{.State.Health.Status}}' "$id") == healthy ]]
done
mkdir -m 0700 -- "$backup"
mkdir -m 0700 -- "$backup/lms-data"
trap 'printf "%s\n" "Backup did not complete. Reconcile the retained project and partial directory before opening ingress." >&2' ERR
dc stop edge frontend lms-instance central-identity
for service in central-identity-db lms-db; do
    dc exec -T "$service" sh -ec 'exec pg_dump -Fc -U "$POSTGRES_USER" "$POSTGRES_DB"' > "$backup/$service.dump"
    test -s "$backup/$service.dump"
    dc exec -T "$service" pg_restore --list < "$backup/$service.dump" > "$backup/$service.toc"
done
for volume in lms-files class-thumbnails assignment-files; do
    dc cp "lms-instance:/data/$volume" "$backup/lms-data/"
done
(
    cd -- "$backup"
    find . -type f ! -name SHA256SUMS -print0 | LC_ALL=C sort -z | xargs -0 -r sha256sum -- > SHA256SUMS
    sha256sum --check --strict SHA256SUMS >/dev/null
)
trap - ERR
printf '%s\n' 'Backup captured and digests verified. Keep ingress quiesced until the approved apply or rollback.'
