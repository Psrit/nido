"""Keyboard-driven dashboard for the Nido command API."""

import os
import sys
import textwrap
from pathlib import Path

from deploy.disks import Share, validate_mount_path, validate_name
from nido.cli import DISK_HEADER, disk_row, execute, share_row
from nido.config import overlap_warnings

REFRESH_INTERVAL_MS = 2000
ESCAPE_DELAY_MS = 150
VIEWS = ("disks", "devices", "shares")
TITLES = {"disks": "Disk slots", "devices": "Devices", "shares": "Shared directories"}
COMPACT_TITLES = {"disks": "Disks", "devices": "Devices", "shares": "Shares"}
COMMON_KEYS = (
    "↑/↓  Select a row", "Tab  Switch tabs", "R  Refresh", "I  Initialize the node", "Q  Quit",
    "", "Disk and share registrations update /etc/nido/nido.toml.",
    "After manual edits, review nido plan before running nido apply --yes.",
)
TAB_KEYS = {
    "disks": ("A  Register a disk", "M  Mount the selected disk", "U  Safely eject the disk",
              "F  Forget the disk registration", "E  Change the host mount mode",
              "Use Shared directories to publish a disk or folder."),
    "devices": ("A  Register the selected device as a disk slot",),
    "shares": ("A  Add a shared directory", "E  Change access mode", "S  Sync the share with OpenList",
               "F  Remove the share", "Overlapping folders: Y confirms, Esc cancels.",
               "Folder browser",
               "Space on a disk selects its root directory.",
               "↑/↓  Move   →/Enter  Open   Space  Select   ←/Bksp  Back", "Esc  Cancel folder selection"),
}
TAB_SHORTCUTS = {
    "disks": "A Register   M Mount   U Eject   F Forget   E Host mode",
    "devices": "A Register selected device",
    "shares": "A Add   E Mode   S Sync OpenList   F Remove",
}


