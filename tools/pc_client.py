from __future__ import annotations

import hashlib
import re
import struct
from pathlib import Path


# Matches the default ClientDir of the plugin project, so both read the same analysed copy.
ANALYSIS_COPY = Path("../dotabyss_pc/toolchain/runtime")
VERSION = re.compile(rb"(?s)(.{4})(\d{1,4}(?:\.\d{1,4}){2})(?![\d.])")


class PcClientError(ValueError):
    pass


def file_digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def application_version(settings: bytes) -> str:
    found = {match.group(2).decode() for match in VERSION.finditer(settings)
             if struct.unpack("<I", match.group(1))[0] == len(match.group(2))}
    if len(found) != 1:
        raise PcClientError("Player settings must hold exactly one application version, found " + (", ".join(sorted(found)) or "none"))
    return found.pop()


class PcClient:
    def __init__(self, root: Path) -> None:
        self.root = Path(root).resolve()
        if not self.root.is_dir():
            raise PcClientError(f"Client directory does not exist: {self.root}")
        data = sorted(path for path in self.root.iterdir() if path.is_dir() and path.name.endswith("_Data"))
        if len(data) != 1:
            raise PcClientError(f"Expected exactly one Unity data directory in {self.root}")
        self.data = data[0]
        self.metadata = self.data / "il2cpp_data/Metadata/global-metadata.dat"
        self.settings = self.data / "globalgamemanagers"
        self.native_library = self.root / "GameAssembly.dll"

    def require(self, path: Path) -> Path:
        if not path.is_file():
            raise PcClientError(f"Required client file does not exist: {path}")
        return path

    def dummy(self, name: str) -> Path:
        path = self.root / "BepInEx/dummy" / name
        if not path.is_file():
            raise PcClientError(f"{path} is missing; generate the dummy assemblies in this copy first")
        return path

    def application_version(self) -> str:
        return application_version(self.require(self.settings).read_bytes())
