import importlib.util
import json
import re
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("translation_overlays", ROOT / "pc-translation/translation_overlays.py")
overlays = importlib.util.module_from_spec(spec)
spec.loader.exec_module(overlays)


def write(path, values):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(values, ensure_ascii=False), encoding="utf-8")


def test_supplements_survive_updates_but_prefer_new_upstream_translation(tmp_path):
    cache, source = tmp_path / "cache", tmp_path / "overrides"
    local = source / "ui_texts/zh_Hant.json"
    target = cache / "ui_texts/zh_Hant.json"
    write(local, {"empty": "空值補譯", "same": "同值補譯", "missing": "缺失補譯", "valid": "本地譯文"})
    write(target, {"empty": "", "same": "same", "valid": "上游譯文"})
    result = overlays.merge_overrides(cache, source)
    assert result["added"] == 3 and result["upstream_preferred"] == 1
    assert overlays.read_json(target)["valid"] == "上游譯文"
    write(target, {"missing": "上游新版譯文"})
    overlays.merge_overrides(cache, source)
    assert overlays.read_json(target)["missing"] == "上游新版譯文"


def test_reviewed_corrections_only_apply_to_known_upstream_value(tmp_path):
    cache, source = tmp_path / "cache", tmp_path / "overrides"
    source.mkdir()
    target, corrections = cache / "ui_texts/zh_Hant.json", tmp_path / "corrections.json"
    write(target, {"old": "已知錯譯", "changed": "上游已修正"})
    write(corrections, {"ui_texts": {key: {"expected": "已知錯譯", "translation": "確認修正"} for key in ("old", "changed")}})
    result = overlays.merge_overrides(cache, source, corrections)
    assert result["corrected"] == 1
    assert overlays.read_json(target) == {"old": "確認修正", "changed": "上游已修正"}


@pytest.mark.parametrize("source,translated", [
    ("ダメージ{15%}", "傷害{16%}"),
    ("上昇{0:P0}", "提升{0:N0}"),
    ("15秒 / 2HIT", "15秒 / 3HIT"),
    ("<b><i>説明</i></b>", "<b><i>說明</b></i>"),
    ("説明\\n詳細", "說明詳細"),
])
def test_structural_changes_are_rejected(source, translated):
    with pytest.raises(ValueError, match="Supplement changes"):
        overlays.validate_translation(source, translated)


def test_translated_slot_order_and_newline_representation_are_supported():
    overlays.validate_translation("{0}から{1}へ\\n{0:P0}", "從{1}到{0}\n{0:P0}")


def test_invalid_later_dictionary_does_not_partially_publish(tmp_path):
    cache, source = tmp_path / "cache", tmp_path / "overrides"
    write(cache / "a/zh_Hant.json", {"old": "原譯文"})
    write(source / "a/zh_Hant.json", {"new": "新譯文"})
    write(source / "z/zh_Hant.json", {"15秒": "16秒"})
    with pytest.raises(ValueError):
        overlays.merge_overrides(cache, source)
    assert overlays.read_json(cache / "a/zh_Hant.json") == {"old": "原譯文"}


@pytest.mark.parametrize("name", ["../escape", "m_ng_words", "novels/a", "/absolute", "other/../x", "manifest"])
def test_unsafe_or_narrative_paths_are_rejected(tmp_path, name):
    with pytest.raises(ValueError):
        overlays.dictionary_path(tmp_path, name)


def test_mapping_preserves_existing_seal_rule_and_adds_new_fields():
    original = {"tables": {"MSkills": {"description": {"dict": "m_skills", "seal": True}}}, "dict_types": ["m_skills"]}
    result = overlays.extend_mapping(original, {"MSkills": {"description": "m_skills", "name": "m_names"}})
    assert result["tables"]["MSkills"]["description"]["seal"]
    assert result["dict_types"] == ["m_skills", "m_names"]
    assert "name" not in original["tables"]["MSkills"]
    with pytest.raises(ValueError):
        overlays.extend_mapping(original, {"MSkills": {"description": "m_unrelated"}})


def test_authored_supplements_preserve_gameplay_values_and_markup():
    for path in (ROOT / "pc-translation/overrides").rglob("zh_Hant.json"):
        for source, translated in overlays.read_json(path).items():
            overlays.validate_translation(source, translated)
    for entries in overlays.read_json(ROOT / "pc-translation/corrections.json").values():
        for source, correction in entries.items():
            overlays.validate_translation(source, correction["translation"])


def test_supplemental_master_bindings_match_native_schema():
    from dotabyss_ps.release_manifest import default_schema_path

    schema = overlays.read_json(default_schema_path(ROOT))["tables"]
    for table, fields in overlays.read_json(ROOT / "pc-translation/mapping-overrides.json").items():
        for field, dictionary in fields.items():
            native = next(row for row in schema[re.sub(r"(?<!^)(?=[A-Z])", "_", table).lower()] if row["name"] == field)
            assert native["type"] == "string"


