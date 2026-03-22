"""
Brightness Controller Daemon v5
Changes from v4:
  - Logging: rotating log (1 MB x 3 backups), INFO by default, DEBUG toggled from tray
  - HID noise: only brightness key events logged at INFO; all other keys suppressed unless debug
  - Uninstall: uses ctypes MessageBox (no tkinter thread issues) then does cleanup inline
  - Uninstall prompt buttons now work correctly
"""

import sys, os, time, logging, logging.handlers, threading, ctypes, ctypes.wintypes
import json, subprocess, shutil, math
from ctypes import windll, byref, sizeof, POINTER, Structure, c_ushort, c_ubyte, c_uint32

# ── Paths ──────────────────────────────────────────────────────────────────────
LOG_DIR     = os.path.join(os.environ.get("APPDATA", "."), "BrightnessController")
os.makedirs(LOG_DIR, exist_ok=True)
LOG_FILE    = os.path.join(LOG_DIR, "brightness_controller.log")
STATE_FILE  = os.path.join(LOG_DIR, "brightness_state.json")
CONFIG_FILE = os.path.join(LOG_DIR, "monitor_config.txt")
PREFS_FILE  = os.path.join(LOG_DIR, "prefs.json")
SCRIPT_DIR  = os.path.dirname(os.path.abspath(__file__))
PICKER_PATH = os.path.join(SCRIPT_DIR, "monitor_picker.py")
STARTUP_VBS = os.path.join(
    os.environ.get("APPDATA", ""),
    r"Microsoft\Windows\Start Menu\Programs\Startup\BrightnessController.vbs"
)

# ── Logging setup: rotating, 1 MB max, 3 backups ──────────────────────────────
_file_handler = logging.handlers.RotatingFileHandler(
    LOG_FILE, maxBytes=1_000_000, backupCount=3, encoding="utf-8"
)
_file_handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))

_console_handler = logging.StreamHandler(sys.stdout)
_console_handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))

log = logging.getLogger("BrightnessController")
log.setLevel(logging.INFO)   # default: INFO (no HID noise)
log.addHandler(_file_handler)
log.addHandler(_console_handler)

def set_debug_mode(enabled: bool):
    log.setLevel(logging.DEBUG if enabled else logging.INFO)
    p = load_prefs(); p["debug"] = enabled; save_prefs(p)
    log.info("Debug mode %s", "ON" if enabled else "OFF")

def is_debug_mode() -> bool:
    return load_prefs().get("debug", False)

# ── Win32 ──────────────────────────────────────────────────────────────────────
user32   = windll.user32
dxva2    = ctypes.WinDLL("dxva2")
kernel32 = windll.kernel32

WM_INPUT         = 0x00FF
RIM_TYPEHID      = 2
RIM_TYPEKEYBOARD = 1
RIDEV_INPUTSINK  = 0x00000100
HWND_MESSAGE     = ctypes.wintypes.HWND(-3)

# MessageBox constants for uninstall confirm (avoids tkinter threading issues)
MB_YESNO          = 0x00000004
MB_ICONQUESTION   = 0x00000020
MB_ICONWARNING    = 0x00000030
IDYES             = 6

HID_BRIGHTNESS_UP   = 0x6F
HID_BRIGHTNESS_DOWN = 0x70

class RAWINPUTDEVICE(Structure):
    _fields_ = [("usUsagePage", c_ushort), ("usUsage", c_ushort),
                ("dwFlags", ctypes.wintypes.DWORD), ("hwndTarget", ctypes.wintypes.HWND)]

class RAWINPUTHEADER(Structure):
    _fields_ = [("dwType", ctypes.wintypes.DWORD), ("dwSize", ctypes.wintypes.DWORD),
                ("hDevice", ctypes.wintypes.HANDLE), ("wParam", ctypes.wintypes.WPARAM)]

class RAWKEYBOARD(Structure):
    _fields_ = [("MakeCode", c_ushort), ("Flags", c_ushort), ("Reserved", c_ushort),
                ("VKey", c_ushort), ("Message", ctypes.wintypes.UINT),
                ("ExtraInformation", ctypes.wintypes.DWORD)]

class PHYSICAL_MONITOR(Structure):
    _fields_ = [("hPhysicalMonitor", ctypes.wintypes.HANDLE),
                ("szPhysicalMonitorDescription", ctypes.wintypes.WCHAR * 128)]

# ── Prefs ──────────────────────────────────────────────────────────────────────

def load_prefs():
    try:
        with open(PREFS_FILE) as f: return json.load(f)
    except Exception: return {}

def save_prefs(p):
    try:
        with open(PREFS_FILE, "w") as f: json.dump(p, f, indent=2)
    except Exception as e: log.warning("save_prefs: %s", e)

def get_step() -> int:
    return load_prefs().get("step", 10)

