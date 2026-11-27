# FFBE-Forever

**The Progressive Historical Edition of Final Fantasy Brave Exvius Offline.**

---

## What is FFBE-Forever?

**FFBE-Forever** is a community-driven, progressive offline edition of *Final Fantasy Brave Exvius*. 

Unlike endgame sandbox editions that immediately provide millions of Lapis and all modern units, **FFBE-Forever recreates the authentic, nostalgic journey of the game starting from Month 1 (July 2016)**. Experience the meta as it originally unfolded—from the 5★ cap and the reign of Chizuru and Barrage, to the arrival of Lightning, the chaining revolution, and beyond—with full, rootless control over your progression.

This project is an unofficial, non-commercial fan creation. It is not affiliated with Square Enix or gumi.

---

## Key Features

### 1. Chronological Banner Progression (July 2016 – 2022)
* **Authentic Month 1 Start**: Starts on **July 8, 2016** with the very first historical featured summon: **Kefka, Golbez, Chizuru** alongside the classic Rare Summon. All modern 7★, Neo Vision, and powercrept banners are hidden.
* **Auto-Incrementing Timeline**: By default, the summon pool automatically advances chronologically through **369 historically documented Global banners** every 7 days (fully customizable).
* **True Rates & Historical Pools**: Every banner preserves its original community-documented summon rates, featured unit rate-ups, and contemporary unit pools.

### 2. Classic 2016 Presentation
* **1-Tile Carousel Wheel**: Uses the authentic, beloved carousel wheel home interface from the original release of the game.
* **Pixel Party Showcase**: Displays your party's classic 2D animated sprites against the Earth Shrine ruins. Vision Card frames, full-screen card art, and modern clutter are deactivated.
* **Streamlined Menus**: Irrelevant modern subsystems (Neo Vision awakens, Brave Shift, Fragment exchange) are hidden so you can focus on pure classic gameplay.

### 3. Customizable Progression & Gameplay Toggles
* **Toggable Stamina (NRG)**: Play with authentic dungeon stamina costs and natural recovery, or toggle infinite stamina on/off anytime.
* **Lapis Multiplier**: Customize reward multipliers (1.0x to 10.0x) for mission challenge stars, rank-up bonuses, and first clears.
* **Daily Login Lapis**: Configure custom base daily login Lapis rewards delivered directly via the in-game calendar.

### 4. Rootless Mobile Web Dashboard (`http://localhost:8080`)
No root, ADB, or computer is required to configure your experience:
1. Launch the game on your Android phone or emulator.
2. Open Chrome, Samsung Internet, or any mobile browser and navigate to **`http://localhost:8080`** (or `http://localhost:8080/settings`).
3. An interactive control panel allows you to:
   * Toggle Infinite Stamina.
   * Adjust Lapis multipliers and daily login rewards with real-time sliders.
   * Switch banner progression modes (Auto-Advance, Manual Era Selection, or Unlock All).
   * **Mailbox Dispatcher**: Instantly send custom bundles of Lapis, Gil, Summon Tickets, or King Metal Minituars straight to your in-game mailbox.

### 5. Game Language Option
* Switch the game to any language of the original Global client (繁體中文, 한국어, Français, Deutsch, Español, ภาษาไทย, Bahasa Indonesia, plus 简体中文 converted from 繁體中文) from the app's System settings (**Language / 語言**), or the dashboard's **Game Language** card.
* The official translations are downloaded once (about 0.9 GB, story included) from the public end-of-service archive on archive.org. With 繁體中文 and 简体中文, announcements, mail, banner names and the app's settings pages are translated too, and story lines Global never translated (scenes it never ran, town talk) come from a bundled table: official Chinese where it exists, machine translation otherwise. English is restored exactly. See [docs/LANGUAGES.md](docs/LANGUAGES.md) ([简体中文](docs/LANGUAGES.zh-CN.md)).

### 6. Modern Hardware & Android 16 Support
* **64-bit Native Execution**: Runs smoothly on modern 64-bit devices (Snapdragon 8 Gen 2/3/4, Google Tensor, etc.).
* **Crash Safeguards**: Includes native memory protections against Knox RKP and Android 16 Write-XOR-Execute (W^X) restrictions, plus companion Vision Card null-pointer dereference safeguards.

---

## Quick Start Guide

1. **Install the APK**:
   * Download and install [`FFBE-Forever.apk`](https://github.com/Frostzone123/ffbe-forever/releases/latest) on your Android device (Android 9 to 16) or 64-bit emulator (BlueStacks 5, LDPlayer 9, MuMu Player 12).
2. **Initial Asset Download**:
   * On first boot, the app will download the required offline game archives. Ensure you have ~30 GB of free storage and a stable Wi-Fi connection.
3. **Begin Your Journey**:
   * Start your campaign at Earth Shrine with Rain and Lasswell.
   * Summon from the classic launch banners.
   * Open `http://localhost:8080` on your phone whenever you wish to customize your pace or send rewards to your mailbox.

---

## Roadmap of Eras

* **Era 1: The Launch Meta (July – August 2016)**
  * 5★ Rarity Cap
  * Grandshelt Isles & Lanzelt
  * Trial 1: *Attack of the Intangir* (Enhancer)
  * Meta Leaders: Chizuru, Exdeath, Cloud of Darkness, Cecil, Vaan
* **Era 2: 6★ Awakening & Dirnado (September 2016)**
  * Lightning Banner (First 6★ Unit)
  * Dirnado Continent
  * Trial 2: *The Surging Menace* (Wizard Rod)
* **Era 3: The Holy Trinity & Chaining Revolution (Late 2016 – Early 2017)**
  * Final Fantasy Tactics (Ramza, Agrias, Delita)
  * Gilgamesh (Genji Glove) & Noctis
  * Trial 3: *The Attack of Antenolla* & *Gilgamesh Offensive*

---

## Manual Configuration (`/sdcard/Download/exvius_config.json`)

If you prefer editing files directly rather than using the web dashboard, you can drop an `exvius_config.json` file into your phone's standard `Download` folder:

```json
{
  "stamina_infinite": false,
  "lapis_multiplier": 1.5,
  "daily_lapis_override": 500,
  "banner_progression_mode": "auto_days",
  "days_per_banner": 7,
  "start_date": "",
  "manual_banner_index": 0
}
```
The local server watches for changes and applies them automatically.

---

## License & Disclaimer

*Final Fantasy Brave Exvius* and all associated characters, assets, and audio are registered trademarks and copyright of **Square Enix Co., Ltd.** and **gumi Inc.** This project is created for preservation and personal nostalgic enjoyment under fair use principles.
