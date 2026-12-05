# PyInstaller recipe for PhonePad. Built by build.bat as a folder app ("onedir"),
# which PyInstaller's maintainers recommend over a single exe and which antivirus
# tools flag far less often. UPX compression stays off for the same reason.
import os
ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
VG = os.path.join(ROOT, "vendor", "vgamepad")

a = Analysis(
    [os.path.join(ROOT, "desktop", "phonepad_app.py")],
    pathex=[ROOT, os.path.join(ROOT, "vendor")],
    datas=[
        (os.path.join(ROOT, "static"), "static"),
        (os.path.join(ROOT, "desktop", "assets"), "assets"),
        (os.path.join(VG, "win", "vigem", "client", "x64", "ViGEmClient.dll"), os.path.join("vgamepad", "win", "vigem", "client", "x64")),
        (os.path.join(VG, "LICENSE"), "vgamepad"),
    ],
    hiddenimports=["vgamepad", "vgamepad.win.virtual_gamepad", "pystray._win32"],
    excludes=["tkinter", "unittest", "pydoc", "test", "lib2to3"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="PhonePad",
    icon=os.path.join(ROOT, "desktop", "assets", "icon.ico"),
    version=os.path.join(SPECPATH, "version_info.txt"),
    console=False,
    uac_admin=False,        # never asks for administrator rights
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="PhonePad", upx=False)
