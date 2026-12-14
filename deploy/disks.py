#!/usr/bin/env python3
"""Mount verified local filesystems and publish restricted directory exports."""

import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path


HOST_ROOT = Path("/mnt/nido-disks")
SAFE_FLAGS = {"nodev", "nosuid", "noexec", "nosymfollow"}
EXPORT_FLAGS = SAFE_FLAGS | {"ro"}
SLOT_NAME = re.compile(r"[a-z][a-z0-9-]{0,31}")


@dataclass(frozen=True)
class Disk:
    slot: str
    uuid: str
    filesystem: str
    mode: str

    @property
    def device(self):
        return Path("/dev/disk/by-uuid") / self.uuid


@dataclass(frozen=True)
class Share:
    name: str
    slot: str
    directory: str
    mount_path: str
    mode: str = "ro"
    pending: bool = False
    local_path: str = ""

    def __post_init__(self):
        validate_name(self.name)
        validate_name(self.slot)
        if self.mode not in ("ro", "rw"):
            raise ValueError("Share mode must be ro or rw")
        if type(self.pending) is not bool:
            raise ValueError("Invalid share publication state")
        validate_directory(self.directory)
        validate_mount_path(self.mount_path)
        if self.local_path:
            validate_local_path(self.local_path)

    @property
    def flags(self):
        return SAFE_FLAGS | {self.mode}

    @property
    def container_path(self):
        return "/run/nido-shares/" + self.name


def valid_path(value):
    return (
        isinstance(value, str) and bool(value) and "\\" not in value and value.isprintable()
        and all(part not in {"", ".", ".."} and part == part.strip() for part in value.split("/"))
    )


def validate_name(name):
    if not isinstance(name, str) or not SLOT_NAME.fullmatch(name):
        raise ValueError("Use 1–32 lowercase letters, digits or hyphens, starting with a letter.")


def validate_directory(directory):
    if directory != "." and not valid_path(directory):
        raise ValueError("Use a relative directory, or '.' for the selected root.")


def validate_mount_path(path):
    if not isinstance(path, str) or not path.startswith("/") or not valid_path(path[1:]) or any(c in path for c in "%?#"):
        raise ValueError("Use a path like /Backup or /Home/Backup. Avoid %, ?, # and backslashes.")


def validate_local_path(path):
    if not isinstance(path, str) or not path.startswith("/") or not valid_path(path[1:]):
        raise ValueError("Use an absolute local directory path below /.")
    protected = (
        "/dev", "/etc", "/proc", "/run", "/sys", "/opt/nido-boot", "/opt/nido-cli",
        "/var/lib/docker", "/var/lib/containerd", str(HOST_ROOT),
    )
    if any(overlapping_paths(path, directory) for directory in protected):
        raise ValueError("Choose a dedicated data directory outside system and Nido disk paths.")


@dataclass(frozen=True)
class LocalRoot:
    name: str
    path: str
    mode: str
    device: int
    inode: int

    def __post_init__(self):
        validate_name(self.name)
        validate_local_path(self.path)
        if self.mode not in ("ro", "rw") or type(self.device) is not int or type(self.inode) is not int:
            raise ValueError("Invalid local source mode or directory identity.")


def read_local_roots(path):
    if path is None or not path.exists():
        return {}
    items = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(items, list):
        raise ValueError("Local source configuration must contain a list")
    try:
        roots = [LocalRoot(**item) for item in items]
    except TypeError as exc:
        raise ValueError("Invalid local source configuration") from exc
    configured = {root.name: root for root in roots}
    if len(configured) != len(roots):
        raise ValueError("Duplicate local source name")
    return configured


def write_local_roots(path, roots):
    replace_file(path, json.dumps([asdict(root) for root in roots.values()], indent=2, ensure_ascii=False) + "\n")


def overlapping_paths(left, right):
    return left == right or left.startswith(right.rstrip("/") + "/") or right.startswith(left.rstrip("/") + "/")


def read_shares(path):
    if path is None or not path.exists():
        return []
    items = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(items, list):
        raise ValueError("Share configuration must contain a list")
    try:
        shares = [Share(**item) for item in items]
    except TypeError as exc:
        raise ValueError("Invalid share configuration") from exc
    for index, share in enumerate(shares):
        if any(other.name == share.name or overlapping_paths(other.mount_path, share.mount_path)
               for other in shares[:index]):
            raise ValueError("Duplicate share name or overlapping OpenList path")
    return shares


def write_shares(path, shares):
    entries = []
    for share in shares:
        entry = asdict(share)
        if not share.local_path:
            del entry["local_path"]
        entries.append(entry)
    replace_file(path, json.dumps(entries, indent=2, ensure_ascii=False) + "\n")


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
            not SLOT_NAME.fullmatch(slot)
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
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            if os.name == "nt" and not hasattr(os, "fchmod"):
                # Older Windows Python only supports chmod by path.
                os.chmod(pending, mode)
            else:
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
        yield mount_unescape(fields[4]), Mount(
            fields[0], mount_unescape(fields[3]), set(fields[5].split(",")), tuple(fields[6:]),
            filesystem, mount_unescape(source), set(options.split(",")), fields[2],
        )


