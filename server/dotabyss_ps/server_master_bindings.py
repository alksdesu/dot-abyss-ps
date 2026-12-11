from __future__ import annotations

from .masterdata import INTEGER_RANGES, MasterDataError
from .release_manifest import load_manifest

SERVER_TABLES = load_manifest()["server_master_bindings"]


def matches(kind, value):
    if kind == "string":
        return value is None or isinstance(value, str)
    bounds = INTEGER_RANGES.get(kind)
    return bounds is not None and type(value) is int and bounds[0] <= value <= bounds[1]


def bound_fields(name, values):
    binding = SERVER_TABLES.get(name)
    if binding is None or not isinstance(values, list):
        raise MasterDataError("Server-only master binding requires review: " + name)
    fields = binding["fields"]
    for row in values:
        if not isinstance(row, list) or len(row) != len(fields):
            raise MasterDataError("Server-only master row does not match its reviewed layout: " + name)
        for field, value in zip(fields, row):
            if not matches(field["type"], value):
                raise MasterDataError("Server-only master field does not match its reviewed type: " + name + "." + field["name"])
    return [field["name"] for field in fields]
