# -*- mode: python ; coding: utf-8 -*-

import os
from pathlib import Path
from PyInstaller.config import CONF

project_root = Path(os.getcwd()).resolve()
cache_root = Path("/tmp/pyinstaller-cache")
cache_root.mkdir(parents=True, exist_ok=True)
CONF["cachedir"] = str(cache_root)

block_cipher = None

a = Analysis(
    [str(project_root / 'app' / 'vaultis.py')],
    pathex=[str(project_root)],
    binaries=[],
    datas=[('app/indexer.py', 'app')],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='Vaultis',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='Vaultis',
)
app = BUNDLE(
    coll,
    name='Vaultis.app',
    icon='build/Vaultis.icns',
    bundle_identifier=None,
)