def mount_unescape(value):
    return re.sub(r"\\([0-7]{3})", lambda match: chr(int(match[1], 8)), value)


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


def publish(source, staged, target, *, flags=EXPORT_FLAGS, expected=None):
    """Set the flags before attaching to the shared tree."""
    if mount_at(staged) or mount_at(target):
        raise RuntimeError(f"unexpected existing publication: {target}")
    if expected is None:
        run("mount", "--bind", source, staged)
    else:
        run("mount", "--no-canonicalize", "--bind", source, staged)
    try:
        run("mount", "--make-private", staged)
        run("mount", "-i", "-o", "remount,bind," + ",".join(sorted(flags)), staged)
        prepared = mount_at(staged)
        if not prepared or not flags <= prepared.flags or ("rw" in flags and "rw" not in prepared.fs_flags):
            access = "read-only" if "ro" in flags else "read-write"
            raise RuntimeError(f"could not prepare a {access} export: {target}")
        if expected and (prepared.device, prepared.root, prepared.source) != expected:
            raise RuntimeError(f"export no longer refers to the verified directory: {target}")
        run("mount", "--move", staged, target)
    finally:
        if mount_at(staged):
            unmount(staged)


def mount_id(descriptor):
    with open(f"/proc/self/fdinfo/{descriptor}", encoding="ascii") as info:
        return next((line.split()[1] for line in info if line.startswith("mnt_id:")), None)


