"""exvius_config.py — User-customizable progression engine and settings management for FFBE-Forever.

Supports rootless configuration via local web UI (http://localhost:8080/settings)
and optional file drops in /sdcard/Download/exvius_config.json.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
SETTINGS_FILE = HERE / "custom_settings.json"
DOWNLOAD_SETTINGS_FILE = Path("/sdcard/Download/exvius_config.json")
COMMUNITY_GACHA_FILE = HERE / "gacha_community.json"

DEFAULT_CONFIG: dict[str, Any] = {
    "stamina_infinite": False,
    "lapis_multiplier": 1.0,
    "daily_lapis_override": 250,
    "banner_progression_mode": "auto_days",  # "auto_days", "manual", "all"
    "days_per_banner": 7,
    "start_date": "",  # Empty = starts on the day player begins playing
    "manual_banner_index": 0,
    "vision_cards_enabled": False,
    "vortex_month1_only": True,
    "announcements_enabled": True,
}

_CONFIG_CACHE: dict[str, Any] | None = None
_LAST_MTIME: float = 0.0


def get_config() -> dict[str, Any]:
    """Retrieve active settings with auto-reload if the file changed on disk."""
    global _CONFIG_CACHE, _LAST_MTIME

    # Check /sdcard/Download override if present on device
    target_file = DOWNLOAD_SETTINGS_FILE if DOWNLOAD_SETTINGS_FILE.exists() else SETTINGS_FILE

    if not target_file.exists():
        _CONFIG_CACHE = dict(DEFAULT_CONFIG)
        save_config(_CONFIG_CACHE)
        return _CONFIG_CACHE

    try:
        mtime = target_file.stat().st_mtime
        if _CONFIG_CACHE is not None and mtime == _LAST_MTIME:
            return _CONFIG_CACHE
        with open(target_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        cfg = dict(DEFAULT_CONFIG)
        cfg.update(data)
        _CONFIG_CACHE = cfg
        _LAST_MTIME = mtime
        return _CONFIG_CACHE
    except Exception as exc:
        if _CONFIG_CACHE is None:
            _CONFIG_CACHE = dict(DEFAULT_CONFIG)
        return _CONFIG_CACHE


def save_config(new_cfg: dict[str, Any]) -> dict[str, Any]:
    """Persist new settings to disk and update cache."""
    global _CONFIG_CACHE, _LAST_MTIME
    cfg = dict(DEFAULT_CONFIG)
    if _CONFIG_CACHE:
        cfg.update(_CONFIG_CACHE)
    cfg.update(new_cfg)
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
        _LAST_MTIME = SETTINGS_FILE.stat().st_mtime
    except Exception as exc:
        print(f"exvius_config: failed to save settings: {exc}", flush=True)
    _CONFIG_CACHE = cfg
    return _CONFIG_CACHE


def get_all_historical_banners() -> list[dict[str, Any]]:
    """Load all 369 historical banners from gacha_community.json sorted by release date."""
    if not COMMUNITY_GACHA_FILE.exists():
        return []
    try:
        with open(COMMUNITY_GACHA_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        banners = data.get("banners", [])
        return sorted(banners, key=lambda b: str(b.get("release") or "9999"))
    except Exception as exc:
        print(f"exvius_config: error loading community banners: {exc}", flush=True)
        return []


def get_banner_progression_status() -> dict[str, Any]:
    """Calculate the current active banner, unlocked list, and upcoming queue."""
    cfg = get_config()
    all_banners = get_all_historical_banners()
    if not all_banners:
        return {"current_index": 0, "active_banners": [], "upcoming_banners": [], "total": 0}

    mode = cfg.get("banner_progression_mode", "auto_days")
    days_per = max(1, int(cfg.get("days_per_banner", 7)))

    if mode == "all":
        idx = len(all_banners) - 1
    elif mode == "manual":
        idx = min(len(all_banners) - 1, max(0, int(cfg.get("manual_banner_index", 0))))
    else:  # auto_days
        start_str = str(cfg.get("start_date") or "").strip()
        now_dt = datetime.now(timezone.utc)
        if not start_str:
            start_str = now_dt.strftime("%Y-%m-%d")
            save_config({"start_date": start_str})
        try:
            start_dt = datetime.strptime(start_str[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
            elapsed_days = max(0, (now_dt - start_dt).days)
            idx = min(len(all_banners) - 1, elapsed_days // days_per)
        except Exception:
            idx = 0

    active = all_banners[: idx + 1]
    upcoming = all_banners[idx + 1 : idx + 4]
    return {
        "current_index": idx,
        "active_banners": active,
        "upcoming_banners": upcoming,
        "total": len(all_banners),
    }


def send_mailbox_gift(title: str, message: str, items: list[tuple[int, int, int]]) -> bool:
    """Send arbitrary items to player mailbox via State.player.add_mail."""
    try:
        from ffbe_state import State
        if not State.player:
            return False
        State.player.add_mail(title, message, items)
        State.state_dirty = True
        return True
    except Exception as exc:
        print(f"exvius_config: send_mailbox_gift failed: {exc}", flush=True)
        return False


_DASHBOARD_SERVER = None


def start_background_dashboard_server(port: int = 8080) -> bool:
    """Launch a background daemon HTTP listener on 127.0.0.1 for the browser dashboard."""
    global _DASHBOARD_SERVER
    if _DASHBOARD_SERVER is not None:
        return True
    import threading
    from http.server import ThreadingHTTPServer

    def run():
        global _DASHBOARD_SERVER
        for p in (port, 8085, 8086, 8000):
            try:
                from capture_server import Handler
                srv = ThreadingHTTPServer(('127.0.0.1', p), Handler)
                _DASHBOARD_SERVER = srv
                print(f"dashboard: HTTP listener active on http://127.0.0.1:{p}", flush=True)
                srv.serve_forever()
                break
            except Exception as exc:
                print(f"dashboard: port {p} failed ({exc}), trying next...", flush=True)

    thread = threading.Thread(target=run, daemon=True, name="FFBE-Dashboard-Server")
    thread.start()
    return True
