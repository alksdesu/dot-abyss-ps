import importlib.util
import json
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest


ROOT = Path(__file__).resolve().parents[1]


spec = importlib.util.spec_from_file_location("translate_missing", ROOT / "pc-translation/translate_missing.py")
tool = importlib.util.module_from_spec(spec)
# Dataclasses resolve their annotations through the module registry.
sys.modules[spec.name] = tool
spec.loader.exec_module(tool)


def write(path, values):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(values, ensure_ascii=False), encoding="utf-8")


def checked(validate):
    return lambda source, text: validate(source, text) or text


def test_spoken_lines_keep_their_first_speaker_and_skip_other_commands():
    script = "\n".join([
        "\ufefflive2dinit", "title,忠誠と愛を捧ぐ", "message,<user>,困ったな……",
        "message,ローザ,はい,100101000G,vc_1,chara_1", "l2dmessage,ローザ,んっ……,,vc_2", "message,,はい",
        "wait,1", "message,ローザ,...", "dotmessage,,そう確信した。,a,b",
    ])
    assert tool.spoken(script) == {"困ったな……": "<user>", "はい": "ローザ", "んっ……": "ローザ", "そう確信した。": ""}
    assert tool.headings(script) == ["忠誠と愛を捧ぐ"] and tool.headings("title,\ntitle,...\nmessage,,はい") == []
    assert tool.speakers_of({"a": script, "b": "message,クレハ,はい"}) == ["ローザ", "クレハ"]


def test_names_are_matched_as_whole_katakana_words_longest_first():
    names = tool.Names({"アクア": "阿克亞", "アクアリーナ": "阿克亞莉娜", "司祭": "祭司", "クレハ": "クレハ"})
    assert set(names.terms) == {"アクア", "アクアリーナ"}
    names.check("アクアが歌う", "阿克亞在唱歌")
    names.check("アクアリウムに行く", "去水族館")
    names.check("アクアーー！", "阿——！")
    names.check("アクアリーナと会う", "和阿克亞莉娜見面")
    with pytest.raises(ValueError, match="アクア must be written 阿克亞"):
        names.check("フレア・アクア", "火與水")
    tool.Names().check("アクアが歌う", "水在唱歌")


def test_batch_sends_speakers_and_drafts_and_reports_why_a_line_was_refused():
    seen = {}

    def send(system, payload):
        seen.update(system=system, payload=json.loads(payload))
        return {"0": "走吧", "1": {"who": "ローザ", "text": "这就走"}, "2": None}

    accepted, refused = tool.translate_batch(
        ["行くぞ", "今行く", "待って"], "rules", {"今行く": "ローザ"}, {"待って": ("等等ね", "Translation keeps kana: ね")},
        checked(tool.validate_novel), send)
    assert seen == {"system": "rules", "payload": {
        "0": "行くぞ", "1": {"text": "今行く", "who": "ローザ"},
        "2": {"text": "待って", "draft": "等等ね", "problem": "Translation keeps kana: ね"}}}
    assert accepted == {"行くぞ": "走吧"}
    assert refused["今行く"][0] == "这就走" and "Simplified" in refused["今行く"][1]
    assert refused["待って"][0] == ""


def test_a_failed_request_keeps_the_earlier_draft():
    def send(system, payload):
        raise TimeoutError

    accepted, refused = tool.translate_batch(["待って", "行くぞ"], "", {}, {"待って": ("等等ね", "kana")}, checked(tool.validate_novel), send)
    assert accepted == {} and refused == {"待って": ("等等ね", "TimeoutError"), "行くぞ": ("", "TimeoutError")}


def test_refused_lines_return_with_their_draft_and_the_last_try_waives_the_name_check():
    saved, requests = {}, []
    answers = [{"0": "芙蕾雅來了", "1": "这就走"}, {"0": "芙蕾雅來了", "1": "這就走"}, {"0": "她來了"}]

    def send(system, payload):
        requests.append(json.loads(payload))
        return answers[len(requests) - 1]

    task = tool.Task(tool.NOVEL_RULES, {"hmr_10010100011": ["フレアが来た", "行くぞ"]}, tool.validate_novel,
                     lambda name, entries: saved.setdefault(name, {}).update(entries), lambda name: {},
                     speakers={"hmr_10010100011": {"フレアが来た": "", "行くぞ": "ローザ"}})
    options = SimpleNamespace(workers=1, attempts=3, batch_size=30, batch_characters=2400)
    assert tool.fill(task, [], tool.Names({"フレア": "芙蕾亞"}), send, options) == {}
    assert saved == {"hmr_10010100011": {"行くぞ": "這就走", "フレアが来た": "她來了"}}
    assert requests[1]["0"] == {"text": "フレアが来た", "who": "", "draft": "芙蕾雅來了", "problem": "Name フレア must be written 芙蕾亞"}
    assert requests[1]["1"]["draft"] == "这就走" and "Simplified" in requests[1]["1"]["problem"]
    assert requests[2] == {"0": {"text": "フレアが来た", "who": "", "draft": "芙蕾雅來了", "problem": "Name フレア must be written 芙蕾亞"}}


