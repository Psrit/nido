#!/bin/sh
set -eu

: "${NIDO_RUN_USER:?}" "${NIDO_PROJECT_DIR:?}" "${NIDO_PROJECT_NAME:?}"
uid=$(id -u "$NIDO_RUN_USER")
gid=$(id -g "$NIDO_RUN_USER")
: "${NIDO_DISKS_CONFIG:?run nido node init to migrate the legacy node}"
script_dir=$(realpath -- "$(dirname -- "$0")")
state_dir=${RUNTIME_DIRECTORY:-/run/nido-boot}
disk_config=$NIDO_DISKS_CONFIG
share_config=$(dirname -- "$disk_config")/shares.json
cd "$NIDO_PROJECT_DIR"

as_operator() {
    if [ "$(id -u)" = "$uid" ]; then
        "$@"
    else
        runuser -u "$NIDO_RUN_USER" -- "$@"
    fi
}

compose() {
    set -- -f deploy/compose.shares.yaml "$@"
    set -- -f deploy/compose.serve.yaml "$@"
    if [ "${NIDO_CLOUD_EGRESS:-no}" = yes ]; then
        set -- -f deploy/compose.cloud.yaml "$@"
    fi
    if [ "${NIDO_OFFLINE:-no}" = yes ]; then
        set -- -f deploy/compose.offline.yaml "$@"
    fi
    set -- docker --host unix:///run/docker.sock compose --project-name "$NIDO_PROJECT_NAME" \
        -f deploy/compose.yaml "$@"
    if [ -n "${NIDO_OPENLIST_IMAGE:-}" ]; then
        set -- NIDO_OPENLIST_IMAGE="$NIDO_OPENLIST_IMAGE" "$@"
    fi
    as_operator env \
        NIDO_SERVE_UID="$uid" NIDO_SERVE_GID="$gid" \
        NIDO_SERVE_IMAGE="${NIDO_SERVE_IMAGE:-}" \
        NIDO_SHARE_EXPORTS="$state_dir/disks/shares" \
        "$@"
}

start_stack() {
    compose config --quiet &&
        compose up -d --wait --wait-timeout 35 --pull never "$@" &&
        as_operator curl --fail --silent --show-error --output /dev/null \
            --max-time 2 --retry 8 --retry-delay 1 --retry-all-errors \
            --noproxy '*' --unix-socket deploy/serve-run/openlist.sock http://localhost/
}

disks() {
    /usr/bin/python3 "$script_dir/disks.py" "$1" "$disk_config" "$state_dir/disks" "$gid" --shares "$share_config"
}
case "${1:-}" in
    start)
        as_operator install -d -m 700 deploy/serve-run
        disks start
        if ! start_stack; then
            compose stop -t 15 serve-proxy openlist && disks stop
            exit 1
        fi
        ;;
    refresh) disks refresh ;;
    stop)
        compose stop -t 15 serve-proxy openlist
        disks stop
        ;;
    *) exit 2 ;;
esac
