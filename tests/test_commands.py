import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from deploy import disks
from nido.cli import execute, main
from nido.node import CommandError, Node


class CommandTests(unittest.TestCase):
    def test_json_command_preserves_default_access_mode(self):
        node = Mock()
        node.register.return_value = {"slot": "media", "mode": "ro"}
        with patch("nido.cli.Node", return_value=node), contextlib.redirect_stdout(io.StringIO()) as output:
            code = main(["--json", "disk", "register", "media", "ab12", "ext4"])
        self.assertEqual(code, 0)
        node.register.assert_called_once_with(slot="media", uuid="ab12", filesystem="ext4", mode="ro")
        self.assertEqual(json.loads(output.getvalue()), {
            "version": 1, "command": "disk.register", "ok": True, "data": {"slot": "media", "mode": "ro"},
        })

    def test_command_error_keeps_its_code(self):
        node = Mock()
        node.disk_mount.side_effect = CommandError("device absent", "device_missing")
        response = execute(node, "disk.mount", slot="media")
        self.assertFalse(response["ok"])
        self.assertEqual(response["error"], {"code": "device_missing", "message": "device absent"})

    def test_root_config_changes_are_not_applied_when_eject_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            node = Node(etc=directory, runtime=directory / "runtime")
            config = directory / "disks.conf"
            node.env.write_text(f'NIDO_DISKS_CONFIG="{config.as_posix()}"\n')
            config.write_text("# keep this\nmedia ab12 ext4 ro\n")
            with (patch("nido.node.require_linux"), patch.object(node, "session", contextlib.nullcontext),
                  patch.object(node, "lock", return_value=contextlib.nullcontext()),
                  patch.object(node, "eject_active", side_effect=CommandError("busy", "busy")),
                  self.assertRaisesRegex(CommandError, "busy")):
                node.forget("media")
            self.assertEqual(config.read_text(), "# keep this\nmedia ab12 ext4 ro\n")

    def test_disk_mode_restores_original_mount_after_write_access_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            node = Node(etc=directory, runtime=directory / "runtime")
            config = directory / "disks.conf"
            node.env.write_text(f'NIDO_DISKS_CONFIG="{config.as_posix()}"\nNIDO_RUN_USER=operator\n')
            original = "# keep this\nmedia ab12 ntfs ro\n"
            config.write_text(original)
            attempted_modes = []

            def refresh(_backend, path):
                attempted_modes.append(disks.read_config(path)[0].mode)

            with (patch("nido.node.require_linux"), patch.object(node, "session", contextlib.nullcontext),
                  patch("nido.node.command", return_value="1000"),
                  patch.object(node, "lock", side_effect=contextlib.nullcontext),
                  patch.object(node, "eject_active"),
                  patch.object(disks.Disks, "refresh", autospec=True, side_effect=refresh),
                  patch.object(node, "disk_status", side_effect=[
                      {"host_mounted": True},
                      {"exported": False, "error": "NTFS mounted media read-only"},
                      {"exported": True},
                  ]), self.assertRaisesRegex(CommandError, "NTFS.*media is back online in ro")):
                node.disk_mode("media", "rw")
            self.assertEqual(attempted_modes, ["rw", "ro"])
            self.assertEqual(config.read_text(), original)

    def test_persistent_configuration_adds_slots_to_running_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            backend = disks.Disks(Path(tmp), 1001)
            old = disks.Disk("media", "ab12", "ntfs", "ro")
            new = disks.Disk("backup", "ab34", "ext4", "rw")
            with (patch.object(disks, "read_config", return_value=[old]),
                  patch.object(disks, "secure_directory") as create,
                  patch.object(disks, "write_config") as save,
                  patch.object(backend, "remove_disk") as remove):
                backend.sync_config([old, new])
            self.assertEqual([call.args[0].name for call in create.call_args_list], ["backup", "backup"])
            save.assert_called_once_with(backend.config, [old, new])
            remove.assert_not_called()
