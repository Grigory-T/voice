#!/usr/bin/env python3

import base64
import sys

import gi

gi.require_version("Gtk", "3.0")

from gi.repository import GLib, Gtk


class PopupWindow:
    def __init__(self) -> None:
        self.window = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        self.window.set_decorated(False)
        self.window.set_keep_above(True)
        self.window.set_skip_taskbar_hint(True)
        self.window.set_skip_pager_hint(True)
        self.window.set_accept_focus(False)
        self.window.set_resizable(False)
        self.window.set_position(Gtk.WindowPosition.CENTER)
        self.window.set_default_size(360, 90)

        frame = Gtk.Frame()
        frame.set_shadow_type(Gtk.ShadowType.OUT)
        self.window.add(frame)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_border_width(18)
        frame.add(box)

        self.label = Gtk.Label()
        self.label.set_justify(Gtk.Justification.CENTER)
        self.label.set_line_wrap(True)
        self.label.set_line_wrap_mode(2)
        self.label.set_markup("<span font='16' weight='bold'>Voice Clipboard</span>")
        box.pack_start(self.label, True, True, 0)

        self.window.connect("delete-event", self._on_delete)
        self.window.hide()
        self.hide_source_id = 0

    def _on_delete(self, *_args):
        self.window.hide()
        return True

    def show_text(self, text: str) -> None:
        self._cancel_hide_timer()
        escaped = GLib.markup_escape_text(text)
        self.label.set_markup(f"<span font='16' weight='bold'>{escaped}</span>")
        self.window.show_all()

    def hide(self) -> None:
        self._cancel_hide_timer()
        self.window.hide()

    def flash_text(self, text: str, timeout_ms: int) -> None:
        self.show_text(text)
        self.hide_source_id = GLib.timeout_add(timeout_ms, self._hide_after_timeout)

    def _hide_after_timeout(self) -> bool:
        self.hide_source_id = 0
        self.window.hide()
        return False

    def _cancel_hide_timer(self) -> None:
        if self.hide_source_id:
            GLib.source_remove(self.hide_source_id)
            self.hide_source_id = 0


def handle_stdin(_source, _condition, popup: PopupWindow):
    line = sys.stdin.readline()
    if line == "":
        Gtk.main_quit()
        return False

    parts = line.rstrip("\n").split("\t", 2)
    if len(parts) != 3:
        return True

    command, timeout_raw, payload = parts
    text = base64.b64decode(payload.encode("ascii")).decode("utf-8") if payload else ""
    timeout_ms = int(timeout_raw or "0")

    if command == "show":
        popup.show_text(text)
    elif command == "hide":
        popup.hide()
    elif command == "flash":
        popup.flash_text(text, timeout_ms)

    return True


def main() -> None:
    popup = PopupWindow()
    GLib.io_add_watch(sys.stdin, GLib.IO_IN | GLib.IO_HUP, handle_stdin, popup)
    Gtk.main()


if __name__ == "__main__":
    main()
