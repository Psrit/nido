#!/usr/bin/env bash
# Validate the sample stack and each overlay combination used by boot.sh.
set -euo pipefail
cd "$(dirname "$0")/.."
compose=(docker compose)
if [[ -n "${COMPOSE_BIN:-}" ]]; then
    compose=("$COMPOSE_BIN")
fi
export NIDO_SERVE_UID=1001 NIDO_SERVE_GID=1001 NIDO_SHARE_EXPORTS=/tmp/nido-ci/shares
unset NIDO_SERVE_IMAGE NIDO_OPENLIST_IMAGE
base=(--env-file /dev/null -p nido-ci -f deploy/compose.yaml)
"${compose[@]}" "${base[@]}" config --quiet
for offline in no yes; do
    for cloud in no yes; do
        args=("${base[@]}")
        if [[ "$offline" == yes ]]; then args+=(-f deploy/compose.offline.yaml); fi
        if [[ "$cloud" == yes ]]; then args+=(-f deploy/compose.cloud.yaml); fi
        echo "Checking offline=$offline cloud=$cloud"
        "${compose[@]}" "${args[@]}" -f deploy/compose.serve.yaml -f deploy/compose.shares.yaml config --quiet
    done
done
