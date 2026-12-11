"""The staged master dataset of the default release, for tests that need real game content."""
import json

import msgpack

from dotabyss_ps.release_manifest import default_data_dir, default_schema_path


def load_verified_master():
    schema = json.loads(default_schema_path().read_text(encoding="utf-8"))
    blob = default_data_dir() / "master" / "blobs" / (schema["source_fingerprints"]["master"] + ".msgpack")
    if not blob.is_file():
        return None
    return schema, msgpack.unpackb(blob.read_bytes(), raw=False)
