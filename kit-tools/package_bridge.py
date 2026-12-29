"""Build independent Kit extension ZIPs from the shared Windows sources."""
import argparse
from pathlib import Path
import tomllib
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
EXTS = ROOT / "exts"
RX = EXTS / "hd.opcua.receiver"
TR = EXTS / "hd.usda.translator"
SOURCES = {
    ROOT / "bridge": "bridge_engine live_session clock_sync project subscription_info mapping_diff",
    RX / "hd_opcua_receiver": "display_format receiver tag_catalog tag_files tag_schema",
    TR / "hd_usda_translator": "mapping measurements telemetry",
    ROOT / "translator": "workbook",
    ROOT / "opcua-test": "connection_diagnostics",
}


def package(name, out):
    ext = EXTS / name
    version = tomllib.loads((ext / "config/extension.toml").read_text(encoding="utf-8"))["package"]["version"]
    target = out / f"{name}-{version}.zip"
    prefix = f"exts/{name}/"
    with ZipFile(target, "w", compression=ZIP_DEFLATED) as z:
        for p in sorted(ext.rglob("*")):
            if not p.is_file() or p.suffix not in (".py", ".md", ".toml"):
                continue
            rel = p.relative_to(ext).as_posix()
            if p.suffix == ".py":
                compile(p.read_bytes(), str(p), "exec")
            if rel == "config/extension.toml":
                z.writestr(prefix + rel, p.read_text(encoding="utf-8").replace("../hd.opcua.receiver/data/", "data/"))
            else:
                z.write(p, prefix + rel)
        if name == "hd.opcua.bridge":
            for base, files in SOURCES.items():
                for mod in files.split():
                    z.write(base / (mod + ".py"), prefix + "hd_opcua_bridge/core/" + mod + ".py")
            z.write(TR / "data/tags.json", prefix + "hd_opcua_bridge/data/tags.json")
            for file in ("hangul.txt", "NotoSansCJK-Regular.ttc", "FONT-LICENSE.txt"):
                z.write(RX / "data" / file, prefix + "data/" + file)
            for abi in ("windows", "linux"):
                for suffix in (".zip", ".zip.sha256"):
                    file = f"{abi}-x86_64-cp312{suffix}"
                    z.write(RX / "bundles" / file, prefix + "bundles/" + file)
            for file in ("LGPL-3.0.txt", "GPL-3.0.txt"):
                z.write(RX / "licenses" / file, prefix + "licenses/" + file)
            notice = (RX / "licenses/asyncua-NOTICE.txt").read_text(encoding="utf-8")
            z.writestr(prefix + "licenses/asyncua-NOTICE.txt", notice.replace("hd.opcua.receiver", name))
    print(target, target.stat().st_size)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "dist/kit-bridge")
    parser.add_argument("--with-example", action="store_true", help="Also package the separate development viewport")
    args = parser.parse_args()
    dest = args.out
    dest.mkdir(exist_ok=True, parents=True)
    package("hd.opcua.bridge", dest)
    if args.with_example:
        package("hd.opcua.bridge.example", dest)
