#!/usr/bin/env python3

import os
import signal
import subprocess
import tempfile
import threading
import time
import atexit
from base64 import b64encode
from dataclasses import dataclass
from pathlib import Path

from Xlib import X, XK, display
from Xlib.error import BadAccess
from deepgram import DeepgramClient


CTRL_SPACE_MASK = X.ControlMask
CTRL_SHIFT_SPACE_MASK = X.ControlMask | X.ShiftMask
IGNORED_STATE_MASK = X.LockMask | X.Mod2Mask | X.Mod3Mask | X.Mod5Mask
IGNORED_GRAB_MASKS = (
    0,
    X.LockMask,
    X.Mod2Mask,
    X.Mod3Mask,
    X.Mod5Mask,
    X.LockMask | X.Mod2Mask,
    X.LockMask | X.Mod3Mask,
    X.LockMask | X.Mod5Mask,
    X.Mod2Mask | X.Mod3Mask,
    X.Mod2Mask | X.Mod5Mask,
    X.Mod3Mask | X.Mod5Mask,
    X.LockMask | X.Mod2Mask | X.Mod3Mask,
    X.LockMask | X.Mod2Mask | X.Mod5Mask,
    X.LockMask | X.Mod3Mask | X.Mod5Mask,
    X.Mod2Mask | X.Mod3Mask | X.Mod5Mask,
    X.LockMask | X.Mod2Mask | X.Mod3Mask | X.Mod5Mask,
)


@dataclass
class Recorder:
    process: subprocess.Popen | None = None
    output_path: Path | None = None


@dataclass
class PopupController:
    process: subprocess.Popen | None = None


@dataclass
class PasteTarget:
    window_id: str | None = None
    class_window_id: str | None = None


