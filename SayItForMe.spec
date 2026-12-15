# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path
from runpy import run_path

from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo,
)

app = run_path(str(Path(SPECPATH) / 'app_info.py'))
app_name = app['APP_NAME']
version = app['VERSION']
numeric_version = (*map(int, version.split('.')), 0)
version_resource = VSVersionInfo(
    ffi=FixedFileInfo(filevers=numeric_version, prodvers=numeric_version, mask=0x3F,
                      flags=0, OS=0x40004, fileType=1, subtype=0, date=(0, 0)),
    kids=[StringFileInfo([StringTable('040904B0', [
        StringStruct('FileDescription', app_name),
        StringStruct('FileVersion', version),
        StringStruct('InternalName', app_name),
        StringStruct('OriginalFilename', f'{app_name}.exe'),
        StringStruct('ProductName', app_name),
        StringStruct('ProductVersion', version),
    ])]), VarFileInfo([VarStruct('Translation', [0x0409, 1200])])],
)

a = Analysis(
    ['bg_app.py'],
    pathex=[],
    binaries=[],
    datas=[('assets', 'assets')],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)

# Ship the standard Windows PortAudio backends used by VB-CABLE.
# sounddevice's wheel also contains separately licensed ASIO builds and a macOS DLL.
for collection in (a.binaries, a.datas):
    collection[:] = [
        entry for entry in collection
        if not (
            Path(entry[0]).parent.name == 'portaudio-binaries'
            and entry[0].endswith(('-asio.dll', '.dylib'))
        )
    ]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name=app_name,
    version=version_resource,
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
    icon=['assets/icon.ico'],
)
