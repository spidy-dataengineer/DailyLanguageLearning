# content/data — 출처와 이용 조건

`content/prepare_sources.py` 가 만든 파일. 2026-11-03 내려받음 (Octanove 2026-12-01). 공개 앱 낼 때 앱 안에도 출처 표시 필요.

| 파일 | 원본 | 조건 |
|---|---|---|
| `tatoeba_eng.tsv`, `tatoeba_cmn.tsv` | Tatoeba, https://tatoeba.org/en/downloads | CC BY 2.0 FR (일부 CC0). 문장 번호 링크로 작성자 확인 가능 |
| `wordlist_en.tsv` | TSL 1.2, NAWL 1.2, https://www.newgeneralservicelist.com/ | CC BY-SA 4.0 |
| `wordlist_en.tsv` 의 `C1`·`C2` 줄 | Octanove C1/C2 낱말 목록 1.0, https://github.com/openlanguageprofiles/olp-en-cefrj | CC BY-SA 4.0 |
| `cedict.txt.gz` | CC-CEDICT, https://www.mdbg.net/chinese/dictionary?page=cc-cedict | CC BY-SA 4.0 |
| `krdict.tsv.gz` (2026-12-17, `prepare_sources.py --korean`) | 국립국어원 한국어기초사전 JSON 2026-11-19 판 (https://krdict.korean.go.kr), 레벨 나누기에 국립국어원 한국어 학습용 어휘 목록 (2003) | 기초사전 CC BY-SA 2.0 KR (https://kdict.korean.go.kr/info/copyright), 어휘 목록 공공누리 1유형. 카드 Source `한국어기초사전` |
| `krdict-skip.json` (2026-12-21) | 한국어 카드 한 번에 채우기 (12-20) 가 안 만들기로 한 `krdict.tsv.gz` 의 `word` 3,778개. 이유는 language-quiz `docs/language-courses-2026-12-20/skip-reasons.jsonl`. 매일 한국어 후보에서 뺌 (`sources.krdict_skipped`) | 우리 판단 목록, 사전 글 없음 |
| `ko-official.tsv` (2026-12-22) | 낱말과 급 9,578줄, 많이 쓰는 순. 급은 국립국어원 국제 통용 한국어 표준 교육과정 1~6급 목록 (2017, https://www.korean.go.kr/front/reportData/reportDataView.do?mn_id=207&report_seq=932), 순서는 wordfreq (Robyn Speer, https://github.com/rspeer/wordfreq), 한 글자 낱말은 조사·어미와 섞여 세어져 맨 뒤. 급이 여럿인 낱말 372개와 기초사전에 없는 것은 뺌. 매일 한국어 낱말 후보와 급이 여기서 나옴 (`sources.ko_words`) | 급 공공누리 1유형, 순서 CC BY-SA 4.0 |

- 문장 파일은 원본 일부: 영어 5~15단어 중 목록 단어당 최대 8문장, 중국어 30자 이하
- CC BY-SA 자료를 고쳐 공개하면 같은 조건으로 공개해야 함. 카드 Source 칸으로 구분