def test_lines_still_refused_after_the_last_try_are_reported():
    task = tool.Task(tool.MASTER_RULES, {"m_items": ["薬草×3"]}, tool.validate_master, lambda name, entries: None, lambda name: {})
    options = SimpleNamespace(workers=1, attempts=2, batch_size=30, batch_characters=2400)
    failures = tool.fill(task, [], tool.Names(), lambda system, payload: {"0": "藥草×5"}, options)
    assert set(failures) == {"m_items"} and failures["m_items"]["薬草×3"][0] == "藥草×5"


def test_spellings_rewrite_the_longest_form_first_and_refuse_a_table_that_rewrites_itself():
    spellings = tool.Spellings({"么": "幺", "什么": "什麼", "妳": "你"})
    assert spellings("妳說什么？老么") == "你說什麼？老幺"
    assert tool.Spellings()("妳說什么") == "妳說什么"
    with pytest.raises(ValueError, match="你"):
        tool.Spellings({"妳": "你", "你": "您"})


def test_tidied_lines_take_chinese_marks_and_close_up_after_punctuation():
    assert tool.tidy("什麼”糖”與“鞭”啊〜！　下一個？ 誒ーー──　入口　前<br>好") == "什麼「糖」與「鞭」啊～！下一個？誒～～――　入口　前<br>好"
    assert tool.tidy("他說”好") == "他說”好"
    assert tool.tidy("Wow! Nice…… 嗯。 <br>好♪ 走") == "Wow! Nice……嗯。<br>好♪ 走"


def test_answers_are_polished_before_they_are_checked_and_saved():
    saved = {}
    spellings = tool.Spellings({"妳": "你"})
    task = tool.Task(tool.NOVEL_RULES, {"hmr_10010100011": ["はぁ？　”海”だと", "行くぞ"]}, tool.validate_novel,
                     lambda name, entries: saved.setdefault(name, {}).update(entries), lambda name: {},
                     polish=lambda text: spellings(tool.tidy(text)))
    options = SimpleNamespace(workers=1, attempts=2, batch_size=30, batch_characters=2400)

    def send(system, payload):
        return {"0": "哈？　妳說”海”", "1": None} if len(json.loads(payload)) == 2 else {"0": None}

    failures = tool.fill(task, [], tool.Names(), send, options)
    assert saved == {"hmr_10010100011": {"はぁ？　”海”だと": "哈？你說「海」"}}
    assert set(failures["hmr_10010100011"]) == {"行くぞ"}


def test_committed_novel_supplements_are_already_polished():
    forms = tool.read_json(tool.SPELLINGS)
    for form in forms.values():
        tool.require_traditional(form)
    spellings = tool.Spellings(forms)
    for path in tool.NOVELS.glob("*/zh_Hant.json"):
        for translated in tool.read_json(path).values():
            assert spellings(tool.tidy(translated)) == translated


ADDRESS = [{"forms": ["主人大人", "主人"], "words": {"ご主人様": "主人", "あるじ": None}},
           {"forms": ["大姐姐大人", "姐姐大人", "姐姐"], "words": {"お姉様": None, "大お姉様": "大姐姐大人"}}]


