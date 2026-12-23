"""Interface wording read out of the staged PC asset bundles."""
from __future__ import annotations

import re
from pathlib import Path

from novel_scripts import JAPANESE, staged_bundles

TABLE = re.compile(r"general-textdata-external_.*\.bundle$")
TIME_FORMAT = re.compile(r"'[^']+'(?:d|h|m|s)|yyyy|HH:mm|hh:mm")
TIME_PARTS = re.compile(r"yyyy|MM|dd|hh|HH|mm|ss|(?<![A-Za-z])[dhms](?![A-Za-z])")


def displayed(text: str) -> str:
    # The client formats these before showing them, so only a template with numbered slots can match.
    if not TIME_FORMAT.search(text):
        return text
    slots = iter(range(len(text)))
    return TIME_PARTS.sub(lambda _: "{" + str(next(slots)) + "}", text).replace("'", "")


def interface_texts(data_dir: Path) -> list[str]:
    result = {}
    for _, item in staged_bundles(data_dir, TABLE):
        if item.type.name == "MonoBehaviour":
            for entry in item.read_typetree().get("_texts", ()):
                if JAPANESE.search(entry["_value"]):
                    result[displayed(entry["_value"])] = None
    return list(result)