def set_step(v: int):
    p = load_prefs(); p["step"] = v; save_prefs(p)
    log.info("Brightness step -> %d%%", v)

# ── Monitor / DDC-CI ───────────────────────────────────────────────────────────

def get_physical_monitors():
    out = []
    def cb(hMon, hdc, rect, data):
        count = ctypes.wintypes.DWORD(0)
        dxva2.GetNumberOfPhysicalMonitorsFromHMONITOR(hMon, byref(count))
        if count.value == 0: return True
        arr = (PHYSICAL_MONITOR * count.value)()
        if not dxva2.GetPhysicalMonitorsFromHMONITOR(hMon, count.value, arr): return True
        for pm in arr:
            out.append({"handle": pm.hPhysicalMonitor,
                        "name": pm.szPhysicalMonitorDescription or "Unknown"})
        return True
    PROC = ctypes.WINFUNCTYPE(ctypes.wintypes.BOOL, ctypes.wintypes.HMONITOR,
                               ctypes.wintypes.HDC, POINTER(ctypes.wintypes.RECT),
                               ctypes.wintypes.LPARAM)
    user32.EnumDisplayMonitors(None, None, PROC(cb), 0)
    return out

def load_state():
    try:
        with open(STATE_FILE) as f: return json.load(f)
    except Exception: return {}

def save_state(s):
    try:
        with open(STATE_FILE, "w") as f: json.dump(s, f)
    except Exception as e: log.warning("save_state: %s", e)

def load_monitor_config():
    if not os.path.exists(CONFIG_FILE): return None
    with open(CONFIG_FILE) as f:
        lines = {l.strip() for l in f if l.strip() and not l.startswith("#")}
    return lines or None

def adjust_brightness(delta_percent: int):
    monitors = get_physical_monitors()
    if not monitors:
        log.warning("No physical monitors found.")
        return None
    enabled = load_monitor_config()
    state   = load_state()
    for m in monitors:
        name = m["name"]
        if enabled is not None and name not in enabled: continue
        cur     = state.get(name, 50)
        new_val = max(0, min(100, cur + delta_percent))
        log.info("'%s': %d%% -> %d%%", name, cur, new_val)
        ok = dxva2.SetMonitorBrightness(m["handle"], ctypes.wintypes.DWORD(new_val))
        if not ok:
            log.warning("DDC/CI failed (err=%d) -- WMI fallback", kernel32.GetLastError())
            _wmi_set(new_val)
        state[name] = new_val
    save_state(state)
    return state

def _wmi_set(level: int):
    cmd = (f'(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods)'
           f'.WmiSetBrightness(1,{level})')
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd],
                   capture_output=True, timeout=5)

# ── Raw Input Listener ─────────────────────────────────────────────────────────

