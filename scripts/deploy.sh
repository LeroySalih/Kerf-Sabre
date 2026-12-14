#!/usr/bin/env bash
# Deploy the latest code on the live server (dino.ksa, /opt/kerf-sabre on the prod branch). Run by the
# dashboard agent (app kerf-sabre) after a Release has moved prod; ./deploy.sh at the repo root runs this too.
#   1. back up the data (./backup.sh: a consistent copy of the database plus the station logs); if that
#      fails, nothing is changed
#   2. git pull (fast-forward only)
#   3. build the Windows Cutter download (best effort, as before) and the new image; if the build fails,
#      the running version is left as it is
#   4. restart and wait until /health answers; if it doesn't, go back to the previous image AND the database
#      from step 1 (a new version may have upgraded it), and still exit non-zero so the dashboard reports it
# Never --remove-orphans and never touches volumes: the live data is in deploy_kerf-data.
#
# Usage: bash scripts/deploy.sh   (from anywhere; it works in the repo it lives in)
#   KERF_SKIP_BACKUP=1   skip step 1 (then a failed deploy goes back to the previous image only)
set -euo pipefail

COMPOSE_FILE=server/deploy/docker-compose.cloudflare.yml

main() {
  cd "$(dirname "$0")/.."
  local before after backup="" prev_image=""

  if command -v flock >/dev/null 2>&1; then
    exec 9>"$PWD/.deploy.lock"
    flock -n 9 || die "Another deploy is running."
  fi

  step "Backing up the data"
  if [ -n "${KERF_SKIP_BACKUP:-}" ]; then
    echo "Skipping the backup (KERF_SKIP_BACKUP is set)."
  else
    ./backup.sh || die "The backup failed, so nothing was changed."
    backup="$(ls -1t backups/kerf-data-*.tgz 2>/dev/null | head -n 1 || true)"
  fi

  step "Pulling the latest code"
  before="$(git rev-parse --short HEAD)"
  git pull --ff-only
  after="$(git rev-parse --short HEAD)"
  if [ "$before" = "$after" ]; then
    echo "Already up to date at $after; rebuilding anyway."
  else
    echo "Updated $before -> $after:"
    git log --oneline "$before..$after" | head -20
  fi

  step "Building the Windows Cutter download (best effort)"
  # Built inside a throwaway Python container, so the server needs no pip or venv of its own. If it cannot be
  # built (offline?), the Admin site offers the pretend Cutter instead and everything else works.
  docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$PWD":/work -w /work python:3.12-slim python cutter/build_cutter.py \
    || echo "Could not build the Cutter download. The Admin site will offer the pretend Cutter."
  mkdir -p cutter/build

  step "Building the new image"
  docker network inspect dino-app >/dev/null 2>&1 || docker network create dino-app >/dev/null
  # Keep the running version's image, so a failed deploy can go back to it.
  prev_image="$(running_image)"
  if [ -n "$prev_image" ]; then docker tag "$prev_image" kerf-sabre:previous; fi
  compose build kerf || die "The new version did not build. The running version was not touched."

  step "Restarting the server"
  if ! compose up -d --wait --wait-timeout 180 kerf || ! healthy; then
    rollback "$before" "$prev_image" "$backup"
  fi

  step "Removing dangling images (volumes are never touched)"
  docker image prune -f >/dev/null || true

  step "Deployed $after"
  echo "Who holds a token (the tokens themselves are only shown once, when made):"
  ./kadmin list-tokens || echo "(the server is still starting: run ./kadmin list-tokens in a moment)"
}

compose() { docker compose -f "$COMPOSE_FILE" "$@"; }
step() { printf '\n==> %s\n' "$*"; }
die() { printf '\nDEPLOY FAILED: %s\n' "$*" >&2; exit 1; }

running_image() {
  local cid
  cid="$(compose ps -q kerf 2>/dev/null | head -n 1 || true)"
  [ -n "$cid" ] && docker inspect -f '{{.Image}}' "$cid" 2>/dev/null || true
}

# /health answers from inside the container.
healthy() {
  local _
  for _ in $(seq 1 30); do
    if compose exec -T kerf python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/health')" >/dev/null 2>&1; then
      echo "OK: the server answers"
      return 0
    fi
    sleep 2
  done
  echo "FAILED: the server did not answer after a minute."
  compose ps
  return 1
}

# The database as it was at the start of this deploy (the snapshot inside the backup), put back in the volume.
restore_database() {
  local backup="$1" vol
  vol="$(docker volume ls -q | grep -E '^deploy_kerf-data$' | head -n 1 || true)"
  [ -n "$vol" ] || { echo "No volume deploy_kerf-data: database not restored."; return 1; }
  tar tzf "$backup" ./backup/kerf-snapshot.db >/dev/null 2>&1 || { echo "$backup has no database snapshot (not SQLite?): not restored."; return 1; }
  docker run --rm -v "$vol":/data -v "$PWD/backups":/backup:ro alpine sh -c "
    set -e
    mkdir -p /tmp/r && tar xzf /backup/$(basename "$backup") -C /tmp/r ./backup/kerf-snapshot.db
    cp /data/kerf.db /data/kerf.db.failed-deploy 2>/dev/null || true
    cp /tmp/r/backup/kerf-snapshot.db /data/kerf.db
    rm -f /data/kerf.db-wal /data/kerf.db-shm"
  echo "Database restored from $backup (the one the failed version ran on is kept as kerf.db.failed-deploy)."
}

rollback() {
  local was="$1" prev_image="$2" backup="$3"
  step "ROLLING BACK to $was"
  compose logs --tail 40 kerf || true
  [ -n "$prev_image" ] || die "The new version failed its checks and there is no earlier version to go back to."
  compose stop kerf || true
  if [ -n "$backup" ]; then
    restore_database "$backup" || echo "WARNING: the database was not restored; check it."
  fi
  docker tag kerf-sabre:previous kerf-sabre:latest
  compose up -d --no-build kerf || die "Rollback: the previous version did not start."
  healthy || die "Rollback: the previous version $was does not answer either."
  die "The new version failed its checks, so $was is running again."
}

# bash has read the whole file before `git pull` can change it.
main "$@"
