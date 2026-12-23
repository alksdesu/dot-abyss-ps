"""Find master and novel text the translation does not cover and fill it in through a chat-completion API."""
from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import sys
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import msgpack

from dotabyss_ps.release_manifest import default_data_dir, default_schema_path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from interface_texts import interface_texts  # noqa: E402
from novel_scripts import JAPANESE, PLAYER, headings, spoken, staged_scripts  # noqa: E402
from translation_overlays import (KANA, LANGUAGE, MARKS, TAGS, corner_quotes, dictionary_path, extend_mapping, read_json,  # noqa: E402
                                  require_traditional, validate_novel, validate_translation)

ROOT = Path(__file__).resolve().parents[1]
INTEGRATION = ROOT / "pc-translation"
OVERRIDES = INTEGRATION / "overrides"
NOVELS = INTEGRATION / "novels"
SPELLINGS = INTEGRATION / "spellings.json"
WORDING = INTEGRATION / "wording.json"
REFERENCE = ROOT.parent / "reference"
NAMES = "names"
TITLES = "titles"
INTERFACE = "ui_texts"
KATAKANA_WORD = "ァ-ヺー"
TERM_LENGTH = 14
TERMS = 80
EXAMPLES = 40
HABIT_LINES = 3
HABIT_SHARE = 0.8
NARRATION = "旁白"
SPACED = re.compile("(?<=[！？。，、…～」』）])[ \u3000]+")
COMMON_RULES = """你是日本手机游戏《ドットアビスX》的繁体中文（台湾用语）本地化译者。
输入是一个 JSON 对象，键是编号，值是日文原文，或带 text（原文）的对象。只输出一个 JSON 对象：键与输入完全相同，值是译文字符串，不要解释。
要求：
- 译成自然的繁体中文，用台湾正体字形；不得残留平假名或片假名，不得混入简体字或日文汉字字形（如 気、発、内、絶）；片假名人名、地名、怪物名一律音译或意译成汉字。
- 花括号占位符（如 {0}、{[ATK.RATE]}）和 <user>、<br>、<size=48> 这类尖括号标签原样保留，一个不多一个不少；</> 是标签的结束标记，同样保留。
- 术语表里出现的词必须使用给定译名。
- 固定写法里列出的词按给定写法翻译；写明说话人的，只对该说话人的台词生效。
- 游戏名「ドットアビス」写作「Dot Abyss」。
- 条目带 draft 时，draft 是没通过检查的旧译文，problem 是原因：在 draft 的基础上改掉这个问题，其余尽量保留。
- 成人内容按原文直白翻译，不淡化、不省略、不加说明。"""
MASTER_RULES = """这一批是界面与主数据文本：
- 原文里的每个阿拉伯数字都照抄：全角数字保持全角，不改成汉字数字，不增删数字（「１つ」译作「１個」）。
- 标签的先后顺序不变；换行符（\\n 或实际换行）的数量与位置保持不变。
- 参考译例是同类文本的既有译文，相同的词和句式沿用其译法。"""
NOVEL_RULES = """这一批是剧情文本：
- who 是说话人（<user> 是玩家，即司令官；为空是旁白），只翻译 text；各行按剧情顺序排列，译文要前后连贯、符合说话人的口吻。
- <ruby=读音>正文</> 是注音：把整段注音连同它的结束标记换成正文的译文，可以把读音的含义融进去。
- 全角数字按中文习惯改写成汉字或半角数字（２人→兩人、１番→第一）。
- 不要用引号把整句台词包起来；句中的引号用「」和『』，不用 “”。
- 拖长的音用 ～，不用 ー；！、？等标点后面不留空格。
- 台词用自然的口语；拟声词、喘息和呻吟也译成中文（如 んっ→嗯、はぁ→哈啊），♡ 等符号保留。
- 参考译例是同一段剧情的既有译文，称呼和语气沿用其译法。"""


def snake(name):
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def master():
    schema = json.loads(default_schema_path().read_text(encoding="utf-8"))
    blob = default_data_dir() / "master" / "blobs" / (schema["source_fingerprints"]["master"] + ".msgpack")
    return schema["tables"], msgpack.unpackb(blob.read_bytes(), raw=False, strict_map_key=False)


