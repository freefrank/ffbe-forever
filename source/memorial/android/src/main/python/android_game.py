"""Android binding for the existing local game engine and bundled data."""
import hashlib
import json
import os
from pathlib import Path
import re
import sys

LIVE_PATCHES_MANIFEST = 'https://exvius-live-feed-de2be7.gitlab.io/patches/manifest.json'


_FETCH_ERRORS = []   # why the last download attempts failed (printed by the sync; never raised)


def _fetch_remote_bytes(url, timeout_ms=4000, deadline=None):
    """Download `url`; None on any failure. TLS certificates are VERIFIED on both paths.

    `urllib` goes first: it works on Android's main thread (where `start()` runs) and follows GitLab Pages'
    308 redirects, with Android's system CA certificates loaded (see `_android_ssl_context`). Android's own
    HTTPS client is the fallback; it is refused on the main thread (NetworkOnMainThreadException) and only
    helps when called from a worker. `deadline` (a `time.monotonic()` value) caps the whole call, so a dead
    network cannot hold startup for two full timeouts.
    """
    import time

    def remaining_ms():
        return timeout_ms if deadline is None else min(timeout_ms, int((deadline - time.monotonic()) * 1000))

    try:
        if remaining_ms() <= 0:
            return None
        import urllib.request

        class _Follow308(urllib.request.HTTPRedirectHandler):
            # Python 3.10's urllib follows 301/302/303/307 but not 308, which GitLab Pages uses.
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                if code == 308 and req.get_method() in ('GET', 'HEAD'):
                    return urllib.request.Request(newurl, headers=dict(req.header_items()),
                                                  origin_req_host=req.origin_req_host, unverifiable=True)
                return super().redirect_request(req, fp, code, msg, headers, newurl)
            http_error_308 = urllib.request.HTTPRedirectHandler.http_error_302

        opener = urllib.request.build_opener(_Follow308(), urllib.request.HTTPSHandler(context=_android_ssl_context()))
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        with opener.open(req, timeout=remaining_ms() / 1000.0) as resp:
            if resp.status == 200:
                return resp.read()
    except Exception as exc:
        _FETCH_ERRORS.append('urllib: %s: %s' % (type(exc).__name__, str(exc)[:120]))
    try:
        if remaining_ms() <= 0:
            return None
        from java import jclass
        URL = jclass('java.net.URL')
        ByteArrayOutputStream = jclass('java.io.ByteArrayOutputStream')
        conn = URL(url).openConnection()
        conn.setConnectTimeout(remaining_ms())
        conn.setReadTimeout(remaining_ms())
        conn.setUseCaches(False)
        if conn.getResponseCode() == 200:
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
    except Exception as exc:
        _FETCH_ERRORS.append('java: %s: %s' % (type(exc).__name__, str(exc)[:120]))
    return None


_SSL_CONTEXT = []


def _android_ssl_context():
    """A VERIFYING `ssl` context that trusts Android's own CA store. Python on Android has no CA bundle of its
    own, so `create_default_context()` alone rejects every site; this loads the system certificates the way
    the Java client already trusts them. Verification (chain and hostname) stays ON."""
    if _SSL_CONTEXT:
        return _SSL_CONTEXT[0]
    import ssl
    ctx = ssl.create_default_context()
    pems = []
    for folder in ('/apex/com.android.conscrypt/cacerts', '/system/etc/security/cacerts'):
        try:
            names = sorted(os.listdir(folder))
        except Exception:
            continue
        for name in names:
            try:
                with open(os.path.join(folder, name), 'r', errors='ignore') as handle:
                    pems.append(handle.read())
            except Exception:
                pass
    try:
        ctx.load_verify_locations(cadata='\n'.join(pems))
    except Exception:
        for pem in pems:                  # one malformed file must not discard the rest
            try:
                ctx.load_verify_locations(cadata=pem)
            except Exception:
                pass
    _SSL_CONTEXT.append(ctx)
    return ctx


def _network_available():
    """False only when Android positively reports no connection. Unknown (no permission, no context)
    counts as available, so the sync still tries and is bounded by its own deadline."""
    try:
        from java import jclass
        context = jclass('com.exvius.local.LocalGameBridge').context
        if context is None:
            return True
        info = context.getSystemService('connectivity').getActiveNetworkInfo()
        return info is not None and bool(info.isConnected())
    except Exception:
        return True


OTA_BUDGET_SECONDS = 5.0   # whole-sync cap (start() runs on Android's UI thread, which already waits on start())
OTA_NEVER_SAVED = ('capture_server.py',)    # in the manifest but intentionally never applied: never download it
OTA_ROLLBACK_AFTER = 2     # consecutive boots that applied a patch set but never started the game


BUNDLE_DIR = os.path.dirname(os.path.abspath(__file__))   # the APK's own Python files (extracted: extract_packages=*)


def _sha_file(path):
    try:
        with open(path, 'rb') as handle:
            return hashlib.sha256(handle.read()).hexdigest().lower()
    except Exception:
        return ''


