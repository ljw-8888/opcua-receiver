from pathlib import Path
import os
import sys
from PyInstaller.utils.hooks import collect_data_files, copy_metadata

root = Path(SPECPATH).parent / "opcua-test"
ext = root.parent / "exts" / "hd.usda.translator"
bridge = root.parent / "bridge"
if sys.platform == "win32":
    # Other desktop tools can put incompatible OpenSSL and ICU DLLs on PATH.
    system = Path(os.environ["SystemRoot"])
    os.environ["PATH"] = os.pathsep.join(map(str, (
        Path(sys.executable).parent, Path(sys.base_prefix), Path(sys.base_prefix) / "DLLs",
        system / "System32", system,
    )))
assets = [(str(root / "fonts"), "fonts")]
icon = str(root / "icons" / "opcua-receiver.ico")
assets.append((icon, "icons"))
assets.append((str(ext / "data" / "tags.json"), "data"))
assets += collect_data_files("asyncua") + copy_metadata("asyncua")
shared = root.parent / "exts" / "hd.opcua.receiver" / "hd_opcua_receiver"
a = Analysis([str(bridge / "main.py")], datas=assets,
             pathex=[str(root), str(shared), str(ext), str(root.parent / "translator"), str(bridge)],
             # Standalone receiver output and Translator file input are not part of Bridge.
             excludes=["tkinter", "PySide6.QtQml", "PySide6.QtQuick",
                       "pxr", "latest_usda", "latest_excel", "saved_preview", "telemetry",
                       "win32com", "pythoncom", "win32ui", "pywin"])
if sys.platform == "win32":
    # QWidget raster UI, no OpenGL views.
    a.binaries = [item for item in a.binaries if Path(item[0]) != Path("PySide6/opengl32sw.dll")]
exe = EXE(PYZ(a.pure), a.scripts, a.binaries, a.datas, [],
          name="OPCUA-Data-Bridge", icon=icon if sys.platform == "win32" else None,
          console=False, upx=False)
