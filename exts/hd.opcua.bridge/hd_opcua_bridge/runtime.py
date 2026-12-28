"""Use local dependencies from the receiver distribution without starting its UI."""
import hashlib
import platform
import site
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile


def prepare(cache):
    ext = Path(__file__).resolve().parents[1]
    bundles = ext / "bundles"
    if not bundles.is_dir():
        bundles = ext.parent / "hd.opcua.receiver/bundles"
    name = {"Windows": "windows", "Linux": "linux"}.get(platform.system())
    abi = f"cp{sys.version_info.major}{sys.version_info.minor}"
    path = bundles / f"{name}-x86_64-{abi}.zip"
    if platform.machine().lower() not in {"x86_64", "amd64"} or not path.is_file():
        raise RuntimeError(f"Bridge requires Kit with Python 3.12 on Windows/Linux x86-64. Found {abi}.")
    digest = path.with_suffix(".zip.sha256").read_text(encoding="ascii").strip()
    cache = Path(cache)
    target = cache / digest
    if not target.is_dir():
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise RuntimeError(f"Bridge bundle checksum mismatch: {path.name}")
        cache.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=cache) as tmp:
            extract = Path(tmp) / "modules"
            with ZipFile(path) as z:
                z.extractall(extract)
            try:
                extract.rename(target)
            except OSError:
                if not target.is_dir():
                    raise
    if str(target) not in sys.path:
        site.addsitedir(str(target))
