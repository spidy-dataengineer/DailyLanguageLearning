"""Build content/data/ from the downloaded word lists and dictionaries. Run by hand to refresh them:

    python content/prepare_sources.py <download_dir>

Korean (2026-12-17): `python content/prepare_sources.py --korean <dir>` with krdict_json_20261119.zip and
learning_vocab_2003.txt makes content/data/krdict.tsv.gz.

The folder needs eng_sentences.tsv.bz2 and cmn_sentences.tsv.bz2 (tatoeba.org/en/downloads),
cedict_1_0_ts_utf-8_mdbg.txt.gz (mdbg.net), {TSL,NAWL}_12_lemmatized_for_teaching.csv (newgeneralservicelist.com)
and octanove-vocabulary-profile-c1c2-1.0.csv (github.com/openlanguageprofiles/olp-en-cefrj).
Licences and attribution: content/data/README.md.
"""
import bz2
import csv
import os
import re
import shutil
import sys

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
EN_WORDS = (5, 15)  # sentence length a card can use
ZH_MAX_CHARS = 30
PER_WORD = 8  # English sentences kept per list word; all 2 million would not fit in the repo


def lemma_rows(path):
    """Each non-comment line is the headword and its inflected forms."""
    with open(path, encoding="latin-1") as f:
        for line in f:
            forms = [w.strip().lower() for w in line.split(",") if w.strip()]
            if forms and not forms[0].startswith("#"):
                yield forms


