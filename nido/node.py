"""Local administration shared by the command line and terminal UI."""

import json
import os
import re
import shlex
import stat
import subprocess
import sys
from contextlib import contextmanager
from dataclasses import asdict, replace
from functools import wraps
from pathlib import Path

from deploy import disks
from nido.config import Config, parse
from nido.openlist import OpenList
from nido.reconcile import OPERATIONS, PROBE_ERRORS, inspect

BOOT_UNIT = "nido-boot.service"
TIMER = "nido-disk-refresh.timer"
UNITS = (BOOT_UNIT, "nido-disk-refresh.service", TIMER)
HELPERS = ("boot.sh", "disks.py")
SOURCE_FILES = (
    *UNITS, *HELPERS, "compose.yaml", "compose.serve.yaml",
    "compose.offline.yaml", "compose.shares.yaml", "Caddyfile.serve",
)


class CommandError(RuntimeError):
    def __init__(self, message, code="operation_failed"):
        super().__init__(message)
        self.code = code


def command(*args, timeout=20):
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)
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


class Storage:
    def __init__(self, etc=Path("/etc/nido"), runtime=Path("/run/nido-boot/disks"),
                 helpers=Path("/opt/nido-boot"), units=Path("/etc/systemd/system")):
        self.etc = etc
        self.toml = etc / "nido.toml"
        self.env = etc / "boot.env"
        self.runtime = runtime
        self.helpers = helpers
        self.units = units

    @staticmethod
    def validate(path):
        config = parse(Path(path).read_text(encoding="utf-8"))
        return {"version": 1, "disks": len(config.disks), "shares": len(config.shares)}

    def state(self, unit):
        return command("systemctl", "show", "--property=ActiveState", "--value", unit)

    def automatic_exports(self):
        helper = self.helpers / "boot.sh"
        return helper.is_file() and "NIDO_DISK_EXPORTS" in helper.read_text(encoding="utf-8")

    def status(self):
        require_linux()
        config = settings(self.env)
        return {
            "configured": bool(config),
            "legacy": bool(config) and (not config.get("NIDO_DISKS_CONFIG") or self.automatic_exports()),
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
        automatic = bool(previous) and self.automatic_exports()
        if (legacy or automatic) and not migrate_legacy:
            raise CommandError("Automatic disk exports will be retired. Review share adopt and pass --migrate-legacy.",
                               "migration_required")
        if automatic and not legacy and (self.state(BOOT_UNIT) != "inactive" or disks.mount_at(self.runtime)):
            raise CommandError("Stop the old nido-boot.service and check its mounts before migrating.", "busy")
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
        if not config.get("NIDO_DISKS_CONFIG") or self.automatic_exports():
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
        mounted = disks.mount_at(host_path)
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
            "verified": active,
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
            if any(share.slot == slot and not share.local_path
                   for share in disks.read_shares(path.with_name("shares.json"))):
                raise CommandError("Remove this disk's shares before forgetting its registration.", "in_use")
            self.eject_active(slot)
            lines = path.read_text().splitlines(keepends=True)
            disks.replace_file(path, "".join(
                line for line in lines if line.partition("#")[0].split()[:1] != [slot]
            ))
            return {"slot": disk.slot, "registered": False}

    def disk_mode(self, slot, mode):
        require_linux(root=True)
        if mode not in ("ro", "rw"):
            raise ValueError("Disk mode must be ro or rw")
        with self.lock():
            path = self.configuration()
            original = path.read_text()
            registered = disks.read_config(path)
            disk = self.select(registered, slot)
            if disk.mode == mode:
                return self.disk_status(disk)
            if mode == "ro" and any(s.slot == slot and s.mode == "rw" and not s.local_path
                                    for s in disks.read_shares(path.with_name("shares.json"))):
                raise CommandError("Change this disk's read-write shares to read-only first.", "in_use")
            active = self.disk_status(disk)["host_mounted"]
            if active:
                operator = settings(self.env)["NIDO_RUN_USER"]
                gid = int(command("id", "-g", operator))
                backend = disks.Disks(self.runtime, gid, path.with_name("shares.json"))
            self.eject_active(slot)
            updated = replace(disk, mode=mode)
            disks.write_config(path, [updated if entry == disk else entry for entry in registered])
            if not active:
                return self.disk_status(updated)
            try:
                return self.refresh_mount(backend, path, updated)
            except (CommandError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
                disks.replace_file(path, original)
                try:
                    self.refresh_mount(backend, path, disk)
                except (CommandError, OSError, RuntimeError, subprocess.SubprocessError) as restore_error:
                    raise CommandError(f"{exc}. Restored {disk.mode} in the configuration, "
                                       f"but {slot} could not be mounted: {restore_error}", "mount_failed") from exc
                raise CommandError(f"{exc}. {slot} is back online in {disk.mode} mode.", "mount_failed") from exc

    def refresh_mount(self, backend, config, disk):
        backend.refresh(config)
        state = self.disk_status(disk)
        if not state["verified"]:
            raise CommandError(state["error"] or f"{disk.slot} did not pass host mount verification.")
        return state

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
        if not state["verified"]:
            raise CommandError(state["error"] or reload_error or f"{slot} did not pass host mount verification.")
        return state

    def eject_active(self, slot):
        config = self.configuration()
        backend = disks.Disks(self.runtime, 0, config.with_name("shares.json"))
        if disks.mount_at(self.runtime):
            backend.verify_tree()
            backend.sync_config(disks.read_config(config))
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

    def share_context(self):
        config = self.configuration()
        path = config.with_name("shares.json")
        registered = {disk.slot: disk for disk in disks.read_config(config)}
        return disks.Disks(self.runtime, 0, path), registered, disks.read_shares(path)

    def allow_share_root(self, name, path, mode="ro"):
        require_linux(root=True)
        with self.lock():
            backend, _, shares = self.share_context()
            roots = disks.read_local_roots(backend.roots_config)
            if (name in roots and roots[name].path != path or
                    any(share.slot == name and share.local_path and share.local_path != path for share in shares)):
                raise CommandError("The local source name already refers to another path.", "conflict")
            root = disks.LocalRoot(name, path, mode, *disks.local_root_identity(path))
            affected = [share for share in shares if share.slot == name and share.local_path == path]
            if mode == "ro" and any(share.mode == "rw" for share in affected):
                raise CommandError("Change the local source's read-write shares to read-only first.", "in_use")
            if roots.get(name) != root:
                for share in affected:
                    backend.unpublish_share(share)
                roots[name] = root
                disks.write_local_roots(backend.roots_config, roots)
            return {"name": name, "path": path, "mode": mode}

    def revoke_share_root(self, name):
        require_linux(root=True)
        with self.lock():
            backend, _, shares = self.share_context()
            roots = disks.read_local_roots(backend.roots_config)
            if name not in roots:
                raise CommandError(f"Unknown local source {name}.", "not_found")
            for share in shares:
                if share.slot == name and share.local_path:
                    backend.unpublish_share(share)
            root = roots.pop(name)
            disks.write_local_roots(backend.roots_config, roots)
            return {"name": root.name, "path": root.path, "authorized": False}

    def share_sources(self):
        require_linux(root=True)
        with self.lock():
            backend, registered, _ = self.share_context()
            entries = []
            for disk in registered.values():
                if self.disk_status(disk)["verified"]:
                    entries.append({"source": "disk", "name": disk.slot, "path": str(disks.HOST_ROOT / disk.slot),
                                    "mode": disk.mode, "online": True})
            for root in disks.read_local_roots(backend.roots_config).values():
                online, mode = False, root.mode
                try:
                    with backend.source_directory(root, ".") as (_, mount, _):
                        online = True
                        if "rw" not in mount.flags or "rw" not in mount.fs_flags:
                            mode = "ro"
                except (OSError, RuntimeError, ValueError):
                    pass
                entries.append({"source": "local", "name": root.name, "path": root.path, "mode": mode, "online": online})
            return entries

    def browse_share_source(self, source, root, directory=".", expected_path=None):
        require_linux(root=True)
        with self.lock():
            backend, registered, _ = self.share_context()
            entries = registered if source == "disk" else disks.read_local_roots(backend.roots_config)
            if source not in ("disk", "local") or root not in entries:
                raise CommandError(f"Unknown share source {root}.", "not_found")
            if source == "local" and expected_path is not None and entries[root].path != expected_path:
                raise CommandError("The selected local source changed. Open the directory browser again.", "conflict")
            with backend.source_directory(entries[root], directory) as (descriptor, mount, _):
                with os.scandir(descriptor) as paths:
                    candidates = [entry.name for entry in paths
                                  if disks.valid_path(entry.name) and entry.is_dir(follow_symlinks=False)]
                children = []
                for candidate in candidates:
                    try:
                        with disks.open_directory(descriptor, candidate, mount.id):
                            children.append(candidate)
                    except (OSError, RuntimeError):
                        continue
            return sorted(children, key=lambda name: (name.casefold(), name))

    def openlist(self):
        root = Path(settings(self.env)["NIDO_PROJECT_DIR"])
        return OpenList(root / "deploy/serve-run/openlist.sock", self.etc / "openlist.token")

    def container(self, service):
        project = settings(self.env)["NIDO_PROJECT_NAME"]
        docker = ("docker", "--host", "unix:///run/docker.sock")
        containers = command(*docker, "ps", "-q", "--filter", f"label=com.docker.compose.project={project}",
                             "--filter", f"label=com.docker.compose.service={service}").splitlines()
        if len(containers) != 1:
            raise CommandError(f"Expected one running {service} container in the configured Compose project.")
        return containers[0]

    def verify_container_share(self, share):
        container = self.container("openlist")
        script = '''
test -r "$1" && test -x "$1" || exit 1
if [ "$2" = rw ]; then test -w "$1" || exit 1; fi
awk -v path="$1" -v mode="$2" '$5 == path {
    flags = "," $6 ","
    if (index(flags, "," mode ",") && index(flags, ",nosymfollow,") &&
        index(flags, ",nodev,") && index(flags, ",nosuid,") && index(flags, ",noexec,")) ok = 1
} END { exit !ok }' /proc/self/mountinfo
'''
        try:
            command("docker", "--host", "unix:///run/docker.sock", "exec", container,
                    "sh", "-c", script, "verify-share", share.container_path, share.mode)
        except CommandError as exc:
            raise CommandError("OpenList cannot access the mounted share with the requested permissions.",
                               "share_permission") from exc

    @staticmethod
    def select_share(shares, name):
        share = next((entry for entry in shares if entry.name == name), None)
        if share is None:
            raise CommandError(f"Unknown share {name}.", "not_found")
        return share

    def share_status(self, backend, registered, roots, share):
        try:
            source = backend.share_source(share, registered, roots)
        except RuntimeError:
            source = None
        error = backend.staging / ("share-" + share.name + ".error")
        return {**asdict(share), "container_path": share.container_path,
                "source_mode": source.mode if source else None,
                "published": not share.pending and backend.share_online(share, source),
                "error": error.read_text().strip() if error.exists() else None}

    def list_shares(self):
        require_linux(root=True)
        with self.lock():
            backend, registered, shares = self.share_context()
            roots = disks.read_local_roots(backend.roots_config)
            return [self.share_status(backend, registered, roots, share) for share in shares]

    def activate_share(self, backend, shares, share, source, publish_entry, entry):
        try:
            backend.publish_share(share, source)
            self.verify_container_share(share)
            publish_entry(share, entry)
            if share.pending:
                online = replace(share, pending=False)
                disks.write_shares(backend.share_config, [online if item == share else item for item in shares])
                share = online
        except (CommandError, RuntimeError, OSError, ValueError, subprocess.SubprocessError):
            if share.pending:
                backend.unpublish_share(share)
            raise
        (backend.staging / ("share-" + share.name + ".error")).unlink(missing_ok=True)
        return share

    def add_share(self, name, slot, directory, mount_path, mode="ro", source="disk", expected_path=None):
        return self._register_share(name, slot, directory, mount_path, mode, source, expected_path)

    def adopt_share(self, name, slot, mount_path, yes=False):
        return self._register_share(name, slot, ".", mount_path, "ro", "disk", None, adopt=True, preview=not yes)

    def _register_share(self, name, slot, directory, mount_path, mode, source, expected_path,
                        *, adopt=False, preview=False):
        require_linux(root=True)
        with self.lock():
            backend, registered, shares = self.share_context()
            roots = disks.read_local_roots(backend.roots_config)
            if source not in ("disk", "local") or source == "local" and slot not in roots:
                raise CommandError(f"Unknown share source {slot}.", "not_found")
            local_path = roots[slot].path if source == "local" else ""
            if source == "local" and expected_path is not None and local_path != expected_path:
                raise CommandError("The selected local source changed. Open the directory browser again.", "conflict")
            share = disks.Share(name, slot, directory, mount_path, mode, local_path=local_path)
            selected = backend.share_source(share, registered, roots)
            backend.verify_share_tree()
            if any(replace(other, pending=False) != share
                   and (other.name == name or disks.overlapping_paths(other.mount_path, mount_path))
                   for other in shares):
                raise CommandError("Share name or OpenList path is already in use.", "conflict")
            with backend.source_directory(selected, directory, mode):
                pass
            api = self.openlist()
            existing = next((item for item in shares if item.name == name), None)
            if adopt:
                entry = api.adoption(share)
                old, update = entry
                if update is None and existing is None:
                    raise CommandError("Storage is already marked as managed without a matching registration.", "conflict")
                if update and existing and not existing.pending:
                    raise CommandError("An active share cannot adopt another storage.", "conflict")
                if preview:
                    return {"name": name, "slot": slot, "mode": mode, "mount_path": mount_path,
                            "storage_id": old["id"], "container_path": share.container_path,
                            "action": "adopt" if update else "already managed"}
            else:
                entry = api.owned(share, api.storages())
            if existing is None:
                share = replace(share, pending=True)
                shares.append(share)
                disks.write_shares(backend.share_config, shares)
            else:
                share = existing
            try:
                publish_entry = api.adopt if adopt else api.ensure
                share = self.activate_share(backend, shares, share, selected, publish_entry, entry)
            except (CommandError, RuntimeError, OSError, ValueError, subprocess.SubprocessError) as exc:
                retry = "share adopt" if adopt else "share sync"
                raise CommandError(f"Share {name} is registered but activation failed: {exc} Retry with {retry}.",
                                   "share_pending") from exc
            return self.share_status(backend, registered, roots, share)

    def sync_share(self, name):
        require_linux(root=True)
        with self.lock():
            backend, registered, shares = self.share_context()
            share = self.select_share(shares, name)
            roots = disks.read_local_roots(backend.roots_config)
            source = backend.share_source(share, registered, roots)
            api = self.openlist()
            share = self.activate_share(backend, shares, share, source, api.ensure, api.owned(share, api.storages()))
            return self.share_status(backend, registered, roots, share)

    def share_mode(self, name, mode):
        require_linux(root=True)
        with self.lock():
            backend, registered, shares = self.share_context()
            share = self.select_share(shares, name)
            roots = disks.read_local_roots(backend.roots_config)
            source = None
            try:
                source = backend.share_source(share, registered, roots)
            except RuntimeError:
                if mode == "rw":
                    raise
            updated = replace(share, mode=mode)
            if mode == "rw" and source.mode != "rw":
                raise ValueError("The selected source must allow read-write access for this share.")
            if updated == share:
                return self.share_status(backend, registered, roots, share)
            active = not share.pending and backend.share_online(share, source)
            backend.unpublish_share(share)
            try:
                if active:
                    backend.publish_share(updated, source)
                    self.verify_container_share(updated)
                disks.write_shares(backend.share_config, [updated if entry == share else entry for entry in shares])
            except (CommandError, RuntimeError, OSError, ValueError, subprocess.SubprocessError):
                backend.unpublish_share(updated)
                if active:
                    backend.publish_share(share, source)
                raise
            return self.share_status(backend, registered, roots, updated)

    def remove_share(self, name):
        require_linux(root=True)
        with self.lock():
            backend, _, shares = self.share_context()
            share = self.select_share(shares, name)
            api = self.openlist()
            backend.unpublish_share(share)
            pending = replace(share, pending=True)
            disks.write_shares(backend.share_config, [pending if entry == share else entry for entry in shares])
            try:
                api.remove(share)
            except RuntimeError as exc:
                raise CommandError(f"Share {name} is offline. Retry share remove to finish: {exc}",
                                   "share_pending") from exc
            disks.write_shares(backend.share_config, [entry for entry in shares if entry != share])
            (backend.staging / ("share-" + share.name + ".error")).unlink(missing_ok=True)
            return {"name": name, "registered": False}


@contextmanager
def management_lock(path, *, shared=False):
    """Serialize management sessions without creating a file during inspection.

    The refresh service only takes its shorter disk lock. Never hold that
    lock across a systemctl reload, which calls the same service.
    """
    import fcntl

    fd = os.open(path, os.O_NOFOLLOW | os.O_RDONLY | os.O_NONBLOCK)
    try:
        fcntl.flock(fd, fcntl.LOCK_SH if shared else fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def managed(operation):
    """Mirror committed registrations, including a partially activated share."""
    @wraps(operation)
    def change(self, *args, **kwargs):
        require_linux(root=True)
        with self.session():
            path = self.configuration()
            before = Config.current(path)
            original = self.read_intent()
            if original is not None and not parse(original).matches(before):
                raise CommandError("Unapplied nido.toml changes. Run nido plan first.", "config_pending")
            succeeded = False
            try:
                result = operation(self, *args, **kwargs)
                succeeded = True
                return result
            finally:
                after = Config.current(path)
                if not before.matches(after) or (original is None and succeeded):
                    self.save_intent(original, after)
    return change


def serialized(operation):
    @wraps(operation)
    def change(self, *args, **kwargs):
        require_linux(root=True)
        with self.session():
            return operation(self, *args, **kwargs)
    return change


class Node(Storage):
    """Public commands. Apply uses the same storage methods under one session."""

    register = managed(Storage.register)
    forget = managed(Storage.forget)
    disk_mode = managed(Storage.disk_mode)
    add_share = managed(Storage.add_share)
    _confirm_adoption = managed(Storage.adopt_share)
    remove_share = managed(Storage.remove_share)
    share_mode = managed(Storage.share_mode)

    disk_mount = serialized(Storage.disk_mount)
    disk_unmount = serialized(Storage.disk_unmount)
    sync_share = serialized(Storage.sync_share)
    allow_share_root = serialized(Storage.allow_share_root)
    revoke_share_root = serialized(Storage.revoke_share_root)

    def adopt_share(self, name, slot, mount_path, yes=False):
        if yes:
            return self._confirm_adoption(name, slot, mount_path, yes=True)
        require_linux(root=True)
        with self.session(shared=True):
            return super().adopt_share(name, slot, mount_path)

    def session(self, *, shared=False):
        if not self.etc.is_dir():
            raise CommandError("Initialize this node with nido node init.", "not_initialized")
        return management_lock(self.etc, shared=shared)

    def read_intent(self):
        if not self.toml.is_symlink() and not self.toml.exists():
            return None
        try:
            fd = os.open(self.toml, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            return None
        with os.fdopen(fd, encoding="utf-8") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
                raise CommandError("nido.toml must be a root-owned regular file without group or other writes.",
                                   "invalid_config")
            return stream.read()

    def save_intent(self, original, config):
        if self.read_intent() != original:
            raise CommandError("nido.toml changed during the operation. Review nido plan.", "conflict")
        disks.replace_file(self.toml, config.render())

    def initialize(self, project_dir=None, *args, **options):
        require_linux(root=True)
        self.etc.mkdir(mode=0o755, exist_ok=True)
        with self.session():
            original = self.read_intent()
            if original is not None:
                parse(original)
            status = super().initialize(project_dir, *args, **options)
            if original is None:
                self.save_intent(None, Config.current(self.configuration()))
            return status

    def inspect_intent(self, original):
        if original is None:
            raise CommandError("Missing nido.toml. Run nido node init to import registrations.", "not_initialized")
        desired = parse(original)
        lock = self.runtime.parent / "disk-operation.lock"
        if lock.exists():
            with management_lock(lock, shared=True):
                return inspect(self, desired)
        return inspect(self, desired)

    def plan(self):
        require_linux(root=True)
        with self.session(shared=True):
            return self.inspect_intent(self.read_intent())

    def doctor(self):
        require_linux(root=True)
        try:
            report = self.plan()
        except PROBE_ERRORS as exc:
            return {"healthy": False, "problems": [str(exc)], "changes": []}
        try:
            result = command("systemctl", "show", "--property=Result", "--value", "nido-disk-refresh.service")
            report["node"]["refresh"] = result
            if result != "success":
                report["problems"].append(f"Last disk refresh result: {result}.")
        except PROBE_ERRORS as exc:
            report["problems"].append(str(exc))
        report["healthy"] = report["healthy"] and not report["problems"]
        return report

    def apply(self, yes=False, prune=False):
        require_linux(root=True)
        with self.session():
            original = self.read_intent()
            report = self.inspect_intent(original)
            if report["problems"]:
                raise CommandError(" ".join(report["problems"]), "plan_blocked")
            changes = report["changes"]
            if changes and not yes:
                raise CommandError("Review nido plan and pass --yes to apply changes.", "confirmation_required")
            if report["requires_prune"] and not prune:
                raise CommandError("Removing registrations requires --prune and --yes.", "prune_required")
            for index, change in enumerate(changes):
                if self.read_intent() != original:
                    raise CommandError("nido.toml changed. Review nido plan before continuing.", "conflict")
                action = change["command"]
                try:
                    getattr(super(), OPERATIONS[action])(**change["arguments"])
                except PROBE_ERRORS as exc:
                    raise CommandError(f"{action} failed after {index} completed steps: {exc}. "
                                       "Review nido plan and retry.", "apply_failed") from exc
            if changes:
                if self.read_intent() != original:
                    raise CommandError("nido.toml changed during apply. Review nido plan.", "conflict")
                check = self.inspect_intent(original)
                if not check["healthy"]:
                    raise CommandError("Changes applied but verification failed. Run nido doctor.", "not_converged")
            return {"changes": changes, "healthy": True}
