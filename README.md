# Voice Clipboard

Voice Clipboard is a small X11 desktop tool that records speech, sends audio to Deepgram for transcription, copies the transcript to the clipboard, and then tries a best-effort paste into the app that was active when recording started.

## Setup

### Requirements

- Linux desktop session running on X11
- Python 3.12+
- `ffmpeg`
- `xclip`
- `xdotool`
- Deepgram API key

### Install dependencies

System packages:

```bash
sudo apt update
sudo apt install -y ffmpeg xclip xdotool python3-venv
```

Python environment:

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
```

### Configure Deepgram

Create a local `.env` file from the example:

```bash
cp .env.example .env
```

Then put your Deepgram API key into `.env`:

```bash
DEEPGRAM_API_KEY=your_key_here
```

### Start the app

```bash
./run_voice_clipboard.sh
```

Optional desktop autostart:

```bash
./install_autostart.sh
```

Recommended autostart on Ubuntu:

```bash
./install_user_service.sh
```

## Usage

### Hotkeys

- `Ctrl+Space`: hold to record, release to stop
- `Ctrl+Shift+Space`: press once to start recording, press again to stop

### What happens

1. Recording starts.
2. Audio is sent to Deepgram using `nova-3` with `language=multi`.
3. The transcript is copied to the clipboard.
4. The app tries a best-effort paste into the previously active window.

### Notes

- Feedback is shown through a single popup window controlled by the app.
- The popup is shown while recording and briefly after clipboard update / paste attempt.
- Paste is best effort. Terminal-style apps use `Ctrl+Shift+V`; typical GUI apps use `Ctrl+V`.
- `install_user_service.sh` is the preferred way to keep the app running automatically after login.
