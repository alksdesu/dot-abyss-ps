from __future__ import annotations

import struct
from pathlib import Path

from .native_methods import NativeLibrary
from .pc_client import PcClient, PcClientError, file_digest


def _order(name: str):
    parts = name.split("/")
    return len(parts), [part.lower() for part in parts]


def fingerprints(client: PcClient) -> dict[str, str]:
    names = sorted((path.relative_to(client.root).as_posix() for path in client.root.rglob("*")
                    if path.is_file() and "Caches" not in path.relative_to(client.root).parts), key=_order)
    return {name: file_digest(client.root / name) for name in names}


def player_settings(payload: bytes) -> tuple[int, int, dict]:
    try:
        import UnityPy
    except ImportError as error:
        raise PcClientError("Install the analysis extra to locate the player settings of a new client build") from error
    for item in UnityPy.load(payload).objects:
        if item.type.name == "PlayerSettings":
            return item.byte_start, item.byte_size, item.read_typetree(check_read=False)
    raise PcClientError("The settings asset holds no player settings")


def _reads_as(payload: bytes, expected: dict) -> bool:
    try:
        return player_settings(payload)[2] == expected
    # A misplaced write can derail the parser in any way; such an offset is simply not the field.
    except Exception:
        return False


def locate_settings(payload: bytes, settings: dict) -> dict:
    start, size, tree = player_settings(payload)
    body = payload[start:start + size]
    strings, integers = [], []
    for change in settings["string_changes"]:
        before, after = (change[name].encode("utf-8") for name in ("before", "after"))
        needle = struct.pack("<I", len(before)) + before
        if tree.get(change["field"]) != change["before"] or body.count(needle) != 1 or len(before) != len(after):
            raise PcClientError(f"Player settings no longer hold {change['field']} as recorded")
        strings.append({**change, "offset": start + body.index(needle)})
    for change in settings["integer_changes"]:
        before = struct.pack("<I", change["before"])
        found = []
        for offset in range(start, start + size - 3, 4):
            if payload[offset:offset + 4] == before:
                patched = payload[:offset] + struct.pack("<I", change["after"]) + payload[offset + 4:]
                if _reads_as(patched, {**tree, change["field"]: change["after"]}):
                    found.append(offset)
        if tree.get(change["field"]) != change["before"] or len(found) != 1:
            raise PcClientError(f"Player settings field {change['field']} could not be located")
        integers.append({**change, "offset": found[0]})
    return {**settings, "string_changes": strings, "integer_changes": integers}


def apply_settings(payload: bytes, settings: dict) -> bytes:
    patched = bytearray(payload)
    for change in settings["string_changes"]:
        after = change["after"].encode("utf-8")
        patched[change["offset"] + 4:change["offset"] + 4 + len(after)] = after
    for change in settings["integer_changes"]:
        struct.pack_into("<I", patched, change["offset"], change["after"])
    return bytes(patched)


def locate_entry(path: Path, signature: bytes) -> int:
    library = NativeLibrary(path)
    position = library.data.find(signature)
    if position < 0 or library.data.find(signature, position + 1) >= 0:
        raise PcClientError(f"{path.name} does not hold the proxied entry exactly once")
    return library.rva(position)


def _single(folder: Path, pattern: str) -> Path:
    found = sorted(folder.glob(pattern)) if folder.is_dir() else []
    if len(found) != 1:
        raise PcClientError(f"Expected exactly one {pattern} in {folder}")
    return found[0]


def _newest(folder: Path, pattern: str) -> Path:
    found = sorted(folder.glob(pattern), key=lambda path: path.stat().st_mtime_ns) if folder.is_dir() else []
    if not found:
        raise PcClientError(f"Expected a {pattern} in {folder}")
    return found[-1]


def content_seeds(profile: Path, previous: list[dict]) -> tuple[list[dict], str, Path]:
    # The client keeps the catalogs of earlier versions next to the current one.
    catalog = _newest(profile / "com.unity.addressables", "*.bin")
    master = _single(profile / "DownloadCache", "*.dat")
    placeholder = previous[0]["source"].removesuffix(previous[0]["relative"].replace("/", "\\"))
    seeds = []
    for path in (catalog, catalog.with_suffix(".hash"), master):
        parts = path.relative_to(profile).parts
        seeds.append({"source": placeholder + "\\".join(parts), "relative": "/".join(parts), "sha256": file_digest(path)})
    return seeds, catalog.with_suffix(".hash").read_text(encoding="ascii").strip(), master