def _bundle_signature(bundle_dir=None):
    """Content hash of the Python app bundled in THIS APK (plus the manifest URL). It changes whenever the
    APK's code changes, so patches cached against an older build are dropped instead of shadowing newer
    bundled code. If the folder cannot be read the signature is just the URL (constant): fail safe, keep cache."""
    bundle_dir = bundle_dir or BUNDLE_DIR
    digest = hashlib.sha256()
    try:
        names = sorted(n for n in os.listdir(bundle_dir) if n.endswith(('.py', '.json', '.yaml')))
    except Exception:
        names = []
    for name in names:
        digest.update(name.encode('utf-8'))
        digest.update(_sha_file(os.path.join(bundle_dir, name)).encode('ascii'))
    digest.update(LIVE_PATCHES_MANIFEST.encode('utf-8'))
    return digest.hexdigest()


def _ota_dirs(root):
    return root / 'live_patches', root / 'live_patches_staging', root / 'live_patches_prev'


def _read_json(path, default):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except Exception:
        return default


def _ota_recover(root):
    """Crash-loop guard. A boot that applied a new patch set writes `.boot_pending`; the game removes it once
    `start()` completes. If it is still there after OTA_ROLLBACK_AFTER boots, the set is bad: put the previous
    files back and remember the bad hashes so the same set is not applied again."""
    import shutil
    patch_dir, _staging, prev = _ota_dirs(root)
    marker = patch_dir / '.boot_pending'
    if not marker.is_file():
        return
    info = _read_json(marker, {})
    attempts = int(info.get('attempts', 0)) + 1
    if attempts < OTA_ROLLBACK_AFTER:
        info['attempts'] = attempts
        marker.write_text(json.dumps(info), encoding='utf-8')
        print('live-feed: last patched boot did not finish starting (%d/%d)' % (attempts, OTA_ROLLBACK_AFTER), flush=True)
        return
    for name in info.get('names', []):
        target = patch_dir / name
        try:
            if (prev / name).is_file():
                shutil.copy2(prev / name, target)
            elif (prev / (name + '.absent')).is_file() and target.is_file():
                target.unlink()
        except Exception:
            pass
    bad = set(_read_json(patch_dir / '.bad_shas', [])) | set(info.get('shas', []))
    (patch_dir / '.bad_shas').write_text(json.dumps(sorted(bad)), encoding='utf-8')
    marker.unlink()
    print('live-feed: ROLLED BACK patch set %s after %d failed boots; those versions are skipped' % (
        info.get('names'), attempts), flush=True)


def _ota_mark_success(root):
    """The game started: the patch set that was applied this boot is good."""
    try:
        marker = _ota_dirs(root)[0] / '.boot_pending'
        if marker.is_file():
            marker.unlink()
    except Exception:
        pass


