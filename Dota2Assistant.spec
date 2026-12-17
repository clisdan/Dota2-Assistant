# -*- mode: python ; coding: utf-8 -*-
# Build the single-file Windows app:  pyinstaller Dota2Assistant.spec

a = Analysis(
    ['Dota2Assistant.py'],
    pathex=[],
    binaries=[],
    datas=[('icon.ico', '.'), ('voice/*.wav', 'voice')],
    hiddenimports=[],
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
    name='Dota2Assistant',
    icon=['icon.ico'],
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
