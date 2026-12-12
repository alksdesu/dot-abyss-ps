"""Novel scripts read out of the staged PC asset bundles."""
from __future__ import annotations

import json
import re
from pathlib import Path

SCRIPT = re.compile(r"_novel_.*_([a-z]{3}_\d+)\.txt_[0-9a-f]{32}\.bundle$")
TEXT_COMMANDS = {"message", "l2dmessage", "dotmessage", "messageTextCenter", "messageTextUnder"}
JAPANESE = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff]")
PLAYER = "<user>"


def staged_scripts(data_dir: Path, only=None):
    import UnityPy

    assets = Path(data_dir) / "assets"
    revision = json.loads((assets / "active.json").read_text(encoding="utf-8"))["revision"]
    entries = json.loads((assets / "manifests" / (revision + ".json")).read_text(encoding="utf-8"))["entries"]
    for path, entry in sorted(entries.items()):
        match = SCRIPT.search(path)
        if not match or only is not None and match.group(1) not in only:
            continue
        for item in UnityPy.load((assets / "blobs" / entry["sha256"]).read_bytes()).objects:
            if item.type.name == "TextAsset":
                yield match.group(1), item.read().m_Script


def headings(script: str) -> list[str]:
    return [parts[1] for parts in (line.split(",") for line in script.lstrip("\ufeff").splitlines())
            if parts[0].strip() == "title" and len(parts) > 1 and JAPANESE.search(parts[1])]


def spoken(script: str) -> dict[str, str]:
    lines = {}
    for line in script.lstrip("\ufeff").splitlines():
        parts = line.split(",")
        if parts[0].strip() in TEXT_COMMANDS and len(parts) > 2 and JAPANESE.search(parts[2]):
            lines.setdefault(parts[2], parts[1])
    return lines
