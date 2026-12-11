#!/bin/sh
set -eu

source=/mnt/nido-localdisk
storage=/run/nido-localdisk

# Compare the pinned Docker bind with the host-verified filesystem.
if awk -v expected="${NIDO_LOCALDISK_IDENTITY:-}" -v path="$source" '
    index($5, path "/") == 1 { nested = 1 }
    $5 == path {
        mounts++
        for (i = 7; i <= NF && $i != "-"; i++) {}
        identity = $3 " " $(i+1) " " $(i+2)
        valid = ($4 == "/" && identity == expected &&
                 $6 ~ /(^|,)ro(,|$)/ && $6 ~ /(^|,)nosymfollow(,|$)/ &&
                 $(i+3) ~ /(^|,)ro(,|$)/)
    }
    END { exit !(mounts == 1 && valid && !nested) }
' /proc/self/mountinfo && [ -r "$source" ] && [ -x "$source" ]; then
    ln -s "$source" "$storage/disk"
    echo 'LocalDisk: verified read-only filesystem.'
else
    echo 'LocalDisk: unavailable; no verified read-only filesystem was exposed.' >&2
fi

chmod 0555 "$storage"
exec "$@"