def mapping():
    upstream = read_json(REFERENCE / "AbyssMod-translator" / "AbyssMod" / "AbyssMod.master_mapping.json")
    upstream["tables"].pop("MNgWords", None)
    return extend_mapping(upstream, read_json(INTEGRATION / "mapping-overrides.json"))["tables"]


def translated(source, text):
    return bool(text) and not (text == source and KANA.search(source))


def is_traditional(text):
    try:
        require_traditional(text)
    except ValueError:
        return False
    return True


def validate_master(source, text):
    validate_translation(source, text)
    require_traditional(text)


def longest_first(choices):
    return "|".join(sorted(map(re.escape, choices), key=len, reverse=True))


def settled(counted, share=HABIT_SHARE):
    total = sum(counted.values()) if counted else 0
    if total < HABIT_LINES:
        return None
    form, count = counted.most_common(1)[0]
    return form if count >= share * total else None


class Wording:
    """Which of several renderings a word takes: the one its speaker keeps to upstream, else the one most speakers keep to."""

    def __init__(self, groups=(), speakers=None):
        for group in groups:
            unknown = [form for form in group["words"].values() if form is not None and form not in group["forms"]]
            if unknown:
                raise ValueError("Wording defaults outside their own forms: " + " ".join(unknown))
        self.groups = [(re.compile(longest_first(group["words"])), re.compile(longest_first(group["forms"])), group["words"]) for group in groups]
        self.fixed = speakers or {}
        self.upstream, self.every, self.votes = {}, {}, {}

    def learn(self, speaker, source, text, upstream):
        plain = TAGS.sub("", text)
        for words, forms, _ in self.groups:
            word, form = set(words.findall(source)), set(forms.findall(plain))
            # A line that names two of a group's words, or writes two forms, does not say which form answers which word.
            if len(word) == len(form) == 1:
                key, written = (speaker, word.pop()), form.pop()
                for counted in (self.every, self.upstream) if upstream else (self.every,):
                    counted.setdefault(key, Counter())[written] += 1
                self.votes.clear()

    def vote(self, word):
        if word not in self.votes:
            self.votes[word] = Counter(filter(None, (settled(counted) for (_, other), counted in self.upstream.items() if other == word)))
        return self.votes[word]

    def preferred(self, speaker, word, default):
        return (self.fixed.get(speaker, {}).get(word) or settled(self.upstream.get((speaker, word))) or settled(self.vote(word))
                or default or settled(self.every.get((speaker, word)), share=0))

    def expected(self, speaker, source):
        for words, forms, defaults in self.groups:
            found = {word: self.preferred(speaker, word, defaults[word]) for word in dict.fromkeys(words.findall(source))}
            # One word without a settled form leaves the line's other forms unaccounted for, so the group is not judged there.
            if found and all(found.values()):
                yield forms, found

    def notes(self, speaker, source):
        return [pair for _, found in self.expected(speaker, source) for pair in found.items()]

    def settle(self, speaker, source, text):
        for forms, found in self.expected(speaker, source):
            if len(set(found.values())) == 1:
                text = forms.sub(next(iter(found.values())), text)
        return text

    def check(self, speaker, source, text):
        plain = TAGS.sub("", text)
        for forms, found in self.expected(speaker, source):
            for written in forms.findall(plain):
                if written not in found.values():
                    raise ValueError("Keep to " + ", ".join(f"{word} = {form}" for word, form in found.items()) + "; not " + written)


