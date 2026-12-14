import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from deploy import disks


class DiskConfigTests(unittest.TestCase):
    def parse(self, contents):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "disks.conf"
            config.write_text(contents)
            return disks.read_config(config)

    def test_preserves_explicit_host_modes(self):
        result = self.parse("disk 0123 ntfs ro\nbackup aabb ext4 rw # backup writer\n")
        self.assertEqual(
            result,
            [disks.Disk("disk", "0123", "ntfs", "ro"), disks.Disk("backup", "aabb", "ext4", "rw")],
        )

    def test_rejects_unsafe_or_duplicate_definitions(self):
        for contents in (
            "disk 0123 ntfs",
            "../disk 0123 ntfs rw",
            "disk ../0123 ntfs rw",
            "disk 0123 ext4 auto",
            "disk 0123 ntfs ro\ndisk abcd ext4 ro",
            "disk abcd ntfs ro\nbackup ABCD ext4 rw",
        ):
            with self.subTest(contents=contents), self.assertRaises(ValueError):
                self.parse(contents)


class SharePublicationTests(unittest.TestCase):
    def test_never_publishes_a_writable_staged_bind(self):
        source = Path("/mnt/source")
        staged = Path("/run/staging/disk")
        target = Path("/run/shares/disk")
        writable = disks.Mount("1", "/", {"rw"}, (), "ext4", "/dev/fixture", {"rw"}, "7:1")
        with (
            patch.object(disks, "mount_at", side_effect=[None, None, writable, writable]),
            patch.object(disks, "run") as run,
            patch.object(disks, "unmount") as unmount,
            self.assertRaisesRegex(RuntimeError, "read-only export"),
        ):
            disks.publish(source, staged, target, flags=disks.SAFE_FLAGS | {"ro"},
                          expected=(writable.device, writable.root, writable.source))
        self.assertFalse(any("--move" in call.args for call in run.call_args_list))
        unmount.assert_called_once_with(staged)