class RawInputListener:
    def __init__(self, on_usage):
        self.on_usage = on_usage
        self._hwnd    = None
        self._ready   = threading.Event()
        self._thread  = threading.Thread(target=self._run, daemon=True, name="RawInput")

    def start(self):
        self._thread.start()
        self._ready.wait(timeout=5)
        if not self._hwnd:
            log.error("Listener window failed to create.")

    def _run(self):
        WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.wintypes.HWND,
                                      ctypes.wintypes.UINT, ctypes.wintypes.WPARAM,
                                      ctypes.wintypes.LPARAM)
        cb = WNDPROC(self._wnd_proc)

        class WNDCLASSEX(Structure):
            _fields_ = [
                ("cbSize", ctypes.wintypes.UINT), ("style", ctypes.wintypes.UINT),
                ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", ctypes.wintypes.HINSTANCE),
                ("hIcon", ctypes.wintypes.HICON), ("hCursor", ctypes.wintypes.HANDLE),
                ("hbrBackground", ctypes.wintypes.HBRUSH),
                ("lpszMenuName", ctypes.wintypes.LPCWSTR),
                ("lpszClassName", ctypes.wintypes.LPCWSTR),
                ("hIconSm", ctypes.wintypes.HICON)]

        cls = "BrightnessCtrlV5"
        wc  = WNDCLASSEX()
        wc.cbSize = sizeof(WNDCLASSEX); wc.lpfnWndProc = cb
        wc.hInstance = kernel32.GetModuleHandleW(None); wc.lpszClassName = cls

        atom = user32.RegisterClassExW(byref(wc))
        if not atom and kernel32.GetLastError() != 1410:
            log.error("RegisterClassEx failed: err=%d", kernel32.GetLastError())
            self._ready.set(); return

        hwnd = user32.CreateWindowExW(0, cls, "BrightnessCtrlV5", 0, 0, 0, 0, 0,
                                       HWND_MESSAGE, None,
                                       kernel32.GetModuleHandleW(None), None)
        if not hwnd:
            log.error("CreateWindowEx failed: err=%d", kernel32.GetLastError())
            self._ready.set(); return

        self._hwnd = hwnd
        devs = (RAWINPUTDEVICE * 2)()
        devs[0].usUsagePage = 0x0C; devs[0].usUsage = 0x01
        devs[0].dwFlags = RIDEV_INPUTSINK; devs[0].hwndTarget = hwnd
        devs[1].usUsagePage = 0x01; devs[1].usUsage = 0x06
        devs[1].dwFlags = RIDEV_INPUTSINK; devs[1].hwndTarget = hwnd

        if not user32.RegisterRawInputDevices(devs, 2, sizeof(RAWINPUTDEVICE)):
            log.error("RegisterRawInputDevices failed: err=%d", kernel32.GetLastError())
            self._ready.set(); return

        log.info("HID listener ready (hwnd=0x%X)", hwnd)
        self._ready.set()

        msg = ctypes.wintypes.MSG()
        while user32.GetMessageW(byref(msg), None, 0, 0) != 0:
            user32.TranslateMessage(byref(msg))
            user32.DispatchMessageW(byref(msg))

    def _wnd_proc(self, hwnd, msg, wparam, lparam):
        if msg == WM_INPUT:
            self._on_raw_input(lparam); return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _on_raw_input(self, lparam):
        size = ctypes.wintypes.UINT(0)
        user32.GetRawInputData(lparam, 0x10000003, None, byref(size), sizeof(RAWINPUTHEADER))
        if size.value == 0: return
        buf = (c_ubyte * size.value)()
        if user32.GetRawInputData(lparam, 0x10000003, buf, byref(size),
                                   sizeof(RAWINPUTHEADER)) == 0xFFFFFFFF: return

        hdr = RAWINPUTHEADER()
        ctypes.memmove(byref(hdr), buf, sizeof(RAWINPUTHEADER))

        if hdr.dwType == RIM_TYPEHID:
            hdr_sz = sizeof(RAWINPUTHEADER)
            if size.value < hdr_sz + 8: return
            sz_hid = c_uint32.from_buffer_copy(buf, hdr_sz).value
            count  = c_uint32.from_buffer_copy(buf, hdr_sz + 4).value
            for i in range(count):
                o      = hdr_sz + 8 + i * sz_hid
                report = list(buf[o: o + sz_hid])
                # Only log raw HID bytes in debug mode
                if log.isEnabledFor(logging.DEBUG):
                    log.debug("HID [%dB]: %s", sz_hid, " ".join(f"{b:02X}" for b in report))
                # Check 1-byte usages
                for start in range(min(len(report), 4)):
                    if report[start] in (HID_BRIGHTNESS_UP, HID_BRIGHTNESS_DOWN):
                        self.on_usage(report[start]); return
                # Check 2-byte LE usages
                for start in range(min(len(report) - 1, 4)):
                    u = report[start] | (report[start + 1] << 8)
                    if u in (HID_BRIGHTNESS_UP, HID_BRIGHTNESS_DOWN):
                        self.on_usage(u); return

        elif hdr.dwType == RIM_TYPEKEYBOARD:
            # Only log keyboard events in debug mode
            if log.isEnabledFor(logging.DEBUG):
                hdr_sz = sizeof(RAWINPUTHEADER)
                kb = RAWKEYBOARD()
                ctypes.memmove(byref(kb), bytes(buf)[hdr_sz:], sizeof(RAWKEYBOARD))
                if not (kb.Flags & 0x01):
                    log.debug("Keyboard VKey=0x%02X MakeCode=0x%02X", kb.VKey, kb.MakeCode)

# ── Uninstall (inline, no subprocess, uses Win32 MessageBox) ──────────────────

def do_uninstall_inline(icon):
    """Show a native MessageBox and uninstall directly -- no tkinter, no subprocess."""
    result = user32.MessageBoxW(
        None,
        "This will:\n"
        "  \u2022 Stop Brightness Controller\n"
        "  \u2022 Remove the startup entry\n"
        "  \u2022 Delete all files in %APPDATA%\\BrightnessController\n\n"
        "Continue?",
        "Uninstall Brightness Controller",
        MB_YESNO | MB_ICONQUESTION
    )
    if result != IDYES:
        return

    log.info("Uninstalling...")

    # Stop tray icon first so file handles are released
    try: icon.stop()
    except Exception: pass

    # Remove startup VBS
    if os.path.exists(STARTUP_VBS):
        try: os.remove(STARTUP_VBS)
        except Exception as e: log.warning("Could not remove startup VBS: %s", e)

    # Close log handlers before deleting the directory
    for h in log.handlers[:]:
        try: h.close()
        except Exception: pass
        log.removeHandler(h)

    # Delete install directory
    try:
        shutil.rmtree(LOG_DIR, ignore_errors=True)
    except Exception as e:
        pass  # handlers are closed, can't log anymore

    user32.MessageBoxW(
        None,
        "Brightness Controller has been uninstalled.\n\nClick OK to close.",
        "Uninstalled",
        0x00000040  # MB_ICONINFORMATION
    )
    os._exit(0)

