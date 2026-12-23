import hashlib
import json
import os
import struct
from pathlib import PureWindowsPath

import pytest

from client_protocol import pc_protocol
from dotabyss_ps.masterdata import canonical_json
from dotabyss_ps.release_manifest import default_client, default_schema_path, project_root
from tools.export_pc_protocol import export_pc_protocol
from tools.follow_pc_update import content_changes, protocol_changes, review_bindings, table_changes
from tools.native_methods import named_strings
from tools.pc_client import ANALYSIS_COPY, PcClient, PcClientError, application_version, file_digest
from tools.pc_master_schema import export_tables
from tools.pc_release import apply_settings, content_seeds


def prefixed(text):
    raw = text.encode("utf-8")
    return struct.pack("<I", len(raw)) + raw + b"\0" * (-len(raw) % 4)


def analysed_client():
    root = project_root() / ANALYSIS_COPY
    if not (root / "BepInEx/dummy/Project.dll").is_file():
        pytest.skip("The analysed client copy is not available on this machine")
    client = PcClient(root)
    if file_digest(client.metadata) != default_client()["metadata_sha256"]:
        pytest.skip("The analysed client copy holds another build")
    return client


def test_application_version_is_the_only_length_prefixed_version_text():
    assert application_version(b"2022.3.62f1\0" + prefixed("EXNOA LLC.") + prefixed("1.19.1") + b"\0" * 8) == "1.19.1"
    assert application_version(prefixed("1.20.10") + prefixed("1.20.10")) == "1.20.10"
    for payload in (b"1.19.1", prefixed("1.19.1") + prefixed("1.19.2"), prefixed("1.19.1.5")):
        with pytest.raises(PcClientError, match="exactly one application version"):
            application_version(payload)


def test_client_copy_needs_one_data_directory_and_generated_assemblies(tmp_path):
    with pytest.raises(PcClientError, match="exactly one Unity data directory"):
        PcClient(tmp_path)
    (tmp_path / "Game_Data").mkdir()
    client = PcClient(tmp_path)
    assert client.metadata == tmp_path / "Game_Data/il2cpp_data/Metadata/global-metadata.dat"
    with pytest.raises(PcClientError, match="generate the dummy assemblies"):
        client.dummy("Project.dll")
    (tmp_path / "Other_Data").mkdir()
    with pytest.raises(PcClientError, match="exactly one Unity data directory"):
        PcClient(tmp_path)


def test_address_attribute_arguments_are_read_by_name():
    blob = b"\x01\x00\x02\x00" + b"\x54\x0e\x03RVA\x040x1f" + b"\x53\x0e\x06Offset\x030xa"
    assert named_strings(blob) == {"RVA": "0x1f", "Offset": "0xa"}
    assert named_strings(b"\x01\x00\x00\x00") == named_strings(b"") == {}


def test_settings_changes_replace_exactly_the_recorded_fields():
    payload = b"\xff" * 4 + prefixed("EXNOA LLC.") + struct.pack("<I", 0) + b"\xee" * 4
    settings = {"string_changes": [{"field": "companyName", "offset": 4, "before": "EXNOA LLC.", "after": "LocalGames"}],
                "integer_changes": [{"field": "insecureHttpOption", "offset": 20, "before": 0, "after": 2}]}
    assert apply_settings(payload, settings) == b"\xff" * 4 + prefixed("LocalGames") + struct.pack("<I", 2) + b"\xee" * 4


def test_content_seeds_follow_the_cached_catalog_and_master(tmp_path):
    for relative, text in (("com.unity.addressables/42.bin", "catalog"), ("com.unity.addressables/42.hash", "abc123\n"),
                           ("DownloadCache/feed.dat", "master")):
        (tmp_path / relative).parent.mkdir(exist_ok=True)
        (tmp_path / relative).write_text(text, encoding="ascii")
    previous = [{"source": "C:\\Users\\YourName\\Game\\com.unity.addressables\\1.bin", "relative": "com.unity.addressables/1.bin", "sha256": "0" * 64}]
    seeds, catalog_hash, master = content_seeds(tmp_path, previous)
    assert [seed["relative"] for seed in seeds] == ["com.unity.addressables/42.bin", "com.unity.addressables/42.hash", "DownloadCache/feed.dat"]
    assert seeds[2] == {"source": "C:\\Users\\YourName\\Game\\DownloadCache\\feed.dat", "relative": "DownloadCache/feed.dat",
                        "sha256": hashlib.sha256(b"master").hexdigest()}
    assert catalog_hash == "abc123" and master == tmp_path / "DownloadCache/feed.dat"
    for suffix, text in ((".bin", "older catalog"), (".hash", "older\n")):
        kept = tmp_path / f"com.unity.addressables/-7{suffix}"
        kept.write_text(text, encoding="ascii")
        os.utime(kept, (1, 1))
    assert content_seeds(tmp_path, previous) == (seeds, catalog_hash, master)
    (tmp_path / "DownloadCache/other.dat").write_text("second", encoding="ascii")
    with pytest.raises(PcClientError, match="exactly one"):
        content_seeds(tmp_path, previous)


