# Story translation table

[简体中文](README.zh-CN.md)

These scripts build `source/server/content/story_zh.json.gz`, the Chinese for story lines that no retail pack
translates (see [docs/LANGUAGES.md](../../../docs/LANGUAGES.md), Story coverage). The
committed table is their output, so the phone needs none of this.

- `glossary.json` is the glossary, English → 繁體中文. It holds about 6,000 official names from the game's
  unit, area and item tables and the retail speaker names, and 755 terms from the Haiku term pass. Every
  translation batch gets the entries it uses.
- `accepted.json` lists reviewed lines that keep Latin letters on purpose (titles, labels, puzzle answers).
- `fix_names.py` holds the reviewed name fixes (`FIXES`) for names that came out differently in different
  batches.

Intermediate files go to `work/` (ignored by git) or to `$STORY_MT_WORK`. Run the steps in order from this
folder, with Python 3.10 or newer:

| Step | Command | Output in `work/` |
| --- | --- | --- |
| 1 | `python scan.py` | `scan.json`: every story row of the phone's packs (data-002 to data-006 in `data/latest.json`, read by HTTP range) |
| 2 | `python fetch_retail.py [threads]` | `retail/`: the `_sg` rows of each pack's retail copy from the archive.org archive (about 3.8 GB downloaded, about 100 MB kept) |
| 3 | `python collect.py` | `rows.json`: official rows to ship (map lines, reworded lines) and the rows to translate; `teller_names.json` |
| 4 | `python glossary.py` | `gloss_official.json`, `term_candidates.json` (downloads three Chinese name tables into `zhcache/`) |
| 5a | `python terms_prep.py` | `terms/NNN.txt`: 50 candidate terms each, with official and untranslated example lines |
| 5b | `wf_terms.js` (see below) | `terms_out/NNN.txt` |
| 5c | `python merge_terms.py` | writes `glossary.json` here |
| 6a | `python build_batches.py [size]` | `batches/NNNN.txt` (80 unique lines each), `batches/index.json` |
| 6b | `wf_translate.js` (see below) | `out/NNNN.txt` |
| 6c | `python validate.py` | `translations.json`, `failed.json` |
| 6d | `python retry.py`, then 6b with the printed batch name and 6c again | `batches/retryN.txt` |
| 7 | `python fix_names.py` | `translations.json`, names made consistent |
| 8 | `python build_table.py` | writes `source/server/content/story_zh.json.gz` |

Steps 5a to 5c rebuild the glossary from nothing and need a new term pass. To change one rendering, edit
`glossary.json` and start again at 6a.

## Translation runs (5b, 6b)

`wf_terms.js` and `wf_translate.js` are Claude Code workflow scripts. Each agent (Claude Haiku) reads one
input file and writes one output file of `N<TAB>text` lines. Run them with the Workflow tool, passing
`args` such as `{"dir": "<absolute path of work>", "names": ["0000", "0001"]}`. The names are file names
without `.txt`, from `terms/` or from the keys of `batches/index.json`. The prompts hold the style rules:
the official Taiwan wording, at most 16 characters a line, 「」 quotes, …… for ellipses, tags kept in order.

## Checks

- `python e2e_fetch.py`, then `python e2e_run.py`: patches three real story packs (an event, a map and an
  unreleased SPR scene) in Traditional and Simplified Chinese, counts the lines still in English, and
  checks that reverting restores the files byte for byte.
- `python -m unittest test_language` in `source/exvius`.
- Steps 6c to 8 on the 2026-11 run's work files rebuild the committed table byte for byte.
