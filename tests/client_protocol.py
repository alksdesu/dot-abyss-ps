"""The exported API models of the default release's client, for tests that compare generated payloads with them."""
import json
from functools import cache

from dotabyss_ps.release_manifest import project_root


@cache
def pc_protocol():
    return json.loads((project_root() / "artifacts/protocol-pc.json").read_text(encoding="utf-8"))


@cache
def pc_models():
    return {model["full_name"]: model for model in pc_protocol()["types"]}


def field_types(name):
    return {field["name"]: field["type"] for field in pc_models()[name]["fields"]}


def field_names(name):
    return set(field_types(name))
