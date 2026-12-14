#!/usr/bin/env bash
# The tests a release must pass before it goes live (run by .github/workflows/release.yml on the merged
# main; run it yourself before saying something is ready). In order:
#   1. Server, Cutter and shared-schema tests (pytest) and the Editor's tests and build (vitest, tsc, vite)
#   2. builds the Docker image the way it runs live and starts it beside anything else, on an empty
#      database with made-up settings and no secrets (own project, name, tag, volume and port:
#      scripts/release-test/compose.yml)
#   3. smoke test with curl: health, the pages, the sign-in settings, and private API calls refused
#   4. tears the stack down with its volume (also on failure)
# Exits non-zero on any failure. Needs Python 3.11+, Node 22 and Docker with Compose 2.24+.
#
#   RELEASE_TEST_PORT   host port (default 18090, on 127.0.0.1 only)
#   KEEP_STACK=1        leave the stack running at the end, to look at a failure
#   SKIP_UNIT=1         only the Docker part (when you have just run the tests yourself)
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$PWD"

PORT="${RELEASE_TEST_PORT:-18090}"
export RELEASE_TEST_PORT="$PORT"
BASE="http://127.0.0.1:$PORT"
compose() { docker compose -f server/deploy/docker-compose.cloudflare.yml -f scripts/release-test/compose.yml "$@"; }
step() { printf '\n== %s\n' "$*"; }
fail() { echo "::error::release-test: $*" >&2; exit 1; }

TMP="$(mktemp -d)"
STACK=0
teardown() {
  local code=$?
  rm -rf "$TMP"
  if [ "$STACK" = 1 ]; then
    if [ "$code" -ne 0 ]; then
      echo "--- container logs (last 60 lines)"
      compose logs --no-color --tail 60 2>/dev/null || true
    fi
    if [ "${KEEP_STACK:-}" = "1" ]; then
      echo "KEEP_STACK=1: the stack is still up at $BASE (stop it: docker compose -p kerf-sabre-release-test down -v)"
    else
      compose down -v --remove-orphans >/dev/null 2>&1 || true
    fi
  fi
  if [ "$code" -eq 0 ]; then echo "release-test: PASSED"; else echo "release-test: FAILED (exit $code)" >&2; fi
}
trap teardown EXIT

if [ -z "${SKIP_UNIT:-}" ]; then
  step "Python packages (.venv)"
  if [ ! -x .venv/bin/python ]; then python3 -m venv .venv; fi
  .venv/bin/pip install -q -e "./server[dev]" -e "./cutter[dev]"

  step "Server tests (pytest)"
  (cd server && "$ROOT/.venv/bin/python" -m pytest -q)

  step "Cutter tests (pytest)"
  (cd cutter && "$ROOT/.venv/bin/python" -m pytest -q)

  step "Shared schema tests (pytest)"
  (cd shared && "$ROOT/.venv/bin/python" -m pytest -q)

  step "Editor tests and build (vitest, tsc, vite)"
  (cd editor && npm ci --no-audit --no-fund && npm test && npm run build)
fi

step "Compose file checks"
compose config -q
docker compose -f server/deploy/docker-compose.cloudflare.yml -f deploy/preview.compose.yml config -q
docker compose -f server/deploy/docker-compose.cloudflare.yml config -q

step "Build the Docker image"
mkdir -p cutter/build   # mounted read-only; empty here, so the Admin site offers the pretend Cutter
STACK=1
compose down -v --remove-orphans >/dev/null 2>&1 || true   # a stack left over from an earlier run
compose build

step "Start the stack (empty database)"
compose up -d --wait --wait-timeout 180

step "Smoke test on $BASE"
code() { curl -sS -o "$TMP/body" -w '%{http_code}' --max-time 15 "$@" || echo "no-answer"; }
expect() {  # expect <status> <path> [grep pattern]
  local got
  got=$(code "$BASE$2")
  [ "$got" = "$1" ] || fail "$2: HTTP $got, wanted $1"
  if [ -n "${3:-}" ]; then grep -qi -- "$3" "$TMP/body" || fail "$2: answered $1 but without \"$3\""; fi
  echo "OK  $2 ($1)"
}
expect 200 /health '"status":"ok"'
expect 200 / '<html'
expect 200 /editor/ '<html'
expect 200 /api/v1/auth/config '"mode"'
expect 401 /api/v1/auth/me
expect 401 /api/v1/staff
expect 401 /api/v1/classes
