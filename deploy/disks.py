#!/usr/bin/env python3
"""Publish verified local filesystems into a one-way, read-only mount tree."""

import os
import re
import stat
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path


HOST_ROOT = Path("/mnt/nido-disks")
SAFE_FLAGS = {"nodev", "nosuid", "noexec", "nosymfollow"}
EXPORT_FLAGS = SAFE_FLAGS | {"ro"}


@dataclass(frozen=True)
class Disk:
    slot: str
    uuid: str
    filesystem: str
    mode: str

    @property
    def device(self):
        return Path("/dev/disk/by-uuid") / self.uuid


def parse_config(text, path):
    disks = []
    slots = set()
    uuids = set()
    for number, line in enumerate(text.splitlines(), 1):
        fields = line.partition("#")[0].split()
        if not fields:
            continue
        if len(fields) != 4:
            raise ValueError(f"{path}:{number}: expected slot, UUID, filesystem and host mode")
        slot, uuid, filesystem, mode = fields
        if (
            not re.fullmatch(r"[a-z][a-z0-9-]{0,31}", slot)
            or not re.fullmatch(r"[0-9A-Fa-f][0-9A-Fa-f-]{0,63}", uuid)
            or filesystem not in {"ext4", "ntfs"}
            or mode not in {"ro", "rw"}
            or slot in slots
            or uuid.lower() in uuids
        ):
            raise ValueError(f"{path}:{number}: invalid or duplicate disk definition")
        slots.add(slot)
        uuids.add(uuid.lower())
        disks.append(Disk(slot, uuid, filesystem, mode))
    return disks


def read_config(path):
    return parse_config(path.read_text(), path)


def write_config(path, disks):
    text = "".join(f"{disk.slot} {disk.uuid} {disk.filesystem} {disk.mode}\n" for disk in disks)
    replace_file(path, text)


def replace_file(path, text, mode=0o600):
    fd, name = tempfile.mkstemp(dir=path.parent)
    pending = Path(name)
    try:
        with os.fdopen(fd, "w") as file:
            os.fchmod(file.fileno(), mode)
            file.write(text)
            file.flush()
            os.fsync(file.fileno())
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


@contextmanager
def file_lock(path):
    import fcntl

    with path.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def disk_lock(runtime):
    return file_lock(runtime.parent / "disk-operation.lock")


@dataclass(frozen=True)
class Mount:
    id: str
    root: str
    flags: set
    propagation: tuple
    filesystem: str
    source: str
    fs_flags: set
    device: str


def mounts():
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        left, right = line.split(" - ", 1)
        fields = left.split()
        filesystem, source, options = right.split()
        yield fields[4], Mount(
            fields[0], fields[3], set(fields[5].split(",")), tuple(fields[6:]),
            filesystem, source, set(options.split(",")), fields[2],
        )


def mount_at(path):
    entries = [mount for target, mount in mounts() if target == str(path)]
    if len(entries) > 1:
        raise RuntimeError(f"multiple mounts at {path}")
    return entries[0] if entries else None


def device_in_use(node):
    device = node.stat().st_rdev
    number = f"{os.major(device)}:{os.minor(device)}"
    return any(
        mount.device == number or (mount.source.startswith("/dev/") and Path(mount.source).resolve() == node)
        for _, mount in mounts()
    )


def run(*args, timeout=15):
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or f"{args[0]} exited with status {result.returncode}")


def unmount(path):
    run("umount", "--internal-only", "--no-canonicalize", path)


def device_identity(disk):
    try:
        node = disk.device.resolve(strict=True)
        if not stat.S_ISBLK(node.stat().st_mode):
            return None
        sysfs = (Path("/sys/class/block") / node.name).resolve(strict=True)
        if (sysfs / "partition").exists():
            sysfs = sysfs.parent
        return node, (sysfs / "diskseq").read_text().strip()
    except OSError:
        return None