class Dashboard:
    def __init__(self, screen, keys, node):
        self.screen = screen
        self.keys = keys
        self.node = node
        self.status = {}
        self.rows = []
        self.message = ""
        self.view = "disks"
        self.selected = 0
        self.accent = 0
        self.help_open = False
        self.help_offset = 0

    def call(self, action, **kwargs):
        result = execute(self.node, action, **kwargs)
        if not result["ok"]:
            self.message = result["error"]["message"]
            return None
        return result["data"]

    def refresh(self):
        self.status = self.call("node.status") or {}
        if self.view == "devices":
            self.rows = self.call("disk.scan") or []
        elif self.status.get("configured"):
            self.rows = self.call("share.list" if self.view == "shares" else "disk.list") or []
        else:
            self.rows = []
        self.selected = min(self.selected, max(0, len(self.rows) - 1))

    def write(self, y, value, style=0, *, column=0):
        height, width = self.screen.getmaxyx()
        if 0 <= y < height and column < width - 1:
            cleaned = "".join(character if character.isprintable() else " " for character in value)
            try:
                self.screen.addnstr(y, column, cleaned, width - column - 1, style)
            except self.keys.error:
                # The terminal may resize or wrap a wide character during drawing.
                pass

    def draw_tabs(self, width):
        self.write(0, " Nido", self.keys.A_BOLD | self.accent)
        titles = TITLES if width >= 47 else COMPACT_TITLES
        column = 1
        for view in VIEWS:
            label = " " + titles[view] + " "
            style = self.keys.A_BOLD | self.keys.A_REVERSE if view == self.view else self.keys.A_DIM
            self.write(1, label, style, column=column)
            column += len(label) + 1

    def draw_help(self, height, width):
        self.write(3, " " + TITLES[self.view] + " help", self.keys.A_BOLD)
        items = (*TAB_KEYS[self.view], "", *COMMON_KEYS)
        lines = [line for item in items for line in (textwrap.wrap(item, max(1, width - 3)) or [""])]
        visible = max(0, height - 7)
        self.help_offset = min(self.help_offset, max(0, len(lines) - visible))
        for index, line in enumerate(lines[self.help_offset:self.help_offset + visible], start=4):
            self.write(index, " " + line)
        self.write(height - 2, "H/Esc Close   ↑/↓ Scroll   Tab Switch", self.keys.A_DIM)

    def draw(self):
        height, width = self.screen.getmaxyx()
        self.screen.erase()
        self.draw_tabs(width)
        if self.help_open:
            self.draw_help(height, width)
            self.screen.refresh()
            return
        node = self.status
        if node.get("configured"):
            state = f"Project {node['project'] or '-'}  |  Service {node['service']}  |  Timer {node['timer']}"
        elif node:
            state = "I to initialize the node"
        else:
            state = "Node status unavailable"
        self.write(2, state)

        if self.view == "devices":
            self.write(4, f"{'DEVICE':<17} {'FILESYSTEM':<11} {'UUID':<36} STATE", self.keys.A_DIM)
        elif self.view == "shares":
            self.write(4, f"{'SHARE':<14} {'SOURCE DIRECTORY':<20} {'OPENLIST PATH':<16} {'MODE':<4} STATE", self.keys.A_DIM)
        else:
            self.write(4, DISK_HEADER, self.keys.A_DIM)
        visible = max(0, height - 10)
        start = max(0, self.selected - visible + 1)
        for index in range(start, min(len(self.rows), start + visible)):
            row = self.rows[index]
            if self.view == "devices":
                used = "mounted" if any(row["mountpoints"]) else "unmounted"
                text = f"{row['path']:<17} {row['fstype']:<11} {row['uuid']:<36} {used}"
            elif self.view == "shares":
                text = share_row(row)
            else:
                text = disk_row(row)
            self.write(5 + index - start, text, self.keys.A_REVERSE if index == self.selected else 0)
        if not self.rows:
            self.write(5, "No " + TITLES[self.view].lower() + " to display.")

        detail = self.message
        if not detail and self.view == "shares" and self.rows:
            detail = self.rows[self.selected].get("error") or ""
        lines = textwrap.wrap(detail, width=max(1, width - 1))
        for offset, line in enumerate(lines[:2]):
            self.write(height - 4 + offset, line)
        self.write(height - 2, TAB_SHORTCUTS[self.view], self.keys.A_DIM)
        self.write(height - 1, "↑/↓ Select   Tab Switch   H Help   R Refresh   Q Quit", self.keys.A_DIM)
        self.screen.refresh()

    def ask(self, prompt, default=""):
        self.screen.timeout(-1)
        try:
            return self.read_prompt(prompt, default)
        finally:
            self.screen.timeout(REFRESH_INTERVAL_MS)

    def read_prompt(self, prompt, default):
        value = default
        while True:
            height, _ = self.screen.getmaxyx()
            self.screen.move(height - 1, 0)
            self.screen.clrtoeol()
            self.write(height - 1, f"{prompt}: {value}")
            key = self.screen.get_wch()
            if key in ("\n", "\r", self.keys.KEY_ENTER):
                self.draw()
                return value.strip()
            if key == "\x1b":
                self.draw()
                return None
            if key in (self.keys.KEY_BACKSPACE, "\b", "\x7f"):
                value = value[:-1]
            elif key == "\x15":
                value = ""
            elif isinstance(key, str) and key.isprintable() and len(value) < 512:
                value += key

    def register(self):
        selected = self.rows[self.selected] if self.view == "devices" and self.rows else {}
        slot = self.ask("Slot name")
        if not slot:
            return
        uuid = self.ask("Filesystem UUID", selected.get("uuid", ""))
        if not uuid:
            return
        filesystem = self.ask("Filesystem (ext4/ntfs)", selected.get("fstype", ""))
        if not filesystem:
            return
        mode = self.ask("Host mode (ro/rw)", "ro")
        if mode is not None and self.call("disk.register", slot=slot, uuid=uuid, filesystem=filesystem, mode=mode):
            self.message = f"Registered {slot}."
            self.view = "disks"

    def add_share(self):
        selection = self.choose_directory()
        if selection is None:
            return
        entry, directory = selection
        name = self.validated_prompt("Share ID (example: backup)", validate_name)
        if name is None:
            return
        path = self.validated_prompt("OpenList path (Ctrl+U clears)", validate_mount_path, "/" + name)
        if path is None:
            return
        mode = self.choose_mode("Share access", "ro", writable=entry["mode"] == "rw")
        if mode is None:
            return
        local = entry["path"] if entry["source"] == "local" else ""
        if not self.confirm_overlap(Share(name, entry["name"], directory, path, mode, local_path=local)):
            return
        if self.call("share.add", name=name, slot=entry["name"], source=entry["source"],
                                          expected_path=entry["path"],
                                          directory=directory, mount_path=path, mode=mode):
            self.message = f"Published {path} in OpenList."

    def validated_prompt(self, title, validate, default=""):
        value = default
        while True:
            value = self.ask(title, value)
            if value is None:
                return None
            try:
                validate(value)
            except ValueError as exc:
                self.message = str(exc)
                self.draw()
            else:
                self.message = ""
                return value

    def modal_rows(self, title, context, rows, help_text, *, selected=0, radio=False, detail="",
                   backspace_back=False):
        self.screen.timeout(-1)
        try:
            while True:
                height, _ = self.screen.getmaxyx()
                self.screen.erase()
                self.write(0, " Nido  /  " + title, self.keys.A_BOLD | self.accent)
                self.write(2, " " + context, self.keys.A_DIM)
                visible = max(1, height - 8)
                start = max(0, selected - visible + 1)
                for index in range(start, min(start + visible, len(rows))):
                    active = index == selected
                    mark = "(●) " if active else "( ) "
                    label = mark + rows[index] if radio else rows[index]
                    self.write(4 + index - start, " " + label, self.keys.A_REVERSE if active else 0)
                self.write(height - 3, " " + detail, self.keys.A_DIM)
                self.write(height - 2, " " + help_text, self.keys.A_DIM)
                self.screen.refresh()
                key = self.screen.get_wch()
                if key in (self.keys.KEY_UP, self.keys.KEY_DOWN):
                    delta = 1 if key == self.keys.KEY_DOWN else -1
                    selected = max(0, min(len(rows) - 1, selected + delta))
                elif backspace_back and key in (self.keys.KEY_BACKSPACE, "\b", "\x7f"):
                    return self.keys.KEY_LEFT, selected
                elif key in ("\n", "\r", self.keys.KEY_ENTER, self.keys.KEY_LEFT,
                             self.keys.KEY_RIGHT, " ", "\x1b"):
                    return key, selected
        finally:
            self.screen.timeout(REFRESH_INTERVAL_MS)

    def choose_directory(self):
        sources = self.call("share.sources")
        if sources is None:
            return None
        sources = [entry for entry in sources if entry["online"]]
        if not sources:
            self.message = "Mount a disk or authorize a local directory with nido share allow-root."
            return None
        labels = [
            ("Disk  " if entry["source"] == "disk" else "Local ") + entry["path"] + f"  [{entry['mode']}]"
            for entry in sources
        ]
        root_index = 0
        parts = []
        entry = None
        while True:
            if entry is None:
                key, root_index = self.modal_rows("Choose a folder", "Mounted disks and authorized local directories",
                                                  labels, "↑/↓ Move   →/Enter Open   Space Select   Esc Cancel",
                                                  selected=root_index, backspace_back=True)
                if key == "\x1b" or key == self.keys.KEY_LEFT:
                    return None
                entry = sources[root_index]
                if key == " ":
                    return entry, "."
                continue
            directory = "/".join(parts) or "."
            children = self.call("share.browse", source=entry["source"], root=entry["name"],
                                 directory=directory, expected_path=entry["path"])
            if children is None:
                return None
            context = str(Path(entry["path"]).joinpath(*parts))
            key, selected = self.modal_rows("Choose a folder", context,
                                             ["Select this folder", *("▸ " + child for child in children)],
                                             "↑/↓ Move   →/Enter Open   Space Select   ←/Bksp Back   Esc Cancel",
                                             backspace_back=True)
            if key == "\x1b":
                return None
            if key == self.keys.KEY_LEFT:
                if parts:
                    parts.pop()
                else:
                    entry = None
                continue
            if selected == 0:
                return entry, directory
            child = children[selected - 1]
            if key == " ":
                return entry, "/".join([*parts, child])
            parts.append(child)

    def choose_mode(self, title, current, *, writable=True):
        modes = ("ro", "rw") if writable else ("ro",)
        labels = ["Read-only (ro)", "Read-write (rw)"][:len(modes)]
        detail = "" if writable else "Read-write is unavailable for this source."
        key, selected = self.modal_rows(title, "Select one access mode", labels,
                                         "↑/↓ Move   Enter Select   Esc Cancel",
                                         selected=modes.index(current) if current in modes else 0,
                                         radio=True, detail=detail)
        if key in ("\n", "\r", self.keys.KEY_ENTER, " "):
            return modes[selected]
        return None

    @staticmethod
    def row_share(row, mode=None):
        return Share(row["name"], row["slot"], row["directory"], row["mount_path"],
                     mode or row["mode"], local_path=row.get("local_path", ""))

    def confirm_overlap(self, proposed):
        others = [self.row_share(row) for row in self.rows if row["name"] != proposed.name]
        warnings = overlap_warnings([proposed, *others], focus=proposed.name)
        if not warnings:
            return True
        offset = 0
        self.screen.timeout(-1)
        try:
            while True:
                height, width = self.screen.getmaxyx()
                lines = [line for warning in warnings
                         for line in [*textwrap.wrap(warning, max(1, width - 3)), ""]]
                visible = max(1, height - 5)
                offset = min(offset, max(0, len(lines) - visible))
                self.screen.erase()
                self.write(0, " Warning: overlapping shares", self.keys.A_BOLD)
                self.write(1, f" {proposed.mount_path} -> {proposed.mode}", self.keys.A_BOLD)
                for index, line in enumerate(lines[offset:offset + visible]):
                    self.write(3 + index, " " + line)
                self.write(height - 2, " Y Confirm   Esc Cancel   ↑/↓ Scroll", self.keys.A_REVERSE)
                self.screen.refresh()
                key = self.screen.get_wch()
                if key in ("y", "Y", "n", "N", "\x1b"):
                    return key in ("y", "Y")
                if key == self.keys.KEY_DOWN:
                    offset += 1
                elif key == self.keys.KEY_UP:
                    offset = max(0, offset - 1)
        finally:
            self.screen.timeout(REFRESH_INTERVAL_MS)

    def manage_share(self, key):
        row = self.rows[self.selected]
        name = row["name"]
        if key == "e":
            mode = self.choose_mode("Share access", row["mode"], writable=row["source_mode"] == "rw")
            if (mode is not None and mode != row["mode"] and self.confirm_overlap(self.row_share(row, mode))
                    and self.call("share.mode", name=name, mode=mode)):
                self.message = f"Share {name} set to {mode}."
        elif key == "s" and self.call("share.sync", name=name):
            self.message = f"Synchronized {name} with OpenList."
        elif (key == "f" and self.ask(f"Type {name} to remove this share") == name
              and self.call("share.remove", name=name)):
            self.message = f"Removed share {name}."
        self.refresh()

    def initialize(self):
        arguments = {"project_dir": None}
        if not self.status.get("configured"):
            project = self.ask("Nido checkout", str(Path.cwd()))
            if project is None:
                return
            operator = self.ask("Linux Docker operator", os.environ.get("SUDO_USER", ""))
            if not operator:
                return
            offline = self.ask("Use preloaded offline images? (y/n)", "n")
            if offline not in ("y", "n"):
                return
            arguments = {"project_dir": project, "operator": operator, "offline": offline == "y"}
            if offline == "y":
                image = self.ask("Local Caddy image tag")
                if not image:
                    return
                arguments["serve_image"] = image
        if self.call("node.init", **arguments):
            self.message = "Node initialized."

    def handle(self, key):
        if key == "\t":
            self.view = VIEWS[(VIEWS.index(self.view) + 1) % len(VIEWS)]
            self.selected = 0
            self.help_offset = 0
            self.refresh()
        elif key == "h" or (self.help_open and key == "\x1b"):
            self.help_open = not self.help_open
            self.help_offset = 0
        elif key in (self.keys.KEY_UP, self.keys.KEY_DOWN):
            step = -1 if key == self.keys.KEY_UP else 1
            if self.help_open:
                self.help_offset = max(0, self.help_offset + step)
            else:
                self.selected = min(max(self.selected + step, 0), max(0, len(self.rows) - 1))
        elif self.help_open:
            return
        elif key == "r":
            self.refresh()
        elif key == "a":
            if self.view == "shares":
                self.add_share()
            else:
                self.register()
            self.refresh()
        elif key == "i":
            self.initialize()
            self.refresh()
        elif self.view == "shares" and self.rows and key in ("e", "s", "f"):
            self.manage_share(key)
        elif self.view == "disks" and self.rows and key == "e":
            row = self.rows[self.selected]
            mode = self.choose_mode("Host mode after safe remount", row["mode"])
            if mode is not None and self.call("disk.mode", slot=row["slot"], mode=mode):
                self.message = f"Host mode for {row['slot']} set to {mode}."
            self.refresh()
        elif self.view == "disks" and self.rows and key in ("m", "u", "f"):
            slot = self.rows[self.selected]["slot"]
            if key == "f" and self.ask(f"Type {slot} to forget this registration") != slot:
                return
            action, message = {
                "m": ("disk.mount", f"{slot} is mounted on the host."),
                "u": ("disk.unmount", f"{slot} is unmounted and safe to remove."),
                "f": ("disk.forget", f"Removed the registration for {slot}."),
            }[key]
            if self.call(action, slot=slot):
                self.message = message
            self.refresh()

    def loop(self):
        self.screen.timeout(REFRESH_INTERVAL_MS)
        self.refresh()
        while True:
            self.draw()
            try:
                key = self.screen.get_wch()
            except self.keys.error:
                self.refresh()
                continue
            if key in ("q", "Q"):
                return
            self.message = ""
            self.handle(key.lower() if isinstance(key, str) else key)


def run(node):
    if sys.platform != "linux" or not (sys.stdin.isatty() and sys.stdout.isatty()):
        print("Run nido tui in an interactive terminal on the Linux node.", file=sys.stderr)
        return 1
    import curses

    def start(screen):
        if "ESCDELAY" not in os.environ:
            curses.set_escdelay(ESCAPE_DELAY_MS)
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        dashboard = Dashboard(screen, curses, node)
        if curses.has_colors():
            try:
                curses.use_default_colors()
                curses.init_pair(1, curses.COLOR_CYAN, -1)
                dashboard.accent = curses.color_pair(1)
            except curses.error:
                pass
        dashboard.loop()

    try:
        curses.wrapper(start)
    except KeyboardInterrupt:
        return 130
    except curses.error as exc:
        print(f"Unable to run the terminal dashboard: {exc}", file=sys.stderr)
        return 1
    return 0
