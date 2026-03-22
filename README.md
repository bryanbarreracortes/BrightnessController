# BrightnessController

Control your monitor brightness with hardware keyboard keys (HID Consumer Controls).  
Pure Python — no third-party packages required. Works with any DDC/CI-capable monitor.

---

## Requirements

| Item | Notes |
|------|-------|
| Windows 10 / 11 | x64 |
| Python 3.9+ | https://python.org — tick "Add to PATH" during install |
| DDC/CI enabled | Enable in your monitor's OSD menu |

No pip packages needed — everything uses the Windows API directly.

---

## Quick Start

### 1. Install

```
python install.py
```

This will:
- Copy scripts to `%APPDATA%\BrightnessController\`
- Register a Task Scheduler logon task (no UAC popup at startup)
- Create a **"Brightness Monitor Setup"** shortcut on your Desktop
- Start the controller immediately

### 2. Pick your monitors (optional)

Double-click **"Brightness Monitor Setup"** on your Desktop.  
All monitors are controlled by default — untick any you want to exclude.  
You can also change the brightness step here.

### 3. Use it

Press your keyboard's brightness keys — brightness changes by 10% per press.

| Key | HID usage | Effect |
|-----|-----------|--------|
| Brightness Up | `0x6F` | +10% |
| Brightness Down | `0x70` | −10% |

---

## Uninstall

```
python uninstall.py
```

Stops the process, removes the scheduled task, shortcut, and optionally all files.

---

## Configuration

Config is stored at `%APPDATA%\BrightnessController\config.json`:

```json
{
  "brightness_step": 10,
  "hid_brightness_up": 111,
  "hid_brightness_down": 112,
  "enabled_monitors": []
}
```

- `enabled_monitors`: list of monitor indices (0-based). Empty list = all monitors.
- `hid_brightness_up` / `hid_brightness_down`: decimal equivalents of your HID usage IDs.

---

## Logs

`%APPDATA%\BrightnessController\brightness_controller.log`

---

## Troubleshooting

| Symptom | Fix |
|---------|-----|
| "No DDC/CI monitors detected" | Enable **DDC/CI** in your monitor OSD (usually under Advanced/Setup) |
| Brightness doesn't change | Some USB-C / DisplayPort-over-hub monitors don't support DDC/CI |
| Keys not detected | Run as Administrator once; some HID devices need elevated access |
| Task not registering | Right-click `install.py → Run as administrator` |

---

## How it works

1. **HID listener** — creates an invisible message-only window and registers for Raw Input from HID Consumer Control devices (Usage Page `0x0C`). This captures dedicated media keys before any other app sees them.
2. **DDC/CI** — uses `dxva2.dll` (`GetMonitorBrightness` / `SetMonitorBrightness`) to read and write brightness over the display cable. No software brightness dimming — the monitor panel itself gets brighter/dimmer.
3. **Startup** — Task Scheduler runs the script at logon with a 5-second delay, silently via a VBScript wrapper (no console window).
