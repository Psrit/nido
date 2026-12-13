import contextlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

from deploy import disks
from nido.cli import parser
from nido.node import CommandError, Node
from nido.openlist import OpenList, OpenListError
from nido.tui import Dashboard


class ShareTests(unittest.TestCase):
    def test_rejects_escaping_directory_and_overlapping_openlist_paths(self):
        for path in ("/etc", "../other", "a/../b", "a//b", "a\\b"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                disks.Share("backup", "media", path, "/Backup")
        with tempfile.TemporaryDirectory() as temporary:
            config = Path(temporary) / "shares.json"
            shares = [disks.Share("media", "disk", "Movies", "/Media"),
                      disks.Share("backup", "disk", "user backups", "/Backup", "rw")]
            disks.write_shares(config, shares)
            self.assertEqual(disks.read_shares(config), shares)
            disks.write_shares(config, [*shares, disks.Share("nested", "disk", ".", "/Media/More")])
            with self.assertRaisesRegex(ValueError, "overlapping"):
                disks.read_shares(config)

    def test_removal_never_deletes_an_unmanaged_storage(self):
        share = disks.Share("backup", "disk", "Backups", "/Backup", "rw")
        api = object.__new__(OpenList)
        api.storages = Mock(return_value=[{"id": 31, "driver": "Local", "mount_path": "/Backup"}])
        api.request = Mock()
        with self.assertRaisesRegex(OpenListError, "overlaps"):
            api.owned(share, api.storages())
        api.remove(share)
        api.request.assert_not_called()
        api.storages.return_value[0].update(remark="nido-managed-share:backup", addition=json.dumps(
            {"root_folder_path": "/different/path"}))
        with self.assertRaisesRegex(OpenListError, "changed outside"):
            api.remove(share)
        api.request.assert_not_called()
        api.storages.return_value[0]["addition"] = json.dumps({"root_folder_path": share.container_path})
        api.remove(share)
        api.request.assert_called_once_with("POST", "delete?id=31")

    def test_disk_read_only_change_requires_read_only_shares(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            node = Node(etc=directory, runtime=directory / "runtime")
            config = directory / "disks.conf"
            node.env.write_text(f'NIDO_DISKS_CONFIG="{config.as_posix()}"\n')
            original = [disks.Disk("disk", "ab12", "ext4", "rw")]
            disks.write_config(config, original)
            disks.write_shares(config.with_name("shares.json"), [disks.Share("backup", "disk", ".", "/Backup", "rw")])
            with (patch("nido.node.require_linux"), patch.object(node, "lock", contextlib.nullcontext),
                  patch.object(node, "eject_active") as eject):
                with self.assertRaisesRegex(CommandError, "Change this disk's read-write shares"):
                    node.disk_mode("disk", "ro")
            eject.assert_not_called()
            self.assertEqual(disks.read_config(config), original)

    def test_cli_and_tui_submit_the_same_share_fields(self):
        parsed = vars(parser().parse_args(["share", "add", "backup", "disk", "backups", "/Backup", "--mode", "rw"]))
        self.assertEqual(parsed["action"], "share.add")
        expected = {key: parsed[key] for key in ("name", "slot", "directory", "mount_path", "mode")}
        dashboard = Dashboard(Mock(), Mock(), Mock())
        dashboard.view = "shares"
        dashboard.call = Mock(side_effect=[[{"slot": "disk", "exported": True}], {"published": True}])
        dashboard.ask = Mock(side_effect=["disk", "backup", "backups", "/Backup", "rw"])
        dashboard.add_share()
        self.assertEqual(dashboard.call.call_args_list, [call("disk.list"), call("share.add", **expected)])