class Dictionaries:
    def __init__(self):
        self.upstream = REFERENCE / "dotabyss-translation" / "translations"
        self.loaded = {}
        self.rejected = {}
        self.wording = Wording()
        self.speakers = {}

    def merged(self, name, upstream, local, settled, validate):
        if name not in self.loaded:
            result = {source: text for source, text in (read_json(upstream) if upstream.exists() else {}).items() if settled(source, text)}
            rejected = self.rejected[name] = {}
            for source, text in (read_json(local) if local.exists() else {}).items():
                if source in result:
                    continue
                try:
                    validate(source, text)
                except ValueError as error:
                    # A supplement the current rules refuse counts as missing, so the next run repairs it from this draft.
                    rejected[source] = (text, str(error))
                else:
                    result[source] = text
            self.loaded[name] = result
        return self.loaded[name]

    def get(self, name):
        return self.merged(name, dictionary_path(self.upstream, name), dictionary_path(OVERRIDES, name), translated, validate_master)

    def novel(self, name):
        file = LANGUAGE + ".json"
        speakers = self.speakers.get(name, {})

        def validate(source, text):
            validate_novel(source, text)
            self.wording.check(speakers.get(source, name), source, text)

        return self.merged(name, self.upstream / "novels" / name / file, NOVELS / name / file, lambda source, text: bool(text), validate)

    def forget(self, names):
        for name in names:
            self.loaded.pop(name, None)


class Names:
    def __init__(self, terms=()):
        word = re.compile(f"[{KATAKANA_WORD}]+")
        self.terms = {source: text for source, text in dict(terms).items() if word.fullmatch(source) and is_traditional(text)}
        choices = longest_first(self.terms)
        self.pattern = re.compile(f"(?<![{KATAKANA_WORD}])(?:{choices})(?![{KATAKANA_WORD}])") if choices else None

    def check(self, source, text):
        for name in dict.fromkeys(self.pattern.findall(source)) if self.pattern else ():
            if self.terms[name] not in text:
                raise ValueError(f"Name {name} must be written {self.terms[name]}")


class Spellings:
    def __init__(self, forms=()):
        self.forms = dict(forms)
        choices = longest_first(self.forms)
        self.pattern = re.compile(choices) if choices else None
        again = [form for form in self.forms.values() if self(form) != form]
        if again:
            raise ValueError("Spellings the table itself rewrites: " + " ".join(again))

    def __call__(self, text):
        return self.pattern.sub(lambda match: self.forms[match.group(0)], text) if self.pattern else text


def tidy(text):
    # Japanese sets a space after ！ and ？ inside a line, where Chinese text runs on.
    return SPACED.sub("", corner_quotes(text).translate(str.maketrans(MARKS)))


def unchanged(text):
    return text


@dataclass
class Task:
    rules: str
    pending: dict[str, list[str]]
    validate: Callable[[str, str], None]
    save: Callable[[str, dict[str, str]], None]
    examples: Callable[[str], dict[str, str]]
    speakers: dict[str, dict[str, str]] = field(default_factory=dict)
    drafts: dict[str, dict[str, tuple[str, str]]] = field(default_factory=dict)
    cast: frozenset[str] = frozenset()
    polish: Callable[[str], str] = unchanged
    wording: Wording = field(default_factory=Wording)

    def summary(self):
        return {"entries": sum(map(len, self.pending.values())),
                "to_repair": sum(source in self.drafts.get(name, {}) for name, sources in self.pending.items() for source in sources),
                "characters": sum(len(source) for sources in self.pending.values() for source in sources)}


def mapped_text():
    schema, tables = master()
    for table, fields in mapping().items():
        name = snake(table)
        if name not in schema or name not in tables:
            continue
        columns = [column["name"] for column in schema[name]]
        for field_name, rule in fields.items():
            if field_name not in columns:
                continue
            targets = [entry["dict"] for entry in (rule if isinstance(rule, list) else [rule])]
            index = columns.index(field_name)
            for row in tables[name]:
                if isinstance(row[index], str) and JAPANESE.search(row[index]):
                    yield targets, row[index]


def unmapped_fields():
    schema, tables = master()
    mapped = {snake(table): fields for table, fields in mapping().items()}
    result = {}
    for name in sorted(set(schema) & set(tables)):
        for index, column in enumerate(schema[name]):
            if name != "m_ng_words" and column["name"] not in mapped.get(name, {}):
                texts = {row[index] for row in tables[name] if isinstance(row[index], str) and JAPANESE.search(row[index])}
                if texts:
                    result[f"{name}.{column['name']}"] = len(texts)
    return result


def line_breaks(text):
    # The plugin treats every spelling of a line break as one, and two translations of one line cancel each other.
    return text.replace("\\r\\n", "\n").replace("\\n", "\n").replace("\r\n", "\n").replace("\r", "\n")


