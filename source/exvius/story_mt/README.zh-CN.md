# 剧情翻译表

[English](README.md)

这些脚本生成 `source/server/content/story_zh.json.gz`，也就是零售版剧情包都没有翻译的那些剧情的中文（见
[docs/LANGUAGES.zh-CN.md](../../../docs/LANGUAGES.zh-CN.md) 的剧情覆盖部分）。仓库里的表就是它们的产物，手机上用不到这些脚本。

- `glossary.json` 是词典，英文 → 繁體中文。包含游戏兵员、地区、道具表和零售版说话人里的约 6000 个官方名称，以及 Haiku
  术语环节补充的 755 个词条。每个翻译批次只附带它用到的词条。
- `accepted.json` 是审过的、有意保留拉丁字母的句子（标题、标签、谜题答案）。
- `fix_names.py` 里的 `FIXES` 是审过的人名修正，用来统一不同批次译法不一致的名字。

中间文件放在 `work/`（git 忽略），或 `$STORY_MT_WORK` 指定的目录。在本目录下按顺序运行，需要 Python 3.10 以上：

| 步骤 | 命令 | `work/` 里的产物 |
| --- | --- | --- |
| 1 | `python scan.py` | `scan.json`：手机剧情包的每一行（`data/latest.json` 里的 data-002 到 data-006，按 HTTP range 读取） |
| 2 | `python fetch_retail.py [线程数]` | `retail/`：每个包在 archive.org 存档里的零售版的 `_sg` 行（下载约 3.8 GB，保留约 100 MB） |
| 3 | `python collect.py` | `rows.json`：直接使用的官方行（地图对话、改写过的行）和待翻译的行；`teller_names.json` |
| 4 | `python glossary.py` | `gloss_official.json`、`term_candidates.json`（下载三张中文名称表到 `zhcache/`） |
| 5a | `python terms_prep.py` | `terms/NNN.txt`：每份 50 个候选词，附官方和待译例句 |
| 5b | `wf_terms.js`（见下） | `terms_out/NNN.txt` |
| 5c | `python merge_terms.py` | 写入本目录的 `glossary.json` |
| 6a | `python build_batches.py [每批行数]` | `batches/NNNN.txt`（每批 80 个不重复句子）、`batches/index.json` |
| 6b | `wf_translate.js`（见下） | `out/NNNN.txt` |
| 6c | `python validate.py` | `translations.json`、`failed.json` |
| 6d | `python retry.py`，再用它打印的批次名跑 6b，然后重跑 6c | `batches/retryN.txt` |
| 7 | `python fix_names.py` | `translations.json`，统一人名 |
| 8 | `python build_table.py` | 写入 `source/server/content/story_zh.json.gz` |

5a 到 5c 会从零重建词典，需要重新跑术语环节。只想改某个译名时，直接改 `glossary.json`，从 6a 重新开始。

## 翻译运行（5b、6b）

`wf_terms.js` 和 `wf_translate.js` 是 Claude Code 的 workflow 脚本。每个 agent（Claude Haiku）读一个输入文件，写一个
`N<TAB>译文` 格式的输出文件。用 Workflow 工具运行，`args` 形如
`{"dir": "<work 的绝对路径>", "names": ["0000", "0001"]}`。名字是不带 `.txt` 的文件名，来自 `terms/` 或
`batches/index.json` 的键。提示词里写了风格规则：台湾官方用语、每行最多 16 字、「」引号、……表示省略、标签按原顺序保留。

## 检查

- `python e2e_fetch.py`，再 `python e2e_run.py`：用繁体和简体中文给三个真实剧情包（一个活动、一个地图、一个未上线的 SPR
  剧情）打补丁，统计仍是英文的行，并检查还原后文件逐字节一致。
- 在 `source/exvius` 下运行 `python -m unittest test_language`。
- 用 2026-11 那次运行的中间文件跑 6c 到 8，能逐字节重建仓库里的表。
