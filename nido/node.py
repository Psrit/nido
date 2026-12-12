"""Local administration shared by the command line and terminal UI."""

import json
import os
import re
import shlex
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path

from deploy import disks

BOOT_UNIT = "nido-boot.service"
TIMER = "nido-disk-refresh.timer"
UNITS = (BOOT_UNIT, "nido-disk-refresh.service", TIMER)
HELPERS = ("boot.sh", "disks.py", "localdisk-identity.sh")
SOURCE_FILES = (
    *UNITS, *HELPERS, "compose.yaml", "compose.disks.yaml", "compose.serve.yaml",
    "compose.offline.yaml", "Caddyfile.serve",
)


class CommandError(Exception):
    def __init__(self, message, code="operation_failed"):
        super().__init__(message)
        self.code = code


def command(*args, timeout=20):
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if result.returncode:
        message = result.stderr.strip() or result.stdout.strip()
        raise CommandError(message or f"{args[0]} exited with status {result.returncode}")
    return result.stdout.strip()


def settings(path):
    """Read the single-line EnvironmentFile form used by the Nido installer."""
    result = {}
    if path.exists():
        for line in path.read_text().splitlines():
            key, separator, value = line.strip().partition("=")
            if separator and re.fullmatch(r"NIDO_[A-Z_]+", key.strip()):
                result[key.strip()] = " ".join(shlex.split(value, comments=False))
    return result


def environment_line(name, value):
    if any(character in value for character in "\r\n\0"):
        raise ValueError(f"invalid value for {name}")
    return f'{name}="' + value.replace("\\", "\\\\").replace('"', '\\"') + '"\n'


def require_linux(root=False):
    if sys.platform != "linux":
        raise CommandError("Run node commands on the Linux storage node, for example over SSH.", "platform")
    if root and os.geteuid() != 0:
        raise CommandError("Run this command as root on the node, for example with sudo.", "permission")