def test_wording_follows_the_speaker_then_most_speakers_then_the_default_then_the_majority():
    wording = tool.Wording(ADDRESS, {"ミコラ": {"あるじ": "主人"}})
    for speaker in ("ニナ", "クルル", "ロゼ", "ヒルダ"):
        for _ in range(3):
            wording.learn(speaker, "あるじ、おはよう", "<size=30>主人大人</>，早安", True)
    for _ in range(3):
        wording.learn("フィオナ", "あるじ、おはよう", "主人，早安", True)
        wording.learn("リエラ", "お姉様！", "姐姐！", False)
    wording.learn("リエラ", "お姉様？", "姐姐大人？", False)
    wording.learn("フィオナ", "あるじとご主人様", "主人大人和主人", True)
    wording.learn("フィオナ", "あるじ……", "主人大人、主人……", True)
    assert wording.upstream[("フィオナ", "あるじ")] == Counter({"主人": 3})
    assert wording.preferred("ミコラ", "あるじ", None) == "主人"
    assert wording.preferred("フィオナ", "あるじ", None) == "主人"
    assert wording.preferred("新兵", "あるじ", None) == "主人大人"
    assert wording.preferred("新兵", "ご主人様", "主人") == "主人"
    assert wording.preferred("リエラ", "お姉様", None) == "姐姐"
    assert wording.preferred("新兵", "お姉様", None) is None
    with pytest.raises(ValueError, match="師傅"):
        tool.Wording([{"forms": ["師父"], "words": {"師匠": "師傅"}}])


def test_one_settled_form_is_written_in_and_a_line_with_two_is_only_checked():
    wording = tool.Wording(ADDRESS, {"リエラ": {"お姉様": "姐姐"}})
    assert wording.settle("新兵", "ご主人様、行こう", "主人大人，<br>走吧，主人") == "主人，<br>走吧，主人"
    assert wording.settle("リエラ", "お姉様も大お姉様も", "姐姐大人和大姐姐大人") == "姐姐大人和大姐姐大人"
    wording.check("リエラ", "お姉様も大お姉様も", "姐姐和大姐姐大人")
    with pytest.raises(ValueError, match="Keep to お姉様 = 姐姐, 大お姉様 = 大姐姐大人; not 姐姐大人"):
        wording.check("リエラ", "お姉様も大お姉様も", "姐姐大人和大姐姐大人")
    wording.check("新兵", "お姉様、あるじが呼んでる", "姐姐大人，主人大人在叫你")
    assert wording.notes("新兵", "ご主人様とお姉様") == [("ご主人様", "主人")]
    assert tool.Wording().settle("新兵", "ご主人様", "主人大人") == "主人大人"


def test_answers_take_the_settled_wording_and_the_prompt_names_it():
    saved, prompts = {}, []
    task = tool.Task(tool.NOVEL_RULES, {"hmr_10010100011": ["ご主人様、おはよう", "お姉様も大お姉様も"]}, tool.validate_novel,
                     lambda name, entries: saved.setdefault(name, {}).update(entries), lambda name: {},
                     speakers={"hmr_10010100011": {"ご主人様、おはよう": "ニナ", "お姉様も大お姉様も": ""}},
                     wording=tool.Wording(ADDRESS, {"": {"お姉様": "姐姐"}}))
    options = SimpleNamespace(workers=1, attempts=2, batch_size=30, batch_characters=2400)

    def send(system, payload):
        prompts.append(system)
        return {"0": "主人大人，早安", "1": "姐姐大人和大姐姐大人"} if len(json.loads(payload)) == 2 else {"0": "姐姐大人和大姐姐大人"}

    failures = tool.fill(task, [], tool.Names(), send, options)
    assert saved == {"hmr_10010100011": {"ご主人様、おはよう": "主人，早安"}}
    assert failures["hmr_10010100011"]["お姉様も大お姉様も"][1].endswith("not 姐姐大人")
    assert "固定写法：\nニナ：ご主人様 = 主人\n旁白：お姉様 = 姐姐\n旁白：大お姉様 = 大姐姐大人" in prompts[0]
    assert "master = 主人" in tool.instructions("", ["a"], {}, [], {}, [(None, "master", "主人")])


