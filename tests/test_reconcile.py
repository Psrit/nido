import contextlib
import io
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

from deploy import disks
from nido.cli import execute, main
from nido.config import Config, parse
from nido.node import CommandError, Node, Storage
from nido.openlist import OpenList, marker
from nido.tui import Dashboard

DISK = disks.Disk("media", "ab12", "ext4", "rw")
SHARE = disks.Share("backup", "media", "backup", "/Backup", "rw")
TARGET = Config((DISK,), (SHARE,))


def commands(report):
    return [item["command"] for item in report["changes"]]


def entry(share):
    return {"id": 1, "remark": marker(share), "mount_path": share.mount_path,
            "driver": "Local", "status": "work",
            "addition": json.dumps({"root_folder_path": share.container_path})}


class ReconcileTests(unittest.TestCase):
    """Exercise real registrations and command dispatch with synthetic devices."""

    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.node = node = Node(directory, directory / "runtime")
        self.path = directory / "disks.conf"
        self.path.write_text("")
        node.env.write_text(f'NIDO_DISKS_CONFIG="{self.path.as_posix()}"\nNIDO_RUN_USER=operator\n')
        self.enterContext(patch("nido.node.require_linux"))
        node.session = lambda **kwargs: contextlib.nullcontext()
        node.lock = contextlib.nullcontext
        node.read_intent = lambda: node.toml.read_text(encoding="utf-8") if node.toml.exists() else None
        node.state = Mock(return_value="active")
        node.container = Mock(return_value="container")
        node.verify_container_share = Mock()
        node.scan = Mock(return_value=[{"uuid": DISK.uuid, "fstype": "ext4", "mountpoints": []}])
        self.mounted = False
        self.ejected = False
        node.disk_status = lambda d: {
            "slot": d.slot, "host_mounted": self.mounted, "verified": self.mounted,
            "present": True, "ejected": self.ejected, "error": None, "filesystem": d.filesystem,
            "host_mode": d.mode if self.mounted else None,
        }
        self.enterContext(patch.object(disks, "device_identity", return_value=("device", "1")))
        self.enterContext(patch("nido.node.command", side_effect=self.command))
        self.enterContext(patch.object(disks.Disks, "refresh", side_effect=self.mount))
        node.eject_active = Mock(side_effect=self.eject)
        for method in ("verify_tree", "verify_share_tree"):
            self.enterContext(patch.object(disks.Disks, method))
        self.enterContext(patch.object(disks.Disks, "source_directory", return_value=contextlib.nullcontext()))
        self.published = set()
        self.enterContext(patch.object(disks.Disks, "publish_share",
                                       side_effect=lambda s, root: self.published.add(replace(s, pending=False))))
        self.enterContext(patch.object(disks.Disks, "unpublish_share",
                                       side_effect=lambda s: self.published.discard(replace(s, pending=False))))
        self.enterContext(patch.object(disks.Disks, "share_online",
                                       side_effect=lambda s, root: s in self.published))
        self.api = Mock(spec=OpenList)
        self.api.owned = OpenList.owned
        self.api.storages.return_value = []
        self.api.ensure.side_effect = lambda s, old: self.api.storages.configure_mock(return_value=[entry(s)])
        self.api.remove.side_effect = lambda s: self.api.storages.configure_mock(return_value=[])
        node.openlist = lambda: self.api
        self.intent(TARGET)

    def command(self, *args, **kwargs):
        if "--property=Result" in args:
            return "success"
        if args[:2] == ("systemctl", "reload"):
            self.mount()
        return "1001"

    def mount(self, *args):
        self.mounted = True
        self.published.update(Config.current(self.path).shares)

    def eject(self, slot):
        self.mounted = False
        self.published.clear()

    def intent(self, config):
        self.node.toml.write_text(config.render(), encoding="utf-8")

    def snapshot(self):
        return {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.path.parent.iterdir()}

    def test_read_only_preview_confirmation_apply_and_repeat(self):
        before = self.snapshot()
        expected = ["disk.register", "disk.mount", "share.add"]
        self.assertEqual(commands(self.node.plan()), expected)
        self.assertFalse(self.node.doctor()["healthy"])
        self.assertEqual(execute(self.node, "apply")["error"]["code"], "confirmation_required")
        self.assertEqual(before, self.snapshot())
        self.api.ensure.assert_not_called()
        self.assertEqual(commands(self.node.apply(yes=True)), expected)
        self.assertEqual(Config.current(self.path), TARGET)
        before = self.snapshot()
        self.assertTrue(self.node.doctor()["healthy"])
        self.assertEqual(commands(self.node.apply()), [])
        self.assertEqual(before, self.snapshot())
        self.api.ensure.assert_called_once()

    def test_access_order_and_guarded_removal(self):
        self.node.apply(yes=True)
        self.intent(Config((replace(DISK, mode="ro"),), (replace(SHARE, mode="ro"),)))
        self.assertEqual(commands(self.node.apply(yes=True)), ["share.mode", "disk.mode"])
        self.intent(TARGET)
        self.assertEqual(commands(self.node.apply(yes=True)), ["disk.mode", "share.mode"])
        self.intent(Config())
        self.assertEqual(execute(self.node, "apply", yes=True)["error"]["code"], "prune_required")
        self.api.remove.assert_not_called()
        self.assertEqual(commands(self.node.apply(yes=True, prune=True)), ["share.remove", "disk.forget"])
        self.assertEqual(Config.current(self.path), Config())

    def test_interrupted_activation_resumes_without_duplicate_registration(self):
        self.api.ensure.side_effect = RuntimeError("unavailable")
        with self.assertRaisesRegex(CommandError, "share.add failed after 2"):
            self.node.apply(yes=True)
        self.assertEqual(commands(self.node.plan()), ["share.sync"])
        self.api.ensure.side_effect = lambda s, old: self.api.storages.configure_mock(return_value=[entry(s)])
        self.node.apply(yes=True)
        self.assertEqual(Config.current(self.path), TARGET)
        self.api.storages.return_value = []
        self.assertEqual(commands(self.node.apply(yes=True)), ["share.sync"])

    def test_dangerous_changes_block_all_writes(self):
        before = self.snapshot()
        for setting in ("ejected", "other_storage", "wrong_fs", "inactive", "not_authorized"):
            with self.subTest(setting=setting):
                self.ejected = setting == "ejected"
                self.api.storages.return_value = [{"mount_path": "/Backup"}] if setting == "other_storage" else []
                self.node.scan.return_value[0]["fstype"] = "ntfs" if setting == "wrong_fs" else "ext4"
                self.node.state.return_value = "inactive" if setting == "inactive" else "active"
                if setting == "not_authorized":
                    self.intent(Config((), (replace(SHARE, local_path="/srv/private"),)))
                    before = self.snapshot()
                self.assertEqual(execute(self.node, "apply", yes=True, prune=True)["error"]["code"], "plan_blocked")
                self.assertEqual(before, self.snapshot())
                self.api.ensure.assert_not_called()

    def test_tui_and_cli_sync_but_respect_manual_edits(self):
        self.node.toml.unlink()
        dashboard = Dashboard(Mock(), Mock(), self.node)
        dashboard.call("disk.register", slot="media", uuid="ab12", filesystem="ext4", mode="rw")
        self.assertEqual(parse(self.node.read_intent()), Config((DISK,), ()))
        self.mount()
        dashboard.call("share.add", name="backup", slot="media", directory="backup", mount_path="/Backup", mode="rw")
        self.assertEqual(parse(self.node.read_intent()), TARGET)
        self.intent(Config())
        self.assertIsNone(dashboard.call("share.remove", name="backup"))
        self.assertIn("nido plan", dashboard.message)
        self.assertEqual(Config.current(self.path), TARGET)
        self.assertEqual(parse(self.node.read_intent()), Config())

    def test_init_import_and_no_overwrite(self):
        self.node.toml.unlink()
        disks.write_config(self.path, [DISK])
        with patch.object(Storage, "initialize"):
            self.node.initialize()
            self.assertEqual(parse(self.node.read_intent()), Config((DISK,), ()))
            self.intent(TARGET)
            self.node.initialize()
            self.assertEqual(parse(self.node.read_intent()), TARGET)

    def test_json_and_exit_codes(self):
        for args, code in ((["doctor"], 1), (["plan"], 0), (["apply"], 1), (["apply", "--yes"], 0),
                           (["doctor"], 0)):
            with (patch("nido.cli.Node", return_value=self.node),
                  contextlib.redirect_stdout(io.StringIO()) as output):
                self.assertEqual(main(["--json", *args]), code)
                self.assertEqual(json.loads(output.getvalue())["command"], args[0])
        self.node.toml.write_text("bad")
        self.assertFalse(self.node.doctor()["healthy"])
        self.assertFalse(execute(self.node, "apply", yes=True)["ok"])

    def test_change_during_apply_stops_before_the_next_step(self):
        original = Storage.register

        def register(node, **kwargs):
            original(node, **kwargs)
            self.intent(Config())

        with patch.object(Storage, "register", register):
            response = execute(self.node, "apply", yes=True)
        self.assertEqual(response["error"]["code"], "conflict")
        self.assertFalse(self.mounted)
        self.assertEqual(parse(self.node.read_intent()), Config())

    def test_post_check_rejects_a_missing_openlist_entry(self):
        self.api.ensure.side_effect = None
        response = execute(self.node, "apply", yes=True)
        self.assertEqual(response["error"]["code"], "not_converged")
        report = self.node.doctor()
        self.assertEqual(report["shares"][0]["openlist"], "missing")
        self.assertEqual(commands(report), ["share.sync"])

    def test_health_checks_and_identity_conflicts(self):
        self.node.apply(yes=True)
        with patch("nido.node.command", return_value="exit-code"):
            self.assertFalse(self.node.doctor()["healthy"])
        self.node.container.side_effect = CommandError("missing openlist")
        self.assertIn("missing openlist", self.node.plan()["problems"])
        self.node.container.side_effect = None
        for config in (Config((replace(DISK, uuid="1234"),), (SHARE,)),
                       Config((DISK,), (replace(SHARE, directory="other"),))):
            self.intent(config)
            self.assertEqual(execute(self.node, "apply", yes=True, prune=True)["error"]["code"], "plan_blocked")
            self.assertEqual(Config.current(self.path), TARGET)
        self.intent(TARGET)
        self.mounted = False
        self.published.clear()
        self.assertIn("disk.mount", commands(self.node.apply(yes=True)))
        self.assertTrue(self.node.doctor()["healthy"])

    def test_unshared_disk_and_root_share_use_independent_actions(self):
        self.intent(Config((DISK,), ()))
        self.assertEqual(commands(self.node.apply(yes=True)), ["disk.register", "disk.mount"])
        self.api.storages.assert_not_called()
        self.assertEqual(self.node.share_sources()[0]["name"], "media")
        self.assertFalse(self.published)
        root = disks.Share("whole", "media", ".", "/LocalDisk")
        self.intent(Config((DISK,), (root,)))
        self.assertEqual(commands(self.node.apply(yes=True)), ["share.add"])
        self.assertIn(root, self.published)
        self.node.share_mode("whole", "rw")
        self.assertEqual(parse(self.node.read_intent()).shares, (replace(root, mode="rw"),))
        self.node.remove_share("whole")
        self.assertTrue(self.mounted)
        self.assertFalse(self.published)
        self.node.eject_active.assert_not_called()

    def legacy_storage(self):
        self.intent(Config((DISK,), ()))
        self.node.apply(yes=True)
        original = {"driver": "Local", "id": 42, "mount_path": "/LocalDisk", "remark": "original",
                    "status": "work", "addition": json.dumps({"root_folder_path": "/run/nido-localdisk/media",
                                                             "show_hidden": False})}
        self.api = object.__new__(OpenList)
        self.api.storages = Mock(return_value=[original])
        self.api.request = Mock()
        return original

    def test_adopt_preserves_identity_and_retries_after_failed_update(self):
        original = self.legacy_storage()
        args = ("whole", "media", "/LocalDisk")
        (self.node.etc / "openlist.token").touch()
        before = self.snapshot()
        self.assertIn("share adopt", self.node.plan()["problems"][0])
        self.assertEqual(self.node.adopt_share(*args)["storage_id"], 42)
        self.assertEqual(before, self.snapshot())
        self.api.request.assert_not_called()
        self.api.request.side_effect = RuntimeError("offline")
        with self.assertRaisesRegex(CommandError, "Retry with share adopt"):
            self.node.adopt_share(*args, yes=True)
        self.assertTrue(self.node.list_shares()[0]["pending"])
        self.assertFalse(self.published)
        self.assertEqual(self.api.storages(), [original])

        def update(method, operation, data):
            self.assertEqual((method, operation), ("POST", "update"))
            self.api.storages.return_value = [data]

        self.api.request.side_effect = update
        state = self.node.adopt_share(*args, yes=True)
        self.assertTrue(state["published"])
        self.assertEqual(state["mode"], "ro")
        row = self.api.storages()[0]
        self.assertEqual((row["id"], row["mount_path"]), (42, "/LocalDisk"))
        self.assertIn("original", row["remark"])
        self.assertEqual(json.loads(row["addition"]), {"root_folder_path": "/run/nido-shares/whole",
                                                       "show_hidden": False})
        self.assertIn('source = "media:/"', self.node.read_intent())
        self.assertTrue(self.node.plan()["healthy"])
        self.api.request.reset_mock()
        self.node.adopt_share(*args, yes=True)
        self.api.request.assert_not_called()

    def test_adopt_refuses_unrelated_or_changed_entries(self):
        original = self.legacy_storage()
        args = ("whole", "media", "/LocalDisk")
        before = self.snapshot()
        for change in ({"driver": "Other"}, {"disabled": True}, {"id": None},
                       {"addition": json.dumps({"root_folder_path": "/run/nido-localdisk/other"})},
                       {"addition": "invalid"}, {"remark": "nido-managed-share:different"}):
            with self.subTest(change=change):
                self.api.storages.return_value = [{**original, **change}]
                with self.assertRaises(RuntimeError):
                    self.node.adopt_share(*args, yes=True)
                self.assertEqual(before, self.snapshot())
        self.api.storages.side_effect = [[original], [dict(original, id=43)]]
        with self.assertRaisesRegex(CommandError, "changed during migration"):
            self.node.adopt_share(*args, yes=True)
        self.api.request.assert_not_called()

    def test_old_service_requires_migration(self):
        self.node.helpers = self.node.etc / "helpers"
        self.node.helpers.mkdir()
        (self.node.helpers / "boot.sh").write_text("NIDO_DISK_EXPORTS=old")
        self.assertTrue(self.node.status()["legacy"])
        self.assertEqual(execute(self.node, "disk.list")["error"]["code"], "migration_required")
        self.assertFalse(self.node.doctor()["healthy"])

    def test_init_retires_old_helper_only_after_confirmation_and_shutdown(self):
        node = self.node
        node.helpers = node.etc / "helpers"
        node.units = node.etc / "units"
        node.helpers.mkdir()
        node.units.mkdir()
        helper = node.helpers / "boot.sh"
        helper.write_text("NIDO_DISK_EXPORTS=old")
        original_env = node.env.read_bytes()
        disks.write_config(self.path, [DISK])
        disks.write_shares(self.path.with_name("shares.json"), [SHARE])
        options = {"project_dir": str(Path(__file__).resolve().parents[1]), "no_start": True}
        pwd = Mock()
        pwd.getpwnam.return_value.pw_uid = 1000
        with (patch.dict("sys.modules", {"pwd": pwd}),
              patch.object(disks, "file_lock", return_value=contextlib.nullcontext()),
              patch.object(disks, "mount_at", return_value=None)):
            self.assertEqual(execute(node, "node.init", **options)["error"]["code"], "migration_required")
            options["migrate_legacy"] = True
            self.assertEqual(execute(node, "node.init", **options)["error"]["code"], "busy")
            self.assertEqual(helper.read_text(), "NIDO_DISK_EXPORTS=old")
            node.state.return_value = "inactive"
            self.assertFalse(node.initialize(**options)["legacy"])
        self.assertNotIn("compose.disks.yaml", helper.read_text())
        self.assertIn("compose.shares.yaml", helper.read_text())
        self.assertEqual(node.env.read_bytes(), original_env)
        self.assertEqual(Config.current(self.path), TARGET)
        self.assertEqual(parse(node.read_intent()), TARGET)