@pytest.mark.parametrize("accept", [False, True])
def test_server_side_bindings_are_reviewed_against_the_new_master(accept):
    fields = [{"name": "id", "type": "int"}, {"name": "label", "type": "string"}]
    reviewed = hashlib.sha256(canonical_json([[1, "a"]])).hexdigest()
    bindings = {name: {"fields": fields, "reviewed_sha256": reviewed} for name in ("m_same", "m_grown", "m_reshaped", "m_adopted", "m_gone")}
    data = {"m_same": [[1, "a"]], "m_grown": [[1, "a"], [2, None]], "m_reshaped": [[1, "a", 3]], "m_adopted": [[1, "a"]]}
    notes = review_bindings(bindings, {"m_adopted": []}, data, accept)
    assert [note.split(":")[0] for note in notes] == ["m_grown", "m_reshaped", "m_adopted", "m_gone"]
    assert set(bindings) == ({"m_same", "m_grown", "m_reshaped"} if accept else {"m_same", "m_grown", "m_reshaped", "m_adopted", "m_gone"})
    assert bindings["m_reshaped"]["reviewed_sha256"] == bindings["m_same"]["reviewed_sha256"] == reviewed
    assert (bindings["m_grown"]["reviewed_sha256"] == hashlib.sha256(canonical_json(data["m_grown"])).hexdigest()) is accept


def test_reports_name_what_an_update_changed():
    assert table_changes({"m_a": [{"name": "id", "type": "long"}], "m_old": []},
                         {"m_a": [{"name": "id", "type": "long"}, {"name": "rank", "type": "int"}], "m_new": []}) == [
        "+ table m_new", "- table m_old", "~ table m_a: +[('rank', 'int')] -[]"]
    assert content_changes({"m_a": [1], "m_old": []}, {"m_a": [1, 2], "m_new": [3]}) == ["+ m_new: 1 rows", "- m_old", "~ m_a: 1 -> 2 rows"]
    before = {"routes": ["api/a", "api/old"], "types": [{"full_name": "T", "fields": [{"name": "x"}]}], "enums": {"E": {"A": 1}}}
    after = {"routes": ["api/a", "api/new"], "types": [{"full_name": "T", "fields": [{"name": "x"}, {"name": "y"}]}, {"full_name": "U", "fields": []}],
             "enums": {"E": {"A": 1, "B": 2}}}
    assert protocol_changes(before, after) == ["+ route api/new", "- route api/old", "+ type U", "~ type T: +['y'] -[]", "~ enum E: +{'B': 2} -[]"]
    assert protocol_changes(before, before) == []


def test_protocol_export_describes_the_default_release():
    schema = json.loads(default_schema_path().read_text(encoding="utf-8"))
    assert pc_protocol()["client"] == default_client() == schema["client"]
    assert pc_protocol()["native_library_sha256"] == schema["native_library_sha256"]


def test_tools_and_plugin_project_share_the_analysed_copy():
    project = (project_root() / "pc/DotAbyss.Local.Pc.csproj").read_text(encoding="utf-8")
    assert "$(MSBuildProjectDirectory)\\..\\" + str(PureWindowsPath(ANALYSIS_COPY)) + "<" in project


def test_committed_exports_match_what_the_tools_read_from_the_client():
    client = analysed_client()
    assert export_tables(client) == json.loads(default_schema_path().read_text(encoding="utf-8"))["tables"]
    assert export_pc_protocol(client, default_client()["package"]) == pc_protocol()