def secure_directory(path, mode):
    path.mkdir(mode=mode, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or stat.S_IMODE(info.st_mode) != mode:
        raise RuntimeError(f"unexpected permissions or directory type: {path}")


def publish(source, staged, target):
    """Set the flags before attaching to the shared tree."""
    if mount_at(staged) or mount_at(target):
        raise RuntimeError(f"unexpected existing publication: {target}")
    run("mount", "--bind", source, staged)
    try:
        run("mount", "--make-private", staged)
        run("mount", "-i", "-o", "remount,bind," + ",".join(sorted(EXPORT_FLAGS)), staged)
        prepared = mount_at(staged)
        if not prepared or not EXPORT_FLAGS <= prepared.flags:
            raise RuntimeError(f"could not prepare a read-only export: {target}")
        run("mount", "--move", staged, target)
    finally:
        if mount_at(staged):
            unmount(staged)


class Disks:
    def __init__(self, runtime, gid):
        self.runtime = runtime
        self.exports = runtime / "exports"
        self.staging = runtime / "staging"
        self.config = runtime / "active.conf"
        self.gid = gid

    def prepare(self, disks):
        secure_directory(self.runtime, 0o755)
        secure_directory(HOST_ROOT, 0o755)
        if mount_at(self.runtime):
            raise RuntimeError("disk mount tree already exists")
        run("mount", "-t", "tmpfs", "-o", "mode=0755,nodev,nosuid,noexec,size=1m",
            "nido-disk-tree", self.runtime)
        try:
            run("mount", "--make-private", self.runtime)
            secure_directory(self.staging, 0o700)
            secure_directory(self.exports, 0o755)
            run("mount", "--bind", self.exports, self.exports)
            run("mount", "--make-shared", self.exports)
            for disk in disks:
                secure_directory(self.exports / disk.slot, 0)
                secure_directory(self.staging / disk.slot, 0o700)
            write_config(self.config, disks)
        except (OSError, RuntimeError, subprocess.SubprocessError):
            if mount_at(self.exports):
                unmount(self.exports)
            unmount(self.runtime)
            raise

    def start(self, config):
        disks = read_config(config)
        if mount_at(self.runtime):
            self.stop()
        self.prepare(disks)
        self.refresh()

    def verify_tree(self):
        tree = mount_at(self.runtime)
        exports = mount_at(self.exports)
        if (
            not tree or tree.source != "nido-disk-tree" or tree.propagation
            or not exports or exports.source != tree.source
            or not any(flag.startswith("shared:") for flag in exports.propagation)
        ):
            raise RuntimeError("Nido disk mount tree is unavailable")

    def sync_config(self, desired):
        active = read_config(self.config)
        if active == desired:
            return
        retained = {disk.slot: disk for disk in desired}
        for disk in active:
            if retained.get(disk.slot) != disk:
                self.remove_disk(disk)
                for suffix in ("eject", "error"):
                    (self.staging / f"{disk.slot}.{suffix}").unlink(missing_ok=True)
        for disk in desired:
            if disk not in active:
                secure_directory(self.exports / disk.slot, 0)
                secure_directory(self.staging / disk.slot, 0o700)
        write_config(self.config, desired)

    def refresh(self, config=None):
        self.verify_tree()
        if config is not None:
            self.sync_config(read_config(config))
        healthy = True
        for disk in read_config(self.config):
            error = self.staging / f"{disk.slot}.error"
            try:
                self.refresh_disk(disk)
                error.unlink(missing_ok=True)
            except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                print(f"{disk.slot}: {exc}", file=sys.stderr)
                replace_file(error, str(exc))
                healthy = False
        return healthy

    def refresh_disk(self, disk):
        host = HOST_ROOT / disk.slot
        target = self.exports / disk.slot
        tracked = self.staging / f"{disk.slot}.mount"
        identity = device_identity(disk)
        ejected = self.staging / f"{disk.slot}.eject"
        mounted = mount_at(host)
        published = mount_at(target)
        recorded = tracked.read_text().split() if tracked.exists() else []
        if ejected.exists():
            if identity and identity[1] == ejected.read_text():
                self.remove_disk(disk)
                return
            ejected.unlink()
        if mounted and (len(recorded) != 2 or mounted.id != recorded[0]):
            if published:
                unmount(target)
            raise RuntimeError(f"refusing a mount not created by Nido at {host}")
        if mounted and identity and recorded[1] == identity[1] and identity == device_identity(disk):
            if self.valid_host(disk, mounted, identity[0]):
                if published and EXPORT_FLAGS <= published.flags:
                    return
                if not published:
                    publish(host, self.staging / disk.slot, target)
                    print(f"{disk.slot}: verified read-only export is online")
                    return

        if published:
            unmount(target)
            print(f"{disk.slot}: export is offline")
        if mounted:
            unmount(host)
        tracked.unlink(missing_ok=True)
        if not identity:
            return

        secure_directory(host, 0)
        node, generation = identity
        uuid = subprocess.check_output(
            ("blkid", "-p", "-s", "UUID", "-o", "value", "--", node), text=True, timeout=5,
        ).strip()
        if uuid.lower() != disk.uuid.lower():
            raise RuntimeError(f"device UUID does not match {disk.slot}")
        if device_in_use(node):
            raise RuntimeError(f"device already mounted outside Nido's management for {disk.slot}")
        base_flags = f"{disk.mode},nodev,nosuid,noexec"
        if disk.filesystem == "ntfs":
            options = f"{base_flags},norecover,uid=1001,gid={self.gid},fmask=0137,dmask=0027"
            driver = "ntfs-3g"
        else:
            options = base_flags + (",noload" if disk.mode == "ro" else "")
            driver = "ext4"
        try:
            run("mount", "-t", driver, "-o", options, node, host)
            mounted = mount_at(host)
            if not mounted:
                raise RuntimeError(f"mount command did not produce a mount at {host}")
            tracked.write_text(f"{mounted.id} {generation}\n")
            run("mount", "-i", "-o", f"remount,bind,{base_flags},nosymfollow", host)
            if device_identity(disk) != identity or not self.valid_host(disk, mount_at(host), node):
                raise RuntimeError(f"mount verification failed at {host}")
            publish(host, self.staging / disk.slot, target)
        except (OSError, RuntimeError, subprocess.SubprocessError):
            if mount_at(host):
                unmount(host)
            tracked.unlink(missing_ok=True)
            raise
        print(f"{disk.slot}: verified read-only export is online")

    def remove_disk(self, disk):
        target = self.exports / disk.slot
        if mount_at(target):
            unmount(target)
        host = HOST_ROOT / disk.slot
        tracked = self.staging / f"{disk.slot}.mount"
        mounted = mount_at(host)
        recorded = tracked.read_text().split() if tracked.exists() else []
        if mounted:
            if len(recorded) != 2 or mounted.id != recorded[0]:
                raise RuntimeError(f"refusing to unmount a mount not created by Nido at {host}")
            unmount(host)
        tracked.unlink(missing_ok=True)

    def eject(self, slot, *, announce=True):
        self.verify_tree()
        disk = next((disk for disk in read_config(self.config) if disk.slot == slot), None)
        if disk is None:
            raise ValueError(f"unknown disk slot: {slot}")
        identity = device_identity(disk)
        if identity:
            (self.staging / f"{slot}.eject").write_text(identity[1])
        self.remove_disk(disk)
        (self.staging / f"{slot}.error").unlink(missing_ok=True)
        if announce:
            print(f"{slot}: safely unmounted")

    @staticmethod
    def valid_host(disk, mounted, node):
        fs_types = {"ext4"} if disk.filesystem == "ext4" else {"fuseblk"}
        return (
            mounted is not None and mounted.root == "/" and mounted.filesystem in fs_types
            and Path(mounted.source).resolve() == node
            and (SAFE_FLAGS | {disk.mode}) <= mounted.flags and disk.mode in mounted.fs_flags
        )

    def stop(self):
        tree = mount_at(self.runtime)
        if not tree:
            return
        self.verify_tree()
        failed = False
        for disk in read_config(self.config):
            try:
                self.remove_disk(disk)
            except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                print(f"{disk.slot}: {exc}", file=sys.stderr)
                failed = True
        if failed:
            raise RuntimeError("one or more disks could not be safely unmounted")
        unmount(self.exports)
        unmount(self.runtime)


def main():
    action, config, runtime, gid, *extra = sys.argv[1:]
    disks = Disks(Path(runtime), int(gid))
    try:
        with disk_lock(disks.runtime):
            if action == "start":
                disks.start(Path(config))
            elif action == "refresh":
                if not disks.refresh(Path(config)):
                    sys.exit(1)
            elif action == "stop":
                disks.stop()
            elif action == "eject" and len(extra) == 1:
                disks.eject(extra[0])
            else:
                raise ValueError(f"invalid action: {action}")
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))


if __name__ == "__main__":
    main()
