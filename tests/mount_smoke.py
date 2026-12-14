"""Run as root via unshare --mount --propagation private in a disposable Linux environment."""

import errno
import json
import os
import tempfile
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

from deploy import disks
from nido.config import Config, parse
from nido.node import Node
from nido.openlist import OpenList, marker


def check(directory):
    node = Node(directory, directory / "runtime")
    path = directory / "disks.conf"
    path.write_text("")
    node.env.write_text(f'NIDO_DISKS_CONFIG="{path}"\n')
    node.state = Mock(return_value="active")
    node.container = Mock(return_value="container")
    node.verify_container_share = Mock()
    api = Mock(spec=OpenList)
    api.owned = OpenList.owned
    api.storages.return_value = []

    def ensure(share, old):
        api.storages.return_value = [{
            "id": 1, "driver": "Local", "mount_path": share.mount_path, "remark": marker(share),
            "addition": json.dumps({"root_folder_path": share.container_path}), "status": "work",
        }]

    api.ensure.side_effect = ensure
    api.remove.side_effect = lambda share: api.storages.return_value.clear()
    node.openlist = lambda: api
    backend, _, _ = node.share_context()
    data = directory / "data"
    data.mkdir()
    (data / "backup").mkdir()
    share = disks.Share("backup", "data", "backup", "/Backup", local_path=str(data))
    backend.prepare([])
    try:
        node.allow_share_root("data", str(data), mode="rw")
        disks.replace_file(node.toml, Config((), (share,)).render())
        assert node.plan()["changes"][0]["command"] == "share.add"
        assert node.apply(yes=True)["healthy"]
        target = backend.shares / "backup" / "probe"
        try:
            target.write_text("unexpected")
        except OSError as exc:
            assert exc.errno == errno.EROFS
        else:
            raise AssertionError("Read-only publication accepted a write")
        node.share_mode("backup", "rw")
        assert parse(node.read_intent()).shares == (replace(share, mode="rw"),)
        target.write_text("sample")
        assert (data / "backup/probe").read_text() == "sample"
        assert not node.apply()["changes"]
        node.revoke_share_root("data")
        assert not disks.mount_at(target.parent)
        assert node.plan()["problems"]
        node.allow_share_root("data", str(data), "rw")
        disks.replace_file(node.toml, Config((), (share,)).render())
        assert node.apply(yes=True)["healthy"]
        assert "ro" in disks.mount_at(target.parent).flags
        disks.replace_file(node.toml, Config().render())
        assert node.apply(yes=True, prune=True)["healthy"]
        assert not disks.mount_at(target.parent)
        assert (data / "backup/probe").read_text() == "sample"
        print("PASS: bind mounts, read-only denial, write, revoke, resync, downgrade, prune, data retained")
    finally:
        for item in disks.read_shares(backend.share_config):
            backend.unpublish_share(item)
        backend.stop()


if __name__ == "__main__":
    if os.geteuid() or os.stat("/proc/self/ns/mnt") == os.stat("/proc/1/ns/mnt"):
        raise SystemExit("Use a private mount namespace as root.")
    with tempfile.TemporaryDirectory(dir="/tmp") as temporary:
        root = Path(temporary)
        with patch.object(disks, "HOST_ROOT", root / "slots"):
            check(root)
