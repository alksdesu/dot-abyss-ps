import json

import pytest

from console import preferences, web_launcher


@pytest.fixture
def folders(tmp_path, monkeypatch):
    default, remembered = tmp_path / "project" / "data-pc", tmp_path / "moved" / "data-pc"
    default.mkdir(parents=True)
    monkeypatch.setattr(preferences, "default_data_dir", lambda: default)
    return default, remembered


def database(directory):
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "local.sqlite3").write_bytes(b"test only")


def test_stale_directory_falls_back_to_the_project_saves_with_a_notice(folders):
    default, remembered = folders
    database(default)
    chosen, notice = preferences.choose_data_dir(None, {"data_dir": str(remembered)})
    assert chosen == default
    assert str(remembered) in notice and str(default) in notice


def test_remembered_directory_with_saves_is_kept(folders):
    default, remembered = folders
    database(default)
    database(remembered)
    assert preferences.choose_data_dir(None, {"data_dir": str(remembered)}) == (remembered, None)


def test_remembered_directory_is_kept_while_the_project_has_no_saves(folders):
    _, remembered = folders
    assert preferences.choose_data_dir(None, {"data_dir": str(remembered)}) == (remembered, None)


def test_supplied_directory_is_never_replaced(folders):
    default, remembered = folders
    database(default)
    assert preferences.choose_data_dir(remembered, {}) == (remembered, None)


@pytest.mark.parametrize("value", [None, "", 5, []])
def test_unusable_record_means_the_default_directory(folders, value):
    assert preferences.choose_data_dir(None, {"data_dir": value}) == (folders[0], None)


def test_launcher_reports_the_switch_and_remembers_the_working_directory(folders, tmp_path, monkeypatch):
    default, remembered = folders
    database(default)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    path = preferences.settings_file()
    preferences.save_settings(path, "http://127.0.0.1:18083", remembered)
    hosts, notices = [], []
    monkeypatch.setattr(web_launcher, "edge_path", lambda: "msedge.exe")
    monkeypatch.setattr(web_launcher, "ensure_host", lambda origin, data: hosts.append(data) or {"url": "http://127.0.0.1:19000/"})
    monkeypatch.setattr(web_launcher.subprocess, "Popen", lambda *args, **kwargs: None)
    web_launcher.launch(None, None, notify=notices.append)
    web_launcher.launch(None, None, notify=notices.append)
    assert hosts == [default, default] and len(notices) == 1
    assert json.loads(path.read_text(encoding="utf-8"))["data_dir"] == str(default)
