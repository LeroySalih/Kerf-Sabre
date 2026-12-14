#!/usr/bin/env sh
# Deploy the Kerf Server on the live server. Kept for habit: the real script is scripts/deploy.sh (back up,
# pull, build, restart, check, and go back to the previous version if the new one fails). On the release flow
# the dashboard runs it after each Release, so you rarely need to run this by hand.
#   ./deploy.sh        (KERF_SKIP_BACKUP=1 ./deploy.sh skips the backup; see backup.sh for where it goes and how to restore)
#
# Manage tokens with ./kadmin (it runs kerf-admin inside the server container):
#   ./kadmin list-tokens
#   ./kadmin create-token --role station --id station-1     # shown once, copy it now
#   ./kadmin revoke --id station-1
set -eu
exec bash "$(dirname "$0")/scripts/deploy.sh" "$@"
