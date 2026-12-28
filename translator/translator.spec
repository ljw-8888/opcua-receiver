"""PyInstaller spec for the standalone mapping editor."""
import os
import sys
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, copy_metadata, get_package_paths

root = Path(SPECPATH)
extension = root.parent / "exts" / "hd.usda.translator"
icon = str(root / "translator.ico")
if sys.platform == "win32":
    system = Path(os.environ["SystemRoot"])
    os.environ["PATH"] = os.pathsep.join(map(str, (
        Path(sys.executable).parent, Path(sys.base_prefix), Path(sys.base_prefix) / "DLLs",
        system / "System32", system,
    )))
assets = [(str(root.parent / "opcua-test" / "fonts"), "fonts"),
          (str(extension / "data" / "tags.json"), "data"),
          (icon, ".")]
assets += collect_data_files("pxr", includes=["pluginfo/plugInfo.json", "pluginfo/ar/**/*", "pluginfo/sdf/**/*"])
assets += copy_metadata("usd-core")
bindings = ["pxr." + n + "._" + n.lower() for n in ("Ar", "Gf", "Plug", "Sdf", "Tf", "Trace", "Ts", "Vt", "Work")]
pxr = Path(get_package_paths("pxr")[1])
if sys.platform == "win32":
    libs = [(str(pxr / name), "pxr") for name in ("usd_ms.dll", "tbb.dll")]
else:
    libs = [(str(p), "usd_core.libs") for p in (pxr.parent / "usd_core.libs").glob("*.so*")]
a = Analysis([str(root / "gui.py")], datas=assets, binaries=libs, pathex=[str(root), str(extension), str(root.parent / "opcua-test"),
                      str(extension.parent / "hd.opcua.receiver" / "hd_opcua_receiver")],
             hiddenimports=bindings, excludes=["tkinter", "PySide6.QtQml", "PySide6.QtQuick"])
exe = EXE(PYZ(a.pure), a.scripts, a.binaries, a.datas, [], name="USDA-Translator",
          icon=icon if sys.platform == "win32" else None, console=False, upx=False)
