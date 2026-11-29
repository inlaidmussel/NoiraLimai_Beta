"""
Autorun Configuration Script for AI PC Assistant.
Configures automatic startup with Administrator privileges via Windows Task Scheduler
(/RL HIGHEST), falling back to HKCU Registry Run key if not elevated.
"""

import os
import subprocess
import sys
import winreg
import ctypes
try:
    import win32com.client
except ImportError:
    pass

def configure_autorun():
    from pathlib import Path
    dest_dir = str(Path(__file__).resolve().parent)
    app_script = os.path.join(dest_dir, "app.py")
    ico_path = os.path.join(dest_dir, "nl_assistant.ico")
    if not os.path.exists(ico_path):
        ico_path = os.path.join(dest_dir, "im_assistant.ico")
    
    exe_path = os.path.join(dest_dir, "NoiraLimai.exe")
    if os.path.exists(exe_path):
        target_cmd = f'"{exe_path}"'
    else:
        python_exe = sys.executable
        pythonw_exe = os.path.join(os.path.dirname(python_exe), "pythonw.exe")
        if not os.path.exists(pythonw_exe):
            pythonw_exe = python_exe
        target_cmd = f'"{pythonw_exe}" "{app_script}"'

    results = {}

    # 1. Clean up duplicate Startup folder shortcuts
    appdata = os.environ.get("APPDATA", "")
    startup_dir = os.path.join(appdata, r"Microsoft\Windows\Start Menu\Programs\Startup")
    for name in ["Помощник для ПК.lnk", "AI PC Assistant.lnk", "AI_PC_Assistant.lnk", "NoiraLimai.lnk"]:
        dup_path = os.path.join(startup_dir, name)
        if os.path.exists(dup_path):
            try:
                os.remove(dup_path)
                print(f"Removed duplicate startup shortcut: {dup_path}")
            except Exception as e:
                print(f"Could not remove {dup_path}: {e}")

    # 2. Task Scheduler (требуется для автозапуска requireAdministrator .exe на Windows 10)
    task_name = "NoiraLimai_Assistant"
    task_ok = False
    try:
        proc = subprocess.run(
            [
                "schtasks.exe",
                "/Create",
                "/TN",
                task_name,
                "/TR",
                target_cmd,
                "/SC",
                "ONLOGON",
                "/RL",
                "HIGHEST",
                "/F",
            ],
            capture_output=True,
            text=True,
            encoding="cp866",
            errors="replace",
            shell=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode == 0:
            task_ok = True
            results["scheduled_task"] = {
                "name": task_name,
                "command": target_cmd,
                "run_level": "HIGHEST",
                "status": "OK",
            }
            print(f"Scheduled Task registered (HIGHEST): {task_name} -> {target_cmd}")
        else:
            results["scheduled_task"] = {
                "name": task_name,
                "error": (proc.stderr or proc.stdout or f"exit={proc.returncode}").strip(),
                "status": "FAILED",
            }
    except Exception as e:
        results["scheduled_task"] = {"error": str(e), "status": "FAILED"}

    # 3. Windows Registry HKCU\Software\Microsoft\Windows\CurrentVersion\Run
    # Note: Windows blocks requireAdministrator EXEs in Run; keep Run synced only if Task Scheduler wasn't registered.
    reg_key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
    reg_name = "NoiraLimai"
    try:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, reg_key_path, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, "AI_PC_Assistant")
        except Exception:
            pass

        if task_ok:
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, reg_key_path, 0, winreg.KEY_SET_VALUE) as key:
                    winreg.DeleteValue(key, reg_name)
            except FileNotFoundError:
                pass
            except Exception:
                pass
            results["registry_run"] = {"status": "SUPERSEDED_BY_TASK"}
        else:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, reg_key_path, 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, reg_name, 0, winreg.REG_SZ, target_cmd)

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, reg_key_path, 0, winreg.KEY_READ) as key:
                val, _ = winreg.QueryValueEx(key, reg_name)
                results["registry_run"] = {
                    "key": f"HKCU\\{reg_key_path}\\{reg_name}",
                    "value": val,
                    "status": "OK"
                }
            print(f"Registry Run key registered: {val}")
    except Exception as e:
        results["registry_run"] = {"error": str(e), "status": "FAILED"}
        print(f"Registry error: {e}")

    # 3. Notify Windows Shell of change
    try:
        SHCNE_ASSOCCHANGED = 0x08000000
        SHCNF_IDLIST = 0x0000
        ctypes.windll.shell32.SHChangeNotify(SHCNE_ASSOCCHANGED, SHCNF_IDLIST, None, None)
    except Exception:
        pass

    return results

if __name__ == "__main__":
    res = configure_autorun()
    print("Configuration finished successfully:", res)
