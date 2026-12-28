from pathlib import Path
import os
import sys
from PyInstaller.utils.hooks import collect_data_files, copy_metadata, get_package_paths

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
assets = [(str(root / "fonts"), "fonts"), (str(root / "data.json"), ".")]
icon = str(root / "icons" / "opcua-receiver.ico")
assets.append((icon, "icons"))
assets.append((str(ext / "data" / "tags.json"), "data"))
assets += collect_data_files("asyncua") + copy_metadata("asyncua")
assets += collect_data_files("pxr", includes=["pluginfo/plugInfo.json", "pluginfo/ar/**/*", "pluginfo/sdf/**/*"])
assets += copy_metadata("usd-core")
# OpenUSD imports its compiled bindings at runtime.
bindings = ["pxr." + name + "._" + name.lower() for name in ("Ar", "Gf", "Plug", "Sdf", "Tf", "Trace", "Ts", "Vt", "Work")]
pxr = Path(get_package_paths("pxr")[1])
if sys.platform == "win32":
    usd_libs = [(str(pxr / name), "pxr") for name in ("usd_ms.dll", "tbb.dll")]
else:
    usd_libs = [(str(p), "usd_core.libs") for p in (pxr.parent / "usd_core.libs").glob("*.so*")]
shared = root.parent / "exts" / "hd.opcua.receiver" / "hd_opcua_receiver"
a = Analysis([str(bridge / "main.py")], datas=assets, binaries=usd_libs,
             pathex=[str(root), str(shared), str(ext), str(root.parent / "translator"), str(bridge)], hiddenimports=bindings,
             # The separate Receiver can drive a live Excel window via COM.
             # Bridge only reads and writes xlsx files with openpyxl.
             excludes=["tkinter", "PySide6.QtQml", "PySide6.QtQuick",
                       "win32com", "pythoncom", "win32ui", "pywin"])
if sys.platform == "win32":
    # Keep USD's own DLL directory. Dependency scanning may collect the
    # exact same files a second time at the top level of the bundle.
    sources = {Path(dest): src for dest, src, _ in a.binaries}
    omit = {Path("PySide6/opengl32sw.dll")}  # QWidget raster UI, no OpenGL views
    for name in ("usd_ms.dll", "tbb.dll"):
        if Path(name) in sources and sources[Path(name)] == sources.get(Path("pxr") / name):
            omit.add(Path(name))
    a.binaries = [item for item in a.binaries if Path(item[0]) not in omit]
exe = EXE(PYZ(a.pure), a.scripts, a.binaries, a.datas, [],
          name="OPCUA-Data-Bridge", icon=icon if sys.platform == "win32" else None,
          console=False, upx=False)
