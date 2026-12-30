"""Build the OPC UA Data Bridge Kit extension from the shared Windows sources."""
import argparse
import hashlib
import subprocess
import sys
import tempfile
from pathlib import Path
import tomllib
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
EXTS = ROOT / "exts"
EXT = EXTS / "opcua.bridge"
SHARED = ROOT / "shared"
SOURCES = {
    ROOT / "bridge": "bridge_engine live_session clock_sync project subscription_info mapping_diff source_rules",
    SHARED / "opcua_receiver": "display_format receiver tag_catalog tag_files tag_schema",
    SHARED / "usda_translator": "mapping measurements telemetry",
    ROOT / "translator": "workbook",
    ROOT / "opcua-test": "connection_diagnostics",
}


def build_bundle(platform, sources):
    target = EXT / "bundles" / f"{platform}-cp312.zip"
    with tempfile.TemporaryDirectory() as tmp:
        args = [sys.executable, "-m", "pip", "install", "--no-compile", "--only-binary=:all:",
                "--target", tmp, "-r", str(ROOT / "kit-tools" / "requirements-kit.txt")]
        if platform == "windows-x86_64":
            args += ["--platform", "win_amd64", "--python-version", "3.12", "pywin32==311"]
        if sources:
            args += ["--no-index", "--find-links", sources]
        subprocess.run(args, check=True)
        with ZipFile(target, "w", compression=ZIP_DEFLATED) as output:
            for path in sorted(Path(tmp).rglob("*")):
                rel = path.relative_to(tmp)
                if path.is_file() and rel.parts[0] not in ("bin", "Scripts") and "__pycache__" not in rel.parts and path.suffix != ".pyc":
                    output.write(path, rel)
    with target.open("rb") as stream:
        target.with_suffix(".zip.sha256").write_text(hashlib.file_digest(stream, "sha256").hexdigest() + "\n")


def package(out):
    for platform in ("linux", "windows"):
        bundle = EXT / "bundles" / f"{platform}-x86_64-cp312.zip"
        with bundle.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != bundle.with_suffix(".zip.sha256").read_text().strip():
                raise ValueError(f"Checksum mismatch: {bundle.name}")
    ext = EXT
    name = ext.name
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
                z.writestr(prefix + rel, p.read_text(encoding="utf-8").replace("../../opcua-test/fonts/", "data/"))
            else:
                z.write(p, prefix + rel)
        for base, files in SOURCES.items():
            for mod in files.split():
                z.write(base / (mod + ".py"), prefix + "opcua_bridge/core/" + mod + ".py")
        z.write(SHARED / "data/tags.json", prefix + "opcua_bridge/data/tags.json")
        z.write(ext / "data/hangul.txt", prefix + "data/hangul.txt")
        fonts = ROOT / "opcua-test/fonts"
        z.write(fonts / "NotoSansCJK-Regular.ttc", prefix + "data/NotoSansCJK-Regular.ttc")
        z.write(fonts / "LICENSE.txt", prefix + "data/FONT-LICENSE.txt")
        for abi in ("windows", "linux"):
            for suffix in (".zip", ".zip.sha256"):
                file = f"{abi}-x86_64-cp312{suffix}"
                z.write(ext / "bundles" / file, prefix + "bundles/" + file)
        for file in ("LGPL-3.0.txt", "GPL-3.0.txt"):
            z.write(ROOT / "licenses" / file, prefix + "licenses/" + file)
        z.write(ROOT / "licenses/kit-asyncua-NOTICE.txt", prefix + "licenses/asyncua-NOTICE.txt")
    print(target, target.stat().st_size)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "dist/kit-bridge")
    parser.add_argument("--rebuild-bundles", action="store_true")
    parser.add_argument("--wheelhouse", help="Local directory of replacement dependency wheels")
    args = parser.parse_args()
    if args.rebuild_bundles:
        if sys.version_info[:2] != (3, 12) or sys.platform != "linux":
            parser.error("Rebuild the Linux and Windows bundles on x86-64 Linux with Python 3.12.")
        for platform in ("windows-x86_64", "linux-x86_64"):
            build_bundle(platform, args.wheelhouse)
    args.out.mkdir(exist_ok=True, parents=True)
    package(args.out)
