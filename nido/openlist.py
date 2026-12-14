"""Manage Nido-owned local storage entries over the node's private Unix socket."""

import http.client
import json
import os
import re
import socket
import stat

from deploy.disks import overlapping_paths


class OpenListError(RuntimeError):
    pass


class UnixConnection(http.client.HTTPConnection):
    def __init__(self, path):
        super().__init__("localhost", timeout=5)
        self.path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(self.timeout)
        self.sock.connect(str(self.path))


def read_token(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as exc:
        raise OpenListError(f"Configure an OpenList administrator API token in {path} (root, mode 0600).") from exc
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or stat.S_IMODE(info.st_mode) != 0o600:
            raise OpenListError("OpenList token must be a root-owned regular file with mode 0600.")
        token = stream.read(8193).strip()
    if len(token) > 8192 or not re.fullmatch(rb"[!-~]+", token):
        raise OpenListError("OpenList token file is empty or invalid.")
    return token.decode("ascii")


def marker(share):
    return "nido-managed-share:" + share.name


def legacy_root(row):
    if row.get("driver") != "Local":
        return None
    try:
        addition = json.loads(row.get("addition", ""))
    except (TypeError, ValueError):
        return None
    root = addition.get("root_folder_path") if isinstance(addition, dict) else None
    if isinstance(root, str) and re.fullmatch(r"/run/nido-localdisk/[a-z][a-z0-9-]{0,31}/?", root):
        return root.rstrip("/")
    return None


class OpenList:
    def __init__(self, socket_path, token_path):
        self.socket_path = socket_path
        self.token = read_token(token_path)

    def request(self, method, endpoint, data=None):
        connection = UnixConnection(self.socket_path)
        try:
            connection.request(method, "/api/admin/storage/" + endpoint,
                               body=json.dumps(data) if data is not None else None,
                               headers={"Authorization": self.token, "Content-Type": "application/json"})
            response = connection.getresponse()
            if response.status != 200:
                raise OpenListError(f"OpenList storage API returned HTTP {response.status}.")
            result = json.loads(response.read(4 << 20))
        except (OSError, http.client.HTTPException, ValueError) as exc:
            raise OpenListError("OpenList storage API did not return a usable response.") from exc
        finally:
            connection.close()
        code = result.get("code") if isinstance(result, dict) else None
        if code != 200:
            status = f" ({code})" if isinstance(code, int) else ""
            raise OpenListError(f"OpenList rejected the storage operation{status}.")
        return result.get("data")

    def storages(self):
        page = 1
        found = []
        while True:
            data = self.request("GET", f"list?page={page}&per_page=100")
            if not isinstance(data, dict) or not isinstance(data.get("total"), int):
                raise OpenListError("OpenList storage list has an unexpected format.")
            entries = data.get("content") or []
            if not isinstance(entries, list) or any(not isinstance(item, dict) for item in entries):
                raise OpenListError("OpenList storage list has an unexpected format.")
            found.extend(entries)
            if len(found) >= data["total"]:
                return found
            if not entries:
                raise OpenListError("OpenList returned an incomplete storage list.")
            page += 1

    @staticmethod
    def owned(share, entries, *, check_overlap=True):
        match = None
        for row in entries:
            path = row.get("mount_path", "")
            if str(row.get("remark")).partition("\n")[0] == marker(share):
                try:
                    addition = json.loads(row.get("addition", ""))
                except (TypeError, ValueError):
                    addition = None
                if (match is not None or path != share.mount_path or row.get("driver") != "Local"
                        or not isinstance(addition, dict) or addition.get("root_folder_path") != share.container_path
                        or type(row.get("id")) is not int):
                    raise OpenListError(f"OpenList entry for {share.name} has changed outside Nido.")
                match = row
            elif check_overlap and path and overlapping_paths(path, share.mount_path):
                raise OpenListError(f"OpenList path {share.mount_path} overlaps an existing storage.")
        return match

    def adoption(self, share):
        """Prepare an in-place update only for the exact legacy Local root."""
        rows = self.storages()
        matches = [r for r in rows if r.get("mount_path") == share.mount_path]
        if len(matches) != 1:
            raise OpenListError("Expected exactly one existing storage at the selected path.")
        row = matches[0]
        if row.get("disabled") or type(row.get("id")) is not int or row["id"] <= 0:
            raise OpenListError("Expected an enabled storage with a valid ID.")
        remark = row.get("remark") or ""
        if not isinstance(remark, str):
            raise OpenListError("Invalid storage remark.")
        if remark.startswith("nido-managed-share:"):
            if self.owned(share, rows) is not row:
                raise OpenListError("Storage belongs to another share.")
            return row, None
        if legacy_root(row) != "/run/nido-localdisk/" + share.slot:
            raise OpenListError("Storage does not point to the selected legacy disk root.")
        addition = json.loads(row["addition"])
        addition["root_folder_path"] = share.container_path
        updated = dict(row, addition=json.dumps(addition), remark=marker(share) + ("\n" + remark if remark else ""))
        self.owned(share, [updated if item is row else item for item in rows])
        return row, updated

    def adopt(self, share, prepared):
        original, updated = prepared
        current, _ = self.adoption(share)
        if any(current.get(key) != original.get(key) for key in set(current) | set(original)
               if key != "mount_details"):
            raise OpenListError("Storage changed during migration. Review it before retrying.")
        if updated is None:
            self.ensure(share, current)
        else:
            self.request("POST", "update", updated)
        result = self.owned(share, self.storages())
        if (not result or result["id"] != original["id"] or result.get("disabled")
                or result.get("status") != "work"):
            raise OpenListError("Migrated storage did not pass verification.")

    def ensure(self, share, existing):
        if existing is None:
            self.request("POST", "create", {
                "driver": "Local", "mount_path": share.mount_path, "remark": marker(share),
                "disable_index": True, "cache_expiration": 0, "webdav_policy": "native_proxy",
                "addition": json.dumps({"root_folder_path": share.container_path, "thumbnail": False}),
            })
        elif existing.get("disabled"):
            self.request("POST", f"enable?id={existing['id']}")
        elif existing.get("status") != "work":
            self.request("POST", "update", existing)

    def remove(self, share):
        row = self.owned(share, self.storages(), check_overlap=False)
        if row is not None:
            self.request("POST", f"delete?id={row['id']}")