def interface_gaps(dictionaries, texts):
    names = {path.parent.name for root in (dictionaries.upstream, OVERRIDES) for path in root.glob(f"*/{LANGUAGE}.json")
             if path.parent.name in (NAMES, TITLES, INTERFACE) or path.parent.name.startswith("m_") and path.parent.name != "m_ng_words"}
    known = {line_breaks(source) for name in names for source in dictionaries.get(name)}
    gap = list({line_breaks(text): text for text in reversed(texts) if line_breaks(text) not in known}.values())[::-1]
    return {INTERFACE: gap} if gap else {}


def missing(dictionaries):
    result = {}
    for targets, source in mapped_text():
        if not any(source in dictionaries.get(target) for target in targets):
            result.setdefault(targets[0], {})[source] = None
    return {name: list(sources) for name, sources in result.items()}


def novel_gaps(dictionaries, scripts):
    lines = {}
    for name, script in scripts.items():
        known = dictionaries.novel(name)
        gap = {text: speaker for text, speaker in spoken(script).items() if text not in known}
        if gap:
            lines[name] = gap
    return lines


def speakers_of(scripts):
    return list(dict.fromkeys(speaker for script in scripts.values() for speaker in spoken(script).values()
                              if speaker != PLAYER and JAPANESE.search(speaker)))


def label_gaps(dictionaries, scripts):
    known = set(supplement_names(dictionaries))
    titles = dict.fromkeys(title for script in scripts.values() for title in headings(script))
    found = {NAMES: [speaker for speaker in speakers_of(scripts) if speaker not in dictionaries.get(NAMES)],
             # The title card shows the script's own heading, which is not always the one the master data lists.
             TITLES: [title for title in titles if not any(title in dictionaries.get(name) for name in known)]}
    return {name: sources for name, sources in found.items() if sources}


def supplement_names(dictionaries):
    for root in (dictionaries.upstream, OVERRIDES):
        for path in root.glob("*/" + LANGUAGE + ".json"):
            try:
                dictionary_path(root, path.parent.name)
            except ValueError:
                continue
            yield path.parent.name


def glossary(dictionaries):
    terms = {}
    for name in sorted(set(supplement_names(dictionaries)), key=lambda value: (value != NAMES, value)):
        for source, text in dictionaries.get(name).items():
            if 2 <= len(source) <= TERM_LENGTH and "\n" not in source and KANA.search(source) and is_traditional(text):
                terms.setdefault(source, text)
    people = dictionaries.get(NAMES)
    # A batch carries only its first matching terms, so the names people go by come before everything else.
    return sorted(terms.items(), key=lambda item: (item[0] not in people, -len(item[0])))


def request(endpoint, model, key, system, payload):
    body = json.dumps({"model": model, "temperature": 0.2, "response_format": {"type": "json_object"},
                       "messages": [{"role": "system", "content": system}, {"role": "user", "content": payload}]}).encode("utf-8")
    call = urllib.request.Request(endpoint, data=body, headers={"Content-Type": "application/json", "Authorization": "Bearer " + key})
    with urllib.request.urlopen(call, timeout=180) as response:
        return json.loads(json.loads(response.read())["choices"][0]["message"]["content"])


def similar(sources, known):
    found = {}
    candidates = list(known)
    for source in sources:
        for match in difflib.get_close_matches(source, candidates, n=2, cutoff=0.5):
            found[match] = known[match]
    return list(found.items())[:EXAMPLES]


def instructions(rules, sources, speakers, terms, examples, wording=()):
    joined = "\n".join([*sources, *(speakers.get(source, "") for source in sources)])
    system = COMMON_RULES + "\n" + rules
    used = [(source, text) for source, text in terms if source in joined][:TERMS]
    if used:
        system += "\n术语表：\n" + "\n".join(f"{source} = {text}" for source, text in used)
    if wording:
        system += "\n固定写法：\n" + "\n".join(dict.fromkeys(
            f"{word} = {form}" if who is None else f"{who or NARRATION}：{word} = {form}" for who, word, form in wording))
    found = similar(sources, examples)
    if found:
        system += "\n参考译例：\n" + json.dumps(dict(found), ensure_ascii=False)
    return system


