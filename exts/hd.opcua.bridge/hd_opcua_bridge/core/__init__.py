"""One implementation, two layouts. The release ZIP collects the modules here."""
from pathlib import Path

_here = Path(__file__).resolve().parent
if not (_here / "live_session.py").is_file():
    root = _here.parents[3]
    for folder in (root / "bridge", root / "translator",
                   root / "exts/hd.opcua.receiver/hd_opcua_receiver",
                   root / "exts/hd.usda.translator/hd_usda_translator", root / "opcua-test"):
        if not folder.is_dir():
            raise ImportError(f"Bridge source missing: {folder}. Install the complete Bridge archive.")
        __path__.append(str(folder))
