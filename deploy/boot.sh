#!/bin/sh
set -eu

: "${NIDO_RUN_USER:?}" "${NIDO_PROJECT_DIR:?}" "${NIDO_PROJECT_NAME:?}"
uid=$(id -u "$NIDO_RUN_USER")
gid=$(id -g "$NIDO_RUN_USER")
disk_identity=
script_dir=$(realpath -- "$(dirname -- "$0")")
identity_check=$script_dir/localdisk-identity.sh
state_dir=${RUNTIME_DIRECTORY:-/run/nido-boot}
mount_record=$state_dir/mount-id
known_disk=$state_dir/known-attachment
active_disk=$state_dir/active-attachment
disk_config=${NIDO_DISKS_CONFIG:-}
if [ -z "$disk_config" ]; then
    : "${NIDO_LOCALDISK_MOUNT:?}" "${NIDO_LOCALDISK_UUID:?}"
    device=/dev/disk/by-uuid/$NIDO_LOCALDISK_UUID
else
    share_config=$(dirname -- "$disk_config")/shares.json
fi
cd "$NIDO_PROJECT_DIR"

as_operator() {
    if [ "$(id -u)" = "$uid" ]; then
        "$@"
    else
        runuser -u "$NIDO_RUN_USER" -- "$@"
    fi
}

compose() {
    if [ -n "$disk_config" ]; then
        set -- -f deploy/compose.disks.yaml -f deploy/compose.shares.yaml "$@"
    elif [ -n "$disk_identity" ]; then
        set -- -f deploy/compose.localdisk.yaml "$@"
    fi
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
        NIDO_LOCALDISK_MOUNT="${NIDO_LOCALDISK_MOUNT:-}" NIDO_LOCALDISK_IDENTITY="$disk_identity" \
        NIDO_DISK_EXPORTS="$state_dir/disks/exports" \
        NIDO_SHARE_EXPORTS="$state_dir/disks/shares" \
        "$@"
}

disk_generation() {
    [ -b "$device" ] || return 1
    node=$(readlink -e -- "$device") || return 1
    sysfs=$(readlink -e -- "/sys/class/block/${node##*/}") || return 1
    if [ -f "$sysfs/partition" ]; then sysfs=${sysfs%/*}; fi
    cat -- "$sysfs/diskseq"
}

select_localdisk() {
    attachment=offline
    disk_identity=
    # Never mount through a symlink or replace an existing mount.
    case "$NIDO_LOCALDISK_MOUNT" in /mnt/*) ;; *) return 1 ;; esac
    case "$NIDO_LOCALDISK_UUID" in ''|*[!0123456789abcdefABCDEF-]*) return 1 ;; esac
    if [ "$1" -gt 0 ] && [ ! -b "$device" ]; then
        udevadm wait --timeout="$1" "$device" || return 1
    fi
    generation=$(disk_generation) || return 1
    [ "$(realpath -m -- "$NIDO_LOCALDISK_MOUNT")" = "$NIDO_LOCALDISK_MOUNT" ] || return 1
    if ! findmnt --mountpoint "$NIDO_LOCALDISK_MOUNT" --noheadings >/dev/null; then
        [ "$(id -u)" -eq 0 ] || return 1
        mkdir -p -- "$NIDO_LOCALDISK_MOUNT" || return 1
        timeout 20 mount -t ntfs-3g -o "ro,norecover,nodev,nosuid,noexec,uid=1001,gid=$gid,fmask=0137,dmask=0027" \
            "$device" "$NIDO_LOCALDISK_MOUNT" || return 1
        findmnt --mountpoint "$NIDO_LOCALDISK_MOUNT" -no ID > "$mount_record" || return 1
        printf '%s %s\n' "$(cat "$mount_record")" "$generation" > "$known_disk" || return 1
        mount -i -o remount,bind,ro,nosymfollow,nodev,nosuid,noexec "$NIDO_LOCALDISK_MOUNT" || return 1
    fi

    identity=$(/bin/sh "$identity_check" "$NIDO_LOCALDISK_UUID" "$NIDO_LOCALDISK_MOUNT") || return 1
    mount_id=$(findmnt --mountpoint "$NIDO_LOCALDISK_MOUNT" -no ID) || return 1
    [ "$(disk_generation)" = "$generation" ] || return 1
    if [ -s "$known_disk" ]; then
        read -r old_mount old_generation < "$known_disk" || return 1
        if [ "$old_mount" = "$mount_id" ] && [ "$old_generation" != "$generation" ]; then
            echo 'LocalDisk is offline: the block device changed under its previous mount.' >&2
            return 1
        fi
    fi
    printf '%s %s\n' "$mount_id" "$generation" > "$known_disk" || return 1
    attachment="$mount_id $generation"
    disk_identity=$identity
}

start_stack() {
    compose config --quiet &&
        compose up -d --wait --wait-timeout 35 --pull never "$@" &&
        as_operator curl --fail --silent --show-error --output /dev/null \
            --max-time 2 --retry 8 --retry-delay 1 --retry-all-errors \
            --noproxy '*' --unix-socket deploy/serve-run/openlist.sock http://localhost/
}

unmount_owned_disk() {
    if [ -s "$mount_record" ]; then
        current_mount=$(findmnt --mountpoint "$NIDO_LOCALDISK_MOUNT" -no ID) || current_mount=
        if [ "$current_mount" = "$(cat "$mount_record")" ]; then
            timeout 10 umount -- "$NIDO_LOCALDISK_MOUNT" || return 1
        fi
        rm -- "$mount_record"
    fi
}

apply_attachment() {
    if [ -n "$disk_identity" ] && start_stack "$@" &&
        compose exec -T openlist test -r /run/nido-localdisk/disk; then
        printf '%s\n' "$attachment" > "$active_disk"
        echo 'Nido is serving the verified read-only LocalDisk.'
        return
    fi
    disk_identity=
    echo 'LocalDisk offline; starting Nido without the disk bind.' >&2
    start_stack "$@" || return 1
    printf '%s\n' offline > "$active_disk"
    if ! unmount_owned_disk; then
        echo 'LocalDisk remains offline; the owned mount is still busy.' >&2
    fi
}

if [ -n "$disk_config" ]; then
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
    exit
fi

case "${1:-}" in
    start)
        as_operator install -d -m 700 deploy/serve-run
        select_localdisk 10 || true
        apply_attachment
        ;;
    refresh)
        select_localdisk 0 || true
        current=$(cat "$active_disk")
        if [ "$current" != "$attachment" ]; then
            # Only OpenList's mount plan changes. Keep the Serve proxy running.
            apply_attachment --no-deps --force-recreate openlist
        elif [ "$attachment" = offline ]; then
            unmount_owned_disk
        fi
        ;;
    stop)
        compose stop -t 15 serve-proxy openlist
        unmount_owned_disk
        ;;
    *) echo 'Usage: boot.sh start|refresh|stop' >&2; exit 2 ;;
esac
