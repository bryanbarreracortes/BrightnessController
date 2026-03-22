"""
Monitor Picker
GUI tool to select which monitors the brightness controller should affect.
Run this once to configure, or re-run any time to change your selection.
"""

import os
import sys
import ctypes
import ctypes.wintypes
from ctypes import windll, byref, sizeof, POINTER, Structure, c_ubyte, c_ushort

try:
    import tkinter as tk
    from tkinter import ttk, messagebox
except ImportError:
    print("tkinter not found. It is included with standard Python installations.")
    sys.exit(1)

# ── Shared constants ───────────────────────────────────────────────────────────
LOG_DIR     = os.path.join(os.environ.get("APPDATA", "."), "BrightnessController")
CONFIG_FILE = os.path.join(LOG_DIR, "monitor_config.txt")
os.makedirs(LOG_DIR, exist_ok=True)

dxva2 = ctypes.WinDLL("dxva2")
user32 = windll.user32

class PHYSICAL_MONITOR(Structure):
    _fields_ = [
        ("hPhysicalMonitor",            ctypes.wintypes.HANDLE),
        ("szPhysicalMonitorDescription", ctypes.wintypes.WCHAR * 128),
    ]

def get_all_physical_monitors():
    monitors_out = []

    def cb(hMonitor, hdc, rect, data):
        count = ctypes.wintypes.DWORD(0)
        dxva2.GetNumberOfPhysicalMonitorsFromHMONITOR(hMonitor, byref(count))
        num = count.value
        if num == 0:
            return True
        arr = (PHYSICAL_MONITOR * num)()
        if not dxva2.GetPhysicalMonitorsFromHMONITOR(hMonitor, num, arr):
            return True
        for pm in arr:
            min_b = ctypes.wintypes.DWORD(0)
            cur_b = ctypes.wintypes.DWORD(0)
            max_b = ctypes.wintypes.DWORD(0)
            ok = dxva2.GetMonitorBrightness(pm.hPhysicalMonitor, byref(min_b), byref(cur_b), byref(max_b))
            monitors_out.append({
                "handle": pm.hPhysicalMonitor,
                "name":   pm.szPhysicalMonitorDescription or "Unknown Monitor",
                "cur":    cur_b.value if ok else 0,
                "min":    min_b.value if ok else 0,
                "max":    max_b.value if ok else 100,
                "ddc":    bool(ok),
            })
        return True

    MONITORENUMPROC = ctypes.WINFUNCTYPE(
        ctypes.wintypes.BOOL,
        ctypes.wintypes.HMONITOR,
        ctypes.wintypes.HDC,
        POINTER(ctypes.wintypes.RECT),
        ctypes.wintypes.LPARAM,
    )
    user32.EnumDisplayMonitors(None, None, MONITORENUMPROC(cb), 0)
    return monitors_out


def load_config():
    if not os.path.exists(CONFIG_FILE):
        return None  # None = all enabled
    with open(CONFIG_FILE) as f:
        lines = {l.strip() for l in f if l.strip() and not l.startswith("#")}
    return lines


def save_config(enabled_names):
    with open(CONFIG_FILE, "w") as f:
        f.write("# Brightness Controller - Monitor Config\n")
        f.write("# One monitor name per line. Only listed monitors will be controlled.\n\n")
        for name in sorted(enabled_names):
            f.write(name + "\n")


# ── GUI ────────────────────────────────────────────────────────────────────────

class MonitorPickerApp:
    def __init__(self, root):
        self.root = root
        root.title("Brightness Controller — Monitor Selection")
        root.resizable(False, False)
        root.configure(bg="#1e1e2e")

        # Style
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame",       background="#1e1e2e")
        style.configure("TLabel",       background="#1e1e2e", foreground="#cdd6f4", font=("Segoe UI", 10))
        style.configure("Title.TLabel", background="#1e1e2e", foreground="#89b4fa", font=("Segoe UI", 13, "bold"))
        style.configure("Sub.TLabel",   background="#1e1e2e", foreground="#a6adc8", font=("Segoe UI", 9))
        style.configure("TCheckbutton", background="#1e1e2e", foreground="#cdd6f4", font=("Segoe UI", 10))
        style.map("TCheckbutton", background=[("active", "#1e1e2e")])
        style.configure("TButton",      font=("Segoe UI", 10), padding=6)
        style.configure("Save.TButton", background="#89b4fa", foreground="#1e1e2e")
        style.map("Save.TButton",       background=[("active", "#74c7ec")])

        self.monitors = get_all_physical_monitors()
        self.enabled  = load_config()
        self.vars     = {}

        self._build_ui()

    def _build_ui(self):
        root = self.root
        pad = {"padx": 20, "pady": 10}

        ttk.Label(root, text="🖥  Brightness Controller", style="Title.TLabel").pack(**pad)
        ttk.Label(root, text="Select which monitors should respond to brightness keys:",
                  style="Sub.TLabel").pack(padx=20, pady=(0, 6))

        frame = ttk.Frame(root)
        frame.pack(padx=20, pady=4, fill="x")

        if not self.monitors:
            ttk.Label(frame, text="⚠  No DDC/CI monitors detected.\n"
                      "Your monitor may not support DDC/CI, or may need it enabled in its OSD menu.",
                      style="Sub.TLabel", justify="left").pack(anchor="w")
        else:
            for m in self.monitors:
                var = tk.BooleanVar()
                # Default: enabled if in config (or all if no config)
                if self.enabled is None:
                    var.set(True)
                else:
                    var.set(m["name"] in self.enabled)
                self.vars[m["name"]] = var

                row = ttk.Frame(frame)
                row.pack(fill="x", pady=4)

                cb = ttk.Checkbutton(row, variable=var, text=m["name"])
                cb.pack(side="left")

                info = f"  ({m['cur']}% brightness" if m["ddc"] else "  (DDC/CI not available)"
                if m["ddc"]:
                    info += f", range {m['min']}–{m['max']})"
                ttk.Label(row, text=info, style="Sub.TLabel").pack(side="left")

        # Buttons
        btn_frame = ttk.Frame(root)
        btn_frame.pack(padx=20, pady=14, fill="x")

        ttk.Button(btn_frame, text="Enable All",  command=self._enable_all ).pack(side="left", padx=(0, 6))
        ttk.Button(btn_frame, text="Disable All", command=self._disable_all).pack(side="left", padx=(0, 6))
        ttk.Button(btn_frame, text="Save & Close", style="Save.TButton",
                   command=self._save).pack(side="right")

        ttk.Label(root,
                  text="Changes take effect after restarting Brightness Controller.",
                  style="Sub.TLabel").pack(pady=(0, 12))

    def _enable_all(self):
        for var in self.vars.values():
            var.set(True)

    def _disable_all(self):
        for var in self.vars.values():
            var.set(False)

    def _save(self):
        enabled = {name for name, var in self.vars.items() if var.get()}
        if not enabled and self.monitors:
            if not messagebox.askyesno("No monitors selected",
                                       "No monitors are selected — brightness keys will do nothing.\nSave anyway?"):
                return
        save_config(enabled)
        messagebox.showinfo("Saved", "Monitor configuration saved.\n"
                            "Restart Brightness Controller for changes to take effect.")
        self.root.destroy()


def main():
    root = tk.Tk()
    app = MonitorPickerApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
