"""Android binding for the existing local game engine and bundled data."""
import hashlib
import json
import os
from pathlib import Path
import re
import sys

LIVE_PATCHES_MANIFEST = 'https://gitlab.com/clbng28/exvius-live-feed/-/raw/main/patches/manifest.json'


def _fetch_remote_bytes(url, timeout_ms=4000):
    try:
        from java import jclass
        URL = jclass('java.net.URL')
        ByteArrayOutputStream = jclass('java.io.ByteArrayOutputStream')
        conn = URL(url).openConnection()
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
            with urllib.request.urlopen(url, timeout=timeout_ms / 1000.0) as resp:
                return resp.read() if resp.status == 200 else None
        except Exception:
            return None


def _sync_ota_patches(root):
    patch_dir = root / 'live_patches'
    patch_dir.mkdir(parents=True, exist_ok=True)
    if str(patch_dir) not in sys.path:
        sys.path.insert(0, str(patch_dir))
    raw = _fetch_remote_bytes(LIVE_PATCHES_MANIFEST)
    if not raw:
        return
    try:
        manifest = json.loads(raw.decode('utf-8'))
        for entry in manifest.get('files') or []:
            name = str(entry.get('name') or '')
            url = str(entry.get('url') or '')
            expected_sha = str(entry.get('sha256') or '').lower()
            if not re.fullmatch(r'[A-Za-z0-9_.-]{1,80}', name) or not expected_sha:
                continue
            target = patch_dir / name
            if target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest().lower() == expected_sha:
                continue
            content = _fetch_remote_bytes(url, timeout_ms=8000)
            if content and hashlib.sha256(content).hexdigest().lower() == expected_sha:
                if name == 'capture_server.py':
                    continue
                if name == 'battle_content.py' and b'_resolve_index_dir' not in content:
                    continue
                tmp = patch_dir / (name + '.tmp')
                tmp.write_bytes(content)
                tmp.replace(target)
                print(f'live-feed: applied OTA patch {name} ({expected_sha[:12]})', flush=True)
    except Exception as exc:
        print(f'live-feed: OTA patch check skipped ({type(exc).__name__})', flush=True)


def _prune_stale_ota_patches(root):
    """Remove cached live_patches files that lack our latest fixes or belong to an older APK bundle."""
    try:
        patch_dir = root / 'live_patches'
        if not patch_dir.is_dir():
            return
        # Always purge older OTA copies of battle_content.py / capture_server.py / ffbe_config.py
        for stale in ('capture_server.py',):
            target = patch_dir / stale
            if target.is_file():
                try:
                    target.unlink()
                    print(f'live-feed: pruned stale live_patches/{stale}', flush=True)
                except Exception:
                    pass
        bc = patch_dir / 'battle_content.py'
        if bc.is_file() and b'_resolve_index_dir' not in bc.read_bytes():
            bc.unlink()
            print('live-feed: pruned stale live_patches/battle_content.py', flush=True)
        fc = patch_dir / 'ffbe_config.py'
        if fc.is_file() and b'_server_file' not in fc.read_bytes():
            fc.unlink()
            print('live-feed: pruned stale live_patches/ffbe_config.py', flush=True)
        sc = patch_dir / 'exvius_shop_catalogue.py'
        if sc.is_file() and b'290060000' not in sc.read_bytes():
            sc.unlink()
            print('live-feed: pruned stale live_patches/exvius_shop_catalogue.py', flush=True)
        import local_game
        # Use local_game's file timestamp / size as bundle signature
        sig_data = f"{getattr(local_game, '__file__', '')}:{os.path.getmtime(local_game.__file__)}"
        sig_hex = hashlib.sha256(sig_data.encode('utf-8')).hexdigest()
        marker = patch_dir / '.bundle_sig'
        if not marker.is_file() or marker.read_text(encoding='utf-8').strip() != sig_hex:
            for f in list(patch_dir.iterdir()):
                if f.name != '.bundle_sig':
                    try:
                        f.unlink()
                        print(f'live-feed: pruned old bundle patch {f.name}', flush=True)
                    except Exception:
                        pass
            marker.write_text(sig_hex, encoding='utf-8')
    except Exception as exc:
        print(f'live-feed: prune check error ({exc!r})', flush=True)


