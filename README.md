# PC Agent

🇬🇧 English · 🇷🇺 [Русский](README.ru.md)

Control your Windows PC from your phone with plain-language commands, powered by a **local** LLM.
No cloud, no subscriptions: the model runs on your own GPU through [Ollama](https://ollama.com),
and commands never leave your home network.

> "make it quieter", "next track", "what's playing?", "how hot is the CPU?", "shut down in an hour"

```
Android app  ──Wi-Fi──▶  agent.py on the PC  ──▶  Ollama (Qwen 3.5)  ──▶  tools/*.py
                              │
                              └─ no matching tool → saved to requests/ → a new tool is written
                                 into tools_pending/ → you tap "Enable" in the app
```

## Features

| | |
|---|---|
| 🎵 **Media** | play/pause, next/previous track, what's playing (any player: YouTube Music, Spotify…) |
| 🔊 **Volume** | set, louder/quieter, mute |
| 🌡 **Hardware** | CPU/GPU temperature, fan RPM, clocks, power, CPU/RAM load |
| ⏻ **Power** | sleep, lock, shutdown timer and cancel |
| 🖥 **Screen & apps** | screenshot, list open apps, close an app |
| ⚡ **Quick buttons** | one-tap actions that skip the model entirely and run instantly |

Everything the model can do is an explicit Python function in `agent/tools/`.
It cannot run arbitrary commands.

## Safety

- **Random 256-bit key**, generated on first start and transferred to the phone by **QR code**.
  `new_key.bat` rotates it and unpairs every phone.
- **PIN lock** in the app, asked every time you return to it; growing lockout after 5 wrong tries.
- **Confirmation for destructive actions**: sleep, shutdown and closing apps only run after you tap
  **Yes** in the app, so a misunderstood command can't turn off your PC.
- **New tools need your approval**: they wait in `tools_pending/` until you tap **Enable**.
- Works only inside your local network (plain HTTP on port 8765 by default).

## Setup

### 1. The agent on your PC (Windows 10/11)

1. Install [Python 3.11+](https://www.python.org/downloads/) (tick **Add to PATH**) and Ollama:
   `winget install Ollama.Ollama`
2. Download **`PCAgent-PC.zip`** from the [latest release](../../releases/tag/latest)
   and **extract it** to any folder (don't run it from inside the zip).
3. Run `setup.bat` once: it installs the Python packages into a local `.venv` and downloads the
   `qwen3.5:9b` model (~6.6 GB).
4. Run `start.bat`. A **QR code** appears in the console.
   On the first start, allow the Windows Firewall prompt for **private networks**.

### 2. The app on your phone (Android 8+)

1. Download **`PCAgent.apk`** from the [latest release](../../releases/tag/latest) and install it.
2. ⚙ → **Scan QR** → point the camera at the console.
3. Choose a PIN. Done.

## Configuration

`agent/config.json` is created on first start:

| key | default | meaning |
|---|---|---|
| `model` | `qwen3.5:9b` | any Ollama model with tool calling; `qwen3.5:4b` uses half the VRAM |
| `keep_alive` | `30s` | idle time before the model is fully unloaded from VRAM/RAM (keeps games happy) |
| `port` | `8765` | port the phone connects to |
| `history_turns` | `4` | how many recent requests the model remembers |

Optional: run [LibreHardwareMonitor](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor)
as administrator with **Options → Remote Web Server** enabled to get CPU clocks and voltages too.
On ASUS laptops CPU temperature and fan speeds are read directly from the ASUS driver, like G-Helper does.

## Adding tools

A tool is a small Python file in `agent/tools/` — see [`agent/TOOL_GUIDE.md`](agent/TOOL_GUIDE.md):

```python
TOOLS = [{
    "name": "set_volume",
    "description": "Set the system volume in percent",
    "parameters": {"type": "object",
                   "properties": {"percent": {"type": "integer"}},
                   "required": ["percent"]},
    "run": set_volume,
    # "confirm": "Shut down in {minutes} min",   # ask for Yes/No in the app first
}]
```

The agent picks up new and changed tools without a restart, installs missing packages from
`requirements.txt`, and restarts itself when `agent.py` is updated.

## Building

The APK and the PC archive are built by GitHub Actions on every push to `main` and published
to the [`latest` release](../../releases/tag/latest). The Android app is plain Kotlin with no UI
frameworks; QR scanning uses Google Play services' code scanner (no camera permission needed).

```
agent/      Python agent (FastAPI + Ollama)
android/    Android app (Kotlin)
.github/    build & release workflow
```
