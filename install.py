"""
install.py  —  Brightness Controller Installer
------------------------------------------------
1. Checks Python version
2. Installs pywin32 (needed for pythoncom / future extensions)
3. Copies scripts to %APPDATA%\\BrightnessController
4. Creates a startup VBScript in the Windows Startup folder
5. Optionally launches the monitor picker immediately
6. Starts the daemon
"""

import sys
import os
import shutil
import subprocess
import traceback

# ── Paths ──────────────────────────────────────────────────────────────────────
APPDATA      = os.environ.get("APPDATA", os.path.expanduser("~"))
INSTALL_DIR  = os.path.join(APPDATA, "BrightnessController")
STARTUP_DIR  = os.path.join(APPDATA, r"Microsoft\Windows\Start Menu\Programs\Startup")
DAEMON_DEST  = os.path.join(INSTALL_DIR, "brightness_daemon.py")
PICKER_DEST  = os.path.join(INSTALL_DIR, "monitor_picker.py")
VBS_DEST     = os.path.join(INSTALL_DIR, "run_daemon_hidden.vbs")
SHORTCUT_VBS = os.path.join(STARTUP_DIR, "BrightnessController.vbs")


def banner(msg):
    print(f"\n{'='*60}\n  {msg}\n{'='*60}")


def step(msg):
    print(f"  >>  {msg}")


def check_python():
    v = sys.version_info
    if v < (3, 8):
        print(f"ERROR: Python 3.8+ required (you have {v.major}.{v.minor}).")
        sys.exit(1)
    step(f"Python {v.major}.{v.minor}.{v.micro} -- OK")


def install_dependencies():
    packages = ["pywin32", "pystray", "Pillow"]
    for pkg in packages:
        step(f"Installing/verifying {pkg} ...")
        result = subprocess.run(
            [sys.executable, "-m", "pip", "install", "--quiet", "--upgrade", pkg],
            capture_output=True, text=True
        )
        if result.returncode != 0:
            print(f"  WARNING: pip install {pkg} failed (may already be present).")
            print(result.stderr)
        else:
            step(f"{pkg} OK")


def copy_files():
    os.makedirs(INSTALL_DIR, exist_ok=True)
    src_dir = os.path.dirname(os.path.abspath(__file__))

    for src_name, dest in [
        ("brightness_daemon.py", DAEMON_DEST),
        ("monitor_picker.py",    PICKER_DEST),
    ]:
        full_src = os.path.join(src_dir, src_name)
        if not os.path.exists(full_src):
            print(f"ERROR: Cannot find {src_name} (expected at {full_src})")
            sys.exit(1)
        shutil.copy2(full_src, dest)
        step(f"Copied {src_name} -> {dest}")


def write_vbs_launcher():
    """VBScript wrapper so the daemon runs completely hidden (no console window)."""
    python_exe = sys.executable.replace('"', '')
    daemon_path = DAEMON_DEST.replace('"', '')
    vbs = (
        '\'Brightness Controller hidden launcher\n'
        'Dim objShell\n'
        'Set objShell = CreateObject("WScript.Shell")\n'
        f'objShell.Run "cmd /c """"{python_exe}"" """"{daemon_path}""""", 0, False\n'
    )
    with open(VBS_DEST, "w") as f:
        f.write(vbs)
    step(f"Created hidden launcher: {VBS_DEST}")


def create_startup_shortcut():
    os.makedirs(STARTUP_DIR, exist_ok=True)
    shutil.copy2(VBS_DEST, SHORTCUT_VBS)
    step(f"Startup shortcut created: {SHORTCUT_VBS}")


def run_monitor_picker():
    print("\n  Opening Monitor Picker so you can choose which displays to control ...")
    subprocess.Popen([sys.executable, PICKER_DEST])


def start_daemon():
    step("Starting Brightness Controller daemon ...")
    flags = 0x08000000  # CREATE_NO_WINDOW
    subprocess.Popen([sys.executable, DAEMON_DEST], creationflags=flags)
    step("Daemon started.")


def main():
    banner("Brightness Controller -- Installer")

    check_python()
    install_dependencies()
    copy_files()
    write_vbs_launcher()
    create_startup_shortcut()

    print()
    answer = input("  Open Monitor Picker now to select which monitors to control? [Y/n]: ").strip().lower()
    if answer in ("", "y", "yes"):
        run_monitor_picker()
        input("  (Close the Monitor Picker when done, then press Enter here to continue ...)")

    start_daemon()

    banner("Installation complete!")
    print(f"""
  Daemon installed to : {INSTALL_DIR}
  Runs on startup     : {SHORTCUT_VBS}
  Log file            : {os.path.join(INSTALL_DIR, 'brightness_controller.log')}

  To reconfigure monitors : run monitor_picker.py in {INSTALL_DIR}
  To uninstall            : run uninstall.py in this folder

  Press Enter to exit ...""")
    input()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        input("\nPress Enter to exit ...")
