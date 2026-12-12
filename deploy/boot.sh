#!/bin/sh
set -eu

: "${NIDO_RUN_USER:?}" "${NIDO_PROJECT_DIR:?}" "${NIDO_PROJECT_NAME:?}"
: "${NIDO_LOCALDISK_MOUNT:?}" "${NIDO_LOCALDISK_UUID:?}"

uid=$(id -u "$NIDO_RUN_USER")
gid=$(id -g "$NIDO_RUN_USER")
disk_identity=
identity_check=$(realpath -- "$(dirname -- "$0")/localdisk-identity.sh")
mount_record=/run/nido-boot/mount-id
cd "$NIDO_PROJECT_DIR"

as_operator() {
    if [ "$(id -u)" = "$uid" ]; then
        "$@"
    else
        runuser -u "$NIDO_RUN_USER" -- "$@"
    fi
}

compose() {
    if [ -n "$disk_identity" ]; then
        set -- -f deploy/compose.localdisk.yaml "$@"
    fi
    set -- -f deploy/compose.serve.yaml "$@"
    if [ "${NIDO_OFFLINE:-no}" = yes ]; then
        set -- -f deploy/compose.offline.yaml "$@"
    fi
    as_operator env \
        NIDO_SERVE_UID="$uid" NIDO_SERVE_GID="$gid" \
        NIDO_SERVE_IMAGE="${NIDO_SERVE_IMAGE:-}" \
        NIDO_LOCALDISK_MOUNT="$NIDO_LOCALDISK_MOUNT" NIDO_LOCALDISK_IDENTITY="$disk_identity" \
        docker --host unix:///run/docker.sock compose --project-name "$NIDO_PROJECT_NAME" \
        -f deploy/compose.yaml "$@"
}

mount_localdisk() {
    # Never mount through a symlink or replace an existing mount.
    case "$NIDO_LOCALDISK_MOUNT" in /mnt/*) ;; *) return 1 ;; esac
    case "$NIDO_LOCALDISK_UUID" in ''|*[!0123456789abcdefABCDEF-]*) return 1 ;; esac
    [ "$(realpath -m -- "$NIDO_LOCALDISK_MOUNT")" = "$NIDO_LOCALDISK_MOUNT" ] || return 1
    if ! findmnt --mountpoint "$NIDO_LOCALDISK_MOUNT" --noheadings >/dev/null; then
        [ "$(id -u)" -eq 0 ] || return 1
        device=/dev/disk/by-uuid/$NIDO_LOCALDISK_UUID
        udevadm wait --timeout=10 "$device" || return 1
        [ -b "$device" ] || return 1
        [ -d "${mount_record%/*}" ] || return 1
        mkdir -p -- "$NIDO_LOCALDISK_MOUNT" || return 1
        timeout 20 mount -t ntfs-3g -o "ro,norecover,nodev,nosuid,noexec,uid=1001,gid=$gid,fmask=0137,dmask=0027" \
            "$device" "$NIDO_LOCALDISK_MOUNT" || return 1
        findmnt --mountpoint "$NIDO_LOCALDISK_MOUNT" -no ID > "$mount_record" || return 1
        mount -i -o remount,bind,ro,nosymfollow,nodev,nosuid,noexec "$NIDO_LOCALDISK_MOUNT" || return 1
    fi
    /bin/sh "$identity_check" "$NIDO_LOCALDISK_UUID" "$NIDO_LOCALDISK_MOUNT"
}

start_stack() {
    compose config --quiet &&
        compose up -d --wait --wait-timeout 35 --pull never &&
        as_operator curl --fail --silent --show-error --output /dev/null \
            --max-time 2 --retry 8 --retry-delay 1 --retry-all-errors \
            --noproxy '*' --unix-socket deploy/serve-run/openlist.sock http://localhost/
}

case "${1:-}" in
    start)
        as_operator install -d -m 700 deploy/serve-run
        if disk_identity=$(mount_localdisk); then
            if start_stack && compose exec -T openlist test -r /run/nido-localdisk/disk; then
                echo 'Nido started with a verified read-only LocalDisk.'
                exit 0
            fi
        fi
        disk_identity=
        echo 'LocalDisk offline; starting Nido without the disk bind.' >&2
        start_stack
        ;;
    stop)
        compose stop -t 15 serve-proxy openlist
        if [ -s "$mount_record" ]; then
            current_mount=$(findmnt --mountpoint "$NIDO_LOCALDISK_MOUNT" -no ID) || current_mount=
            if [ "$current_mount" = "$(cat "$mount_record")" ]; then
                umount -- "$NIDO_LOCALDISK_MOUNT"
            fi
        fi
        ;;
    *) echo 'Usage: boot.sh start|stop' >&2; exit 2 ;;
esac