@contextmanager
def open_directory(host, relative=".", filesystem=None):
    """Pin a directory without following symlinks, optionally restricting its mount."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    descriptor = os.open(host, flags) if not isinstance(host, int) else os.dup(host)
    try:
        parts = [] if relative == "." else relative.split("/")
        for part in [None, *parts]:
            if part is not None:
                child = os.open(part, flags, dir_fd=descriptor)
                os.close(descriptor)
                descriptor = child
            if filesystem is not None and mount_id(descriptor) != filesystem:
                raise RuntimeError("share directory crosses a mount boundary")
        yield descriptor
    finally:
        os.close(descriptor)


def local_root_identity(path):
    validate_local_path(path)
    with open_directory("/", path[1:]) as descriptor:
        info = os.fstat(descriptor)
        return info.st_dev, info.st_ino


class Disks:
    def __init__(self, runtime, gid, share_config=None):
        self.runtime = runtime
        self.exports = runtime / "exports"
        self.shares = runtime / "shares"
        self.staging = runtime / "staging"
        self.config = runtime / "active.conf"
        self.gid = gid
        self.share_config = share_config
        self.roots_config = share_config.with_name("share-roots.json") if share_config is not None else None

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
            for tree in self.trees():
                secure_directory(tree, 0o755)
                run("mount", "--bind", tree, tree)
                run("mount", "--make-shared", tree)
            for disk in disks:
                secure_directory(self.exports / disk.slot, 0)
                secure_directory(self.staging / disk.slot, 0o700)
            write_config(self.config, disks)
        except (OSError, RuntimeError, subprocess.SubprocessError):
            for tree in reversed(self.trees()):
                if mount_at(tree):
                    unmount(tree)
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

    def trees(self):
        return [self.exports, self.shares] if self.share_config is not None else [self.exports]

    def verify_share_tree(self):
        runtime = mount_at(self.runtime)
        tree = mount_at(self.shares)
        if (self.share_config is None or not runtime or not tree or tree.source != "nido-disk-tree"
                or tree.device != runtime.device or tree.root != "/shares"
                or not any(flag.startswith("shared:") for flag in tree.propagation)):
            raise RuntimeError("Share mount tree is unavailable. Install the updated node files and restart Nido.")

    def owned_host(self, disk):
        host = HOST_ROOT / disk.slot
        mounted = mount_at(host)
        identity = device_identity(disk)
        tracked = self.staging / f"{disk.slot}.mount"
        if (not identity or not mounted or not tracked.exists()
                or tracked.read_text().split() != [mounted.id, identity[1]]
                or (self.staging / f"{disk.slot}.eject").exists()
                or not self.valid_host(disk, mounted, identity[0])):
            raise RuntimeError(f"Mount disk slot {disk.slot} before publishing its directories")
        return host, mounted

    def share_source(self, share, disks, roots):
        if share.local_path:
            source = roots.get(share.slot)
            if source is None or source.path != share.local_path:
                raise RuntimeError(f"Local source {share.slot} is outside the authorized paths")
            return source
        disk = disks.get(share.slot)
        if disk is None:
            raise RuntimeError(f"Disk slot {share.slot} is not registered")
        return disk

    @contextmanager
    def source_directory(self, source, relative, mode="ro"):
        validate_directory(relative)
        if mode == "rw" and source.mode != "rw":
            raise ValueError("The selected source must allow read-write access for this share.")
        if isinstance(source, Disk):
            host, mount = self.owned_host(source)
            with open_directory(host, relative, mount.id) as descriptor:
                yield descriptor, mount, str(Path(mount.root) / relative)
            return
        with open_directory("/", source.path[1:]) as root:
            info = os.fstat(root)
            if (info.st_dev, info.st_ino) != (source.device, source.inode):
                raise RuntimeError(f"Local source {source.name} changed identity")
            identifier = mount_id(root)
            match = next(((target, mount) for target, mount in mounts() if mount.id == identifier), None)
            if match is None:
                raise RuntimeError(f"Local source {source.name} no longer has a mounted filesystem")
            target, mount = match
            if mode == "rw" and ("rw" not in mount.flags or "rw" not in mount.fs_flags):
                raise ValueError("The selected local filesystem is mounted read-only.")
            with open_directory(root, relative, mount.id) as descriptor:
                expected = Path(mount.root) / Path(source.path).relative_to(target) / relative
                yield descriptor, mount, str(expected)

    def share_online(self, share, source):
        if source is None:
            return False
        try:
            with self.source_directory(source, share.directory, share.mode) as (_, host, root):
                return self.share_mounted(share, host, root)
        except (OSError, RuntimeError, ValueError):
            return False

    def share_mounted(self, share, host, root):
        mounted = mount_at(self.shares / share.name)
        return bool(mounted and (mounted.device, mounted.root, mounted.source) == (
            host.device, root, host.source,
        ) and share.flags <= mounted.flags and (share.mode == "ro" or "rw" in mounted.fs_flags))

    def unpublish_share(self, share):
        target = self.shares / share.name
        if mount_at(target):
            unmount(target)

    def publish_share(self, share, source):
        self.verify_share_tree()
        target = self.shares / share.name
        staged = self.staging / ("share-" + share.name + ".stage")
        with self.source_directory(source, share.directory, share.mode) as (descriptor, host, root):
            if self.share_mounted(share, host, root):
                return
            self.unpublish_share(share)
            secure_directory(target, 0)
            secure_directory(staged, 0o700)
            pinned = Path(f"/proc/{os.getpid()}/fd/{descriptor}")
            publish(pinned, staged, target, flags=share.flags, expected=(host.device, root, host.source))
        if not self.share_online(share, source):
            self.unpublish_share(share)
            raise RuntimeError(f"Share {share.name} failed the published mount checks")

    def revoke_disk_shares(self, slot):
        for share in read_shares(self.share_config):
            if share.slot == slot and not share.local_path:
                self.unpublish_share(share)

    def refresh_shares(self, disks):
        if self.share_config is None:
            return True
        self.verify_share_tree()
        healthy = True
        slots = {disk.slot: disk for disk in disks}
        roots = read_local_roots(self.roots_config)
        for share in read_shares(self.share_config):
            if not mount_at(self.shares / share.name):
                secure_directory(self.shares / share.name, 0)
            error = self.staging / ("share-" + share.name + ".error")
            if share.pending:
                self.unpublish_share(share)
                continue
            try:
                source = self.share_source(share, slots, roots)
                if isinstance(source, Disk):
                    self.owned_host(source)
            except RuntimeError as exc:
                self.unpublish_share(share)
                replace_file(error, str(exc))
                continue
            try:
                self.publish_share(share, source)
                error.unlink(missing_ok=True)
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
                self.unpublish_share(share)
                replace_file(error, str(exc))
                healthy = False
        return healthy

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
        disks = read_config(self.config)
        for disk in disks:
            error = self.staging / f"{disk.slot}.error"
            try:
                self.refresh_disk(disk)
                error.unlink(missing_ok=True)
            except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                print(f"{disk.slot}: {exc}", file=sys.stderr)
                replace_file(error, str(exc))
                healthy = False
        return self.refresh_shares(disks) and healthy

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
            self.revoke_disk_shares(disk.slot)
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

        self.revoke_disk_shares(disk.slot)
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
            if disk.mode == "rw" and ("rw" not in mounted.flags or "rw" not in mounted.fs_flags):
                raise RuntimeError(f"{disk.filesystem.upper()} mounted {disk.slot} read-only; read-write access was refused")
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
        self.revoke_disk_shares(disk.slot)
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
        for share in read_shares(self.share_config):
            if share.local_path:
                self.unpublish_share(share)
        for disk in read_config(self.config):
            try:
                self.remove_disk(disk)
            except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                print(f"{disk.slot}: {exc}", file=sys.stderr)
                failed = True
        if failed:
            raise RuntimeError("one or more disks could not be safely unmounted")
        for tree in reversed(self.trees()):
            if mount_at(tree):
                unmount(tree)
        unmount(self.runtime)


def main():
    action, config, runtime, gid, *extra = sys.argv[1:]
    share_config = None
    if extra and extra[0] == "--shares":
        share_config = Path(extra[1])
        extra = extra[2:]
    disks = Disks(Path(runtime), int(gid), share_config)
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
