from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from dotabyss_ps.release_manifest import ReleaseManifestError, default_release, project_root

from .binary_reader import BinaryFormatError
from .export_protocol import select_protocol_literals
from .il2cpp_metadata import read_literals
from .managed_metadata import ManagedMetadata
from .pc_client import ANALYSIS_COPY, PcClient, PcClientError, file_digest


ASSEMBLIES = ("Absf.dll", "Project.dll")
API_NAMESPACES = ("Absf.Api", "Project.Api")
ENUM_NAMESPACES = (*API_NAMESPACES, "Project.Master")
OUTPUT = Path("artifacts/protocol-pc.json")


def export_pc_protocol(client: PcClient, package: str) -> dict:
    metadata = client.require(client.metadata)
    types, enums = [], {}
    for name in ASSEMBLIES:
        assembly = ManagedMetadata(client.dummy(name).read_bytes(), name)
        enums.update(assembly.enums(ENUM_NAMESPACES))
        for entry in assembly.types(API_NAMESPACES):
            if entry["base_type"] == "System.Enum":
                continue
            types.append({
                "assembly": name, "full_name": entry["full_name"], "base_type": entry["base_type"],
                "fields": [{"name": field["name"], "type": field["type"]} for field in entry["fields"] if not field.get("static")],
            })
    return {
        "schema_version": 1,
        "client": {"package": package, "version": client.application_version(), "metadata_sha256": file_digest(metadata)},
        "native_library_sha256": file_digest(client.require(client.native_library)),
        **select_protocol_literals(read_literals(metadata.read_bytes())),
        "types": types,
        "enums": dict(sorted(enums.items())),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export the Windows client's API models, enums and route literals from an analysed copy.")
    parser.add_argument("--root", type=Path)
    parser.add_argument("--client", type=Path)
    parser.add_argument("--output", type=Path)
    arguments = parser.parse_args(argv)
    try:
        root = project_root(arguments.root)
        client = PcClient(arguments.client or root / ANALYSIS_COPY)
        protocol = export_pc_protocol(client, default_release(root)["build"]["launcher_product_id"])
        output = (arguments.output or root / OUTPUT).resolve()
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(protocol, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    except (OSError, BinaryFormatError, PcClientError, ReleaseManifestError) as error:
        print(f"Protocol export failed: {error}", file=sys.stderr)
        return 1
    print(f"Exported {len(protocol['routes'])} routes, {len(protocol['types'])} types and {len(protocol['enums'])} enums "
          f"of client {protocol['client']['version']} to {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
