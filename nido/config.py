"""Portable storage intent. Never serialize credentials or live mount identities."""

import json
import tomllib
from dataclasses import dataclass, replace
from itertools import combinations
from pathlib import PurePosixPath

from deploy import disks as storage


def overlap_warnings(shares, *, focus=None):
    """Compare source paths, independent of the virtual OpenList paths."""
    warnings = []
    for a, b in combinations(shares, 2):
        if focus is not None and focus not in (a.name, b.name):
            continue
        if bool(a.local_path) != bool(b.local_path) or (not a.local_path and a.slot != b.slot):
            continue
        left = PurePosixPath(a.local_path, a.directory)
        right = PurePosixPath(b.local_path, b.directory)
        if left.is_relative_to(right):
            a, b, left, right = b, a, right, left
        elif not right.is_relative_to(left):
            continue
        alias = str(PurePosixPath(a.mount_path) / right.relative_to(left))
        message = f"{alias} ({a.mode}) and {b.mount_path} ({b.mode}) point to the same folder."
        if a.mode != b.mode:
            writable = alias if a.mode == "rw" else b.mount_path
            message += f" Users with write access via {writable} can change files visible through both paths."
        elif focus is None:
            continue
        elif a.mode == "rw":
            message += " Writes through either path affect both views."
        warnings.append(message)
    return warnings


@dataclass(frozen=True)
class Config:
    disks: tuple[storage.Disk, ...] = ()
    shares: tuple[storage.Share, ...] = ()

    @classmethod
    def current(cls, path):
        return cls(tuple(storage.read_config(path)), tuple(
            replace(s, pending=False) for s in storage.read_shares(path.with_name("shares.json"))
        ))

    def matches(self, other):
        return set(self.disks) == set(other.disks) and set(self.shares) == set(other.shares)

    def render(self):
        lines = ["version = 1"]

        def table(kind, **fields):
            lines.extend(("", f"[[{kind}]]"))
            for key, value in fields.items():
                lines.append(f"{key} = {json.dumps(value, ensure_ascii=False)}")

        for disk in self.disks:
            table("disks", name=disk.slot, uuid=disk.uuid, filesystem=disk.filesystem, mode=disk.mode)
        for share in self.shares:
            prefix = "local:" if share.local_path else ""
            directory = "" if share.directory == "." else share.directory
            extra = {"local_path": share.local_path} if share.local_path else {}
            table("shares", name=share.name, source=f"{prefix}{share.slot}:/{directory}",
                  path=share.mount_path, mode=share.mode, **extra)
        return "\n".join(lines) + "\n"


def rows(data, key, required, optional):
    items = data.get(key, [])
    if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
        raise ValueError(f"Use [[{key}]] tables.")
    for index, item in enumerate(items, 1):
        if (not required <= item.keys() <= required | optional
                or any(not isinstance(v, str) or not v for v in item.values())):
            raise ValueError(f"Check required fields, unknown keys and string values in {key} #{index}.")
        yield item


def parse(text):
    data = tomllib.loads(text)
    if type(data.get("version")) is not int or data["version"] != 1:
        raise ValueError("Expected version = 1 in nido.toml.")
    if data.keys() - {"version", "disks", "shares"}:
        raise ValueError("Unknown top-level key in nido.toml.")
    definitions = []
    for row in rows(data, "disks", {"name", "uuid", "filesystem"}, {"mode"}):
        fields = (row["name"], row["uuid"], row["filesystem"], row.get("mode", "ro"))
        if any("#" in field or any(c.isspace() for c in field) for field in fields):
            raise ValueError("Invalid disk field.")
        definitions.append(" ".join(fields))
    registered = storage.parse_config("\n".join(definitions), "nido.toml")
    slots = {disk.slot: disk for disk in registered}
    shares = []
    for row in rows(data, "shares", {"name", "source", "path"}, {"mode", "local_path"}):
        source = row["source"]
        local = source.startswith("local:") and not source.startswith("local:/")
        slot, separator, relative = (source.removeprefix("local:") if local else source).partition(":/")
        if not separator or relative == "." or local != ("local_path" in row):
            raise ValueError("Use slot:/directory or local:name:/directory with local_path.")
        share = storage.Share(row["name"], slot, relative or ".", row["path"], row.get("mode", "ro"),
                            local_path=row.get("local_path", ""))
        if not local and slot not in slots:
            raise ValueError(f"Unknown disk {slot} for share {share.name}.")
        if not local and share.mode == "rw" and slots[slot].mode != "rw":
            raise ValueError(f"Share {share.name} requires a writable disk.")
        if any(s.name == share.name or storage.overlapping_paths(s.mount_path, share.mount_path) for s in shares):
            raise ValueError("Duplicate share name or overlapping OpenList path.")
        shares.append(share)
    return Config(tuple(registered), tuple(shares))
