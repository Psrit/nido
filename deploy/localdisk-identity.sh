#!/bin/sh
set -eu

if [ "$#" -ne 2 ]; then
    echo 'Usage: sh deploy/localdisk-identity.sh <filesystem-uuid> <absolute-mountpoint>' >&2
    exit 2
fi

uuid=$1
mountpoint=$2
case "$uuid" in
    ''|*[!0123456789abcdefABCDEF-]*) exit 2 ;;
esac

if ! mount_record=$(findmnt --raw --noheadings --submounts --mountpoint "$mountpoint" \
    --output MAJ:MIN,FSTYPE,SOURCE,VFS-OPTIONS,FS-OPTIONS); then
    echo 'LocalDisk is offline: no exact mount at the configured path.' >&2
    exit 1
fi

expected_device=$(readlink -e "/dev/disk/by-uuid/$uuid") || expected_device=
if [ "$(printf '%s\n' "$mount_record" | wc -l)" -ne 1 ] || [ ! -b "$expected_device" ]; then
    echo 'LocalDisk is offline: expected one mount and the configured block device.' >&2
    exit 1
fi

read -r device fs_type source vfs_options fs_options <<EOF
$mount_record
EOF
if [ "$(readlink -e "$source")" != "$expected_device" ]; then
    echo 'LocalDisk is offline: the mounted device has a different UUID.' >&2
    exit 1
fi

for options in "$vfs_options" "$fs_options"; do
    case ",$options," in
        *,ro,*) ;;
        *) echo 'LocalDisk is offline: mount and filesystem must both be read-only.' >&2; exit 1 ;;
    esac
done
case ",$vfs_options," in
    *,nosymfollow,*) ;;
    *) echo 'LocalDisk is offline: the mount must block symbolic-link traversal.' >&2; exit 1 ;;
esac

printf '%s %s %s\n' "$device" "$fs_type" "$source"
