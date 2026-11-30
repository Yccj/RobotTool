# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['mian.py'],
    pathex=[],
    binaries=[],
    datas=[('config.py', '.'), ('models.py', '.'), ('utils.py', '.'), ('services', 'services'), ('widgets', 'widgets'), ('ui', 'ui')],
    hiddenimports=['paramiko', 'tkinter', 'tkinter.scrolledtext', 'tkinter.filedialog', 'tkinter.messagebox', 'tkinter.ttk'],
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
    name='机械臂备份工具0313',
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
