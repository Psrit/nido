"""Versioned local command interface for Nido."""

import argparse
import json
import subprocess
import sys
from contextlib import redirect_stdout

from nido.node import CommandError, Node
from nido.reconcile import OPERATIONS

COMMANDS = {
    **OPERATIONS,
    "doctor": "doctor",
    "plan": "plan",
    "apply": "apply",
    "config.validate": "validate",
    "node.init": "initialize",
    "node.status": "status",
    "disk.scan": "scan",
    "disk.list": "list_disks",
    "disk.unmount": "disk_unmount",
    "share.list": "list_shares",
    "share.adopt": "adopt_share",
    "share.sources": "share_sources",
    "share.browse": "browse_share_source",
    "share.allow-root": "allow_share_root",
    "share.revoke-root": "revoke_share_root",
}


def execute(node, action, **arguments):
    """Execute a management command and return the same envelope used by --json."""
    response = {"version": 1, "command": action}
    try:
        with redirect_stdout(sys.stderr):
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
    add_action(groups, "doctor", "check node, disk and share health", "doctor")
    add_action(groups, "plan", "preview changes from /etc/nido/nido.toml", "plan")
    apply = add_action(groups, "apply", "reconcile storage with /etc/nido/nido.toml", "apply")
    apply.add_argument("--yes", action="store_true", help="confirm the current plan")
    apply.add_argument("--prune", action="store_true", help="also remove omitted shares and disk registrations")
    config = groups.add_parser("config", help="inspect declarative storage configuration")
    commands = config.add_subparsers(required=True, dest="operation")
    check = add_action(commands, "validate", "validate a TOML file without contacting a node", "config.validate")
    check.add_argument("path", nargs="?", default="/etc/nido/nido.toml")

    node = groups.add_parser("node", help="initialize or inspect the node")
    setup = node.add_subparsers(required=True, dest="operation")
    init = add_action(setup, "init", "install and initialize the local node", "node.init")
    init.add_argument("--project-dir", help="Nido checkout that contains the deploy directory")
    init.add_argument("--operator", help="non-root Linux account with Docker access; defaults to SUDO_USER")
    init.add_argument("--project-name", help="Compose project name (default nido for a new node)")
    init.add_argument("--offline", action="store_true", help="use the preloaded offline images")
    init.add_argument("--serve-image", help="local Caddy image tag")
    init.add_argument("--no-start", action="store_true", help="install the units without starting services")
    init.add_argument("--migrate-legacy", action="store_true", help="migrate legacy node settings and retire automatic disk exports")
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
    add_action(storage, "mount", "mount a registered disk on the host", "disk.mount").add_argument("slot")
    add_action(storage, "unmount", "safely eject a disk while keeping its registration", "disk.unmount").add_argument("slot")
    add_action(storage, "forget", "safely unmount a disk and remove its registration", "disk.forget").add_argument("slot")
    disk_mode = add_action(storage, "mode", "change the host mount mode for a disk slot", "disk.mode")
    disk_mode.add_argument("slot")
    disk_mode.add_argument("mode", choices=("ro", "rw"))

    share = groups.add_parser("share", help="manage OpenList shares from disks and authorized local directories")
    sharing = share.add_subparsers(required=True, dest="operation")
    add_action(sharing, "list", "list registered shares and their published state", "share.list")
    add = add_action(sharing, "add", "publish a directory and create its OpenList entry", "share.add")
    add.add_argument("name")
    add.add_argument("slot", metavar="ROOT", help="disk slot or authorized local source name")
    add.add_argument("directory", help="relative directory, or '.' for the selected root")
    add.add_argument("mount_path", help="OpenList path, for example /Backup")
    add.add_argument("--mode", default="ro", choices=("ro", "rw"), help="container access mode (default ro)")
    add.add_argument("--source", choices=("disk", "local"), default="disk")
    adopt = add_action(sharing, "adopt", "preview migration of a legacy whole-disk Local storage", "share.adopt")
    adopt.add_argument("name")
    adopt.add_argument("slot")
    adopt.add_argument("mount_path")
    adopt.add_argument("--yes", action="store_true", help="migrate in place as a read-only root share")
    add_action(sharing, "sync", "retry publishing a registered share and its OpenList entry", "share.sync").add_argument("name")
    share_mode = add_action(sharing, "mode", "change the share's container access mode", "share.mode")
    share_mode.add_argument("name")
    share_mode.add_argument("mode", choices=("ro", "rw"))
    add_action(sharing, "remove", "remove the share and its OpenList entry", "share.remove").add_argument("name")
    add_action(sharing, "sources", "list mounted disks and authorized local directories", "share.sources")
    browse = add_action(sharing, "browse", "list directories below a share source", "share.browse")
    browse.add_argument("source", choices=("disk", "local"))
    browse.add_argument("root")
    browse.add_argument("directory", default=".", nargs="?")
    allow = add_action(sharing, "allow-root", "authorize an existing local data directory", "share.allow-root")
    allow.add_argument("name")
    allow.add_argument("path")
    allow.add_argument("--mode", choices=("ro", "rw"), default="ro", help="maximum share access (default ro)")
    add_action(sharing, "revoke-root", "withdraw a local source and its exports", "share.revoke-root").add_argument("name")
    groups.add_parser("tui", help="open the terminal dashboard")
    return main


