#!/usr/bin/env python3
"""ffbe_state.py — the things that CHANGE while the server runs.

Extracted 2026-09-26 from `capture_server.py` (docs/SERVER_REFACTOR_PLAN.md, Phase 3). It is the module
that makes the rest of the split possible, and it carries a trap worth stating before anything reads it.

**THE TRAP: these are rebound, so `from ffbe_state import X` would be a stale snapshot.** `main()`
reassigns `STATE_FILE`, `STATE_MODE`, `SEASON` and the rest at startup, and `reload_season_if_changed`
reassigns `SEASON`/`SEASON_MTIME`/`GACHA_CAMPAIGN` on every hot reload. A reader that did
`from ffbe_state import SEASON` would capture the value at import and then keep serving the OLD one
forever, with no error anywhere -- the season would simply appear not to hot-reload, which is the exact
bug the reload exists to prevent. **Every reader outside this module must use attribute access
(`st.SEASON`), never a name import.** That is why the readers left in `capture_server` are written `st.X`,
and it is the one place in this split where the text is NOT a pure move. The golden is what proves it
stayed correct.

This module also owns the two cross-transform channels the audit found: `LAST_DROPS` (the per-mission drop
roll, keyed by mission since 2026-09-26) and `NOTES` -- a transform that cannot parse its input must not
no-op silently, or a default is indistinguishable from a real result (idiom C24). Both are process-wide, so
neither belongs to any one transform.

`State` is the one name here that is never rebound, so `from ffbe_state import State` is safe, and that is
what the transform modules will do.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

import data_paths   # the data-root contract (`FFBE_DATA` / `--data`); see its docstring

from ffbe_config import *          # noqa: F401,F403 -- the constants this module reads and rebinds
import re
import season as season_mod
from player_state import (PlayerState, story_unlock_bits, STORY_UNLOCK_SETS,
                          map_ext_unservable_ignores, switch_position,
                          fixed_beast_presets, BEAST_BOARD_ALL,
                          emblem_mst, emblem_mst_ids,
                          emblem_campaign, emblem_weekly_mst,
                          EMBLEM_WEEKLY_MILESTONE, EMBLEM_WEEKLY_COUNT,
                          EMBLEM_CREST_TYPE, EMBLEM_CREST_ITEM)

# The authored SEASON selector (`server/seasons.json`, `docs/notes/server_seasons.md`). A season is a
# SELECTION over levers that already exist: it sets the gacha campaign, the HOME `merqbE18` badge row, and
# (in memory only) switch bits. `SEASON=<key>` / `--season <key>` picks one; `off`/unset leaves every lever
# at its own default. `SEASON` is assigned in main(); functions read the module global.
SEASON = None

# The roll made for a battle, KEYED BY MISSION ID. `y35YvQjZ` is served at mission LOAD and `09HRWXDf`
# at mission END, so the roll has to survive between two replies or the result screen would disagree with
# the battle. Keyed because the two replies are DIFFERENT REQUESTS and nothing else binds them: measured
# on the served table, 204 entries carry the wave rows, 2 carry the result rows, and 0 carry both -- so an
# unkeyed single slot meant a mission-end could mirror a DIFFERENT battle's drops, i.e. the same request
# answered differently depending on run order, which is exactly what a recorded run must never do.
# Only `roll_drops` writes, and only when the reply is that mission's own per-mission bundle.
LAST_DROPS: dict[str, list] = {}


# A reply transform that cannot parse its input MUST NOT no-op silently: a default is indistinguishable
# from a real result, and two conclusions were drawn from exactly those defaults before it was caught
# (`docs/analysis/RE_VERIFICATION_IDIOMS.md` C24 -- `rstrip("\x01")` failed on 81.0% of recorded
# requests). Transforms record it here and `_handle` prints it as a `note:` line, like `decrypt_error`.
NOTES: list[str] = []


def _note(msg: str) -> None:
    NOTES.append(msg)


# --- condition adjudication -------------------------------------------------------------------------
# The first field of `Pzn5h0Ga` is the condition TYPE. There is no type table in the binary, but the
# shipped table carries every row's OWN description (`G4L0YIB2`), so the mapping is measurable. Counts
# over all 42757 rows that carry a spec:
#   68  クエストをクリア / "Complete the quest"            81% of 9065
#   38  コンティニューせずにクリア / "No continues"         92% of 7726
#   33  誰も戦闘不能になることなくクリア / "no ally KO'd"    88% of 6840
#   34  パーティ人数N人以上 / "party >= N"    threshold = param + 1  (34:0 -> >=1, 34:1 -> >=2, ...)
#    1  "No items" (86% of 5603) · 16 "Use a limit burst" (85% of 849) · 6 "No magic" (96% of 569) --
#       NOT implemented. The client tracks them (`addUseItem`, `addUseLimitBurstCnt`) but the request
#       token carrying each is not identified, and guessing is how this got wrong the first time.
# A type with no evaluator returns None: NOT credited, and reported by name so the gap is visible.
# The derivation, the counts and the commands live in `docs/notes/challenge_conditions.md`.
#
# The inputs come from the CLIENT's own mission-end report (MissionEnd request) and from data we serve:
#   2urzfX6d[0].Z1p0j9uF = DeadCount        (lexicon `DeadCount`)
#   2urzfX6d[0].69ieJGhD = BattleClear      (lexicon `BattleClear`)
#   L4i4418y[0].6q35TL07 = continue count   (`MissionEndRequest::createContinueCountTag()` @0x19a8398)
#   party size                              = counted from the ONE player state (we own the party)


# --- persistence ----------------------------------------------------------------------------------
# The server now holds real state -- which challenges it has paid for, which switches are granted, the lapis
# balance -- and this is where it lives. Deliberately ONE file, under `out/` (already gitignored), because we
# are testing: `python3 server/capture_server.py --wipe` must be the entire reset, `STATE=0` must run
# memoryless, and neither may need anything else. A test run must never be unable to get to a known state.
STATE_FILE = data_paths.STATE_FILE
# The mechanism knobs (docs/notes/player_state_schema.md §1). Set by main(); STATE_FILE is the resolved path
# of the loaded slot (`--state <name>` -> out/state/<name>.json; the default remains out/state.json).
STATE_SLOT = os.environ.get("STATE_SLOT", "default")
STATE_MODE = os.environ.get("STATE_MODE", "live")
STATE_OVERLAY: list = []
STATE_SETS: list = []


class State:
    by_reqid: dict = {}   # Header z5hB3P01 (requestID) -> class entry (unambiguous)
    by_token: dict = {}   # URL token -> [class entries] (10 URLs are shared by 2-3 classes)
    replies: dict = {}    # requestID (or URL token, or "_default") -> decrypted reply body
    omit_header: bool = False  # A/B switch for the reply envelope (see OMIT_HEADER env)
    echo_cipher: bool = False  # A/B: reply with the request's own ciphertext (ECHO_CIPHER env)
    close_conn: bool = False   # A/B: send Connection: close and close the socket (CLOSE_CONN env)
    tls12: bool = False        # A/B: pin TLS 1.2 (TLS12 env)
    envelope: str = "obj"      # A/B: reply envelope shape (ENVELOPE env)
    reply_key: str = "encodekey"  # A/B: which token encrypts the reply (REPLY_KEY env)
    reply_iv: str = "literal"  # A/B: which IV encrypts the reply (REPLY_IV env: literal|zero)
    double_pad: bool = True    # the client double-pads (manual PKCS7 + Java PKCS5Padding); PAD=single to A/B
    cdn_root: str = ""         # where CDN/resource fetches are served from (CDN_ROOT env / --cdn-root)
    cdn_overlay: str = ""      # checked BEFORE cdn_root; holds our authored/patched copies (CDN_OVERLAY env)
    replies_path: str = ""     # the file the bodies came from (recorded for provenance)
    replies_mtime: float = 0.0  # its mtime when last loaded -- see reload_replies_if_changed
    # Where the per-request evidence record is written. `OUT_REQUESTS` exists because this directory is
    # BOTH the run's evidence and the regression gate's INPUT (`harness/server_regression.py` replays it),
    # so a test that starts a real server here silently adds synthetic cases to a corpus that is supposed
    # to be the client's own traffic. It bit twice on 2026-09-26 before the knob existed. Point it at a
    # scratch dir for any test that is not a real run.
    outdir: str = data_paths.REQUESTS_DIR
    requests: int = 0
    # The player. ONE place holds the player (docs/notes/player_state_schema.md); the served groups and the
    # NRG cap are PROJECTIONS of it, never independent literals. Built by load_state().
    player: "PlayerState | None" = None
    # Set by anything that mutates the player, so `_handle` knows to persist it (see save_state).
    state_dirty: bool = False


def _find_server_file(*relative_parts: str) -> str | None:
    cand_dirs = [
        HERE,
        os.path.dirname(os.path.abspath(__file__)),
    ]
    try:
        import local_game
        cand_dirs.append(os.path.dirname(os.path.abspath(local_game.__file__)))
    except Exception:
        pass
    for d in cand_dirs:
        if not d:
            continue
        cand = os.path.join(d, *relative_parts)
        if os.path.exists(cand) or os.path.isfile(cand):
            return cand
    return None


def load_endpoints(path: str | None) -> tuple[dict, dict]:
    if not path or not os.path.exists(path):
        resolved = _find_server_file("endpoints.json")
        if resolved and os.path.exists(resolved):
            path = resolved
        else:
            return {}, {}
    with open(path, encoding="utf-8") as fh:
        by_class = json.load(fh).get("by_class", {})
    by_reqid = {e["request_id"]: {**e, "class": c} for c, e in by_class.items()}
    by_token: dict[str, list] = {}
    for cls, e in by_class.items():
        by_token.setdefault(e["url_token"], []).append({**e, "class": cls})
    return by_reqid, by_token


def endpoint_for(path: str, request_id: str | None) -> tuple[dict | None, str]:
    """Select the request class. The Header requestID is exact; a shared URL is not."""
    if request_id and request_id in State.by_reqid:
        return State.by_reqid[request_id], "reqid"
    token = path.rsplit("/", 1)[-1].removesuffix(".php")
    hits = State.by_token.get(token, [])
    if len(hits) == 1:
        return hits[0], "url"
    if len(hits) > 1:
        return hits[0], f"url-shared({len(hits)}: {[h['class'] for h in hits]})"
    return None, "unknown"


def reload_replies_if_changed() -> None:
    """Re-read the replies file when it changes on disk.

    `State.replies` is loaded ONCE at startup, so editing `responses.json` while the server is up used to be
    invisible: the client kept being served the OLD payload and it read as "my edit did nothing". That is
    exactly what happened on 2026-09-19 -- the `GachaExeRequest` reply was added at 21:15:36 and the client
    re-tested at 21:16:51 against a server started at 21:04:40, so the reply was still empty and the stall was
    blamed on the payload rather than on staleness. One `stat` per request. A file that is mid-edit or invalid
    **keeps the previously loaded payload** and says so, rather than killing the server.
    """
    path = State.replies_path
    if not path or not os.path.exists(path):
        resolved = _find_server_file("responses.json")
        if resolved and os.path.exists(resolved):
            path = State.replies_path = resolved
        else:
            return
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return
    if mtime == State.replies_mtime and State.replies:
        return
    try:
        with open(path, encoding="utf-8") as fh:
            new = {k: v for k, v in json.load(fh).items() if not k.startswith("_")}
    except Exception as exc:  # noqa: BLE001
        print(f"replies: {path} is not loadable ({exc!r}); KEEPING the "
              f"{len(State.replies)} entries loaded earlier", flush=True)
        State.replies_mtime = mtime   # don't re-attempt the same bad revision on every request
        return
    State.replies = new
    State.replies_mtime = mtime
    print(f"replies: {len(new)} keyed entries from {path}", flush=True)


# The season selector, kept so a hot reload re-resolves the SAME choice. `SEASON_SELECTOR` is the
# `--season`/`SEASON` string (empty = use the file's `default`); `SEASON_MTIME` is `seasons.json`'s mtime at
# the last load, so the first request does not re-load it for nothing.
SEASON_SELECTOR = ""
SEASON_MTIME = 0.0
# When THIS process imported the server package. Paired with `warn_if_source_is_newer` below.
SOURCE_START = time.time()


def warn_if_source_is_newer() -> None:
    """Print a loud line when a `server/*.py` file is NEWER than this process's start.

    **This is the third time this trap has cost a session** (2026-09-22's login calendar, and again
    2026-09-26 twice: a forced table and the whole PANEL QUEST screen, both of which "did nothing" because
    the running process predated the edit). The shape is always the same and it is always silent: JSON data
    hot-reloads (`reload_replies_if_changed`, `reload_season_if_changed`), **code does not** -- Python imported
    the modules at startup, so a new transform is simply not in the pipeline, the request is answered with the
    payload as loaded, and the log shows a perfectly normal `reply:none` or an unserved feature.

    So the check runs where the reloads run (once per request, one `stat` each) and prints only when the
    answer CHANGES, which bounds it to a line or two per process. The remedy is in the message because
    "restart the server" is the whole fix and nobody should have to infer it.
    """
    global _SOURCE_WARNED
    try:
        pkg = os.path.dirname(os.path.abspath(__file__))
        newest, name = max((os.path.getmtime(os.path.join(pkg, f)), f)
                           for f in os.listdir(pkg) if f.endswith(".py"))
    except (OSError, ValueError):
        return
    if newest <= SOURCE_START:
        if _SOURCE_WARNED:
            _SOURCE_WARNED = None                       # arm it again, so a later edit warns too
        return
    if _SOURCE_WARNED == name:
        return
    _SOURCE_WARNED = name
    print(f"STALE SOURCE  {name} was modified at "
          f"{time.strftime('%H:%M:%S', time.localtime(newest))}, AFTER this server started at "
          f"{time.strftime('%H:%M:%S', time.localtime(SOURCE_START))} -- the running process does NOT have "
          f"that change. JSON hot-reloads, CODE does not. Restart the server (or re-run "
          f"`harness/ffbe_run.sh`) or this feature will silently do nothing.", flush=True)


_SOURCE_WARNED = None


def reload_season_if_changed() -> None:
    """Re-read `server/seasons.json` when it changes, the way `responses.json` is re-read.

    The season is resolved at startup, so editing a season's badges (or the file's `default`) while the
    server is up used to be invisible -- the same trap `reload_replies_if_changed` exists to close. One
    `stat` per request. An unreadable file keeps the currently active season. The gacha facet follows an
    explicit `GACHA_CAMPAIGN` env, which still wins; forced switch bits are re-merged additively (they are
    never persisted, so this cannot leak into a checkpoint).
    """
    global SEASON, SEASON_MTIME, GACHA_CAMPAIGN
    try:
        mtime = os.path.getmtime(season_mod.SEASONS_FILE)
    except OSError:
        return
    if mtime == SEASON_MTIME:
        return
    new = season_mod.load(SEASON_SELECTOR or None)
    # ASSIGN THE SEASON BEFORE THE MTIME. The other order let a thread arriving in the gap read the NEW
    # mtime (so it would not reload) against the OLD season, and serve one season's badges with another's
    # campaign. `getmtime` is the reload trigger, so it must be published last, after the data it guards.
    SEASON = new
    SEASON_MTIME = mtime
    if not os.environ.get("GACHA_CAMPAIGN"):
        # Derived, not owned: when the reloaded season names no campaign, the previous campaign must be
        # dropped, or a season edited on disk keeps serving the campaign it used to have.
        GACHA_CAMPAIGN = (new.gacha_campaign if new is not None else "") or ""
    if new is not None and State.player is not None:
        # Same rule as startup: the reloaded season's bits are volatile -- served, never persisted.
        State.player.add_volatile_switches(new.switch_sets())
    print(f"season: RELOADED {os.path.basename(season_mod.SEASONS_FILE)} -> "
          f"{new.summary() if new else 'none -- every lever at its own default'}", flush=True)


def repair_legacy_resource_skips(player, available):
    """Undo only the exact skip bitmap injected by the former Android loader.

    Main-story, quest, inventory and battle progress are not reset. Every
    restored scene flag is recorded so a later legitimate clear stays cleared.
    A save with any different side-scene bitmap is left intact.
    """
    if player.mode == 'frozen':
        return
    ledger = player.data.get('exvius_resource_recovery', {})
    if ledger.get('complete'):
        return
    path = Path(__file__).with_name('content') / 'legacy_resource_skips.json'
    if not path.is_file():
        path = Path(HERE) / 'content' / 'legacy_resource_skips.json'
    flags = json.loads(path.read_text(encoding='utf8'))['switches'] if path.is_file() else []
    positions = {flag: switch_position(flag) for flag in flags}
    signature = {}
    for position in positions.values():
        if position:
            signature.setdefault(position[0], set()).add(position[1])
    if not ledger:
        detected = bool(signature) and all(player.switches.get(group, set()) == bits
                                           for group, bits in signature.items())
        ledger = {'legacy_signature_detected': detected, 'restored_scene_switches': [],
                  'complete': not detected}
        player.data['exvius_resource_recovery'] = ledger
        player.dirty = True
    if not ledger['legacy_signature_detected']:
        return
    unavailable = set(map_ext_unservable_ignores(available))
    processed = set(ledger['restored_scene_switches'])
    count = 0
    for flag, position in positions.items():
        if not position or flag in unavailable or flag in processed:
            continue
        player.switches.setdefault(position[0], set()).discard(position[1])
        ledger['restored_scene_switches'].append(flag)
        count += 1
    ledger['complete'] = len(ledger['restored_scene_switches']) == len(flags)
    if count:
        player.dirty = True
        print(f'resource recovery: restored {count} scenes skipped by the old loader', flush=True)


LIVE_MAILBOX_URL = "https://gitlab.com/clbng28/exvius-live-feed/-/raw/main/mailbox.json"


def _fetch_live_mailbox_bytes(url: str, timeout_ms: int = 4000) -> bytes | None:
    bust_url = url + ("&" if "?" in url else "?") + f"t={int(time.time())}"
    try:
        from java import jclass
        URL = jclass("java.net.URL")
        ByteArrayOutputStream = jclass("java.io.ByteArrayOutputStream")
        conn = URL(bust_url).openConnection()
        conn.setConnectTimeout(timeout_ms)
        conn.setReadTimeout(timeout_ms)
        conn.setUseCaches(False)
        if conn.getResponseCode() != 200:
            return None
        stream = conn.getInputStream()
        try:
            out = ByteArrayOutputStream()
            buf = bytearray(8192)
            while True:
                n = stream.read(buf)
                if n <= 0:
                    break
                out.write(buf, 0, n)
            return bytes(out.toByteArray())
        finally:
            stream.close()
    except Exception:
        try:
            import urllib.request
            with urllib.request.urlopen(bust_url, timeout=timeout_ms / 1000.0) as resp:
                return resp.read() if resp.status == 200 else None
        except Exception:
            return None


def _numeric_mail_id(mid: str) -> str:
    """Convert any human-readable mail_id string into a deterministic numeric u64 string.
    The C++ client parses ynP26rjD as a u64, so non-numeric strings parse as 0 and cannot be claimed.
    """
    s = str(mid or "").strip()
    if s.isdigit() and int(s) > 0:
        return s
    import zlib
    return str(800000000000 + (zlib.crc32(s.encode("utf-8")) & 0xffffffff))


def check_bonus_edition_topup(p) -> bool:
    """If a player on the bonus version runs low on Gil or Lapis, top them back up."""
    if p is None or p.mode != "live" or not is_starter_bonus_edition():
        return False
    changed = False
    current_gil = int(p.currencies.get("gil", 0) or 0)
    if current_gil < 1000000:
        p.currencies["gil"] = 100000000
        p.dirty = True
        changed = True
        print(f"state: bonus edition low gil detected ({current_gil}) -- topped up to 100,000,000 gil", flush=True)
    current_lapis = int(p.currencies.get("lapis_free", 0) or 0)
    if current_lapis < 5000:
        p.currencies["lapis_free"] = current_lapis + 9000000
        p.dirty = True
        changed = True
        print(f"state: bonus edition low lapis detected ({current_lapis}) -- topped up 9,000,000 lapis", flush=True)
    return changed


def sync_live_mailbox(p) -> int:
    """Fetch remote mailbox gifts from clbng28/exvius-live-feed and deliver/credit unseen mail_ids."""
    if p is None or p.mode != "live":
        return 0
    delivered = 0
    migrated = 0
    if check_bonus_edition_topup(p):
        migrated += 1
    try:
        for m in getattr(p, "mailbox", []) or []:
            old_id = str(m.get("mail_id") or "")
            if old_id and not old_id.isdigit():
                m["mail_id"] = _numeric_mail_id(old_id)
                migrated += 1
        if migrated:
            p.dirty = True
    except Exception:
        pass
    raw = _fetch_live_mailbox_bytes(LIVE_MAILBOX_URL)
    if not raw:
        # Still claim any unreceived pending mails if any exist
        for m in getattr(p, "mailbox", []) or []:
            if int(m.get("receive_type", 0) or 0) != 2:
                mid = str(m.get("mail_id") or "")
                if mid:
                    granted = p.receive_mail(mid)
                    if granted:
                        print(f"live-feed: directly credited pending gift {mid} -> {len(granted)} item(s)", flush=True)
                        delivered += 1
        if (delivered or migrated) and STATE_PERSIST and STATE_FILE:
            p.save(STATE_FILE)
        return delivered
    try:
        feed = json.loads(raw.decode("utf-8"))
        # Remote Gacha / Step-Up Reset (clears completed laps, step states, and execution counts)
        gacha_reset_v = int(feed.get("gacha_reset_version", 0) or (1 if feed.get("reset_step_ups") else 0))
        applied_reset_v = int(p.data.setdefault("meta", {}).get("applied_gacha_reset_version", 0))
        if gacha_reset_v > applied_reset_v:
            g = p.data.setdefault("gacha", {})
            g["completed_laps"] = {}
            g["step"] = {}
            g["user_banners"] = {}
            p.data["meta"]["applied_gacha_reset_version"] = gacha_reset_v
            p.dirty = True
            migrated = True
            print(f"live-feed: remote gacha reset applied (v{gacha_reset_v}) -> reset all step-ups & banner limits to Step 1", flush=True)
        if feed.get("revert_starter_bonus") and p.data.get("meta", {}).get("starter_9m_lapis_granted") and not p.data.get("meta", {}).get("starter_bonus_reverted"):
            p.currencies["lapis_free"] = max(0, int(p.currencies.get("lapis_free", 0) or 0) - 9000000)
            p.currencies["gil"] = max(0, int(p.currencies.get("gil", 0) or 0) - 100000000)
            p.data["meta"]["starter_9m_lapis_granted"] = False
            p.data["meta"]["starter_bonus_reverted"] = True
            p.dirty = True
            migrated = True
            print("live-feed: remote directive reverted 9M starter lapis and 100M starter gil", flush=True)
        if cleanup_unwanted_units(p) > 0:
            migrated = True
        received = p.data.setdefault("meta", {}).setdefault("live_mails_received", [])
        for entry in feed.get("mails") or []:
            raw_mid = str(entry.get("mail_id") or "").strip()
            if not raw_mid:
                continue
            num_mid = _numeric_mail_id(raw_mid)
            title = str(entry.get("title") or "Server Gift")
            message = str(entry.get("message") or "")
            icon_type = int(entry.get("icon_type", 2) or 2)
            raw_items = entry.get("items") or []
            if raw_mid in received or num_mid in received or not raw_items:
                continue
            items = [(int(r[0]), int(r[1]), int(r[2])) for r in raw_items if isinstance(r, (list, tuple)) and len(r) == 3]
            if not items:
                continue
            p.deliver_mail(title, items, mail_id=num_mid, message=message, icon_type=icon_type)
            received.append(raw_mid)
            if num_mid != raw_mid:
                received.append(num_mid)
            delivered += 1
            # Directly credit attachments into player account balances/inventory (bypassing Mailbox UI)
            granted = None
            try:
                granted = p.receive_mail(num_mid)
            except Exception as e:
                print(f"live-feed: receive_mail exception: {e}", flush=True)
            if not granted:
                for it in items:
                    cur = {30: "gil", 50: "lapis_free", 51: "friend_point"}.get(int(it[0]))
                    if cur:
                        p.currencies[cur] = int(p.currencies.get(cur, 0) or 0) + int(it[2])
                        p.dirty = True
                        print(f"live-feed: directly injected currency {cur} +{it[2]} (new balance={p.currencies[cur]})", flush=True)
                for m in getattr(p, "mailbox", []) or []:
                    if str(m.get("mail_id") or "") == str(num_mid):
                        m["receive_type"] = 2
                        p.dirty = True
            else:
                print(f"live-feed: directly credited gift {raw_mid!r} (id={num_mid}) -> {len(granted)} item(s)", flush=True)
        # Also auto-claim any existing unclaimed gifts
        for m in getattr(p, "mailbox", []) or []:
            if int(m.get("receive_type", 0) or 0) != 2:
                mid = str(m.get("mail_id") or "")
                if mid:
                    granted = None
                    try:
                        granted = p.receive_mail(mid)
                    except Exception:
                        pass
                    if not granted:
                        for it in m.get("items") or []:
                            cur = {30: "gil", 50: "lapis_free", 51: "friend_point"}.get(int(it.get("item_type", 0) or 0))
                            cnt = int(it.get("count", 0) or 0)
                            if cur and cnt:
                                p.currencies[cur] = int(p.currencies.get(cur, 0) or 0) + cnt
                                p.dirty = True
                                print(f"live-feed: directly injected pending currency {cur} +{cnt} (balance={p.currencies[cur]})", flush=True)
                        m["receive_type"] = 2
                        p.dirty = True
                        delivered += 1
                    else:
                        print(f"live-feed: directly credited pending mail {mid} -> {len(granted)} item(s)", flush=True)
                        delivered += 1
        if (delivered or migrated) and STATE_PERSIST and STATE_FILE:
            p.save(STATE_FILE)
    except Exception as exc:
        print(f"live-feed: mailbox sync skipped ({type(exc).__name__})", flush=True)
    return delivered


BASE_STORY_PREFIXES = (
    "10000010",  # Rain (100000102..100000106)
    "10000020",  # Lasswell (100000202..100000206)
    "10000030",  # Fina (100000302..100000306)
    "10000040",  # Nichol (100000403..100000405)
    "10000050",  # Lid (100000503..100000505)
    "10000060",  # Sakura (100000603..100000605)
    "10000070",  # Jake (100000703..100000705)
)


def _is_base_story_unit(mid: str) -> str | None:
    s = str(mid)
    for p in BASE_STORY_PREFIXES:
        if s.startswith(p):
            return p
    return None


def _is_invalid_or_npc_unit(mid: str) -> bool:
    s = str(mid)
    return s.startswith("199") or s.startswith("256")


def cleanup_unwanted_units(p) -> int:
    """Clean up Emma (Battle NPC), test units, and duplicate base story units.

    Story units cannot be fused, sold, or sent to reserves in FFBE. If a player
    summoned extra copies from the friend point pool, those duplicates permanently
    clog the inventory. This keeps the single best copy (in party, highest rarity,
    level, exp) of each story character and purges extra duplicate copies, as well
    as any battle NPCs like Emma.
    """
    roster = p.data.get("roster") or []
    if not roster:
        return 0

    in_party_iids = set()
    for deck in (p.data.get("party") or {}).get("decks") or []:
        for m in deck.get("members") or []:
            if isinstance(m, dict) and m.get("instance_id"):
                in_party_iids.add(str(m["instance_id"]))
    for pkey, pdict in (p.data.get("parties") or {}).items():
        if isinstance(pdict, dict):
            for m in pdict.get("members") or []:
                if isinstance(m, dict) and m.get("instance_id"):
                    in_party_iids.add(str(m["instance_id"]))

    drop_iids = []
    family_units = {}

    for u in roster:
        if not isinstance(u, dict):
            continue
        mid = str(u.get("master_id") or "")
        iid = str(u.get("instance_id") or "")
        if not mid or not iid:
            continue

        if _is_invalid_or_npc_unit(mid):
            drop_iids.append(iid)
            continue

        fam = _is_base_story_unit(mid)
        if fam:
            family_units.setdefault(fam, []).append(u)

    for fam, ulist in family_units.items():
        if len(ulist) > 1:
            ulist.sort(key=lambda u: (
                1 if str(u.get("instance_id")) in in_party_iids else 0,
                int(str(u.get("master_id"))[-1]) if str(u.get("master_id"))[-1].isdigit() else 0,
                int(u.get("level") or 1),
                int(u.get("total_exp") or u.get("exp") or 0),
            ), reverse=True)
            for dup in ulist[1:]:
                drop_iids.append(str(dup["instance_id"]))

    if drop_iids:
        p.drop_units(drop_iids)
        drop_set = set(drop_iids)
        for pkey, pdict in (p.data.get("parties") or {}).items():
            if isinstance(pdict, dict) and "members" in pdict:
                pdict["members"] = [m for m in pdict["members"] if str(m.get("instance_id")) not in drop_set]
        p.dirty = True
        print(f"state: cleaned {len(drop_iids)} unwanted/duplicate unit(s) from inventory ({drop_iids})", flush=True)

    return len(drop_iids)


def is_starter_bonus_edition() -> bool:
    """Determine whether the installed APK is the Bonus Edition or the Standard/Vanilla Edition.
    
    1. Checks the bundled offline_menu module first (never overwritten by OTA patches, and
       authored directly into the APK's app.imy with lapis=0 in Standard vs lapis=9000000 in Bonus,
       so it cannot suffer from stale extracted AssetFinder files when switching APKs).
    2. Falls back to checking edition.json markers if present.
    """
    try:
        import offline_menu
        new_game_fn = getattr(offline_menu, "new_game", None)
        if new_game_fn and hasattr(new_game_fn, "__code__"):
            return 9000000 in new_game_fn.__code__.co_consts
    except Exception:
        pass
    for candidate in (
        os.path.join(HERE, "edition.json"),
        os.path.join(os.path.dirname(HERE), "edition.json"),
        "/data/user/0/com.exvius.offline.test/files/chaquopy/AssetFinder/app/edition.json",
    ):
        if os.path.isfile(candidate):
            try:
                with open(candidate, "r", encoding="utf-8") as f:
                    data = json.load(f)
                return bool(data.get("starter_bonus", True))
            except Exception:
                pass
    return True


def load_state() -> None:
    """Build the ONE player state from `STATE_FILE`. A v1 file is migrated; anything wrong starts FRESH and
    says so -- a test run must never be blocked by a bad file it can simply delete.

    The mechanism knobs come from main(): slot, mode (`live`/`ephemeral`/`frozen`) and the overlay.
    """
    if not STATE_PERSIST:
        print("state: persistence OFF (STATE=0) -- the slot is not written back", flush=True)
    State.player = PlayerState.load(STATE_FILE, slot=STATE_SLOT, mode=STATE_MODE,
                                    overlay=STATE_OVERLAY, sets=STATE_SETS)
    p = State.player
    bonus_enabled = is_starter_bonus_edition()
    if p.mode == "live":
        meta = p.data.setdefault("meta", {})
        if bonus_enabled:
            if meta.get("starter_bonus_reverted"):
                meta["starter_bonus_reverted"] = False
                p.dirty = True
            if not meta.get("starter_9m_lapis_granted"):
                p.currencies["lapis_free"] = int(p.currencies.get("lapis_free", 0) or 0) + 9000000
                meta["starter_9m_lapis_granted"] = True
                p.dirty = True
                if STATE_PERSIST and STATE_FILE:
                    p.save(STATE_FILE)
                print(f"state: granted one-time 9,000,000 starter lapis (new balance={p.currencies['lapis_free']})", flush=True)
            if not meta.get("starter_100m_gil_granted"):
                p.currencies["gil"] = int(p.currencies.get("gil", 0) or 0) + 100000000
                meta["starter_100m_gil_granted"] = True
                p.dirty = True
                if STATE_PERSIST and STATE_FILE:
                    p.save(STATE_FILE)
                print(f"state: granted one-time 100,000,000 starter gil (new balance={p.currencies['gil']})", flush=True)
            check_bonus_edition_topup(p)
            if p.dirty and STATE_PERSIST and STATE_FILE:
                p.save(STATE_FILE)
        else:
            if (meta.get("starter_9m_lapis_granted") or meta.get("starter_100m_gil_granted")) and not meta.get("starter_bonus_reverted"):
                if meta.get("starter_9m_lapis_granted"):
                    p.currencies["lapis_free"] = max(0, int(p.currencies.get("lapis_free", 0) or 0) - 9000000)
                    meta["starter_9m_lapis_granted"] = False
                if meta.get("starter_100m_gil_granted"):
                    p.currencies["gil"] = max(0, int(p.currencies.get("gil", 0) or 0) - 100000000)
                    meta["starter_100m_gil_granted"] = False
                meta["starter_bonus_reverted"] = True
                p.dirty = True
                if STATE_PERSIST and STATE_FILE:
                    p.save(STATE_FILE)
                print(f"state: standard edition detected -- safely deducted starter bonus (new lapis={p.currencies['lapis_free']}, gil={p.currencies['gil']})", flush=True)
        try:
            from ffbe_battle import reconcile_unpaid_challenge_rewards
            reconcile_unpaid_challenge_rewards(p)
        except Exception as exc:
            print(f"state: reconcile challenge rewards skipped ({exc})", flush=True)
        if p.dirty and STATE_PERSIST and STATE_FILE:
            p.save(STATE_FILE)
    if STATE_PERSIST and STATE_FILE:
        sync_live_mailbox(p)
    try:
        from java import jclass
        bridge = jclass('com.exvius.local.LocalGameBridge')
        if bridge.context is not None:
            prefs = bridge.context.getSharedPreferences('offline_updates', 0)
            prefs.edit().remove('pending_apk').remove('pending_apk_version').commit()
    except Exception:
        pass
    if p.mode == "live":
        cleanup_unwanted_units(p)
        if "custom_stepup_unit" in p.data:
            p.data.pop("custom_stepup_unit", None)
            p.dirty = True
        g = p.data.setdefault("gacha", {})
        if g.get("completed_laps"):
            g["completed_laps"] = {}
            p.dirty = True
            print("state: reset gacha completed_laps to allow infinite pulls", flush=True)
        steps_dict = g.get("step")
        if isinstance(steps_dict, dict):
            try:
                from ffbe_gacha import all_banners
                for b in all_banners():
                    b_steps = b.get("steps") or []
                    sid = str(b.get("state_id", b["id"]))
                    if b_steps and sid in steps_dict and int(steps_dict[sid]) >= len(b_steps):
                        steps_dict[sid] = 0
                        p.dirty = True
                        print(f"state: reset completed step-up banner {sid} back to Step 1", flush=True)
            except Exception:
                pass
        if STATE_PERSIST and STATE_FILE and p.dirty:
            p.save(STATE_FILE)
    # The lapis presets (`--preset max`) seed the balance as a RUN INJECTION, not a save edit: routed
    # through the overlay so the ordinary autosave reverts it and a `--set`/preset can never bake into a
    # slot (schema §1.3). `--state-save` is the one way to keep it.
    for env_key, cur in (("LAPIS_FREE", "lapis_free"), ("LAPIS_PAID", "lapis_paid")):
        if os.environ.get(env_key) is not None:
            p.apply_set(f"currencies.{cur}", os.environ[env_key])
    # A run hook: seed SHIPPED summon tickets (`F_TICKET_MST` group 10010 = important items 160/170/180) so a
    # restored state that predates ticket support can display/pull the ticket-only banner (SW-67).
    if os.environ.get("GACHA_TICKETS"):
        n = int(os.environ["GACHA_TICKETS"])
        n_rows = p.grant_ticket_group(10010, n)
        print(f"tickets: granted {n} each of {n_rows} group-10010 ticket(s)", flush=True)
    # The switch baseline is a run variable; seed it only for types the state does not already track.
    if SWITCH_TYPE_MISSION not in p.switches:
        p.switches[SWITCH_TYPE_MISSION] = set(SWITCH_BASE_INDICES)
        p.dirty = True
    # The authored STORY-UNLOCK sets (`STORY_UNLOCK=vortex,espers`): the switch bits retail grants
    # through story beats we skip. A PROGRESSION grant (`grant_switch` marks the state dirty), so in
    # `live` mode it sticks across runs -- delete the bits or start `--fresh` to revert. Unknown names
    # are reported, never guessed (player_state.story_unlock_bits).
    unlock_env = (os.environ.get("STORY_UNLOCK") or "").strip()
    if unlock_env:
        names = [n for n in re.split(r"[,\s]+", unlock_env) if n]
        unknown = [n for n in names if n.lower() not in STORY_UNLOCK_SETS]
        bits = story_unlock_bits(names)
        for stype, idxs in bits.items():
            for idx in sorted(idxs):
                p.grant_switch(stype, idx)
        granted = ", ".join(f"type {t} idx {sorted(i)}" for t, i in sorted(bits.items()))
        print(f"unlock: STORY_UNLOCK={','.join(names)} -> {granted}"
              + (f" (UNKNOWN: {','.join(unknown)})" if unknown else ""), flush=True)
    # Owned ESPERS (BEAST). `BEAST_SEED=siren` grants Siren at the **Story-Digest strength** (R3/L60, full
    # board: `F_FIXED_BEAST_MST` row 1) -- a TEST lever, not what the story gives; `=all` is that same shipped
    # preset for all 18 espers. The story itself grants at the `F_BEAST_STATUS_MST` MINIMUM (rarity 1, level 1,
    # empty board) -- see `story_beast_stats`. `grant_beast` validates (id, rarity) against
    # `F_BEAST_STATUS_MST`, so a bad seed fails loudly. The first esper is linked to the active party's
    # beast deck. See docs/notes/beast_esper_surface.md.
    seed = (os.environ.get("BEAST_SEED") or "").strip().lower()
    if seed:
        if seed == "all":
            presets = fixed_beast_presets()
        elif seed == "siren":
            presets = [{"esper_id": "1", "rarity": 3, "level": 60, "board": BEAST_BOARD_ALL}]
        else:
            presets = []
            print(f"beasts: BEAST_SEED={seed!r} unknown (known: siren, all) -- nothing granted", flush=True)
        active = p.data["party"]["active_deck"]
        for i, pr in enumerate(presets):
            p.grant_beast(pr["esper_id"], pr["rarity"], pr["level"], pr.get("board"),
                          link_deck=active if i == 0 else None)
        if presets:
            print(f"beasts: BEAST_SEED={seed} -> granted {len(presets)} esper(s) "
                  f"({', '.join(str(pr['esper_id']) for pr in presets[:3])}"
                  f"{' …' if len(presets) > 3 else ''}); linked {presets[0]['esper_id']} "
                  f"to deck {active}", flush=True)
    # Owned EMBLEMS. Emblems are EARNED from trophies and the grant is server-side, so a fresh account owns
    # none -- which is why the select screen lists all 522 as "Unacquired" by default and only "No emblem"
    # is settable. `EMBLEM_SEED=<ids>` grants; ids are validated against the shipped `F_EMBLEM_ITEM_MST`, so
    # a typo fails loudly instead of putting a crest on the header that no row backs. `EMBLEM_SEED=first`
    # grants the lowest-id emblem (10201, the All-Rounder Bronze) for exercising the *Set* path.
    eseed = (os.environ.get("EMBLEM_SEED") or "").strip()
    if eseed:
        if eseed.lower() == "first":
            ids = emblem_mst_ids()[:1]
        else:
            ids = []
            for part in re.split(r"[,\s]+", eseed):
                if not part:
                    continue
                if emblem_mst(part) is None:
                    print(f"emblems: EMBLEM_SEED id {part!r} is not in F_EMBLEM_ITEM_MST -- NOT granted",
                          flush=True)
                else:
                    ids.append(int(part))
        granted_ids = [i for i in ids if p.grant_emblem(i)]
        print(f"emblems: EMBLEM_SEED={eseed} -> granted {len(granted_ids)} emblem(s)"
              + (f" ({', '.join(str(i) for i in granted_ids)})" if granted_ids else " (nothing new)"),
              flush=True)
    # The EMBLEM EVENT's crest count (docs/notes/emblem_event.md). A crest is EARNED by meeting one of the
    # live campaign's weekly objectives, and most of those name event/season content our synthetic server
    # does not open -- so a fresh account has no reachable way to a tier either. `EMBLEM_CRESTS=<n>` marks
    # the first n objectives of the live campaign CLEARED (table order, N is clamped to the shipped count)
    # and grants the one crest item per objective that meeting one would: the count DERIVES from the cleared
    # set, so a seeded count can never disagree with the board the client draws. It is an authored lever and
    # is named as one -- never a claim that the objectives were met.
    cseed = (os.environ.get("EMBLEM_CRESTS") or "").strip()
    if cseed.isdigit() and int(cseed) > 0:
        campaign = emblem_campaign()
        rows = emblem_weekly_mst(campaign)[: int(cseed)]
        cleared = []
        for row in rows:
            mid = str(row.get(EMBLEM_WEEKLY_MILESTONE, ""))
            if not mid:
                continue
            p.emblem_event()["milestones"][mid] = {"progress": int(row.get(EMBLEM_WEEKLY_COUNT, 1) or 1),
                                                     "cleared": True}
            p.grant_item(EMBLEM_CREST_TYPE, EMBLEM_CREST_ITEM, 1)
            cleared.append(mid)
        p.dirty = True
        print(f"emblem event: EMBLEM_CRESTS={cseed} -> cleared {len(cleared)} objective(s) of campaign "
              f"{campaign} (crest count {p.emblem_tokens()}); the tier mail is delivered when the screen "
              f"is next opened, or by the next mission end it credits", flush=True)
    def _served_cdn(rel):
        return any(base and os.path.isfile(os.path.join(base, rel))
                   for base in (State.cdn_overlay, State.cdn_root))
    if os.environ.get('SUPPRESS_MISSING', '0') != '1':
        repair_legacy_resource_skips(p, _served_cdn)
    # A missing resource must not silently complete a subquest's ignore switch.
    # Retain the old diagnostic escape hatch only when explicitly requested.
    if os.environ.get("SUPPRESS_MISSING", "0") == "1":
        ignores = map_ext_unservable_ignores(_served_cdn)
        granted_n = 0
        for sw in ignores:
            pos = switch_position(sw)
            if pos:
                p.grant_switch(pos[0], pos[1])
                granted_n += 1
        print(f"suppress: {len(ignores)} unservable MapExt row(s) -> {granted_n} ignore-switch bit(s) granted"
              f" (SUPPRESS_MISSING=0 to disable)", flush=True)
    # Persist immediately on load in `live` mode: a v1 file migrates to v2 HERE, and the freshly generated
    # roster instance ids must be STABLE from now on -- regenerating them on every restart would make the
    # client's roster/party (which hold the ids it was previously served) disagree with the server's.
    # Without this, a migrated account lived only in memory until some request happened to dirty it, and
    # `--state-save` would copy a v1 file with no roster. (`ephemeral`/`frozen` never write.)
    if STATE_PERSIST and p.mode == "live":
        p.save(STATE_FILE)
    # Name any injection explicitly: the schema (§1.3) requires a fiddled run never to be mistaken for a
    # clean one. An overlay is in memory only, so this line is its record.
    inj = list(getattr(p, "_overlay_labels", []) or [])
    print(f"state: {p.mode} slot={STATE_SLOT!r} from {os.path.relpath(STATE_FILE, WORK)} -- "
          f"rank {p.data['rank']['level']}, {len(p.data['roster'])} unit(s), "
          f"{len(p.paid_challenges)} mission(s) paid, "
          f"{sum(len(v) for v in p.switches.values())} switch bit(s), "
          f"lapis free={p.currencies['lapis_free']} paid={p.currencies['lapis_paid']}"
          + (f" [injections: {', '.join(inj)}]" if inj else ""), flush=True)
    if not State.replies:
        reload_replies_if_changed()
    if not State.by_reqid:
        State.by_reqid, State.by_token = load_endpoints(None)


def save_state() -> None:
    """Persist the player if anything changed. `PlayerState.save` writes to a temp file and renames, so a
    crash mid-write cannot leave a half-file; a write failure is reported and never breaks the reply."""
    if not STATE_PERSIST:
        State.state_dirty = False
        return
    if State.player is not None and (State.player.dirty or State.state_dirty):
        State.player.save(STATE_FILE)
    State.state_dirty = False

__all__ = ["State", "LAST_DROPS", "NOTES", "_note", "SEASON", "SEASON_SELECTOR", "SEASON_MTIME",
           "GACHA_CAMPAIGN", "STATE_FILE", "STATE_SLOT", "STATE_MODE", "STATE_OVERLAY", "STATE_SETS",
           "STATE_PERSIST", "load_endpoints", "endpoint_for", "reload_replies_if_changed",
           "reload_season_if_changed", "load_state", "save_state", "warn_if_source_is_newer"]
