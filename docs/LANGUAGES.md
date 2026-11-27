# Game language option

[简体中文](LANGUAGES.zh-CN.md)

In the app, open the System settings (Forever System Settings) and choose **Language / 語言**. The
browser dashboard (`http://localhost:8080`) has the same option as a **Game Language** card, which opens
`/language`. Either one switches the game between English and the other languages of the original
Global client: 繁體中文, 한국어, Français, Deutsch,
Español, ภาษาไทย and Bahasa Indonesia, plus 简体中文.

## Simplified Chinese

The Global client never had Simplified Chinese. **简体中文** uses the same archive download as 繁體中文
and converts it on the phone: text tables, story scenes, announcements, mail, banner names and the app
pages. The conversion is OpenCC's Taiwan-to-mainland chain (phrases such as 記憶體 → 内存, then single
characters; dictionaries in `source/server/content/opencc/`, Apache License 2.0), followed by the
`zh-Hans-terms` table in `content/language_ui.json` for names the mainland release (2019) wrote
differently, such as 萨菲罗斯 and 赛西尔. The mainland release otherwise kept the Taiwan wording, so the list
is short (checked against the [FFBE wiki on biligame](https://wiki.biligame.com/ffbe1)). Images keep their Traditional Chinese text. Switching between 繁體中文 and 简体中文 downloads
nothing new.

## How it works

The Global client always reads its English files and shows the first text column. Choosing a language
rewrites those English files on the phone, and every change can be undone:

| Content | Source | What changes on the phone |
| --- | --- | --- |
| Menus, unit, item, ability and quest names, descriptions, battle dialogue (`localized_texts/en/*.dat`) | The retail table for that language, from the public [end-of-service CDN archive](https://archive.org/details/ffbe-eos-contentserver-archive) on archive.org | Merged into the phone's own table row by row. A row is translated only if the archive's English matches the phone's English, so text this project added or reworded stays English. |
| Images with text (`en/sd/*.cpk`) | The archive's pack for that language | Swapped in only for untouched retail English packs. Packs this project repaired or added are kept. |
| Story scenes (`common_lang/sd/*.cpk`) | Every `*_sg.txt` script has a cell for all eight languages. Most event scenes on the phone were restored from the Memorial download and hold English only; their retail packs in the archive hold the official translations | The chosen column is copied into the English one, and the TOC entry is repointed to the rewritten member. The original TOC is saved. For an English-only event scene, the retail pack is downloaded, only its script rows are kept (`cache/story/*.json`), and a line takes the retail translation when both copies have the same English (game commands and line breaks aside), or when the line was only reworded (same row, same speakers). Lines no retail pack translates come from `content/story_zh.json.gz` (Chinese only, see Story coverage). |

- **Download size.** About 0.9 GB for the first language: 114 MB of text tables and 167 image packs (Traditional Chinese), and about 370 MB of retail event scenes, which later languages reuse. Files download six at a time.
- **Story coverage.** Every story pack was compared with its retail copy. About 68,000 English-only event lines match the retail English and are filled on the phone. For Chinese, `content/story_zh.json.gz` (about 1 MB) covers the rest:
  - about 14,600 lines of town map talk and 7,000 reworded event lines, with the official Chinese (so the map art is never downloaded);
  - about 21,500 lines (16,500 distinct) that no retail pack translates: scenes that never came out in Global. These are machine translated (Claude Haiku) from the Japanese original where the pack keeps it, otherwise from the English, with names fixed by a glossary built from the game's own tables and retail scripts;
  - about 3,000 speaker names, from the same glossary.

  Each row applies only while the phone's English is the one it was translated from. Other languages get the retail fill only.
- **Downloads.** Files come straight from archive.org, one at a time. Nothing else is contacted.
- **Restart.** Restart the game after a change. The client loads its text at start-up.
- **Back to English.** English restores the original files exactly. The originals are moved aside, never copied.
- **Data updates.** If an update replaces a translated file, the new English file is kept. The next start translates it again in the background.
- **Delete Downloaded Language Data** removes a language's files once it is no longer active.

## Announcements, mail, banners and app pages

With 繁體中文 active, these are translated too:

- The announcements board, its detail pages and the mailbox, as the server sends them.
- Summon banner names and descriptions in the summon and event archive menus.
- The app's System settings, the browser dashboard and the summon drop-rate page.

Unit, item, area and banner names come from the game's own Chinese tables. Fixed sentences (rates, cost,
dates, gift messages) use templates in `exvius_language.py`, and the app pages use
`content/language_ui.json`. Pages are translated as they are served, and a small script translates the
text they write later. The save keeps English, and client text keys such as `SG_DAILY_LOGIN_TITLE` are
never changed. Banner and event names the game's tables don't have (community banners, monthly
archives, series names) are translated in `content/language_ui.json`. Images with English text and
player-written text stay English. Other languages show these texts in English.

## The game's own Options language

The Global client's Options can only switch between English and 中文 (`P_GS_ACTIVE_LANGUAGES`). Choosing
中文 there makes the client read separate `zh` files, file versions and download lists, and this project's
fixes exist only for English. Story scenes would also show their Chinese column, which holds Japanese in
the scenes restored from the Memorial download. The option is therefore left at English. Use
**Language / 語言** in System settings instead. While another language is active, the caption beside the
Options language button (`MENUSETTING_LANG_EXPL`, normally "Current Language") says so, for example
請到系統設定切換 (`TEXT_OVERRIDES` in `exvius_language.py`).

## What stays English

- Text that is not in the retail tables, such as this project's own events, banners and messages (announcements and mail excepted, see above).
- Story lines in languages other than Chinese where no retail pack translates them (see Story coverage above).
- The few start-up strings inside the APK (`assets/localized_texts/*/0ThfQQWd.csv`).
- Server-side names in the dashboard and in logs. The server's logic matches English names, so its tables are not changed.

## Building the APK

The released FFBE-Forever APK carries newer server code than this repository's `main`, so the
language option is grafted onto a released APK instead of rebuilding from source:

```
python scripts/build_language_apk.py --base FFBE-Forever.apk --out out/FFBE-Forever-language.apk \
    --zipalign <build-tools>/zipalign --apksigner <build-tools>/apksigner --keystore signing.jks
```

It adds `exvius_language.py`, `client_manifest.py` and the archive index to `assets/chaquopy/app.imy`.
It also adds two route hooks to the APK's `capture_server.py`, one after the reply transform chain
that translates announcements and mail (`reply_hook`), one that translates the in-game pages the
server builds (`localize_page`), and one that adds the Language
category to the settings page it serves (the app's WebView opens `/settings2`, from `settings_v2.py`;
the category is added to the HTML on its way out, so that file stays as it is). It adds the start-up
hook to `android_game.py` and a dashboard link to `settings_ui.py`, then aligns and signs the APK. Set `KEYSTORE_PASSWORD` in the
environment. The GitHub Actions workflow `build-language-apk.yml` does the same with the
`KEYSTORE_BASE64` and `KEYSTORE_PASSWORD` secrets, and publishes a release.

The APK is signed with your own key, not the official one. Android will not install it over the
official app: uninstall that first (back up your save). The game data then downloads again.

## For maintainers

- `source/server/exvius_language.py` holds the merge, the CPK patch, apply and revert, the start-up repair, the `/api/language` handler, the settings-page category (`inject_settings`) and the announcement and mail translation (`reply_hook`).
- `source/server/content/language_archive_index.json` lists the archive files used. Rebuild it with `python source/exvius/build_language_index.py`.
- `source/exvius/story_mt/` holds the scripts and the glossary (`glossary.json`) that build `content/story_zh.json.gz`, with the steps in its README.
- The text-table keys are read on the phone from the installed `libgame.so`, which is identical to the original (`client_manifest.py`).
- `source/exvius/test_language.py` covers the merge, the CPK patch and the apply/revert round trip with synthetic data.
- The approach follows the [ffbe-offline-localization](https://github.com/S0524/ffbe-offline-localization) guide (GPL-3.0): `key^text^text` rows, and story members appended with a repointed TOC. The code here is a separate implementation.
- Untested on a device so far: the on-phone key extraction, download speed and the first full run.
