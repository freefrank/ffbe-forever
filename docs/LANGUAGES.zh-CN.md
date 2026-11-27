# 游戏语言选项

[English](LANGUAGES.md)

在 App 里打开系统设置（Forever System Settings），选 **Language / 語言**。浏览器控制面板（`http://localhost:8080`）上也有同样的 **Game Language / 遊戲語言** 卡片，点开是 `/language` 页面。两处都可以在英文和原版国际服的其他语言之间切换：繁體中文、한국어、Français、Deutsch、Español、ภาษาไทย、Bahasa Indonesia，另外还有简体中文。

## 简体中文

国际服本身没有简体中文。**简体中文**与繁體中文使用同一份存档下载，在手机上转换：文本表、剧情、公告、邮件、卡池名称和 App 页面都会转换。转换使用 OpenCC 的台湾繁体到大陆简体规则（先转词组，如 記憶體 → 内存，再转单字；词典在 `source/server/content/opencc/`，Apache License 2.0），然后用 `content/language_ui.json` 里的 `zh-Hans-terms` 表替换大陆版（2019 年）写法不同的人名，例如 萨菲罗斯、赛西尔。大陆版其余用词基本沿用台版，所以这张表很短（对照的是 [灰机 wiki FFBE 站](https://wiki.biligame.com/ffbe1)）。图片里的文字仍是繁体。在繁體中文和简体中文之间切换不会重新下载。

## 原理

国际服客户端始终读取英文文件，并显示第一列文本。选择语言后，手机上的英文文件会被改写成目标语言，所有改动都可以还原：

| 内容 | 来源 | 手机上的改动 |
| --- | --- | --- |
| 菜单、兵员、道具、技能、任务名称和说明、战斗对话（`localized_texts/en/*.dat`） | archive.org 上公开的[停服 CDN 存档](https://archive.org/details/ffbe-eos-contentserver-archive)中该语言的官方文本表 | 按行合并进手机上的表。存档里该行的英文和手机上的英文一致时才翻译，本项目新增或改写的文本保持英文。 |
| 带文字的图片（`en/sd/*.cpk`） | 存档中该语言的图片包 | 只替换未改动的官方英文图片包，本项目修复或新增的保留原样。 |
| 剧情（`common_lang/sd/*.cpk`） | 每个 `*_sg.txt` 剧本都有 8 种语言的列。手机上大部分活动剧情是从 Memorial 补回的，只有英文；存档里对应的官方剧情包带官方译文 | 把所选语言列复制到英文列，再把 TOC 条目指向改写后的文件。原始 TOC 会保存下来。只有英文的活动剧情会下载官方剧情包，只保留剧本行（`cache/story/*.json`），两边英文一致（忽略游戏指令和换行），或者只是改写过的同一句（同一行、同样的说话人）时使用官方译文。官方剧情包没有译文的台词来自 `content/story_zh.json.gz`（仅中文，见“剧情覆盖”）。 |

- **下载量**：第一种语言约 0.9 GB：繁体中文的 114 MB 文本表和 167 个图片包，加上约 370 MB 官方活动剧情（之后的语言共用）。同时下载 6 个文件。
- **剧情覆盖**：所有剧情包都和官方版本逐行比对过。约 68,000 行只有英文的活动台词和官方英文一致，在手机上直接用官方译文。中文还有 `content/story_zh.json.gz`（约 1 MB）补齐剩下的部分：
  - 约 14,600 行城镇地图对话和 7,000 行改写过的活动台词，使用官方中文（所以不用下载地图图片）；
  - 约 21,500 行（去重后 16,500 句）官方没有译文的台词，即国际服从未上线的剧情。由 Claude Haiku 机器翻译：剧情包里保留了日文原文的从日文翻，否则从英文翻；人名地名用从游戏数据表和官方剧本整理的词典统一；
  - 约 3,000 个说话人名字，同样来自这份词典。

  每一行只在手机上的英文与翻译时的英文一致时才替换。其他语言只用官方剧情包补。
- **下载来源**：直接从 archive.org 逐个下载，不连接其他地方。
- **重启**：切换后要重启游戏，客户端启动时才载入文本。
- **切回英文**：切回 English 会原样恢复原始文件。原文件是移走保存，不是复制。
- **数据更新**：数据更新覆盖了已翻译的文件时，保留新的英文文件，下次启动时在后台重新翻译。
- **删除数据**：「Delete Downloaded Language Data」可以删除不再使用的语言数据。

## 公告、邮件、卡池和 App 页面

切换到繁體中文后，下面这些也会翻译：

- 公告列表、公告详情页和邮件，在服务端发出时翻译。
- 召唤和活动存档菜单里的卡池名称和说明。
- App 的系统设置、浏览器控制台和召唤出现概率页面。

兵员、道具、地区和卡池名称取自游戏自带的中文表。固定句子（概率、消耗、日期、礼物说明）用 `exvius_language.py` 里的模板，App 页面用 `content/language_ui.json`。页面在发出时翻译，之后页面脚本新写入的文字由一段小脚本翻译。存档仍保存英文，`SG_DAILY_LOGIN_TITLE` 这类客户端文本键不会改动。游戏表里没有的卡池和活动名称（社区卡池、按月存档、系列作品名）在 `content/language_ui.json` 里人工翻译。图片里的英文和玩家自己写的文字保持英文。其他语言下这些文字仍是英文。

## 游戏自带的选项语言

Global 客户端的选项菜单只能在 English 和 中文 之间切换（`P_GS_ACTIVE_LANGUAGES`）。在那里选中文后，客户端会改读单独的 `zh` 文件、版本表和下载列表，而本项目的修复只做在英文文件上。剧情也会改显示中文那一列，而从 Memorial 下载恢复的剧情里那一列是日文。所以这个选项保持英文，请改用系统设置里的 **Language / 語言**。切换到其他语言后，选项菜单语言按钮旁的说明（`MENUSETTING_LANG_EXPL`，原文是“Current Language”）会提示这一点，例如 请到系统设置切换（`exvius_language.py` 里的 `TEXT_OVERRIDES`）。

## 仍是英文的部分

- 官方表里没有的文本，比如本项目自己的活动、卡池和提示（公告和邮件除外，见上文）。
- 中文以外的语言里，官方剧情包没有译文的台词（见上文“剧情覆盖”）。
- APK 内少量启动文字（`assets/localized_texts/*/0ThfQQWd.csv`）。
- 控制面板和日志里由服务端显示的名称。服务端逻辑按英文名匹配，所以不改服务端的表。

## 构建 APK

已发布的 FFBE-Forever APK 里的服务端代码比本仓库 `main` 新，所以不从源码重建，而是把语言功能加到已发布的 APK 上：

```
python scripts/build_language_apk.py --base FFBE-Forever.apk --out out/FFBE-Forever-language.apk \
    --zipalign <build-tools>/zipalign --apksigner <build-tools>/apksigner --keystore signing.jks
```

脚本会做这些事：
- 往 `assets/chaquopy/app.imy` 里加入 `exvius_language.py`、`client_manifest.py` 和存档索引；
- 在 APK 自带的 `capture_server.py` 里加两条路由；在回复处理链之后加一处钩子，翻译公告和邮件（`reply_hook`）；再加一处钩子，翻译服务端生成的游戏内页面（`localize_page`）；再加一处钩子，把「Language」分类加进它返回的设置页（App 的 WebView 打开的是 `/settings2`，即 `settings_v2.py`；分类是在 HTML 输出时加上的，不改这个文件）；
- 在 `android_game.py` 里加启动钩子，在 `settings_ui.py` 里加控制面板入口；
- 对齐并签名。

签名前要先在环境变量里设置 `KEYSTORE_PASSWORD`。GitHub Actions 工作流 `build-language-apk.yml` 做同样的事，用 `KEYSTORE_BASE64` 和 `KEYSTORE_PASSWORD` 两个 secret，并发布 release。

APK 用你自己的密钥签名，不是官方签名，Android 不允许直接覆盖安装官方版。要先卸载官方版（先备份存档），卸载后游戏数据需要重新下载。

## 维护说明

- `source/server/exvius_language.py`：合并、CPK 修改、应用和还原、启动修复、`/api/language` 接口，设置页里的语言分类（`inject_settings`），以及公告和邮件的翻译（`reply_hook`）。
- `source/server/content/language_archive_index.json`：用到的存档文件清单，用 `python source/exvius/build_language_index.py` 重新生成。
- `source/exvius/story_mt/`：生成 `content/story_zh.json.gz` 的脚本和词典（`glossary.json`），步骤见其中的 README。
- 文本表密钥在手机上从已安装的 `libgame.so` 读取，它和原版完全相同（`client_manifest.py`）。
- `source/exvius/test_language.py`：用合成数据测试合并、CPK 修改和应用/还原的往返。
- 做法参考了 [ffbe-offline-localization](https://github.com/S0524/ffbe-offline-localization)（GPL-3.0）：文本表行写成 `key^译文^译文`，剧情文件追加后改写 TOC。这里的代码是独立实现。
- 尚未在真机上验证：手机端读取密钥、下载速度，以及第一次完整切换。