DISK_HEADER = f"{'SLOT':<14} {'DEVICE':<9} {'FILESYSTEM':<12} {'HOST':<8} STATUS"


def disk_row(disk):
    device = "present" if disk["present"] else "absent"
    host = disk["host_mode"] or "-"
    state = "online" if disk["verified"] else "offline"
    if disk["ejected"]:
        state = "ejected"
    elif disk["host_mounted"] and not disk["verified"]:
        state = "unverified"
    return f"{disk['slot']:<14} {device:<9} {disk['filesystem']:<12} {host:<8} {disk['error'] or state}"


def share_row(share):
    state = "needs sync" if share["pending"] else "published" if share["published"] else "offline"
    directory = "" if share["directory"] == "." else share["directory"]
    source = (share["local_path"] if share.get("local_path") else share["slot"] + ":") + "/" + directory
    return f"{share['name']:<14} {source:<20} {share['mount_path']:<16} {share['mode']:<4} {state}"


def print_data(action, data):
    if action in ("doctor", "plan", "apply"):
        if action == "doctor" and "node" in data:
            print("Service:", data["node"]["service"], "Timer:", data["node"]["timer"],
                  "Refresh:", data["node"].get("refresh", "unknown"))
            if data["disks"]:
                print(DISK_HEADER)
            for disk in data["disks"]:
                print(disk_row(disk))
            for share in data["shares"]:
                print(share_row(share))
                if share.get("openlist"):
                    print("  OpenList:", share["openlist"])
                if share["error"]:
                    print(" ", share["error"])
        for problem in data.get("problems", []):
            print("Blocked:", problem)
        for step in data["changes"]:
            args = (f"{k}={v!r}" for k, v in step["arguments"].items() if v is not None)
            print("Applied" if action == "apply" else "Planned", step["command"], *args)
        if data.get("requires_prune"):
            print("Removing registrations requires --prune and --yes.")
        if data["healthy"]:
            print("Healthy." if action == "doctor" else "Configuration is in sync.")
        return
    if action == "share.sources":
        for entry in data:
            state = entry["mode"] if entry["online"] else "offline"
            print(f"{entry['source']:<6} {entry['name']:<16} {state:<7} {entry['path']}")
        if not data:
            print("No share sources available.")
        return
    if action == "share.browse":
        for child in data:
            print(child)
        return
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
        print(DISK_HEADER)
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
    arguments.pop("operation", None)
    action = arguments.pop("action")
    result = execute(node, action, **arguments)
    if output_json:
        print(json.dumps(result, ensure_ascii=False))
    elif result["ok"]:
        print_data(action, result["data"])
    else:
        print(result["error"]["message"], file=sys.stderr)
    if not result["ok"]:
        return 1
    if action == "doctor" and not result["data"]["healthy"]:
        return 1
    if action == "plan" and result["data"]["problems"]:
        return 1
    return 0
