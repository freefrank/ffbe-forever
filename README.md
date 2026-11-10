# Exvius Offline

**Play Final Fantasy Brave Exvius offline on Android.**

**[Download the APK (74 MB)](https://github.com/Elvlin/exvius-offline/releases/download/v0.1.24/exvius-offline-v0.1.24.apk)**

This is a fan project built from the original Global game. Download the game data once, then play it offline.

Replay stages to farm Lapis, pick the summon banner you want, and revisit events you want

This project is still being worked on. It is unofficial and is not affiliated with Square Enix or gumi.

[What changed in v0.1.24](release/notes-v0.1.24.md)

## Screenshots

| Home | Choose a summon season | Choose an event season |
| :---: | :---: | :---: |
| ![Home screen](release/screenshots/home.png) | ![Summon dropdown showing Standard, Seasons 1 to 4 and Collab](release/screenshots/summon-seasons.png) | ![Vortex dropdown showing All Events, Permanent, Seasons 1 to 4, Collab and Other Events](release/screenshots/vortex-seasons.png) |

## What changed from the online game?

### You can farm Lapis by replaying stages.

Quest objectives that award Lapis can pay out again when you replay the stage and meet those objectives again. For example, if a quest gives Lapis for clearing it without using an item, you can earn that Lapis again on another successful run.

Other first-clear rewards, such as equipment, units and tickets, stay one-time. Normal battle drops still work as usual. This gives you a way to keep earning Lapis for summons without a cash shop.

### You choose which summon banners you want.

The dropdown at the top of **Summon** lets you pick **Standard, Season 1, Season 2, Season 3, Season 4 or Collab**. Choose a group, then use the Rare Summon, Standard Summon and Limited Time tabs to find its banners.

Seasons group banners by when they came out. Collab groups crossover banners by series.

Banner prices, featured units, tickets, step-ups and guarantees are kept where their original details are known. Some missing campaign details use replacements. You can check the current pool and rates through the banner's **Drop Rates** button.

### Events are always available

Open **Vortex** and use **Filter** to choose **All Events, Permanent, Season 1, Season 2, Season 3, Season 4, Collab or Other Events**. 
The summon dropdown and Vortex filter are separate. You can browse one season's summons and another season's events on the same save.

### Raids are adjusted for solo play

The shared raid progress is adjusted for one player. The original bosses, battle stats and personal point reward targets are kept; this change is to the shared progress, rather than a blanket reduction in enemy difficulty.

### Stat Pot & Door Exchange Shop (Gil-Based)

Enhance and limit-break units without relying on retired raid summons:
- Open **Shop → Exchange Shop → Tab 2 (Special / Coin Exchange)** to access the **`Stat Pot & Door Exchange`**.
- Features King Stat Pots (10,000 Gil), King Burst Pots (25,000 Gil), Stat Doors (50,000 Gil), EXP Gigantuars, Eraser Gigantuars, and Trust Moogles (10% & 100%).
- All items have unlimited stock (`-1`) with the native quantity slider enabled for buying 1–99 at once.

### "United Forces" Custom Step-Up (Banner 9900001)

Build your dream summon banner:
- Pick your desired Neo Vision (NV) and 5★ rate-up units directly from the in-game **Drop Rates** screen.
- Step 6 includes a guaranteed NV step awarding one of your selected rate-up units.
- An empty pool safety guard locks the summon button if no units are selected, preventing accidental Lapis waste.

### Infinite Step-Up Summon Loops

- Step-up banners no longer lock out or disappear after lap 1. Finishing the final step automatically resets back to Step 1.

### Native Companion Settings & Deck Customization

- Unlocked **Friends → Companion Settings** (`ReinforcementSettingScene`) allowing full equipment, esper, and vision card loadouts across all 5 reinforcement tabs.
- Battle support and quest companion lists automatically serve your custom companion deck as **Frostzn** (Rank 1000).

### Former cash bundles cost Lapis

Bundles that used to cost real money are bought with Lapis. There is also a **2,000 Friend Points** bundle for **100 Lapis**.

Daily login rewards use your local save and date.


## Install

1. [Download the APK](https://github.com/Elvlin/exvius-offline/releases/download/v0.1.24/exvius-offline-v0.1.24.apk) from the [release page](https://github.com/Elvlin/exvius-offline/releases/tag/v0.1.24).
2. Install it on an **Android 7.0 or newer phone with 64-bit ARM support**.
3. Open it with an internet connection. The app downloads all the game data automatically, about **14.5 GB**. Allow about **18 GB of free space** for setup.
4. Once setup is done, you can play offline.

If the download stops, reopen the app to continue. You do not have to choose or download chapters separately.

To update, install the newer APK over the existing app. **Uninstalling the app can erase your save.**

## Updates and offline play

When you open the app online, it checks GitHub for updates. If there is nothing new, it uses the files already on your phone. If you are offline, it skips the check and uses your downloaded data.

Changed data downloads in the background and is installed after you close and reopen the app. Existing data is reused across app updates.

## Still being worked on

Some advanced upgrades and event interactions still need fixes. Loading can also be slow on some devices. 
Restored text, artwork and events may have mistakes, so please report anything you find.
To report a problem, [open an issue](https://github.com/Elvlin/exvius-offline/issues). Tell me which screen or quest you were on, what you tried and what happened. A screenshot helps.

## Support or get in touch

If you need support, want to report an issue, or would like to discuss the project with other players, join the Discord server:
* **Discord:** [https://discord.gg/aqXCqAJw4E](https://discord.gg/aqXCqAJw4E)

If you would like to support the original creator, you can find Elvlin on [Ko-fi](https://ko-fi.com/elvlin) or [Patreon](https://www.patreon.com/c/ElvlinGame).

You can also contact Elvlin there if you have a project request or an idea you want to discuss. 

## Files in this repository

- [source/](source/): the code and build instructions.
- [release/](release/): the APK, screenshots and release notes.
- [data/](data/): information about the downloadable game data.

The APK is in the release folder. The large game data packs are in GitHub Releases and download automatically when you first open the app.

## Credits

Final Fantasy Brave Exvius and its original characters, artwork, music and other game content belong to their respective owners, including Square Enix and gumi. This is an unofficial fan project.
