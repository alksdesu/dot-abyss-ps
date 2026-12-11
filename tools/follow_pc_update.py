from __future__ import annotations

import argparse
import copy
import hashlib
import json
import sys
from pathlib import Path

import msgpack

from dotabyss_ps.masterdata import MAX_PAYLOAD_BYTES, canonical_json
from dotabyss_ps.release_manifest import MANIFEST_PATH, ReleaseManifestError, default_data_dir, legacy_release, project_root, release_client
from dotabyss_ps.server_master_bindings import matches

from .binary_reader import BinaryFormatError
from .export_pc_protocol import OUTPUT as PROTOCOL_PATH, export_pc_protocol
from .pc_client import ANALYSIS_COPY, PcClient, PcClientError, file_digest
from .pc_master_schema import export_tables, unknown_table_evidence
from .pc_release import apply_settings, content_seeds, fingerprints, locate_entry, locate_settings


def encoded(document: dict, indent: int) -> bytes:
    return (json.dumps(document, ensure_ascii=False, indent=indent) + "\n").encode("utf-8")


def review_bindings(bindings: dict, tables: dict, data: dict, accept: bool) -> list[str]:
    notes = []
    for name in list(bindings):
        binding = bindings[name]
        rows = data.get(name)
        if name in tables or rows is None:
            notes.append(f"{name}: {'now read by the client' if name in tables else 'gone from the master'}, so its binding is obsolete")
            if accept:
                del bindings[name]
            continue
        fields = binding["fields"]
        if not isinstance(rows, list) or any(not isinstance(row, list) or len(row) != len(fields)
                                             or not all(matches(field["type"], value) for field, value in zip(fields, row)) for row in rows):
            notes.append(f"{name}: rows no longer match the reviewed layout")
            continue
        digest = hashlib.sha256(canonical_json(rows)).hexdigest()
        if digest != binding["reviewed_sha256"]:
            notes.append(f"{name}: content changed, {len(rows)} rows now")
            if accept:
                binding["reviewed_sha256"] = digest
    return notes


def read_master(path: Path) -> dict:
    if path.stat().st_size > MAX_PAYLOAD_BYTES:
        raise PcClientError(f"{path.name} exceeds the master size the server accepts")
    return msgpack.unpackb(path.read_bytes(), raw=False, strict_map_key=True, max_bin_len=MAX_PAYLOAD_BYTES, max_ext_len=0)


def content_changes(before: dict, after: dict) -> list[str]:
    notes = [f"+ {name}: {len(after[name])} rows" for name in sorted(set(after) - set(before))]
    notes.extend(f"- {name}" for name in sorted(set(before) - set(after)))
    notes.extend(f"~ {name}: {len(before[name])} -> {len(after[name])} rows"
                 for name in sorted(set(before) & set(after)) if len(before[name]) != len(after[name]))
    return notes


def protocol_changes(before: dict | None, after: dict) -> list[str]:
    if before is None:
        return ["no earlier protocol export to compare with"]
    notes = []
    for label, old, new in (("route", set(before["routes"]), set(after["routes"])),
                            ("type", {item["full_name"] for item in before["types"]}, {item["full_name"] for item in after["types"]})):
        notes.extend(f"+ {label} {name}" for name in sorted(new - old))
        notes.extend(f"- {label} {name}" for name in sorted(old - new))
    earlier = {item["full_name"]: [field["name"] for field in item["fields"]] for item in before["types"]}
    for item in after["types"]:
        fields = [field["name"] for field in item["fields"]]
        known = earlier.get(item["full_name"])
        if known is not None and known != fields:
            notes.append(f"~ type {item['full_name']}: +{[name for name in fields if name not in known]} -{[name for name in known if name not in fields]}")
    for name, values in after["enums"].items():
        known = before["enums"].get(name)
        if known is not None and known != values:
            notes.append(f"~ enum {name}: +{ {key: value for key, value in values.items() if known.get(key) != value} } -{[key for key in known if key not in values]}")
    return notes


def table_changes(before: dict, after: dict) -> list[str]:
    notes = [f"+ table {name}" for name in after if name not in before] + [f"- table {name}" for name in before if name not in after]
    for name, columns in after.items():
        if name in before and before[name] != columns:
            known = [(column["name"], column["type"]) for column in before[name]]
            current = [(column["name"], column["type"]) for column in columns]
            notes.append(f"~ table {name}: +{[column for column in current if column not in known]} -{[column for column in known if column not in current]}")
    return notes


