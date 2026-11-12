import json
import logging
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

log = logging.getLogger(__name__)


def pick_directory_native(initialdir: Optional[str] = None, title: str = "Select Workspace Directory with Images") -> Dict[str, Any]:
    """Invokes Windows native folder browser via isolated subprocess, eliminating COM conflicts and thread deadlocks"""
    if "MARKUSH_PICKER_OVERRIDE_DIR" in os.environ:
        p = os.environ["MARKUSH_PICKER_OVERRIDE_DIR"]
        return {"path": str(Path(p).resolve()), "cancelled": False} if p else {"path": "", "cancelled": True}

    init_dir = str(Path(initialdir).resolve()) if initialdir and Path(initialdir).exists() else ""

    # Option 1: Isolated Python subprocess with dedicated STA COM apartment
    script = f"""
import sys
import json
import tkinter as tk
from tkinter import filedialog

try:
    root = tk.Tk()
    root.withdraw()
    root.wm_attributes('-topmost', 1)
    root.focus_force()
    chosen = filedialog.askdirectory(
        title={json.dumps(title)},
        initialdir={json.dumps(init_dir)}
    )
    print(json.dumps({{"ok": True, "path": chosen.strip() if chosen else ""}}))
except Exception as e:
    sys.stderr.write(str(e))
    sys.exit(1)
"""
    try:
        proc = subprocess.run(
            [sys.executable, "-c", script],
            capture_output=True,
            text=True,
            timeout=45,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode == 0 and proc.stdout.strip():
            res = json.loads(proc.stdout.strip())
            chosen_path = res.get("path", "")
            if chosen_path and Path(chosen_path).exists():
                return {"path": str(Path(chosen_path).resolve()), "cancelled": False}
            return {"path": "", "cancelled": True}
    except subprocess.TimeoutExpired:
        log.warning("Python native directory picker timed out after 45s")
        return {"path": "", "cancelled": True, "error": "Directory picker dialog timed out (45s)"}
    except Exception as e:
        log.warning(f"Python native picker failed: {e}")

    # Option 2: Windows native PowerShell STA FolderBrowserDialog fallback
    ps_cmd = f"""
Add-Type -AssemblyName System.Windows.Forms
$dialog = New-Object System.Windows.Forms.FolderBrowserDialog
$dialog.Description = {json.dumps(title)}
$dialog.ShowNewFolderButton = $true
if ({json.dumps(init_dir)} -ne '') {{
    $dialog.SelectedPath = {json.dumps(init_dir)}
}}
if ($dialog.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) {{
    Write-Output $dialog.SelectedPath
}}
"""
    try:
        proc = subprocess.run(
            ["powershell", "-STA", "-NoProfile", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            timeout=45,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        out = proc.stdout.strip()
        if out and Path(out).exists():
            return {"path": str(Path(out).resolve()), "cancelled": False}
        return {"path": "", "cancelled": True}
    except subprocess.TimeoutExpired:
        log.warning("PowerShell native directory picker timed out after 45s")
        return {"path": "", "cancelled": True, "error": "Directory picker dialog timed out (45s)"}
    except Exception as e:
        log.exception(f"PowerShell native picker failed: {e}")
        return {"path": "", "cancelled": True, "error": str(e)}


def pick_files_native(initialdir: Optional[str] = None, title: str = "Select Document or Image Files (PDF & Multi-Image Supported)") -> Dict[str, Any]:
    """通过隔离子进程调起 Windows 原生文件选择窗口"""
    if "MARKUSH_PICKER_OVERRIDE_FILES" in os.environ:
        raw = os.environ["MARKUSH_PICKER_OVERRIDE_FILES"]
        files = [str(Path(f).resolve()) for f in json.loads(raw)] if raw else []
        return {
            "paths": files,
            "files": files,
            "count": len(files),
            "cancelled": len(files) == 0,
        }

    init_dir = str(Path(initialdir).resolve()) if initialdir and Path(initialdir).exists() else ""

    script = f"""
import sys
import json
import tkinter as tk
from tkinter import filedialog

try:
    root = tk.Tk()
    root.withdraw()
    root.wm_attributes('-topmost', 1)
    root.focus_force()
    chosen = filedialog.askopenfilenames(
        title={json.dumps(title)},
        initialdir={json.dumps(init_dir)},
        filetypes=[
            ("Supported Documents & Images", "*.pdf *.png *.jpg *.jpeg *.bmp *.tif *.tiff *.webp"),
            ("PDF Documents", "*.pdf"),
            ("Image Files", "*.png *.jpg *.jpeg *.bmp *.tif *.tiff *.webp"),
            ("All Files", "*.*")
        ]
    )
    print(json.dumps({{"ok": True, "paths": list(chosen) if chosen else []}}))
except Exception as e:
    sys.stderr.write(str(e))
    sys.exit(1)
"""
    try:
        proc = subprocess.run(
            [sys.executable, "-c", script],
            capture_output=True,
            text=True,
            timeout=45,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode == 0 and proc.stdout.strip():
            res = json.loads(proc.stdout.strip())
            raw_paths = res.get("paths", [])
            norm_paths = [str(Path(p).resolve()) for p in raw_paths if Path(p).exists()]
            return {
                "paths": norm_paths,
                "files": norm_paths,
                "count": len(norm_paths),
                "cancelled": len(norm_paths) == 0,
            }
    except subprocess.TimeoutExpired:
        log.warning("Python native files picker timed out after 45s")
        return {
            "paths": [],
            "files": [],
            "count": 0,
            "cancelled": True,
            "error": "File picker dialog timed out (45s)",
        }
    except Exception as e:
        log.warning(f"Python native files picker failed: {e}")

    # PowerShell 兜底
    ps_cmd = f"""
Add-Type -AssemblyName System.Windows.Forms
$dialog = New-Object System.Windows.Forms.OpenFileDialog
$dialog.Title = {json.dumps(title)}
$dialog.Multiselect = $true
$dialog.Filter = "Supported Documents & Images (*.pdf;*.png;*.jpg;*.jpeg;*.bmp;*.webp;*.tif;*.tiff)|*.pdf;*.png;*.jpg;*.jpeg;*.bmp;*.webp;*.tif;*.tiff|PDF Documents (*.pdf)|*.pdf|Image Files (*.png;*.jpg;*.jpeg;*.bmp;*.webp;*.tif;*.tiff)|*.png;*.jpg;*.jpeg;*.bmp;*.webp;*.tif;*.tiff|All Files (*.*)|*.*"
if ({json.dumps(init_dir)} -ne '') {{
    $dialog.InitialDirectory = {json.dumps(init_dir)}
}}
if ($dialog.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) {{
    $dialog.FileNames | ForEach-Object {{ Write-Output $_ }}
}}
"""
    try:
        proc = subprocess.run(
            ["powershell", "-STA", "-NoProfile", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            timeout=45,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        lines = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
        norm_paths = [str(Path(p).resolve()) for p in lines if Path(p).exists()]
        return {
            "paths": norm_paths,
            "files": norm_paths,
            "count": len(norm_paths),
            "cancelled": len(norm_paths) == 0,
        }
    except subprocess.TimeoutExpired:
        log.warning("PowerShell native files picker timed out after 45s")
        return {
            "paths": [],
            "files": [],
            "count": 0,
            "cancelled": True,
            "error": "File picker dialog timed out (45s)",
        }
    except Exception as e:
        log.exception(f"PowerShell native files picker failed: {e}")
        return {
            "paths": [],
            "files": [],
            "count": 0,
            "cancelled": True,
            "error": str(e),
        }
