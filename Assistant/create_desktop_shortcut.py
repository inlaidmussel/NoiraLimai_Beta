"""
Script to create Desktop shortcuts for AI PC Assistant with custom IM icon.
"""

import os
import sys
import ctypes
from PIL import Image
import win32com.client

def main():
    from pathlib import Path
    dest_dir = str(Path(__file__).resolve().parent)
    src_png = os.path.join(dest_dir, "icon.png")
    dest_ico = os.path.join(dest_dir, "nl_assistant.ico")

    # Save multi-resolution ICO with unique name
    img = Image.open(src_png)
    sizes = [(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (24, 24), (16, 16)]
    img.save(dest_ico, format="ICO", sizes=sizes)
    print("Saved unique ICO:", dest_ico)

    python_exe = sys.executable
    project_root = Path(__file__).resolve().parent.parent
    venv_pythonw = project_root / ".venv" / "Scripts" / "pythonw.exe"
    if venv_pythonw.exists():
        pythonw_exe = str(venv_pythonw)
    else:
        pythonw_exe = os.path.join(os.path.dirname(python_exe), "pythonw.exe")
        if not os.path.exists(pythonw_exe):
            pythonw_exe = python_exe

    desktop = os.path.join(os.environ.get("USERPROFILE", os.path.expanduser("~")), "Desktop")
    app_script = os.path.join(dest_dir, "app.py")

    shell = win32com.client.Dispatch("WScript.Shell")

    # Clean up old shortcuts
    for old_sc in ["AI PC Assistant.lnk", "Помощник для ПК.lnk"]:
        old_path = os.path.join(desktop, old_sc)
        if os.path.exists(old_path):
            try:
                os.remove(old_path)
            except Exception:
                pass

    # Create / refresh primary shortcuts (Desktop, Project Root, Start Menu)
    exe_path = os.path.join(dest_dir, "NoiraLimai.exe")
    use_exe = os.path.exists(exe_path)
    target_path = exe_path if use_exe else pythonw_exe
    target_args = "" if use_exe else f'"{app_script}"'

    start_menu_dir = os.path.join(
        os.environ.get("APPDATA", ""),
        "Microsoft",
        "Windows",
        "Start Menu",
        "Programs",
    )
    shortcut_targets = [
        os.path.join(desktop, "NoiraLimai v5.0.lnk"),
        os.path.join(str(project_root), "NoiraLimai v5.0.lnk"),
    ]
    if os.path.isdir(start_menu_dir):
        shortcut_targets.append(os.path.join(start_menu_dir, "NoiraLimai v5.0.lnk"))

    for sc_path in shortcut_targets:
        try:
            sc = shell.CreateShortCut(sc_path)
            sc.TargetPath = target_path
            sc.Arguments = target_args
            sc.WorkingDirectory = dest_dir
            sc.IconLocation = f"{dest_ico},0"
            sc.Description = "NoiraLimai — Помощница для ПК v5.0"
            sc.Save()
            print("Created shortcut successfully:", sc_path)
        except Exception as sc_exc:
            print(f"Shortcut warning ({sc_path}): {sc_exc}")

    # Flush Windows Shell Icon Cache
    try:
        SHCNE_ASSOCCHANGED = 0x08000000
        SHCNF_IDLIST = 0x0000
        ctypes.windll.shell32.SHChangeNotify(SHCNE_ASSOCCHANGED, SHCNF_IDLIST, None, None)
        print("Flushed Windows Shell icon cache.")
    except Exception as e:
        print("Shell notify error:", e)

if __name__ == "__main__":
    main()