def test_wording_is_learnt_from_upstream_lines_before_local_ones(tmp_path, monkeypatch):
    upstream, overrides, novels = tmp_path / "upstream", tmp_path / "overrides", tmp_path / "novels"
    write(tmp_path / "wording.json", {"groups": [{"forms": ["夫君", "老爺"], "words": {"旦那様": None}},
                                                 {"forms": ["大洞穴", "大洞窟", "大穴"], "words": {"大穴": "大洞穴"}}]})
    write(upstream / "novels/hmr_1/zh_Hant.json", {"旦那様！": "夫君！", "旦那様？": "夫君？", "旦那様。": "夫君。", "旦那様～": ""})
    write(novels / "hmr_1/zh_Hant.json", {"旦那様！": "老爺！", "旦那様……": "老爺……", "旦那様～": "老爺～"})
    for name in ("m_items", "m_quests", "m_missions"):
        write(upstream / name / "zh_Hant.json", {"大穴の" + kind: "大洞窟的" + kind for kind in "石花魚"})
    write(overrides / "m_items/zh_Hant.json", {"大穴の石": "大穴之石", "大穴の剣": "大穴之劍"})
    for name, value in (("WORDING", tmp_path / "wording.json"), ("OVERRIDES", overrides), ("NOVELS", novels)):
        monkeypatch.setattr(tool, name, value)
    dictionaries = tool.Dictionaries()
    dictionaries.upstream = upstream
    spoken = tool.novel_wording(dictionaries, {"hmr_1": "".join(f"message,クレハ,旦那様{mark}\n" for mark in "！？。～…") + "message,クレハ,旦那様……"})
    assert spoken.upstream == {("クレハ", "旦那様"): Counter({"夫君": 3})}
    assert spoken.every == {("クレハ", "旦那様"): Counter({"夫君": 3, "老爺": 2})}
    assert spoken.settle("クレハ", "旦那様……", "老爺……") == "夫君……"
    written = tool.master_wording(dictionaries)
    assert written.every[("m_items", "大穴")] == Counter({"大洞窟": 3, "大穴": 1})
    assert written.settle("m_weapons", "大穴の剣", "大穴之劍") == "大洞窟之劍"


def test_supplements_that_break_a_speakers_wording_count_as_missing(tmp_path, monkeypatch):
    novels = tmp_path / "novels"
    write(novels / "hmr_10010100011/zh_Hant.json", {"お姉様も大お姉様も": "姐姐大人和姐姐大人", "行くぞ": "走吧"})
    monkeypatch.setattr(tool, "NOVELS", novels)
    dictionaries = tool.Dictionaries()
    dictionaries.upstream = tmp_path / "upstream"
    dictionaries.wording = tool.Wording(ADDRESS, {"パウリーナ": {"お姉様": "姐姐"}})
    dictionaries.speakers = {"hmr_10010100011": {"お姉様も大お姉様も": "パウリーナ", "行くぞ": ""}}
    assert dictionaries.novel("hmr_10010100011") == {"行くぞ": "走吧"}
    assert dictionaries.rejected["hmr_10010100011"]["お姉様も大お姉様も"][1].endswith("not 姐姐大人")
    script = "message,パウリーナ,お姉様も大お姉様も\nmessage,,行くぞ"
    assert tool.novel_gaps(dictionaries, {"hmr_10010100011": script}) == {"hmr_10010100011": {"お姉様も大お姉様も": "パウリーナ"}}


def test_committed_wording_is_spelt_like_the_supplements_and_names_only_its_own_forms():
    data = tool.read_json(tool.WORDING)
    tool.Wording(**data)
    spellings = tool.Spellings(tool.read_json(tool.SPELLINGS))
    forms = {form for group in data["groups"] for form in group["forms"]}
    words = {word for group in data["groups"] for word in group["words"]}
    for form in forms:
        tool.require_traditional(form)
        assert spellings(form) == form
    assert all(word in words and form in forms for chosen in data["speakers"].values() for word, form in chosen.items())


def test_instructions_carry_only_the_terms_and_examples_a_batch_uses():
    system = tool.instructions(tool.NOVEL_RULES, ["ローザが来た"], {"ローザが来た": "クレハ"},
                               [("ローザ", "羅莎"), ("クレハ", "紅葉"), ("ヒルダ", "希爾達")],
                               {"ローザが来る": "羅莎要來了", "全然違う話": "完全不同的話題"})
    assert system.startswith(tool.COMMON_RULES) and tool.NOVEL_RULES in system
    assert "ローザ = 羅莎" in system and "クレハ = 紅葉" in system and "ヒルダ" not in system
    assert "羅莎要來了" in system and "完全不同的話題" not in system


