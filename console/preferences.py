from __future__ import annotations

import json
import os
from pathlib import Path

from dotabyss_ps.release_manifest import default_data_dir

DATABASE_NAME = "local.sqlite3"
MAX_SETTINGS_BYTES = 16384


def settings_file():
    return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "DotAbyssConsole" / "settings.json"


def load_settings(path):
    try:
        if path.stat().st_size < MAX_SETTINGS_BYTES:
            value = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(value, dict):
                return value
    except (OSError, ValueError):
        pass
    return {}


def save_settings(path, origin, data_dir):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps({"origin": origin, "data_dir": str(data_dir)}, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def has_database(directory):
    return (Path(directory) / DATABASE_NAME).is_file()


def choose_data_dir(supplied, settings):
    """返回数据目录，以及改用默认目录时要告诉用户的说明。"""
    if supplied is not None:
        return Path(supplied), None
    default = default_data_dir()
    remembered = settings.get("data_dir")
    if not isinstance(remembered, str) or not remembered:
        return default, None
    remembered = Path(remembered)
    if has_database(remembered) or not has_database(default):
        return remembered, None
    return default, (f"上次使用的存档目录里没有存档数据库：\n{remembered}\n\n已改用当前项目的存档目录：\n{default}\n\n"
                     "若存档在移动硬盘等位置，请先接好，再用 start-console.ps1 -DataDirectory 指定原目录。")
