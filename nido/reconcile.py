"""Build a read-only plan from verified mounts and OpenList ownership."""

import subprocess
from dataclasses import replace

from deploy import disks
from nido.openlist import OpenList, legacy_root

PROBE_ERRORS = (OSError, RuntimeError, ValueError, subprocess.SubprocessError)
OPERATIONS = {
    "disk.register": "register",
    "disk.mount": "disk_mount",
    "disk.mode": "disk_mode",
    "disk.forget": "forget",
    "share.add": "add_share",
    "share.mode": "share_mode",
    "share.sync": "sync_share",
    "share.remove": "remove_share",
}


def step(command, **arguments):
    return {"command": command, "arguments": arguments}


def disk_changes(node, wanted, registered, disk_states, problems):
    storage = []
    devices = node.scan() if wanted else []
    for disk in wanted:
        slot = disk.slot
        previous = registered.get(slot)
        if previous and replace(previous, mode=disk.mode) != disk:
            problems.append(f"{slot}: disk identity or filesystem changed. Explicitly forget the old disk first.")
            continue
        if not previous and any(old.uuid.lower() == disk.uuid.lower() for old in registered.values()):
            problems.append(f"{slot}: UUID is already registered under a different name.")
            continue
        state = disk_states.get(slot) or node.disk_status(disk)
        if state["ejected"]:
            problems.append(f"{slot}: safely ejected. Run nido disk mount {slot} explicitly.")
            continue
        if not state["present"]:
            problems.append(f"{slot}: device missing.")
            continue
        matches = [item for item in devices if item["uuid"].lower() == disk.uuid.lower()]
        if len(matches) != 1 or matches[0]["fstype"] != disk.filesystem:
            problems.append(f"{slot}: expected one matching UUID and filesystem.")
            continue
        if not state["host_mounted"] and any(matches[0]["mountpoints"]):
            problems.append(f"{slot}: device is already mounted elsewhere.")
            continue
        if state["host_mounted"] and not state["verified"]:
            problems.append(f"{slot}: cannot verify the host mount.")
            continue
        if not previous:
            storage.append(step("disk.register", slot=slot, uuid=disk.uuid, filesystem=disk.filesystem, mode=disk.mode))
        elif previous.mode != disk.mode:
            storage.append(step("disk.mode", slot=slot, mode=disk.mode))
        if not state["verified"] or state["error"]:
            storage.append(step("disk.mount", slot=slot))

    return storage


def inspect(node, desired):
    status = node.status()
    backend, registered, shares = node.share_context()
    roots = disks.read_local_roots(backend.roots_config)
    problems = []
    removals, restrict, publish = [], [], []
    for name in ("service", "timer"):
        if status[name] != "active":
            problems.append(f"Node {name} is {status[name]}.")
    for service in ("openlist", "serve-proxy"):
        try:
            node.container(service)
        except PROBE_ERRORS as exc:
            problems.append(str(exc))
    try:
        backend.verify_tree()
        backend.verify_share_tree()
    except PROBE_ERRORS as exc:
        problems.append(str(exc))

    disk_states = {slot: node.disk_status(disk) for slot, disk in registered.items()}
    share_states = {s.name: node.share_status(backend, registered, roots, s) for s in shares}
    wanted_slots = {d.slot for d in desired.disks}
    wanted_names = {s.name for s in desired.shares}
    existing = {s.name: s for s in shares}
    entries = None
    if shares or desired.shares or (node.etc / "openlist.token").exists():
        try:
            entries = node.openlist().storages()
            for row in entries:
                root = legacy_root(row)
                if root and not row.get("disabled"):
                    problems.append(f"Legacy storage {row.get('mount_path')} still uses {root}. Run nido share adopt.")
        except PROBE_ERRORS as exc:
            problems.append(str(exc))
    for share in shares:
        if share.name not in wanted_names:
            if entries is not None:
                try:
                    OpenList.owned(share, entries, check_overlap=False)
                except PROBE_ERRORS as exc:
                    problems.append(str(exc))
            removals.append(step("share.remove", name=share.name))
    forget = [step("disk.forget", slot=slot) for slot in registered if slot not in wanted_slots]

    storage = disk_changes(node, desired.disks, registered, disk_states, problems)

    for share in desired.shares:
        name = share.name
        previous = existing.get(name)
        if previous and replace(previous, mode=share.mode, pending=False) != share:
            problems.append(f"{name}: source or path changed. Remove the old share in a separate plan first.")
            continue
        try:
            if share.local_path:
                source = backend.share_source(share, registered, roots)
                with backend.source_directory(source, share.directory, share.mode):
                    pass
            elif share.slot in registered and disk_states[share.slot]["verified"]:
                with backend.source_directory(registered[share.slot], share.directory):
                    pass
            if entries is None:
                continue
            entry = OpenList.owned(share, entries)
        except PROBE_ERRORS as exc:
            problems.append(f"{name}: {exc}")
            continue
        if previous is None:
            publish.append(step("share.add", name=name, slot=share.slot, directory=share.directory,
                                mount_path=share.mount_path, mode=share.mode,
                                source="local" if share.local_path else "disk",
                                expected_path=share.local_path or None))
            continue
        state = share_states[name]
        if not entry:
            state["openlist"] = "missing"
        elif entry.get("disabled"):
            state["openlist"] = "disabled"
        elif entry.get("status") != "work":
            state["openlist"] = "unhealthy"
        else:
            state["openlist"] = "ready"
        if previous.mode != share.mode:
            queue = restrict if share.mode == "ro" else publish
            queue.append(step("share.mode", name=name, mode=share.mode))
        if not state["published"] or state["error"] or state["openlist"] != "ready":
            publish.append(step("share.sync", name=name))
        else:
            try:
                node.verify_container_share(previous)
            except PROBE_ERRORS as exc:
                problems.append(f"{name}: {exc}")

    changes = removals + restrict + storage + publish + forget
    return {"node": status, "disks": list(disk_states.values()), "shares": list(share_states.values()),
            "changes": changes, "problems": problems, "requires_prune": bool(removals or forget),
            "healthy": not changes and not problems}
