import contextlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

from deploy import disks
from nido.cli import DISK_HEADER, parser, share_row
from nido.config import overlap_warnings
from nido.node import CommandError, Node
from nido.openlist import OpenList, OpenListError
from nido.tui import Dashboard


class ShareTests(unittest.TestCase):
    def test_overlap_requires_explicit_confirmation_for_add_and_edit(self):
        screen = Mock()
        screen.getmaxyx.return_value = (24, 80)
        screen.get_wch.side_effect = ["\n", "\x1b", "Y", "n"]
        dashboard = Dashboard(screen, Mock(), Mock())
        dashboard.call = Mock()
        dashboard.refresh = Mock()
        dashboard.choose_mode = Mock(return_value="rw")
        dashboard.rows = [
            dict(name="whole", slot="disk", directory=".", mount_path="/LocalDisk", mode="ro", source_mode="rw"),
            dict(name="backup", slot="disk", directory="Backups", mount_path="/Backups", mode="ro"),
        ]
        dashboard.manage_share("e")
        dashboard.call.assert_not_called()
        shown = " ".join(c.args[2] for c in screen.addnstr.call_args_list)
        self.assertIn("/LocalDisk/Backups (rw)", shown)
        self.assertIn("/Backups (ro)", shown)
        dashboard.manage_share("e")
        dashboard.call.assert_called_once_with("share.mode", name="whole", mode="rw")
        dashboard.choose_directory = Mock(return_value=(
            dict(name="disk", source="disk", path="/mnt/nido-disks/disk", mode="rw"), "Other"))
        dashboard.ask = Mock(side_effect=["other", "/Other"])
        dashboard.add_share()
        self.assertEqual(dashboard.call.call_count, 1)

    def test_overlap_uses_source_components_and_local_roots(self):
        a = disks.Share("a", "media", "dir", "/A")
        b = disks.Share("b", "media", "directory", "/B", "rw")
        c = disks.Share("c", "second", ".", "/C", "rw")
        self.assertFalse(overlap_warnings([a, b, c]))
        parent = disks.Share("parent", "one", "dir", "/Parent", "rw", local_path="/srv/data")
        child = disks.Share("child", "two", ".", "/Child", local_path="/srv/data/dir/sub")
        self.assertIn("/Parent/sub (rw)", overlap_warnings([child, parent])[0])
        same = disks.Share("same", "media", "dir", "/Same")
        self.assertTrue(overlap_warnings([same, a], focus="a"))
        self.assertFalse(overlap_warnings([same, a]))

    def test_select_disk_root_and_edit_share_mode(self):
        self.assertNotIn("OPENLIST", DISK_HEADER)
        self.assertIn("FILESYSTEM", DISK_HEADER)
        dashboard = Dashboard(Mock(), Mock(), Mock())
        source = {"name": "media", "source": "disk", "path": "/mnt/nido-disks/media", "mode": "rw", "online": True}
        dashboard.call = Mock(side_effect=[[source], {"published": True}, {"mode": "rw"}])
        dashboard.modal_rows = Mock(side_effect=[(" ", 0), ("\n", 0)])
        dashboard.ask = Mock(side_effect=["whole", "/LocalDisk"])
        dashboard.add_share()
        dashboard.call.assert_called_with("share.add", name="whole", slot="media", directory=".", source="disk",
                                          mount_path="/LocalDisk", mode="ro", expected_path=source["path"])
        dashboard.rows = [{"name": "whole", "slot": "media", "directory": ".", "mount_path": "/LocalDisk",
                           "pending": False, "published": True, "mode": "ro", "source_mode": "rw"}]
        self.assertIn("media:/ ", share_row(dashboard.rows[0]))
        dashboard.choose_mode = Mock(return_value="rw")
        dashboard.refresh = Mock()
        dashboard.manage_share("e")
        dashboard.call.assert_called_with("share.mode", name="whole", mode="rw")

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
            self.assertNotIn("local_path", json.loads(config.read_text())[0])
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
            with (patch("nido.node.require_linux"), patch.object(node, "session", contextlib.nullcontext),
                  patch.object(node, "lock", contextlib.nullcontext),
                  patch.object(node, "eject_active") as eject,
                  self.assertRaisesRegex(CommandError, "Change this disk's read-write shares")):
                node.disk_mode("disk", "ro")
            eject.assert_not_called()
            self.assertEqual(disks.read_config(config), original)

    def test_cli_and_tui_submit_the_same_share_fields(self):
        parsed = vars(parser().parse_args(
            ["share", "add", "backup", "data", "backups", "/Backup", "--source", "local", "--mode", "rw"]
        ))
        self.assertEqual(parsed["action"], "share.add")
        expected = {key: parsed[key] for key in ("name", "slot", "directory", "mount_path", "mode", "source")}
        expected["expected_path"] = "/srv/data"
        dashboard = Dashboard(Mock(), Mock(), Mock())
        dashboard.view = "shares"
        sources = [
            {"name": "disk", "source": "disk", "path": "/mnt/nido-disks/disk", "mode": "ro", "online": True},
            {"name": "data", "source": "local", "path": "/srv/data", "mode": "rw", "online": True},
        ]
        dashboard.call = Mock(side_effect=[sources, ["backups"], {"published": True}])
        dashboard.modal_rows = Mock(side_effect=[("\n", 1), (" ", 1), ("\n", 1)])
        dashboard.ask = Mock(side_effect=["bad/id", "backup", "/Bad//Path", "/Backup"])
        dashboard.draw = Mock()
        dashboard.add_share()
        self.assertEqual(dashboard.call.call_args_list, [
            call("share.sources"),
            call("share.browse", source="local", root="data", directory=".", expected_path="/srv/data"),
            call("share.add", **expected),
        ])
        self.assertEqual(dashboard.draw.call_count, 2)

    def test_directory_browser_recognizes_backspace_from_different_terminals(self):
        keys = Mock(A_BOLD=1, A_DIM=2, A_REVERSE=4, KEY_BACKSPACE=263, KEY_LEFT=260)
        screen = Mock()
        screen.getmaxyx.return_value = (24, 80)
        dashboard = Dashboard(screen, keys, Mock())
        for key in (keys.KEY_BACKSPACE, "\b", "\x7f"):
            with self.subTest(key=key):
                screen.get_wch.return_value = key
                self.assertEqual(
                    dashboard.modal_rows("Choose a folder", "/", ["Select this folder"], "", backspace_back=True),
                    (keys.KEY_LEFT, 0),
                )
