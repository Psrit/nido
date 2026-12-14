"""Exercise a synthetic ext4 disk inside a private Linux mount namespace."""

import errno
import os
import subprocess
import tempfile
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from deploy import disks
from nido.node import Node


def exercise(root, device):
    uuid = subprocess.check_output(["blkid", "-p", "-s", "UUID", "-o", "value", device], text=True).strip()
    disk = disks.Disk("media", uuid, "ext4", "rw")
    config = root / "disks.conf"
    disks.write_config(config, [disk])
    node = Node(etc=root, runtime=root / "runtime")
    backend = disks.Disks(node.runtime, 1001, root / "shares.json")
    host = disks.HOST_ROOT / disk.slot
    whole = disks.Share("whole", disk.slot, ".", "/LocalDisk")
    backup = disks.Share("backup", disk.slot, "Backups", "/Backups", "rw")
    backend.prepare([disk])
    try:
        assert backend.refresh(config)
        assert node.disk_status(disk)["verified"]
        assert not (node.runtime / "exports").exists()
        assert not list(backend.shares.iterdir())
        (host / "Backups").mkdir()
        disks.write_shares(backend.share_config, [whole, backup])
        assert backend.refresh(config)
        assert backend.share_online(whole, disk) and backend.share_online(backup, disk)
        shared = backend.shares / "whole" / "Backups" / "sample"
        (backend.shares / "backup" / "sample").write_text("one")
        assert shared.read_text() == "one"
        try:
            shared.write_text("blocked")
        except OSError as exc:
            assert exc.errno == errno.EROFS
        else:
            raise AssertionError("Root share accepted a write")
        writable = replace(whole, mode="rw")
        disks.write_shares(backend.share_config, [writable, replace(backup, mode="ro")])
        assert backend.refresh(config)
        shared.write_text("two")
        assert (backend.shares / "backup" / "sample").read_text() == "two"
        backend.eject(disk.slot)
        assert backend.refresh(config)
        assert node.disk_status(disk)["ejected"] and not disks.mount_at(host)
        assert all(not disks.mount_at(backend.shares / name) for name in ("backup", "whole"))
        (backend.staging / "media.eject").unlink()
        assert backend.refresh(config) and shared.read_text() == "two"
        assert backend.share_online(writable, disk)
        backend.stop()
        backend.start(config)
        assert backend.share_online(writable, disk) and shared.read_text() == "two"
        print("PASS: host-only mount, root and child access, ejection, remount and restart")
    finally:
        backend.stop()


if __name__ == "__main__":
    if os.geteuid() or os.stat("/proc/self/ns/mnt") == os.stat("/proc/1/ns/mnt"):
        raise SystemExit("Use a private mount namespace as root.")
    with tempfile.TemporaryDirectory(dir="/tmp") as temporary:
        root = Path(temporary)
        image = root / "disk.img"
        with image.open("xb") as file:
            file.truncate(64 << 20)
        subprocess.run(["mkfs.ext4", "-q", image], check=True)
        device = Path(subprocess.check_output(["losetup", "--find", "--show", image], text=True).strip())
        try:
            with patch.object(disks, "HOST_ROOT", root / "slots"), patch.object(disks.Disk, "device", device):
                exercise(root, device)
        finally:
            subprocess.run(["losetup", "-d", device], check=True)
