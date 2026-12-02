"""Build and validate a reproducible installation ZIP. No HA instance required."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "custom_components" / "marketplace_sync"
NAME = "marketplace_sync.zip"
REQUIRED = {"__init__.py", "manifest.json", "config_flow.py", "services.yaml",
            "translations/en.json", "translations/hu.json", "translations/ru.json",
            "translations/uk.json", "brand/icon.png", "brand/icon@2x.png"}


def png_size(data):
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        raise ValueError("Invalid PNG")
    return struct.unpack(">II", data[16:24])


def build(output, version):
    manifest = json.loads((COMPONENT / "manifest.json").read_text())
    hacs = json.loads((ROOT / "hacs.json").read_text())
    if (manifest["version"] != version or manifest["domain"] != "marketplace_sync"
            or hacs["filename"] != NAME or hacs["zip_release"] is not True):
        raise ValueError("Release metadata mismatch")
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    target = output / NAME
    with tempfile.TemporaryDirectory() as work:
        work = Path(work)
        entries = {}
        for file in COMPONENT.rglob("*"):
            if file.is_symlink():
                raise ValueError("Symlinks not permitted")
            if file.is_file() and "__pycache__" not in file.parts and file.suffix in {".py", ".json", ".yaml", ".png"}:
                entries[file.relative_to(COMPONENT).as_posix()] = file.read_bytes()
        for filename, size in (("icon.png", 256), ("icon@2x.png", 512)):
            path = work / filename
            subprocess.run(["rsvg-convert", "--width", str(size), "--height", str(size),
                            "--output", str(path), str(ROOT / "assets" / "icon.svg")], check=True)
            data = path.read_bytes()
            if png_size(data) != (size, size):
                raise ValueError("Wrong brand image dimensions")
            entries["brand/" + filename] = data
        entries["LICENSE"] = (ROOT / "LICENSE").read_bytes()
        with ZipFile(target, "w") as archive:
            for name, data in sorted(entries.items()):
                info = ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
                info.compress_type = ZIP_DEFLATED
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                archive.writestr(info, data, compresslevel=9)
    with ZipFile(target) as archive:
        names = archive.namelist()
        if (len(names) != len(set(names)) or not REQUIRED <= set(names)
                or archive.testzip() is not None
                or any(n.startswith("/") or ".." in n.split("/") or "__pycache__" in n.split("/") for n in names)
                or json.loads(archive.read("manifest.json"))["version"] != version
                or png_size(archive.read("brand/icon.png")) != (256, 256)
                or png_size(archive.read("brand/icon@2x.png")) != (512, 512)):
            raise ValueError("Invalid release archive")
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    (output / (NAME + ".sha256")).write_text(f"{digest}  {NAME}\n", encoding="utf-8")
    print(f"{target}: {target.stat().st_size} bytes, SHA-256 {digest}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: python tools/package_release.py OUTPUT VERSION")
    build(sys.argv[1], sys.argv[2])
