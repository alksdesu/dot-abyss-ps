from __future__ import annotations

import os
import subprocess
from pathlib import Path

from .client import ConsoleError, service_origin
from .host_runtime import ensure_host
from .preferences import choose_data_dir, load_settings, save_settings, settings_file


def edge_path() -> Path:
    candidates = [Path(os.environ.get(name, "")) / "Microsoft" / "Edge" / "Application" / "msedge.exe" for name in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA")]
    for path in candidates:
        if path.is_file():
            return path
    raise ConsoleError("找不到 Microsoft Edge。请安装 Edge，或用 --classic 启动备用界面。")


def launch(origin: str | None, data_dir: Path | None, *, demo=False, notify=None):
    settings_path = settings_file()
    settings = load_settings(settings_path)
    origin = service_origin(origin or settings.get("origin", "http://127.0.0.1:18083"))
    executable = edge_path()
    if demo:
        url = (Path(__file__).resolve().parent / "host_web" / "index.html").as_uri() + "?demo=1"
    else:
        directory, notice = choose_data_dir(data_dir, settings)
        if notice and notify:
            notify(notice)
        host = ensure_host(origin, directory)
        url = host["url"]
        save_settings(settings_path, origin, directory.resolve())
    subprocess.Popen([str(executable), "--app=" + url, "--window-size=1440,960", "--no-first-run", "--user-data-dir=" + str(settings_path.parent / "Edge")], close_fds=True)