def entry(source, speakers, drafts):
    draft, problem = drafts.get(source, ("", ""))
    if source not in speakers and not draft:
        return source
    item = {"text": source}
    if source in speakers:
        item["who"] = speakers[source]
    if draft:
        item.update(draft=draft, problem=problem)
    return item


def translate_batch(sources, system, speakers, drafts, settle, send):
    try:
        answer = send(system, json.dumps({str(index): entry(source, speakers, drafts) for index, source in enumerate(sources)}, ensure_ascii=False))
    except Exception as error:
        return {}, {source: (drafts.get(source, ("", ""))[0], type(error).__name__) for source in sources}
    accepted, refused = {}, {}
    for index, source in enumerate(sources):
        text = answer.get(str(index)) if isinstance(answer, dict) else None
        text = text.get("text") if isinstance(text, dict) else text
        try:
            accepted[source] = settle(source, text)
        except ValueError as error:
            refused[source] = (text if isinstance(text, str) else "", str(error))
    return accepted, refused


def batches(sources, size, characters):
    current, length = [], 0
    for source in sources:
        if current and (len(current) >= size or length + len(source) > characters):
            yield current
            current, length = [], 0
        current.append(source)
        length += len(source)
    if current:
        yield current


def fill(task, terms, names, send, arguments):
    pending, drafts, failures = task.pending, task.drafts, {}
    with ThreadPoolExecutor(arguments.workers) as pool:
        for attempt in range(arguments.attempts):
            # The last try sends each line alone, without examples or the name check, so a stubborn line cannot hold the rest back.
            alone = attempt == arguments.attempts - 1
            jobs = [(name, group) for name, sources in pending.items()
                    for group in ([[source] for source in sources] if alone else batches(sources, arguments.batch_size, arguments.batch_characters))]
            if not jobs:
                break
            examples = {} if alone else {name: task.examples(name) for name in pending}

            def work(job):
                name, sources = job
                speakers = task.speakers.get(name, {})

                def settle(source, text):
                    who = speakers.get(source, name)
                    text = task.wording.settle(who, source, task.polish(text)) if isinstance(text, str) else text
                    task.validate(source, text)
                    task.wording.check(who, source, text)
                    if not alone:
                        names.check(source, text)
                    return text

                wording = [(speakers.get(source), *pair) for source in sources for pair in task.wording.notes(speakers.get(source, name), source)]
                system = instructions(task.rules, sources, speakers, terms, examples.get(name, {}), wording)
                return name, *translate_batch(sources, system, speakers, drafts.get(name, {}), settle, send)

            failures = {}
            for name, accepted, refused in pool.map(work, jobs):
                if accepted:
                    task.save(name, accepted)
                if refused:
                    failures.setdefault(name, {}).update(refused)
            pending, drafts = {name: list(refused) for name, refused in failures.items()}, failures
            print(f"attempt {attempt + 1}: {sum(map(len, pending.values()))} left in {len(pending)} dictionaries", flush=True)
    return failures


