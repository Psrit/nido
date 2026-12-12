"""Keyboard-driven dashboard for the Nido command API."""

import os
import sys
import textwrap
from pathlib import Path

from nido.cli import disk_row, execute

REFRESH_INTERVAL_MS = 2000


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
        elif self.status.get("configured") and not self.status.get("legacy"):
            self.rows = self.call("disk.list") or []
        else:
            self.rows = []
        self.selected = min(self.selected, max(0, len(self.rows) - 1))

    def write(self, y, value, style=0):
        height, width = self.screen.getmaxyx()
        if 0 <= y < height and width > 1:
            cleaned = "".join(character if character.isprintable() else " " for character in value)
            try:
                self.screen.addnstr(y, 0, cleaned, width - 1, style)
            except self.keys.error:
                # The terminal may resize or wrap a wide character during drawing.
                pass

    def draw(self):
        height, width = self.screen.getmaxyx()
        self.screen.erase()
        self.write(0, " Nido  /  " + ("Devices" if self.view == "devices" else "Disk slots"), self.keys.A_BOLD)
        node = self.status
        if node.get("legacy"):
            state = "Legacy deployment  |  I to migrate"
        elif node.get("configured"):
            state = f"Project {node['project'] or '-'}  |  Service {node['service']}  |  Timer {node['timer']}"
        elif node:
            state = "I to initialize the node"
        else:
            state = "Node status unavailable"
        self.write(2, state)

        if self.view == "devices":
            self.write(4, f"{'DEVICE':<17} {'FILESYSTEM':<11} {'UUID':<36} STATE", self.keys.A_DIM)
        else:
            self.write(4, f"{'SLOT':<14} {'DEVICE':<9} {'HOST':<8} {'OPENLIST':<10} STATUS", self.keys.A_DIM)
        visible = max(0, height - 10)
        start = max(0, self.selected - visible + 1)
        for index in range(start, min(len(self.rows), start + visible)):
            row = self.rows[index]
            if self.view == "devices":
                used = "mounted" if any(row["mountpoints"]) else "unmounted"
                text = f"{row['path']:<17} {row['fstype']:<11} {row['uuid']:<36} {used}"
            else:
                text = disk_row(row)
            self.write(5 + index - start, text, self.keys.A_REVERSE if index == self.selected else 0)
        if not self.rows:
            self.write(5, "No devices found." if self.view == "devices" else "No disk slots to display.")

        lines = textwrap.wrap(self.message, width=max(1, width - 1))
        for offset, line in enumerate(lines[:2]):
            self.write(height - 4 + offset, line)
        if self.view == "devices":
            self.write(height - 2, "Up/Down Select   A Register   Tab Disks   R Refresh   Q Quit", self.keys.A_DIM)
        else:
            self.write(height - 2, "Up/Down Select   A Register   M Mount   U Eject   F Forget", self.keys.A_DIM)
            self.write(height - 1, "Tab Devices   I Initialize   R Refresh   Q Quit", self.keys.A_DIM)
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

    def initialize(self):
        legacy = self.status.get("legacy", False)
        if legacy and self.ask("Type migrate to switch the legacy deployment") != "migrate":
            return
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
        if self.call("node.init", **arguments, migrate_legacy=legacy):
            self.message = "Node initialized."

    def handle(self, key):
        if key in (self.keys.KEY_UP, self.keys.KEY_DOWN):
            step = -1 if key == self.keys.KEY_UP else 1
            self.selected = min(max(self.selected + step, 0), max(0, len(self.rows) - 1))
        elif key == "\t":
            self.view = "devices" if self.view == "disks" else "disks"
            self.selected = 0
            self.refresh()
        elif key == "r":
            self.refresh()
        elif key == "a":
            self.register()
            self.refresh()
        elif key == "i":
            self.initialize()
            self.refresh()
        elif self.view == "disks" and self.rows and key in ("m", "u", "f"):
            slot = self.rows[self.selected]["slot"]
            if key == "f" and self.ask(f"Type {slot} to forget this registration") != slot:
                return
            action, message = {
                "m": ("disk.mount", f"{slot} is mounted and available to OpenList."),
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
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        Dashboard(screen, curses, node).loop()

    try:
        curses.wrapper(start)
    except KeyboardInterrupt:
        return 130
    except curses.error as exc:
        print(f"Unable to run the terminal dashboard: {exc}", file=sys.stderr)
        return 1
    return 0