# ── Tray Icon ──────────────────────────────────────────────────────────────────

def build_tray_icon(brightness_state_ref):
    try:
        import pystray
        from PIL import Image, ImageDraw
    except ImportError:
        log.error("pystray/Pillow not installed -- tray icon unavailable")
        # Fall back to a simple sleep loop
        try:
            while True: time.sleep(60)
        except KeyboardInterrupt: pass
        return

    # ── Icon image: sun ───────────────────────────────────────────────────────
    def make_icon():
        size = 64
        img  = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        d    = ImageDraw.Draw(img)
        cx = cy = size // 2
        # Rays
        for i in range(8):
            angle = math.radians(i * 45)
            x1 = cx + int(18 * math.cos(angle)); y1 = cy + int(18 * math.sin(angle))
            x2 = cx + int(30 * math.cos(angle)); y2 = cy + int(30 * math.sin(angle))
            d.line([(x1, y1), (x2, y2)], fill=(255, 215, 50, 255), width=3)
        # Core
        d.ellipse([cx - 13, cy - 13, cx + 13, cy + 13], fill=(255, 215, 50, 255))
        return img

    # ── Menu callbacks ────────────────────────────────────────────────────────

    def brightness_label(item):
        state = brightness_state_ref[0] or {}
        if not state: return "Brightness: unknown"
        return "  |  ".join(
            f"{(n[:20] + '…') if len(n) > 21 else n}: {v}%"
            for n, v in state.items()
        )

    def open_log(icon, item):
        subprocess.Popen(["notepad", LOG_FILE])

    def open_picker(icon, item):
        subprocess.Popen([sys.executable, PICKER_PATH])

    def toggle_debug(icon, item):
        set_debug_mode(not is_debug_mode())
        icon.update_menu()

    def on_set_step(n):
        def _f(icon, item): set_step(n); icon.update_menu()
        return _f

    def on_uninstall(icon, item):
        # Run in a thread so the tray message loop stays responsive
        threading.Thread(target=do_uninstall_inline, args=(icon,), daemon=True).start()

    def on_exit(icon, item):
        log.info("Exit via tray.")
        icon.stop()
        os._exit(0)

    # ── Menu definition ───────────────────────────────────────────────────────
    menu = pystray.Menu(
        pystray.MenuItem(brightness_label, None, enabled=False),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Pick Monitors...", open_picker),
        pystray.MenuItem(
            "Brightness Step",
            pystray.Menu(
                pystray.MenuItem(" 5%",  on_set_step(5),  checked=lambda i: get_step() == 5),
                pystray.MenuItem("10%",  on_set_step(10), checked=lambda i: get_step() == 10),
                pystray.MenuItem("20%",  on_set_step(20), checked=lambda i: get_step() == 20),
                pystray.MenuItem("25%",  on_set_step(25), checked=lambda i: get_step() == 25),
            )
        ),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Debug Logging",  toggle_debug,
                         checked=lambda i: is_debug_mode()),
        pystray.MenuItem("Open Log File",  open_log),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Uninstall...",   on_uninstall),
        pystray.MenuItem("Exit",           on_exit),
    )

    icon = pystray.Icon("BrightnessController", make_icon(),
                        "Brightness Controller", menu=menu)
    log.info("Tray icon starting.")
    icon.run()   # blocks on main thread

# ── Entry Point ────────────────────────────────────────────────────────────────

def main():
    log.info("=== Brightness Controller v5 ===")
    log.info("UP=0x%X  DOWN=0x%X  Step=%d%%  Debug=%s",
             HID_BRIGHTNESS_UP, HID_BRIGHTNESS_DOWN, get_step(), is_debug_mode())

    # Restore debug mode from prefs
    if is_debug_mode():
        log.setLevel(logging.DEBUG)

    monitors = get_physical_monitors()
    log.info("Monitors: %s", [m["name"] for m in monitors] or "none detected")

    _lock  = threading.Lock()
    _last  = [0.0]
    _state = [load_state()]

    def on_usage(usage):
        now = time.time()
        if now - _last[0] < 0.15: return
        _last[0] = now
        delta = get_step() if usage == HID_BRIGHTNESS_UP else -get_step()
        with _lock:
            ns = adjust_brightness(delta)
            if ns: _state[0] = ns

    listener = RawInputListener(on_usage=on_usage)
    listener.start()
    if listener._hwnd:
        log.info("Ready.")
    else:
        log.error("HID listener failed!")

    build_tray_icon(_state)   # blocks

if __name__ == "__main__":
    main()