def test_novel_supplements_fill_missing_lines_and_keep_upstream_ones(tmp_path):
    cache, novels = tmp_path / "cache", tmp_path / "novels"
    write(novels / "hmr_10010100011/zh_Hant.json", {"新しい台詞<br>です": "新的台詞<br>喔", "既存の台詞": "本地譯文"})
    write(novels / "evs_10220010101/zh_Hant.json", {"全部新しい": "全新的"})
    target = cache / "novels/hmr_10010100011/zh_Hant.json"
    write(target, {"既存の台詞": "上游譯文"})
    assert overlays.merge_novels(cache, novels) == 2
    assert overlays.read_json(target) == {"既存の台詞": "上游譯文", "新しい台詞<br>です": "新的台詞<br>喔"}
    assert overlays.read_json(cache / "novels/evs_10220010101/zh_Hant.json") == {"全部新しい": "全新的"}


@pytest.mark.parametrize("name,values", [("Bad-Name", {"a": "b"}), ("hmr_1", {"a": "b"}), ("hmr_10010100011", {"<br>改行": "換行"}),
                                         ("hmr_10010100011", {"行くぞ": "这就走"})])
def test_invalid_novel_supplements_are_rejected_without_publishing(tmp_path, name, values):
    cache, novels = tmp_path / "cache", tmp_path / "novels"
    write(novels / "evs_10220010101/zh_Hant.json", {"先に並ぶ": "排在前面"})
    write(novels / name / "zh_Hant.json", values)
    with pytest.raises(ValueError):
        overlays.merge_novels(cache, novels)
    assert not (cache / "novels").exists()


def test_committed_novel_supplements_follow_the_novel_rules():
    for path in (ROOT / "pc-translation/novels").glob("*/zh_Hant.json"):
        assert overlays.NOVEL.fullmatch(path.parent.name)
        for source, translated in overlays.read_json(path).items():
            overlays.validate_novel(source, translated)


def test_committed_supplements_are_written_in_traditional_characters():
    for path in (ROOT / "pc-translation/overrides").rglob("zh_Hant.json"):
        for translated in overlays.read_json(path).values():
            overlays.require_traditional(translated)


@pytest.mark.parametrize("translated", ["这样也行", "気持ちいい", "啊の", "絶對", "内側"])
def test_simplified_japanese_and_kana_text_is_not_traditional(translated):
    with pytest.raises(ValueError):
        overlays.require_traditional(translated)


def test_traditional_text_may_hold_tags_variants_and_colloquial_characters():
    overlays.require_traditional("臺灣的台詞裡，<color=#ffffff>後</color>面喔♡<br>嗯、哈啊……內側絕對沒問題ー・")


@pytest.mark.parametrize("source,translated", [
    ("<ruby=コード>真名</>とは？", "<ruby=コード>真名</>是什麼？"),
    ("<ruby=コード>真名</>とは？", "真名</>是什麼？"),
    ("<size=30>小声で</>", "<size=30>小聲地"),
    ("あ<br>い", "啊"),
    ("<user>、行くぞ", "走吧"),
    ("２人で行く", "２人一起去"),
    ("行くぞ", "「走吧」"),
    ("”海”に行くぞ", "「去海邊吧」"),
    ("”海”に行くぞ", "去”海”吧"),
    ("“海”に行くぞ", "去“海”吧"),
    ("行くぞー", "走吧ー"),
    ("行くぞ〜", "走吧〜"),
    ("――行くぞ", "──走吧"),
    ("行くぞ", "走吧ぞ"),
    ("行くぞ", "这就走"),
    ("行くぞ", ""),
])
def test_novel_lines_that_break_the_rules_are_rejected(source, translated):
    with pytest.raises(ValueError):
        overlays.validate_novel(source, translated)


def test_novel_lines_may_reorder_tags_drop_readings_and_quote_inside():
    overlays.validate_novel("<user>を見つめる。<br>その期待に", "回應那份期待，<br>凝視著<user>。")
    overlays.validate_novel("２人の<ruby=アイドル>星</>は<brlog>輝く", "兩顆星<brlog>閃耀著")
    overlays.validate_novel("己の命を<ruby=まき>薪</ruby>とする", "以自己的生命為柴薪")
    overlays.validate_novel("<size=30>……<ruby=コード>真名</>か</><br>行くぞ", "<size=30>……真名嗎</><br>走吧")
    overlays.validate_novel("それは聖痕だと言った", "他說「那是聖痕」")
    overlays.validate_novel("「A」と「B」", "「A」和「B」")
    overlays.validate_novel("『行くぞ』", "『走吧』")
    overlays.validate_novel("”アメとムチ”", "「糖果與鞭子」")
    overlays.validate_novel("“海”に行くぞー", "去「海」吧～")


def test_curly_quotes_pair_up_by_position():
    assert overlays.corner_quotes("”a”と“b”、”c") == "「a」と「b」、”c"
    assert overlays.corner_quotes("「a」") == "「a」"
