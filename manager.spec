# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all

from pathlib import Path

# Git LFS checkouts without the actual tools contain small text pointers.
# Stop here so the build cannot succeed with unusable video exports.
for name in ("ffmpeg.exe", "ffprobe.exe"):
    tool = Path(SPECPATH) / "bin" / name
    if not tool.is_file() or tool.stat().st_size < 1024:
        raise SystemExit(f"Missing {name}. Run 'git lfs pull' in the project folder and rebuild.")

# Bundle only the runtime tools and their notices, even if a developer
# has other utilities or private files in the local bin folder.
datas = [(f"bin/{name}", "bin") for name in ("ffmpeg.exe", "ffprobe.exe", "LICENSE", "README.txt")]
binaries = []
hiddenimports = []
# Tk drag-and-drop and OCIO rely on resources outside their Python modules.
for package in ("tkinterdnd2", "PyOpenColorIO"):
    data, libs, imports = collect_all(package)
    datas.extend(data)
    binaries.extend(libs)
    hiddenimports.extend(imports)


a = Analysis(
    ['portable.py'],
    pathex=['.'],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='nDisplay Render Manager',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