def octanove_rows(path):
    """(CEFR level, headword, forms) for each word of the Octanove C1/C2 list once; "harbor/harbour" spellings are forms."""
    seen = set()
    with open(path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            forms = [w.strip().lower() for w in row["headword"].split("/") if w.strip()]
            if forms and forms[0] not in seen:
                seen.add(forms[0])
                yield row["CEFR"], forms[0], forms


def main(src):
    os.makedirs(OUT, exist_ok=True)
    wanted = {}  # inflected form -> headwords wanting a sentence with it
    with open(os.path.join(OUT, "wordlist_en.tsv"), "w", encoding="utf-8", newline="\n") as out:
        for name in ("TSL", "NAWL"):
            for forms in lemma_rows(os.path.join(src, f"{name}_12_lemmatized_for_teaching.csv")):
                out.write(f"{name}\t{forms[0]}\t{','.join(forms)}\n")
                for form in forms:
                    wanted.setdefault(form, set()).add(forms[0])
        for level, word, forms in octanove_rows(os.path.join(src, "octanove-vocabulary-profile-c1c2-1.0.csv")):
            out.write(f"{level}\t{word}\t{','.join(forms)}\n")

    kept = {}
    with bz2.open(os.path.join(src, "eng_sentences.tsv.bz2"), "rt", encoding="utf-8") as f, \
            open(os.path.join(OUT, "tatoeba_eng.tsv"), "w", encoding="utf-8", newline="\n") as out:
        for line in f:
            sid, _, text = line.rstrip("\n").split("\t", 2)
            if not EN_WORDS[0] <= len(text.split()) <= EN_WORDS[1]:
                continue
            heads = {h for w in re.findall(r"[a-z']+", text.lower()) for h in wanted.get(w, ())}
            heads = [h for h in heads if kept.get(h, 0) < PER_WORD]
            if heads:
                for h in heads:
                    kept[h] = kept.get(h, 0) + 1
                out.write(f"{sid}\t{text}\n")

    with bz2.open(os.path.join(src, "cmn_sentences.tsv.bz2"), "rt", encoding="utf-8") as f, \
            open(os.path.join(OUT, "tatoeba_cmn.tsv"), "w", encoding="utf-8", newline="\n") as out:
        for line in f:
            sid, _, text = line.rstrip("\n").split("\t", 2)
            if len(text) <= ZH_MAX_CHARS:
                out.write(f"{sid}\t{text}\n")

    shutil.copy(os.path.join(src, "cedict_1_0_ts_utf-8_mdbg.txt.gz"), os.path.join(OUT, "cedict.txt.gz"))


KRDICT_ZIP = "krdict_json_20261119.zip"  # krdict.korean.go.kr 사전 내려받기, JSON (2026-11-19 판)
VOCAB_2003 = "learning_vocab_2003.txt"  # 국립국어원 한국어 학습용 어휘 목록 (2003), cp949
KRDICT_COLUMNS = ("word", "homonym", "kind", "pos", "grade", "level", "origin", "pron", "senses", "ko_def", "en", "zh",
                  "sentence_ex", "dialog_ex", "rank2003")
# The 2003 list's part-of-speech marks, as the dictionary spells them (보 = 보조 동사 or 보조 형용사).
POS_2003 = {"명": ("명사",), "동": ("동사",), "형": ("형용사",), "부": ("부사",), "의": ("의존 명사",), "관": ("관형사",),
            "대": ("대명사",), "수": ("수사",), "감": ("감탄사",), "보": ("보조 동사", "보조 형용사")}


def _feats(node) -> dict:
    found = node.get("feat", []) if isinstance(node, dict) else []
    return {f["att"]: f.get("val", "") for f in ([found] if isinstance(found, dict) else found)
            if isinstance(f, dict) and "att" in f}


def _listed(node) -> list:
    return node if isinstance(node, list) else [node] if node else []


def ko_level(kind: str, grade: str, g2003: str) -> str:
    """KO1–KO6 for a word or phrase (language-quiz docs/language-courses-2026-12-09/levels.md, owner 2026-12-09):
    the dictionary's grade, split by whether the 2003 learning list has the word (KO1 takes only its grade A).
    Grammar, idioms, proverbs and ungraded words get none: the card job judges them."""
    if kind != "word":
        return ""
    if grade == "초급":
        return "KO1" if g2003 == "A" else "KO2"
    if grade == "중급":
        return "KO3" if g2003 else "KO4"
    if grade == "고급":
        return "KO5" if g2003 else "KO6"
    return ""


def korean(src):
    """content/data/krdict.tsv.gz: one line per entry of 한국어기초사전 (CC BY-SA 2.0 KR), affixes left out, with
    the card kind (language-quiz docs/language-courses.md 5절), the level, the first sense's Korean definition,
    English and Chinese words and one sentence and one dialogue example, and the 2003 list's frequency rank."""
    import gzip
    import json
    import zipfile

    vocab = {}  # (word, part of speech) -> [(hanja, grade, rank)]
    with open(os.path.join(src, VOCAB_2003), encoding="cp949") as f:
        next(f)
        for line in f:
            cells = line.rstrip("\r\n").split("\t")
            if len(cells) < 5 or not cells[0].strip().isdigit():
                continue
            rank, word, pos, hanja, grade = cells[:5]
            for name in POS_2003.get(pos, ()):
                vocab.setdefault((re.sub(r"\d+$", "", word), name), []).append((hanja, grade, int(rank)))

    rows = []
    with zipfile.ZipFile(os.path.join(src, KRDICT_ZIP)) as z:
        for name in sorted(z.namelist(), key=lambda n: int(n.split("_")[0])):
            for entry in json.load(z.open(name))["LexicalResource"]["Lexicon"]["LexicalEntry"]:
                info = _feats(entry)
                unit, pos = info.get("lexicalUnit", ""), info.get("partOfSpeech", "")
                if pos == "접사":
                    continue
                kind = {"관용구": "idiom", "속담": "proverb", "문법‧표현": "grammar"}.get(unit, "grammar" if pos == "어미" else "word")
                word = _feats(_listed(entry.get("Lemma"))[0])["writtenForm"]  # a list when it has variant spellings
                sounds = [_feats(w).get("pronunciation", "") for w in _listed(entry.get("WordForm"))]
                senses = _listed(entry.get("Sense"))
                first = senses[0] if senses else {}
                equivalents = {_feats(e).get("language"): _feats(e).get("lemma", "") for e in _listed(first.get("Equivalent"))}
                examples = [_feats(x) for s in senses for x in _listed(s.get("SenseExample"))]
                sentence = next((x["example"] for x in examples if x.get("type") == "문장"), "")
                dialog = next((x["example"] for x in examples if x.get("type") == "대화"), "")
                rows.append({"word": word, "homonym": info.get("homonym_number", "0"), "kind": kind, "pos": pos,
                             "grade": info.get("vocabularyLevel", ""), "origin": info.get("origin", ""),
                             "pron": "/".join(p for p in sounds if p), "senses": str(len(senses)),
                             "ko_def": _feats(first).get("definition", ""), "en": equivalents.get("영어", ""),
                             "zh": equivalents.get("중국어", ""), "sentence_ex": sentence, "dialog_ex": dialog})

    # The 2003 list names each word with its part of speech and a note: the hanja of a Sino-Korean word with "-" for
    # its native part (可能-), or a usage hint (~ 차다). A homonym takes the line whose hanja matches its own, a line
    # with no hanja the first entry left, native words first.
    def hanja_of(text: str) -> str:
        return "".join(re.findall(r"[\u4e00-\u9fff]", text))

    by_word: dict[tuple, list] = {}
    for r in rows:
        by_word.setdefault((r["word"], r["pos"]), []).append(r)
    for key, lines in vocab.items():
        same = by_word.get(key, [])
        for note, grade, rank in sorted(lines, key=lambda line: not hanja_of(line[0])):
            hanja = hanja_of(note)
            left = [r for r in same if "rank2003" not in r]
            pick = next((r for r in left if hanja and hanja_of(r["origin"]) == hanja), None) if hanja else \
                next((r for r in sorted(left, key=lambda r: bool(hanja_of(r["origin"])))), None)
            if pick:
                pick["g2003"], pick["rank2003"] = grade, str(rank)
    with gzip.open(os.path.join(OUT, "krdict.tsv.gz"), "wt", encoding="utf-8", newline="\n") as out:
        out.write("\t".join(KRDICT_COLUMNS) + "\n")
        for r in rows:
            r["level"] = ko_level(r["kind"], r["grade"], r.get("g2003", ""))
            r.setdefault("rank2003", "")
            out.write("\t".join(re.sub(r"[\t\r\n]+", " ", r[c]) for c in KRDICT_COLUMNS) + "\n")
    print(f"krdict.tsv.gz: {len(rows)} entries, {sum(1 for r in rows if r['rank2003'])} in the 2003 list")


if __name__ == "__main__":
    if sys.argv[1] == "--korean":
        korean(sys.argv[2])
    else:
        main(sys.argv[1])