class VoiceClipboardDaemon:
    TERMINAL_IDENTIFIERS = {
        "gnome-terminal",
        "gnome-terminal-server",
        "kgx",
        "tilix",
        "xfce4-terminal",
        "konsole",
        "xterm",
        "alacritty",
        "kitty",
        "wezterm",
        "terminator",
        "urxvt",
        "st",
        "codex",
        "claude",
        "claude code",
    }

    def __init__(self) -> None:
        api_key = os.environ.get("DEEPGRAM_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("DEEPGRAM_API_KEY is not set")

        self.deepgram = DeepgramClient(api_key=api_key)
        self.event_display = display.Display()
        self.query_display = display.Display()
        self.root = self.event_display.screen().root
        self.space_keycode = self.event_display.keysym_to_keycode(XK.string_to_keysym("space"))
        self.ctrl_l_keycode = self.event_display.keysym_to_keycode(XK.string_to_keysym("Control_L"))
        self.ctrl_r_keycode = self.event_display.keysym_to_keycode(XK.string_to_keysym("Control_R"))
        self.state_lock = threading.Lock()
        self.query_lock = threading.Lock()
        self.recorder = Recorder()
        self.popup = PopupController()
        self.paste_target = PasteTarget()
        self.is_recording = False
        self.is_processing = False
        self.recording_mode: str | None = None
        self._ensure_popup()
        atexit.register(self._cleanup)

    def run(self) -> None:
        self._grab_hotkey()

        while True:
            event = self.event_display.next_event()
            if event.type != X.KeyPress:
                continue

            if event.detail != self.space_keycode:
                continue

            if self._should_stop_toggle():
                self._handle_toggle_hotkey_press()
            elif self._is_ctrl_shift_from_state(event.state):
                self._handle_toggle_hotkey_press()
            elif self._is_ctrl_only_from_state(event.state):
                self._handle_hold_hotkey_press()

    def _grab_hotkey(self) -> None:
        try:
            for mask in IGNORED_GRAB_MASKS:
                self.root.grab_key(
                    self.space_keycode,
                    CTRL_SPACE_MASK | mask,
                    True,
                    X.GrabModeAsync,
                    X.GrabModeAsync,
                )
                self.root.grab_key(
                    self.space_keycode,
                    CTRL_SHIFT_SPACE_MASK | mask,
                    True,
                    X.GrabModeAsync,
                    X.GrabModeAsync,
                )
            self.event_display.flush()
        except BadAccess as exc:
            raise RuntimeError("Failed to grab Ctrl+Space or Ctrl+Shift+Space.") from exc

    def _ensure_popup(self) -> None:
        if self.popup.process is not None and self.popup.process.poll() is None:
            return

        popup_path = Path(__file__).with_name("voice_popup.py")
        self.popup.process = subprocess.Popen(
            ["/usr/bin/python3", str(popup_path)],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            text=True,
        )

    def _handle_hold_hotkey_press(self) -> None:
        self._clear_stale_recorder()
        with self.state_lock:
            if self.is_processing:
                return

            if self.is_recording:
                return

            self.is_recording = True
            self.recording_mode = "hold"

        try:
            self._start_recording(mode="hold")
        except Exception as exc:
            with self.state_lock:
                self.is_recording = False
                self.recording_mode = None
            self._flash_popup(f"Recording failed\n{exc}", timeout_ms=2200)
            return

        thread = threading.Thread(target=self._watch_for_release, daemon=True)
        thread.start()

    def _handle_toggle_hotkey_press(self) -> None:
        self._clear_stale_recorder()
        with self.state_lock:
            if self.is_processing:
                return

            if self.is_recording:
                if self.recording_mode != "toggle":
                    return
                should_stop = True
            else:
                self.is_recording = True
                self.recording_mode = "toggle"
                should_stop = False

        if should_stop:
            self._stop_and_process_async()
            return

        try:
            self._start_recording(mode="toggle")
        except Exception as exc:
            with self.state_lock:
                self.is_recording = False
                self.recording_mode = None
            self._flash_popup(f"Recording failed\n{exc}", timeout_ms=2200)

    def _watch_for_release(self) -> None:
        try:
            while True:
                if not self._combo_is_pressed():
                    break
                time.sleep(0.03)

            self._stop_and_process()
        except Exception as exc:
            self._flash_popup(f"Voice clipboard error\n{exc}", timeout_ms=2200)

    def _combo_is_pressed(self) -> bool:
        with self.query_lock:
            keymap = self.query_display.query_keymap()
        return self._key_is_down(keymap, self.space_keycode) and (
            self._key_is_down(keymap, self.ctrl_l_keycode)
            or self._key_is_down(keymap, self.ctrl_r_keycode)
        )

    @staticmethod
    def _key_is_down(keymap: bytes, keycode: int) -> bool:
        return bool(keymap[keycode // 8] & (1 << (keycode % 8)))

    def _should_stop_toggle(self) -> bool:
        with self.state_lock:
            return self.is_recording and self.recording_mode == "toggle"

    @staticmethod
    def _is_ctrl_shift_from_state(state: int) -> bool:
        return bool(state & X.ControlMask) and bool(state & X.ShiftMask)

    @staticmethod
    def _is_ctrl_only_from_state(state: int) -> bool:
        return bool(state & X.ControlMask) and not bool(state & X.ShiftMask)

    def _start_recording(self, mode: str) -> None:
        self.paste_target = self._get_active_window_ids()
        temp_dir = Path(tempfile.mkdtemp(prefix="voice_clipboard_"))
        output_path = temp_dir / "clip.wav"
        command = [
            "ffmpeg",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "alsa",
            "-i",
            "default",
            "-ac",
            "1",
            "-ar",
            "16000",
            str(output_path),
        ]
        process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
        )

        time.sleep(0.2)
        if process.poll() is not None:
            stderr = process.stderr.read().strip() if process.stderr else "ffmpeg exited early"
            raise RuntimeError(f"ffmpeg could not start recording: {stderr}")

        self.recorder = Recorder(process=process, output_path=output_path)
        if mode == "hold":
            self._show_popup("Recording\nRelease Ctrl or Space to stop")
        else:
            self._show_popup("Recording\nPress Ctrl+Shift+Space again to stop")

    def _stop_and_process_async(self) -> None:
        thread = threading.Thread(target=self._stop_and_process, daemon=True)
        thread.start()

    def _stop_and_process(self) -> None:
        try:
            with self.state_lock:
                self.is_processing = True

            audio_path = self._stop_recording()
            if audio_path is None:
                return

            self._transcribe_to_clipboard(audio_path)
        except Exception as exc:
            self._flash_popup(f"Voice clipboard error\n{exc}", timeout_ms=2200)
        finally:
            with self.state_lock:
                self.is_recording = False
                self.is_processing = False
                self.recording_mode = None

    def _stop_recording(self) -> Path | None:
        recorder = self.recorder
        if recorder.process is None or recorder.output_path is None:
            return None

        self._hide_popup()

        recorder.process.send_signal(signal.SIGINT)
        _, stderr = recorder.process.communicate(timeout=10)
        self.recorder = Recorder()

        if recorder.process.returncode not in (0, 255):
            raise RuntimeError(f"ffmpeg failed to stop cleanly: {stderr.strip()}")

        if not recorder.output_path.exists() or recorder.output_path.stat().st_size == 0:
            self._flash_popup("No audio captured", timeout_ms=1500)
            return None

        return recorder.output_path

    def _transcribe_to_clipboard(self, audio_path: Path) -> None:
        with audio_path.open("rb") as audio_file:
            response = self.deepgram.listen.v1.media.transcribe_file(
                request=audio_file.read(),
                model="nova-3",
                language="multi",
                punctuate=True,
                smart_format=True,
            )

        transcript = (
            response.results.channels[0].alternatives[0].transcript.strip()
            if response.results and response.results.channels
            else ""
        )

        if not transcript:
            self._flash_popup("No transcript", timeout_ms=1400)
            return

        subprocess.run(
            ["xclip", "-selection", "clipboard"],
            input=transcript,
            text=True,
            check=True,
        )
        paste_attempted = self._attempt_paste()
        if paste_attempted:
            self._flash_popup("Paste attempted", timeout_ms=1200)
        else:
            self._flash_popup("Clipboard updated", timeout_ms=1400)

    def _attempt_paste(self) -> bool:
        try:
            target_window_id = self.paste_target.window_id
            class_window_id = self.paste_target.class_window_id
            if target_window_id is None:
                return False

            subprocess.run(
                ["xdotool", "windowactivate", "--sync", target_window_id],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            subprocess.run(
                ["xdotool", "windowfocus", "--sync", target_window_id],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            time.sleep(0.12)

            if self._prefers_terminal_paste(target_window_id, class_window_id):
                return self._send_key("ctrl+shift+v")

            return self._send_key("ctrl+v")
        except Exception:
            return False

    def _send_key(self, key_combo: str) -> bool:
        result = subprocess.run(
            ["xdotool", "key", "--clearmodifiers", key_combo],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        return result.returncode == 0

    def _get_active_window_ids(self) -> PasteTarget:
        try:
            result = subprocess.run(
                ["xdotool", "getactivewindow"],
                capture_output=True,
                text=True,
                check=False,
            )
            target_id = result.stdout.strip() if result.returncode == 0 else None
            if not target_id:
                return PasteTarget()

            class_id = target_id
            with self.query_lock:
                current = self.query_display.create_resource_object("window", int(target_id))
                while hasattr(current, "query_tree"):
                    result = subprocess.run(
                        ["xprop", "-id", str(current.id), "WM_CLASS"],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    if result.returncode == 0 and "WM_CLASS" in result.stdout:
                        class_id = str(current.id)
                        break

                    parent = current.query_tree().parent
                    if parent.id == self.root.id:
                        break
                    current = parent

            return PasteTarget(window_id=target_id, class_window_id=class_id)
        except Exception:
            return PasteTarget()

    def _prefers_terminal_paste(self, target_window_id: str, class_window_id: str | None) -> bool:
        haystacks = [
            self._read_xprop(class_window_id, "WM_CLASS"),
            self._get_window_name(target_window_id),
            self._get_window_name(class_window_id),
        ]
        combined = " ".join(part.lower() for part in haystacks if part)
        return any(identifier in combined for identifier in self.TERMINAL_IDENTIFIERS)

    def _read_xprop(self, window_id: str | None, prop_name: str) -> str:
        if window_id is None:
            return ""
        try:
            result = subprocess.run(
                ["xprop", "-id", window_id, prop_name],
                capture_output=True,
                text=True,
                check=False,
            )
            if result.returncode != 0:
                return ""
            return result.stdout.strip()
        except Exception:
            return ""

    def _get_window_name(self, window_id: str | None) -> str:
        if window_id is None:
            return ""
        try:
            result = subprocess.run(
                ["xdotool", "getwindowname", window_id],
                capture_output=True,
                text=True,
                check=False,
            )
            if result.returncode != 0:
                return ""
            return result.stdout.strip()
        except Exception:
            return ""

    def _send_popup_command(self, command: str, text: str = "", timeout_ms: int = 0) -> None:
        self._ensure_popup()
        if self.popup.process is None or self.popup.process.stdin is None:
            return

        payload = b64encode(text.encode("utf-8")).decode("ascii")
        try:
            self.popup.process.stdin.write(f"{command}\t{timeout_ms}\t{payload}\n")
            self.popup.process.stdin.flush()
        except BrokenPipeError:
            self.popup.process = None

    def _show_popup(self, text: str) -> None:
        self._send_popup_command("show", text=text)

    def _hide_popup(self) -> None:
        self._send_popup_command("hide")

    def _flash_popup(self, text: str, timeout_ms: int) -> None:
        self._send_popup_command("flash", text=text, timeout_ms=timeout_ms)

    def _clear_stale_recorder(self) -> None:
        process = self.recorder.process
        if process is None or process.poll() is not None:
            return

        with self.state_lock:
            if self.is_recording:
                return

        try:
            process.send_signal(signal.SIGINT)
            process.wait(timeout=2)
        except Exception:
            try:
                process.kill()
            except Exception:
                pass
        finally:
            self.recorder = Recorder()

    def _cleanup(self) -> None:
        process = self.recorder.process
        if process is not None and process.poll() is None:
            try:
                process.send_signal(signal.SIGINT)
                process.wait(timeout=2)
            except Exception:
                try:
                    process.kill()
                except Exception:
                    pass

        popup = self.popup.process
        if popup is not None and popup.poll() is None:
            try:
                popup.terminate()
                popup.wait(timeout=2)
            except Exception:
                try:
                    popup.kill()
                except Exception:
                    pass


def main() -> None:
    daemon = VoiceClipboardDaemon()
    try:
        daemon.run()
    finally:
        daemon._cleanup()


if __name__ == "__main__":
    main()
