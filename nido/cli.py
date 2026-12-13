"""Versioned local command interface for Nido."""

import argparse
import json
import subprocess
import sys

from nido.node import CommandError, Node

COMMANDS = {
    "node.init": "initialize",
    "node.status": "status",
    "disk.scan": "scan",
    "disk.list": "list_disks",
    "disk.register": "register",
    "disk.mount": "disk_mount",
    "disk.unmount": "disk_unmount",
    "disk.forget": "forget",
    "disk.mode": "disk_mode",
    "share.list": "list_shares",
    "share.add": "add_share",
    "share.sync": "sync_share",
    "share.mode": "share_mode",
    "share.remove": "remove_share",
}


def execute(node, action, **arguments):
    """Execute a management command and return the same envelope used by --json."""
    response = {"version": 1, "command": action}
    try:
        result = getattr(node, COMMANDS[action])(**arguments)
    except CommandError as exc:
        return {**response, "ok": False, "error": {"code": exc.code, "message": str(exc)}}
    except PermissionError as exc:
        return {**response, "ok": False, "error": {"code": "permission", "message": str(exc)}}
    except (ValueError, KeyError) as exc:
        return {**response, "ok": False, "error": {"code": "invalid_input", "message": str(exc)}}
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        return {**response, "ok": False, "error": {"code": "operation_failed", "message": str(exc)}}
    return {**response, "ok": True, "data": result}


def add_action(group, name, help_text, action):
    parser = group.add_parser(name, help=help_text)
    parser.set_defaults(action=action)
    return parser


def parser():
    main = argparse.ArgumentParser(prog="nido", description="Manage the local Nido storage node.")
    main.add_argument("--json", action="store_true", help="emit a versioned JSON response")
    groups = main.add_subparsers(required=True, dest="group")

    node = groups.add_parser("node", help="initialize or inspect the node")
    setup = node.add_subparsers(required=True, dest="operation")
    init = add_action(setup, "init", "install and initialize the local node", "node.init")
    init.add_argument("--project-dir", help="Nido checkout that contains the deploy directory")
    init.add_argument("--operator", help="non-root Linux account with Docker access; defaults to SUDO_USER")
    init.add_argument("--project-name", help="Compose project name (default nido for a new node)")
    init.add_argument("--offline", action="store_true", help="use the preloaded offline images")
    init.add_argument("--serve-image", help="local Caddy image tag")
    init.add_argument("--no-start", action="store_true", help="install the units without starting services")
    init.add_argument("--migrate-legacy", action="store_true", help="stop the legacy unit and preserve its disk as slot disk")
    add_action(setup, "status", "show the current node and timer state", "node.status")

    disk = groups.add_parser("disk", help="manage disk slots")
    storage = disk.add_subparsers(required=True, dest="operation")
    add_action(storage, "scan", "discover ext4 and NTFS devices", "disk.scan")
    add_action(storage, "list", "show registered disks and mount state", "disk.list")
    register = add_action(storage, "register", "register a disk by filesystem UUID", "disk.register")
    register.add_argument("slot")
    register.add_argument("uuid")
    register.add_argument("filesystem", choices=("ext4", "ntfs"))
    register.add_argument("--mode", choices=("ro", "rw"), default="ro", help="host access mode (default ro)")
    add_action(storage, "mount", "mount and publish a registered disk now", "disk.mount").add_argument("slot")
    add_action(storage, "unmount", "safely eject a disk while keeping its registration", "disk.unmount").add_argument("slot")
    add_action(storage, "forget", "safely unmount a disk and remove its registration", "disk.forget").add_argument("slot")
    disk_mode = add_action(storage, "mode", "change the host mount mode for a disk slot", "disk.mode")
    disk_mode.add_argument("slot")
    disk_mode.add_argument("mode", choices=("ro", "rw"))

    share = groups.add_parser("share", help="manage OpenList shares backed by disk slots")
    sharing = share.add_subparsers(required=True, dest="operation")
    add_action(sharing, "list", "list registered shares and their published state", "share.list")
    add = add_action(sharing, "add", "publish a disk directory and create its OpenList entry", "share.add")
    add.add_argument("name")
    add.add_argument("slot")
    add.add_argument("directory", help="relative directory on the disk, or '.' for the root")
    add.add_argument("mount_path", help="OpenList path, for example /Backup")
    add.add_argument("--mode", default="ro", choices=("ro", "rw"), help="container access mode (default ro)")
    add_action(sharing, "sync", "retry publishing a registered share and its OpenList entry", "share.sync").add_argument("name")
    share_mode = add_action(sharing, "mode", "change the share's container access mode", "share.mode")
    share_mode.add_argument("name")
    share_mode.add_argument("mode", choices=("ro", "rw"))
    add_action(sharing, "remove", "remove the share and its OpenList entry", "share.remove").add_argument("name")
    groups.add_parser("tui", help="open the terminal dashboard")
    return main


def disk_row(disk):
    device = "present" if disk["present"] else "absent"
    host = disk["host_mode"] or "offline"
    export = "read-only" if disk["exported"] else "offline"
    state = disk["error"] or ("ejected" if disk["ejected"] else "")
    return f"{disk['slot']:<14} {device:<9} {host:<8} {export:<10} {state}".rstrip()


def share_row(share):
    state = "needs sync" if share["pending"] else "published" if share["published"] else "offline"
    source = share["slot"] + ":" + share["directory"]
    return f"{share['name']:<14} {source:<20} {share['mount_path']:<16} {share['mode']:<4} {state}"


def print_data(action, data):
    if action == "share.list":
        if not data:
            print("No shares registered.")
        for share in data:
            print(share_row(share))
            if share["error"]:
                print(f"  {share['error']}")
        return
    if action == "disk.list":
        if not data:
            print("No disks registered.")
            return
        print(f"{'SLOT':<14} {'DEVICE':<9} {'HOST':<8} {'OPENLIST':<10} STATUS")
        for disk in data:
            print(disk_row(disk))
    elif action == "disk.scan":
        for disk in data:
            paths = ", ".join(path for path in disk["mountpoints"] if path)
            print(disk["path"], disk["uuid"], disk["fstype"], paths or "unmounted")
        if not data:
            print("No ext4 or NTFS devices found.")
    else:
        for key, value in data.items():
            if value is not None:
                print(f"{key}={value}")


def main(argv=None):
    arguments = vars(parser().parse_args(argv))
    group = arguments.pop("group")
    output_json = arguments.pop("json")
    node = Node()
    if group == "tui":
        if output_json:
            print("The terminal dashboard requires interactive output.", file=sys.stderr)
            return 2
        from nido.tui import run

        return run(node)
    arguments.pop("operation")
    action = arguments.pop("action")
    result = execute(node, action, **arguments)
    if output_json:
        print(json.dumps(result, ensure_ascii=False))
    elif result["ok"]:
        print_data(action, result["data"])
    else:
        print(result["error"]["message"], file=sys.stderr)
    return 0 if result["ok"] else 1
