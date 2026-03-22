"""
uninstall.py  -  Brightness Controller Uninstaller
"""
import sys, os, shutil, subprocess, traceback

APPDATA      = os.environ.get("APPDATA", os.path.expanduser("~"))
INSTALL_DIR  = os.path.join(APPDATA, "BrightnessController")
STARTUP_DIR  = os.path.join(APPDATA, r"Microsoft\Windows\Start Menu\Programs\Startup")
SHORTCUT_VBS = os.path.join(STARTUP_DIR, "BrightnessController.vbs")

def banner(msg): print(f"\n{'='*60}\n  {msg}\n{'='*60}")
def step(msg):   print(f"  >>  {msg}")

def kill_daemon():
    step("Stopping running daemon (if any) ...")
    result = subprocess.run(
        ["wmic","process","where","commandline like '%brightness_daemon%'","call","terminate"],
        capture_output=True, text=True)
    if "successful" in result.stdout.lower():
        step("Daemon process terminated.")
    else:
        step("No running daemon found (that is OK).")

def remove_startup_shortcut():
    if os.path.exists(SHORTCUT_VBS):
        os.remove(SHORTCUT_VBS)
        step(f"Removed startup shortcut: {SHORTCUT_VBS}")
    else:
        step("Startup shortcut not found.")

def remove_install_dir():
    if os.path.exists(INSTALL_DIR):
        answer = input(f"\n  Remove all files in {INSTALL_DIR}? [Y/n]: ").strip().lower()
        if answer in ("","y","yes"):
            shutil.rmtree(INSTALL_DIR, ignore_errors=True)
            step(f"Removed: {INSTALL_DIR}")
        else:
            step("Skipped removing install directory.")
    else:
        step("Install directory not found.")

def main():
    banner("Brightness Controller -- Uninstaller")
    kill_daemon()
    remove_startup_shortcut()
    remove_install_dir()
    banner("Uninstall complete!")
    print("\n  Press Enter to exit ...")
    input()

if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        input("\nPress Enter to exit ...")