def _sync_ota_patches(root, budget=None):
    """Make `live_patches` importable, then (if online) bring it up to the manifest as ONE set.

    Run it BEFORE any server module is imported: a module already in memory keeps its old code, which is
    why patches used to take two boots to apply. The sys.path entry is added unconditionally, so patches
    cached by an earlier boot win even when the network is down.

    Downloads go to a staging folder, in parallel. Only when EVERY changed file is staged and hash-verified
    are they swapped in together (never a mixed set). If the budget runs out first, the downloads keep
    running and stay staged, so the next boot finishes the job; nothing is applied half-way.
    """
    import time
    patch_dir, staging, prev = _ota_dirs(root)
    patch_dir.mkdir(parents=True, exist_ok=True)
    if str(patch_dir) not in sys.path:
        sys.path.insert(0, str(patch_dir))
    started = time.monotonic()
    deadline = None if budget is None else started + budget
    if not _network_available():
        print('live-feed: offline, using cached patches', flush=True)
        return
    _android_ssl_context()
    ctx_s = time.monotonic() - started
    raw = _fetch_remote_bytes(LIVE_PATCHES_MANIFEST, timeout_ms=3000, deadline=deadline)
    manifest_s = time.monotonic() - started
    if not raw:
        print('live-feed: manifest not fetched (%s); using cached patches' % ('; '.join(_FETCH_ERRORS[-2:]) or 'no detail'),
              flush=True)
        return
    try:
        manifest = json.loads(raw.decode('utf-8'))
        bad = set(_read_json(patch_dir / '.bad_shas', []))
        pending, revert = [], []
        for entry in manifest.get('files') or []:
            name = str(entry.get('name') or '')
            url = str(entry.get('url') or '')
            sha = str(entry.get('sha256') or '').lower()
            if not re.fullmatch(r'[A-Za-z0-9_.-]{1,80}', name) or not sha or name in OTA_NEVER_SAVED or sha in bad:
                continue
            target = patch_dir / name
            if target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest().lower() == sha:
                continue
            if _sha_file(os.path.join(BUNDLE_DIR, name)) == sha:
                if target.is_file():
                    revert.append(name)     # the APK already has this exact version; the cached copy is stale
                continue                    # ...so there is nothing to download
            rejected = patch_dir / (name + '.rejected')
            if rejected.is_file() and rejected.read_text(encoding='utf-8').strip() == sha:
                continue                # this exact version was downloaded and refused before
            pending.append((name, url, sha))
        if not pending and not revert:
            print('live-feed: up to date (ssl %.2fs, manifest %.2fs)' % (ctx_s, manifest_s), flush=True)
            return

        def staged(name, sha):
            f = staging / name
            return f.is_file() and hashlib.sha256(f.read_bytes()).hexdigest().lower() == sha

        staging.mkdir(parents=True, exist_ok=True)
        todo = [item for item in pending if not staged(item[0], item[2])]

        def fetch_to_staging(name, url, sha):
            content = _fetch_remote_bytes(url, 8000, None)
            if not content or hashlib.sha256(content).hexdigest().lower() != sha:
                return False
            if name == 'battle_content.py' and b'_resolve_index_dir' not in content:
                (patch_dir / (name + '.rejected')).write_text(sha, encoding='utf-8')
                return True
            tmp = staging / (name + '.tmp')
            tmp.write_bytes(content)
            tmp.replace(staging / name)
            return True

        if todo:
            from concurrent.futures import ThreadPoolExecutor, wait
            pool = ThreadPoolExecutor(max_workers=6)
            futures = [pool.submit(fetch_to_staging, *item) for item in todo]
            left = None if deadline is None else max(0.1, deadline - time.monotonic())
            wait(futures, timeout=left)
            pool.shutdown(wait=False)       # stragglers keep downloading into staging for the next boot

        def settled(name, sha):
            rejected = patch_dir / (name + '.rejected')
            return staged(name, sha) or (rejected.is_file() and rejected.read_text(encoding='utf-8').strip() == sha)

        waiting = [name for name, _url, sha in pending if not settled(name, sha)]
        if waiting:
            print('live-feed: %d of %d patch file(s) staged in %.2fs (ssl %.2fs, manifest %.2fs); applying together once %s '
                  'arrive' % (len(pending) - len(waiting), len(pending), time.monotonic() - started, ctx_s, manifest_s,
                              waiting[:4]), flush=True)
            return
        import shutil
        names = [name for name, _url, sha in pending if (staging / name).is_file()]
        shutil.rmtree(prev, ignore_errors=True)
        prev.mkdir(parents=True, exist_ok=True)
        (patch_dir / '.boot_pending').write_text(json.dumps(          # written BEFORE the swap: crash-safe
            {'names': names + revert, 'shas': [sha for n, _u, sha in pending if n in names], 'attempts': 0}),
            encoding='utf-8')
        for name in revert:
            shutil.copy2(patch_dir / name, prev / name)
            (patch_dir / name).unlink()
            print('live-feed: dropped stale cached %s (the APK already has the current version)' % name, flush=True)
        for name in names:
            target = patch_dir / name
            if target.is_file():
                shutil.copy2(target, prev / name)
            else:
                (prev / (name + '.absent')).write_text('', encoding='utf-8')
            (staging / name).replace(target)
            print('live-feed: applied OTA patch %s (%s)' % (name, [s for n, _u, s in pending if n == name][0][:12]), flush=True)
        print('live-feed: patch set applied in %.2fs (ssl %.2fs, manifest %.2fs): %d file(s), %d dropped' % (
            time.monotonic() - started, ctx_s, manifest_s, len(names), len(revert)), flush=True)
    except Exception as exc:
        print(f'live-feed: OTA patch check skipped ({type(exc).__name__}: {exc})', flush=True)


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
        fs = patch_dir / 'ffbe_state.py'
        if fs.is_file() and b'Frostzone123' in fs.read_bytes():
            fs.unlink()
            print('live-feed: pruned stale live_patches/ffbe_state.py', flush=True)
        sc = patch_dir / 'exvius_shop_catalogue.py'
        if sc.is_file() and b'290060000' not in sc.read_bytes():
            sc.unlink()
            print('live-feed: pruned stale live_patches/exvius_shop_catalogue.py', flush=True)
        sig_hex = _bundle_signature()
        marker = patch_dir / '.bundle_sig'
        if not marker.is_file() or marker.read_text(encoding='utf-8').strip() != sig_hex:
            for f in list(patch_dir.iterdir()):
                if f.name != '.bundle_sig':
                    try:
                        f.unlink()
                        print(f'live-feed: pruned old bundle patch {f.name}', flush=True)
                    except Exception:
                        pass
            import shutil
            for extra in (root / 'live_patches_staging', root / 'live_patches_prev'):
                shutil.rmtree(extra, ignore_errors=True)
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
    _ota_recover(root)
    _sync_ota_patches(root, budget=OTA_BUDGET_SECONDS)   # before LocalGame imports the server modules
    native_files = root.parent
    if (native_files / 'mst').is_dir() and (native_files / 'common_lang').is_dir():
        try:   # FFBE-Forever language option: repair before the client opens its files
            __import__('exvius_language').boot(native_files, root)
        except Exception as exc:
            print(f'language: {exc!r}', flush=True)
        # Content availability is consulted while LocalGame loads the save.
        # Bind the real native cache before that initialization takes place.
        os.environ['CDN_ROOT'] = str(native_files)
        os.environ['CDN_OVERLAY'] = str(native_files)
    from local_game import LocalGame
    game = LocalGame(root)
    _ota_mark_success(root)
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