def test_supplements_the_rules_refuse_count_as_missing_and_become_drafts(tmp_path, monkeypatch):
    upstream, overrides, novels = tmp_path / "upstream", tmp_path / "overrides", tmp_path / "novels"
    write(upstream / "names/zh_Hant.json", {"ローザ": "羅莎", "クレハ": "クレハ", "ヒルダ": ""})
    write(upstream / "m_items/zh_Hant.json", {"ポーションの瓶": "藥水瓶", "薬草": "藥草", "エリクサー": "エリクサー"})
    write(overrides / "names/zh_Hant.json", {"ローザ": "蘿莎", "クレハ": "紅葉", "ヒルダ": "希尔达"})
    write(upstream / "novels/hmr_10010100011/zh_Hant.json", {"はい": "是"})
    write(novels / "hmr_10010100011/zh_Hant.json", {"はい": "好", "行くぞ": "「走吧」", "待って": "等等"})
    monkeypatch.setattr(tool, "OVERRIDES", overrides)
    monkeypatch.setattr(tool, "NOVELS", novels)
    dictionaries = tool.Dictionaries()
    dictionaries.upstream = upstream
    assert dictionaries.get("names") == {"ローザ": "羅莎", "クレハ": "紅葉"}
    assert list(dictionaries.rejected["names"]) == ["ヒルダ"] and dictionaries.rejected["names"]["ヒルダ"][0] == "希尔达"
    assert dictionaries.novel("hmr_10010100011") == {"はい": "是", "待って": "等等"}
    assert dictionaries.rejected["hmr_10010100011"] == {"行くぞ": ("「走吧」", "Novel translation wraps the whole line in quotes")}
    write(overrides / "names/zh_Hant.json", {"ヒルダ": "希爾達"})
    dictionaries.forget(["names"])
    assert dictionaries.get("names") == {"ローザ": "羅莎", "ヒルダ": "希爾達"} and dictionaries.rejected["names"] == {}
    assert sorted(tool.supplement_names(dictionaries)) == ["m_items", "names", "names"]
    assert tool.glossary(dictionaries) == [("ローザ", "羅莎"), ("ヒルダ", "希爾達"), ("ポーションの瓶", "藥水瓶")]


def test_interface_wording_is_missing_only_when_no_dictionary_has_it(tmp_path, monkeypatch):
    upstream, overrides = tmp_path / "upstream", tmp_path / "overrides"
    write(upstream / "ui_texts/zh_Hant.json", {"購入する": "購買"})
    write(overrides / "m_items/zh_Hant.json", {"薬草": "藥草"})
    monkeypatch.setattr(tool, "OVERRIDES", overrides)
    dictionaries = tool.Dictionaries()
    dictionaries.upstream = upstream
    assert tool.interface_gaps(dictionaries, ["購入する", "薬草", "移動する"]) == {"ui_texts": ["移動する"]}
    assert tool.interface_gaps(dictionaries, ["薬草"]) == {}
    write(upstream / "ui_texts/zh_Hant.json", {"確認\\nしますか": "確認嗎\\n？"})
    dictionaries.forget(["ui_texts"])
    assert tool.interface_gaps(dictionaries, ["確認\nしますか", "戻る\\nか", "戻る\nか"]) == {"ui_texts": ["戻る\\nか"]}


@pytest.mark.parametrize("source, shown", [
    ("'あと'dd'日'hh'時間'mm'分'", "あと{0}日{1}時間{2}分"), ("yyyy年MM月dd日HH:mmに解放", "{0}年{1}月{2}日{3}:{4}に解放"),
    ("あと{0}回", "あと{0}回"), ("<color=#4cf37b>移動する</color>", "<color=#4cf37b>移動する</color>")])
def test_time_formats_become_numbered_templates(source, shown):
    from interface_texts import displayed

    assert displayed(source) == shown


def test_speakers_and_headings_without_a_translation_are_listed_once(tmp_path, monkeypatch):
    upstream, overrides = tmp_path / "upstream", tmp_path / "overrides"
    write(upstream / "names/zh_Hant.json", {"ローザ": "羅莎"})
    write(upstream / "m_novel_characters/zh_Hant.json", {"忠誠と愛を捧ぐ": "獻上忠誠與愛"})
    write(overrides / "titles/zh_Hant.json", {"海辺の夜": "海邊之夜"})
    monkeypatch.setattr(tool, "OVERRIDES", overrides)
    dictionaries = tool.Dictionaries()
    dictionaries.upstream = upstream
    scripts = {"hmr_1": "title,忠誠と愛を捧ぐ\nmessage,ローザ,はい\nmessage,クレハ,はい",
               "hmr_2": "title,海辺の夜\nmessage,クレハ,いいえ", "hmr_3": "title,騎士の誓い\nmessage,<user>,ああ",
               "hmr_4": "title,騎士の誓い"}
    assert tool.label_gaps(dictionaries, scripts) == {"names": ["クレハ"], "titles": ["騎士の誓い"]}
    assert tool.label_gaps(dictionaries, {"hmr_1": "title,忠誠と愛を捧ぐ\nmessage,ローザ,はい"}) == {}