def follow(root: Path, game: Path, profile: Path, analysis: Path, *, accept_bindings: bool = False, write: bool = True) -> dict:
    manifest = json.loads((root / MANIFEST_PATH).read_text(encoding="utf-8"))
    previous_id = manifest["default_release"]
    entry = copy.deepcopy(manifest["releases"][previous_id])
    build, content, paths = entry["build"], entry["content"], entry["paths"]
    previous_client = release_client(entry)
    recorded = build["source_fingerprints"]
    previous_schema_path = root / build["schema"]["path"]
    previous_projection = root / paths["legacy_projection"]
    previous_schema = json.loads(previous_schema_path.read_text(encoding="utf-8"))

    installed = PcClient(game)
    source = fingerprints(installed)
    lost = [name for name in recorded if name not in source]
    if lost:
        raise PcClientError("The installed client lacks files of the recorded build: " + ", ".join(lost))
    metadata = source[installed.metadata.relative_to(installed.root).as_posix()]
    native = source[installed.native_library.relative_to(installed.root).as_posix()]
    client = {"package": build["launcher_product_id"], "version": installed.application_version(), "metadata_sha256": metadata}
    renewed = client != previous_client
    analysed = PcClient(analysis)
    if file_digest(analysed.require(analysed.metadata)) != metadata or file_digest(analysed.require(analysed.native_library)) != native:
        raise PcClientError(f"{analysed.root} holds another client build; copy the installed client over it and regenerate its dummy assemblies")

    settings = build["settings"]
    payload = (installed.root / settings["path"]).read_bytes()
    if source[settings["path"]] != settings["sha256"]:
        settings = {**locate_settings(payload, settings), "sha256": source[settings["path"]]}
    identity = build["identity"]
    prepared = {**source, settings["path"]: hashlib.sha256(apply_settings(payload, settings)).hexdigest(),
                build["app_info"]: hashlib.sha256(f"{identity['company']}\n{identity['product']}\n".encode("utf-8")).hexdigest()}
    proxy = build["proxy"]
    if proxy["unity_player_sha256"] != source["UnityPlayer.dll"]:
        proxy = {**proxy, "unity_player_sha256": source["UnityPlayer.dll"],
                 "entry_rva": locate_entry(installed.root / "UnityPlayer.dll", bytes.fromhex(proxy["entry_hex"]))}
    seeds, catalog_hash, master = content_seeds(profile, content["profile_seeds"])

    tables = export_tables(analysed)
    evidence = previous_schema["compatibility"]["unknown_table_evidence"]
    if renewed:
        evidence = {**unknown_table_evidence(analysed), "client_metadata_sha256": metadata, "native_library_sha256": native}
    schema = {**previous_schema, "client": client, "native_library_sha256": native,
              "field_order_source": previous_schema["field_order_source"].replace(previous_client["version"], client["version"]),
              "source_fingerprints": {"metadata": metadata, "native_library": native, "master": seeds[-1]["sha256"]}, "tables": tables,
              "compatibility": {**previous_schema["compatibility"], "unknown_table_evidence": evidence}}

    release = f"pc-{client['version']}-{metadata[:8]}"
    schema_relative = f"artifacts/master-schema-pc-{client['version']}.json"
    build.update(release=release, application_version=client["version"], source_fingerprints=source, settings=settings,
                 prepared_fingerprints=prepared, proxy=proxy,
                 schema={"path": schema_relative, "sha256": hashlib.sha256(canonical_json(schema)).hexdigest()})
    content.update(profile_seeds=seeds, catalog_version_hash=catalog_hash)
    paths.update(local_release=f"pc/releases/pc-{client['version']}.json", legacy_projection=f"pc/releases/pc-{client['version']}.example.json")
    manifest["releases"] = {release if key == previous_id else key: entry if key == previous_id else value
                            for key, value in manifest["releases"].items()}
    manifest["default_release"] = release
    if renewed and previous_client not in manifest["supported_clients"]:
        manifest["supported_clients"].append(previous_client)
    data = read_master(master)
    bindings = review_bindings(manifest["server_master_bindings"], tables, data, accept_bindings)
    staged = default_data_dir(root) / "master/blobs" / (previous_schema["source_fingerprints"]["master"] + ".msgpack")

    protocol_path = root / PROTOCOL_PATH
    protocol = export_pc_protocol(analysed, client["package"])
    outputs = {root / MANIFEST_PATH: encoded(manifest, 2), root / schema_relative: encoded(schema, 2),
               root / paths["legacy_projection"]: encoded(legacy_release(entry), 2), protocol_path: encoded(protocol, 1)}
    stale = [path for path in outputs if not path.is_file() or path.read_bytes().replace(b"\r\n", b"\n") != outputs[path]]
    superseded = [path for path in (previous_schema_path, previous_projection) if path not in outputs and path.is_file()]
    report = {
        "release": release, "previous_release": previous_id, "client_changed": renewed,
        "client_files": [f"{'~' if name in recorded else '+'} {name}" for name in source if recorded.get(name) != source[name]],
        "tables": table_changes(previous_schema["tables"], tables),
        "protocol": protocol_changes(json.loads(protocol_path.read_text(encoding="utf-8")) if protocol_path.is_file() else None, protocol),
        "content": content_changes(read_master(staged), data) if staged.is_file() else ["the previous master is not staged here to compare with"],
        "server_side_bindings": bindings,
        "unbound_server_side_tables": sorted(set(data) - set(tables) - set(manifest["server_master_bindings"])),
        "files": [path.relative_to(root).as_posix() for path in stale] + ["- " + path.relative_to(root).as_posix() for path in superseded],
    }
    if write:
        for path in stale:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(outputs[path])
        for path in superseded:
            path.unlink()
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bind the repository to the installed Windows client and its cached content.")
    parser.add_argument("--game", type=Path, required=True, help="untouched client installation")
    parser.add_argument("--profile", type=Path, required=True, help="the client's LocalLow folder holding its catalog and master cache")
    parser.add_argument("--client", type=Path, help="analysed copy with dummy assemblies")
    parser.add_argument("--root", type=Path)
    parser.add_argument("--accept-bindings", action="store_true", help="record reviewed server-side tables as they are now")
    parser.add_argument("--check", action="store_true", help="report without writing")
    arguments = parser.parse_args(argv)
    try:
        root = project_root(arguments.root)
        report = follow(root, arguments.game, arguments.profile, arguments.client or root / ANALYSIS_COPY,
                        accept_bindings=arguments.accept_bindings, write=not arguments.check)
    except (OSError, ValueError, KeyError, BinaryFormatError, PcClientError, ReleaseManifestError, msgpack.UnpackException) as error:
        print(f"Update failed: {error}", file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 1 if arguments.check and report["files"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