class Node:
    def __init__(self, etc=Path("/etc/nido"), runtime=Path("/run/nido-boot/disks"),
                 helpers=Path("/opt/nido-boot"), units=Path("/etc/systemd/system")):
        self.etc = etc
        self.env = etc / "boot.env"
        self.runtime = runtime
        self.helpers = helpers
        self.units = units

    def state(self, unit):
        return command("systemctl", "show", "--property=ActiveState", "--value", unit)

    def status(self):
        require_linux()
        config = settings(self.env)
        return {
            "configured": bool(config),
            "legacy": bool(config) and not bool(config.get("NIDO_DISKS_CONFIG")),
            "project": config.get("NIDO_PROJECT_NAME"),
            "service": self.state(BOOT_UNIT),
            "timer": self.state(TIMER),
        }

    def initialize(self, project_dir, operator=None, project_name=None, offline=False,
                   serve_image=None, no_start=False, migrate_legacy=False):
        require_linux(root=True)
        self.etc.mkdir(mode=0o755, exist_ok=True)
        with disks.file_lock(self.etc / "init.lock"):
            return self.install(project_dir, operator, project_name, offline, serve_image,
                                no_start, migrate_legacy)

    def install(self, project_dir, operator, project_name, offline, serve_image, no_start, migrate_legacy):
        import pwd

        previous = settings(self.env)
        legacy = bool(previous) and not previous.get("NIDO_DISKS_CONFIG")
        if legacy and not migrate_legacy:
            raise CommandError("This node uses the legacy configuration. Pass --migrate-legacy to switch it.",
                               "migration_required")
        if self.env.exists() and not previous:
            raise CommandError(f"Cannot read a Nido configuration from {self.env}.", "invalid_config")

        project_dir = Path(project_dir or previous.get("NIDO_PROJECT_DIR") or Path.cwd()).resolve(strict=True)
        operator = operator or previous.get("NIDO_RUN_USER") or os.environ.get("SUDO_USER")
        if not operator or pwd.getpwnam(operator).pw_uid == 0:
            raise ValueError("Select a non-root Docker operator with --operator.")
        project_name = project_name or previous.get("NIDO_PROJECT_NAME") or "nido"
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", project_name):
            raise ValueError("Invalid Compose project name.")
        for name, value in (
            ("NIDO_PROJECT_DIR", str(project_dir)), ("NIDO_PROJECT_NAME", project_name),
            ("NIDO_RUN_USER", operator),
        ):
            if name in previous and previous[name] != value:
                raise CommandError(f"Existing node setting differs: {name}.", "conflict")
        if previous and ((offline and previous.get("NIDO_OFFLINE") != "yes")
                         or (serve_image is not None and previous.get("NIDO_SERVE_IMAGE") != serve_image)):
            raise CommandError("Existing node image settings differ.", "conflict")

        source = project_dir / "deploy"
        files = {name: (source / name).read_text(encoding="utf-8") for name in SOURCE_FILES}
        config_path = Path(previous.get("NIDO_DISKS_CONFIG") or self.etc / "disks.conf")
        if legacy:
            uuid = previous.get("NIDO_LOCALDISK_UUID", "")
            records = disks.parse_config(f"disk {uuid} ntfs ro\n", self.env)
            if config_path.exists() and disks.read_config(config_path) != records:
                raise CommandError("The target disk configuration already contains different entries.", "conflict")
        elif config_path.exists():
            records = disks.read_config(config_path)
        else:
            records = []

        if not (source / "sample").is_dir():
            command("runuser", "-u", operator, "--", "mkdir", "-p", source / "sample")
        self.helpers.mkdir(mode=0o755, exist_ok=True)
        if legacy:
            if command("systemctl", "show", "--property=LoadState", "--value", BOOT_UNIT) != "not-found":
                command("systemctl", "stop", BOOT_UNIT, timeout=70)
            mountpoint = previous.get("NIDO_LOCALDISK_MOUNT")
            if mountpoint and disks.mount_at(Path(mountpoint)):
                raise CommandError("The legacy mount is still active. Safely unmount it before retrying.", "busy")

        with self.lock():
            if not config_path.exists():
                disks.write_config(config_path, records)
            for name in HELPERS:
                disks.replace_file(self.helpers / name, files[name], 0o755)
            for name in UNITS:
                disks.replace_file(self.units / name, files[name], 0o644)
            if legacy:
                original = self.env.read_text().rstrip("\n") + "\n"
                disks.replace_file(self.env, original + environment_line("NIDO_DISKS_CONFIG", str(config_path)))
            elif not previous:
                config = {
                    "NIDO_RUN_USER": operator, "NIDO_PROJECT_DIR": str(project_dir),
                    "NIDO_PROJECT_NAME": project_name, "NIDO_DISKS_CONFIG": str(config_path),
                    "NIDO_OFFLINE": "yes" if offline else "no",
                }
                if serve_image is not None:
                    config["NIDO_SERVE_IMAGE"] = serve_image
                disks.replace_file(self.env, "".join(environment_line(k, str(v)) for k, v in config.items()))
        command("systemctl", "daemon-reload")
        if not no_start:
            command("systemctl", "enable", "--now", BOOT_UNIT, TIMER, timeout=175)
        return self.status()

    def lock(self):
        self.runtime.parent.mkdir(mode=0o755, exist_ok=True)
        return disks.disk_lock(self.runtime)

    def configuration(self):
        config = settings(self.env)
        if not config:
            raise CommandError("Initialize this node with nido node init.", "not_initialized")
        if not config.get("NIDO_DISKS_CONFIG"):
            raise CommandError("Migrate the legacy node to manage its disks through Nido.", "migration_required")
        return Path(config["NIDO_DISKS_CONFIG"])

    def scan(self):
        require_linux()
        data = json.loads(command(
            "lsblk", "--json", "--bytes", "--output", "PATH,TYPE,SIZE,FSTYPE,UUID,MOUNTPOINTS",
        ))

        def partitions(entries):
            for entry in entries:
                if entry.get("uuid") and entry.get("fstype") in {"ext4", "ntfs"}:
                    yield {**{name: entry[name] for name in ("path", "size", "fstype", "uuid")},
                           "mountpoints": entry.get("mountpoints") or []}
                yield from partitions(entry.get("children") or [])

        return list(partitions(data["blockdevices"]))

    def list_disks(self):
        require_linux(root=True)
        with self.lock():
            return [self.disk_status(disk) for disk in disks.read_config(self.configuration())]

    def disk_status(self, disk):
        host_path = disks.HOST_ROOT / disk.slot
        public_path = self.runtime / "exports" / disk.slot
        mounted = disks.mount_at(host_path)
        public = disks.mount_at(public_path)
        error = self.runtime / "staging" / f"{disk.slot}.error"
        ejected = self.runtime / "staging" / f"{disk.slot}.eject"
        tracked = self.runtime / "staging" / f"{disk.slot}.mount"
        identity = disks.device_identity(disk)
        owned = tracked.read_text().split() if tracked.exists() else []
        active = bool(mounted and identity and owned == [mounted.id, identity[1]]
                      and disks.Disks.valid_host(disk, mounted, identity[0]))
        return {
            **asdict(disk), "present": identity is not None, "host_mounted": mounted is not None,
            "host_path": str(host_path), "host_mode": ("ro" if "ro" in mounted.flags else "rw") if mounted else None,
            "exported": bool(active and public and public.device == mounted.device
                             and public.source == mounted.source and disks.EXPORT_FLAGS <= public.flags),
            "container_path": f"/run/nido-localdisk/{disk.slot}",
            "ejected": bool(identity and ejected.exists() and ejected.read_text() == identity[1]),
            "error": error.read_text().strip() if error.exists() else None,
        }

    @staticmethod
    def select(entries, slot):
        disk = next((entry for entry in entries if entry.slot == slot), None)
        if disk is None:
            raise CommandError(f"Unknown disk slot: {slot}", "not_found")
        return disk

    def register(self, slot, uuid, filesystem, mode="ro"):
        require_linux(root=True)
        if any(any(character.isspace() or character == "#" for character in value)
               for value in (slot, uuid, filesystem, mode)):
            raise ValueError("Invalid disk definition.")
        definition = f"{slot} {uuid} {filesystem} {mode}\n"
        with self.lock():
            path = self.configuration()
            current = path.read_text()
            entries = disks.parse_config(current, path)
            disk = disks.parse_config(definition, path)[0]
            if disk not in entries:
                updated = current.rstrip("\n") + "\n" + definition
                disks.parse_config(updated, path)
                disks.replace_file(path, updated.lstrip("\n"))
            return self.disk_status(disk)

    def forget(self, slot):
        require_linux(root=True)
        with self.lock():
            path = self.configuration()
            disk = self.select(disks.read_config(path), slot)
            self.eject_active(slot)
            lines = path.read_text().splitlines(keepends=True)
            disks.replace_file(path, "".join(
                line for line in lines if line.partition("#")[0].split()[:1] != [slot]
            ))
            return {"slot": disk.slot, "registered": False}

    def disk_mount(self, slot):
        require_linux(root=True)
        if self.state(BOOT_UNIT) != "active":
            raise CommandError("The Nido boot service must be active.", "service_inactive")
        with self.lock():
            disk = self.select(disks.read_config(self.configuration()), slot)
            if not disks.device_identity(disk):
                raise CommandError(f"The registered device for {slot} is absent.", "device_missing")
            (self.runtime / "staging" / f"{slot}.eject").unlink(missing_ok=True)
        reload_error = None
        try:
            command("systemctl", "reload", BOOT_UNIT, timeout=155)
        except CommandError as exc:
            # A different disk may have failed during the same refresh.
            reload_error = str(exc)
        with self.lock():
            state = self.disk_status(disk)
        if not state["exported"]:
            raise CommandError(state["error"] or reload_error or f"{slot} did not become available to OpenList.")
        return state

    def eject_active(self, slot):
        backend = disks.Disks(self.runtime, 0)
        if disks.mount_at(self.runtime):
            backend.verify_tree()
            backend.sync_config(disks.read_config(self.configuration()))
            backend.eject(slot, announce=False)
            return
        if disks.mount_at(disks.HOST_ROOT / slot):
            raise CommandError(f"Refusing to unmount an unmanaged mount for {slot}.", "busy")

    def disk_unmount(self, slot):
        require_linux(root=True)
        with self.lock():
            disk = self.select(disks.read_config(self.configuration()), slot)
            self.eject_active(slot)
            return self.disk_status(disk)