def save(path, entries):
    existing = read_json(path) if path.exists() else {}
    existing.update(entries)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(existing, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def supplements(upstream, local, counts):
    known = {source: text for source, text in (read_json(upstream) if upstream.exists() else {}).items() if counts(source, text)}
    yield from ((source, text, True) for source, text in known.items())
    yield from ((source, text, False) for source, text in (read_json(local) if local.exists() else {}).items() if source not in known and text)


def master_wording(dictionaries):
    wording = Wording(**read_json(WORDING))
    # Master text has no speakers; each dictionary stands in for one, so a habit is what most dictionaries agree on.
    for name in sorted(set(supplement_names(dictionaries))):
        for source, text, upstream in supplements(dictionary_path(dictionaries.upstream, name), dictionary_path(OVERRIDES, name), translated):
            wording.learn(name, source, text, upstream)
    return wording


def novel_wording(dictionaries, scripts):
    wording, file = Wording(**read_json(WORDING)), LANGUAGE + ".json"
    for name, script in scripts.items():
        speakers = spoken(script)
        for source, text, upstream in supplements(dictionaries.upstream / "novels" / name / file, NOVELS / name / file, lambda source, text: bool(text)):
            if source in speakers:
                wording.learn(speakers[source], source, text, upstream)
    return wording


def master_task(dictionaries, pending, spellings, wording):
    return Task(MASTER_RULES, pending, validate_master, lambda name, entries: save(dictionary_path(OVERRIDES, name), entries),
                dictionaries.get, drafts=dictionaries.rejected, polish=spellings, wording=wording)


def novel_task(dictionaries, lines, spellings):
    # Speakers include plain nouns such as staff or a memo, so only the characters the master data names keep one fixed spelling.
    cast = frozenset(source for targets, source in mapped_text() if NAMES in targets)
    return Task(NOVEL_RULES, {name: list(gap) for name, gap in lines.items()}, validate_novel,
                lambda name, entries: save(NOVELS / name / (LANGUAGE + ".json"), entries),
                dictionaries.novel, speakers=lines, drafts=dictionaries.rejected, cast=cast, polish=lambda text: spellings(tidy(text)),
                wording=dictionaries.wording)


def main():
    parser = argparse.ArgumentParser(description="Report or translate master and novel text that has no Traditional Chinese entry")
    parser.add_argument("--translate", action="store_true")
    parser.add_argument("--novels", action="store_true", help="work on novel lines and speaker names instead of master text")
    parser.add_argument("--endpoint", default="https://api.deepseek.com/chat/completions")
    parser.add_argument("--model", default="deepseek-flash")
    parser.add_argument("--key-variable", default="DEEPSEEK_API_KEY")
    parser.add_argument("--batch-size", type=int, default=30)
    parser.add_argument("--batch-characters", type=int, default=2400)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--attempts", type=int, default=4)
    parser.add_argument("--only", nargs="*", default=None, metavar="DICTIONARY")
    arguments = parser.parse_args()
    dictionaries, spellings = Dictionaries(), Spellings(read_json(SPELLINGS))
    habits = master_wording(dictionaries)
    if arguments.novels:
        # A speaker's habits come from every script they appear in, not only the ones being worked on.
        staged = dict(staged_scripts(default_data_dir()))
        scripts = {name: script for name, script in staged.items() if arguments.only is None or name in arguments.only}
        dictionaries.wording = novel_wording(dictionaries, staged)
        dictionaries.speakers = {name: spoken(script) for name, script in scripts.items()}
        labels, lines = label_gaps(dictionaries, scripts), novel_gaps(dictionaries, scripts)
        tasks = [master_task(dictionaries, labels, spellings, habits), novel_task(dictionaries, lines, spellings)]
        report = {"scripts": len(lines), "speaker_names": len(labels.get(NAMES, ())), "titles": len(labels.get(TITLES, ()))}
    else:
        gaps = {**missing(dictionaries), **interface_gaps(dictionaries, interface_texts(default_data_dir()))}
        pending = {name: sources for name, sources in gaps.items() if arguments.only is None or name in arguments.only}
        tasks = [master_task(dictionaries, pending, spellings, habits)]
        report = {"dictionaries": {name: len(sources) for name, sources in sorted(pending.items(), key=lambda item: -len(item[1]))},
                  "unmapped_fields": unmapped_fields()}
    report.update(tasks[-1].summary())
    if not arguments.translate:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return
    key = os.environ.get(arguments.key_variable)
    if not key:
        raise SystemExit(f"Set {arguments.key_variable} to the API key before translating")
    send = lambda system, payload: request(arguments.endpoint, arguments.model, key, system, payload)
    failures = {}
    for task in tasks:
        if task.pending:
            names = Names({name: text for name, text in dictionaries.get(NAMES).items() if name in task.cast})
            failures.update(fill(task, glossary(dictionaries), names, send, arguments))
            dictionaries.forget(task.pending)
    print(json.dumps({"requested": sum(task.summary()["entries"] for task in tasks), "left": sum(map(len, failures.values())),
                      "reasons": {name: sorted({reason for _, reason in refused.values()})[:5] for name, refused in failures.items()}},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