def start(writable_root, data_root=None):
    if data_root is None:
        import exvius_pack
        static = Path(exvius_pack.__file__).parent
    else:
        static = Path(data_root)
    for key, relative in (
        ('MST_DIR', 'mst_decoded'), ('TEXT_DIR', 'text_decoded'),
        ('ART_ROOT', 'cpk_extract'), ('CDN_ROOT', 'client/files'),
        ('COMMUNITY_ART_ROOT', 'gacha_community/art'),
        ('CDN_OVERLAY', 'overlay'), ('VERSION_TABLE_XML', 'client/shared_prefs/gamedata.xml'),
    ):
        os.environ[key] = str(static / relative)
    root = Path(writable_root)
    root.mkdir(parents=True, exist_ok=True)
    _prune_stale_ota_patches(root)
    try:
        from java import jclass
        bridge = jclass('com.exvius.local.LocalGameBridge')
        if bridge.context is not None:
            prefs = bridge.context.getSharedPreferences('offline_updates', 0)
            prefs.edit().remove('pending_apk').remove('pending_apk_version').commit()
    except Exception:
        pass
    import threading
    threading.Thread(target=_sync_ota_patches, args=(root,), daemon=True).start()
    native_files = root.parent
    if (native_files / 'mst').is_dir() and (native_files / 'common_lang').is_dir():
        # Content availability is consulted while LocalGame loads the save.
        # Bind the real native cache before that initialization takes place.
        os.environ['CDN_ROOT'] = str(native_files)
        os.environ['CDN_OVERLAY'] = str(native_files)
    from local_game import LocalGame
    game = LocalGame(root)
    try:
        from exvius_config import start_background_dashboard_server
        start_background_dashboard_server(port=8080)
    except Exception as exc:
        print(f"dashboard server error: {exc}", flush=True)
    if (native_files / 'mst').is_dir() and (native_files / 'common_lang').is_dir():
        game.server.State.cdn_root = str(native_files)
        # Index the native cache where the original Android game stores images.
        from ffbe_gacha import BANNER_ART_ROOTS, _BANNER_ART_INDEX
        for relative in ('homeMarquee', 'en/sd/static_banner', 'common_lang/sd/static_banner'):
            native_art = str(native_files / relative)
            if native_art not in BANNER_ART_ROOTS:
                BANNER_ART_ROOTS.append(native_art)
                _BANNER_ART_INDEX.clear()
    return game


def request(game, method, path, body, headers):
    try:
        return game.request(str(method), str(path), bytes(body), json.loads(str(headers)))
    except Exception as error:
        # Report only code locations, never request bodies, headers or saves.
        import traceback
        frames = traceback.extract_tb(error.__traceback__)
        print('LOCAL_REQUEST_FAILED type=' + type(error).__name__ + ' err=' + str(error) + ' at=' +
              '>'.join(frame.name + ':' + str(frame.lineno) for frame in frames), flush=True)
        raise


def summon_archive(game, selection=''):
    from ffbe_gacha import all_banners, missing_gacha_names
    from gacha_archive import menu
    with game.server.STATE_LOCK:
        player = game.server.State.player
        banners = all_banners()
        result = menu(player, banners, str(selection))
        result['names'] = missing_gacha_names(banners)
        result['limited_steps'] = [int(b['id']) for b in banners if b.get('steps') and b.get('tab') == 'limited']
        result['explanations'] = {str(b['id']): (
            'Choose a unit or prism from the selection list.' if b.get('selection') else
            str(len(b['steps'])) + '-step summon. Review each step\'s contents above.' if b.get('steps') else
            'Summon ' + str(b.get('draws', 1)) + ' reward(s). The button shows the cost. See Drop Rates for the reward list.')
            for b in banners}
        import ffbe_gacha
        if hasattr(ffbe_gacha, 'custom_target_name'):
            result['custom_target_name'] = ffbe_gacha.custom_target_name(player)
        else:
            result['custom_target_name'] = "Select in Drop Rates (Locked)"
        if hasattr(ffbe_gacha, 'custom_banner_explanation'):
            exp = ffbe_gacha.custom_banner_explanation(player)
            if exp and '9900001' in result.get('explanations', {}):
                result['explanations']['9900001'] = exp
        if selection:
            player.save(game.server.st.STATE_FILE, force=True)
        return json.dumps(result)


def event_archive(game, selection=''):
    from event_archive import menu
    with game.server.STATE_LOCK:
        player = game.server.State.player
        result = menu(player, str(selection))
        if selection:
            player.save(game.server.st.STATE_FILE, force=True)
        return json.dumps(result)


def shop_archive(game, selection=''):
    from exvius_shop_catalogue import labels
    return json.dumps(labels())


def raid_action(game, actor, skill, party):
    from exvius_raid_progress import record_party_action
    with game.server.STATE_LOCK:
        player = game.server.State.player
        changed = record_party_action(player, str(actor), int(skill), json.loads(str(party)))
        if changed:
            player.save(game.server.st.STATE_FILE, force=True)
        return changed


def title_action(game, action):
    from offline_menu import new_game, status
    server = game.server
    with server.STATE_LOCK:
        if action == 'new':
            result = new_game(server.State, server.st.STATE_FILE, server.st.STATE_SLOT)
        elif action == 'status':
            result = status(server.State, server.st.STATE_FILE)
        elif action == 'reload':
            from player_state import PlayerState
            server.State.player = PlayerState.load(server.st.STATE_FILE, slot=server.st.STATE_SLOT, mode='live')
            server.State.state_dirty = False
            result = status(server.State, server.st.STATE_FILE)
        elif action == 'save':
            if getattr(server.State, 'player', None):
                server.State.player.save(server.st.STATE_FILE, force=True)
            result = {'status': 'saved', 'path': server.st.STATE_FILE}
        elif action == 'get_state_file':
            result = {'status': 'ok', 'path': server.st.STATE_FILE}
        else:
            raise ValueError('Unknown title action: ' + str(action))
    return json.dumps(result)
