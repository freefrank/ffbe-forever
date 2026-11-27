#!/usr/bin/env python3
"""Add the in-game language option to a released FFBE-Forever / Exvius Offline APK.

The released APK's Python bundle (`assets/chaquopy/app.imy`) is newer than this repository's
`main`, so it is not replaced. Only the language feature is grafted onto it:

* new modules: `exvius_language.py`, `client_manifest.py`, `content/language_archive_index.json`;
* two one-line hooks in the APK's own `capture_server.py` (`/language`, `/api/language`), one that
  adds the Language category to the settings page it serves (the app opens `/settings2`), and one after
  the reply transform chain that translates server-written announcements and mail, and one that
  translates the in-game pages the server builds (summon drop rates);
* the start-up repair hook in its `android_game.py`;
* a link card on its dashboard (`settings_ui.py`), if the anchor is there.

Then `build.json` gets the new bundle hash, the old signature is dropped, and the APK is aligned and
signed with your key (Android requires a signature; it differs from the official one, so the official
app must be uninstalled before this one is installed).

usage:
  build_language_apk.py --base FFBE-Forever.apk --out FFBE-Forever-language.apk \
      [--zipalign PATH --apksigner PATH --keystore KS --ks-alias ALIAS]   (password: env KEYSTORE_PASSWORD)
"""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / 'source/server'
NEW_FILES = ('exvius_language.py', 'client_manifest.py', 'content/language_archive_index.json',
             'content/language_ui.json', 'content/story_zh.json.gz') + tuple(
    'content/opencc/' + name for name in ('TWPhrasesRev.txt', 'TWVariantsRevPhrases.txt', 'TWVariantsRev.txt',
                                          'TSPhrases.txt', 'TSCharacters.txt', 'LICENSE.txt', 'README.txt'))

GET_ANCHOR = "        clean_path = self.path.split('?')[0].rstrip('/') or '/'\n"
GET_HOOK = ("        if clean_path in ('/language', '/api/language'):   # FFBE-Forever language option\n"
            "            return __import__('exvius_language').handle_http(self)\n")
POST_ANCHOR = "    def do_POST(self):\n"
POST_HOOK = ("        if self.path == '/api/language':   # FFBE-Forever language option; never holds the game lock\n"
             "            return __import__('exvius_language').handle_http(self)\n")
BOOT_ANCHOR = ("    native_files = root.parent\n"
               "    if (native_files / 'mst').is_dir() and (native_files / 'common_lang').is_dir():\n")
BOOT_HOOK = ("        try:   # FFBE-Forever language option: repair before the client opens its files\n"
             "            __import__('exvius_language').boot(native_files, root)\n"
             "        except Exception as exc:\n"
             "            print(f'language: {exc!r}', flush=True)\n")
LINK_ANCHOR = "  </header>\n"
LINK = ('  </header>\n\n'
        '  <a href="/language" style="display:block; text-decoration:none; color:inherit; background:#181d27; '
        'border:1px solid #2b3548; border-radius:12px; padding:14px 16px; margin-bottom:16px;">\n'
        '    <b style="color:#60a5fa">Game Language / 遊戲語言 &rarr;</b>\n'
        '    <div style="font-size:12px; color:#94a3b8">English, 繁體中文, 简体中文, 한국어, Français, Deutsch, Español, '
        'ภาษาไทย, Bahasa Indonesia</div>\n'
        '  </a>\n')
# Every settings page leaves through this line; the language category is added on the way out.
SETTINGS_LINE = re.compile(r"^(?P<i>[ \t]+)content = (?P<f>get_page_html|get_settings_html)\(\)\.encode\('utf-8'\)\n", re.M)
SETTINGS_HOOK = ("{i}content = __import__('exvius_language').inject_settings({f}())"
                 ".encode('utf-8')   # FFBE-Forever language option\n")
# Every game reply leaves the transform chain through this statement; server-written announcement and mail text
# is translated right after it.
REPLY_LINE = re.compile(r"^(?P<i>[ \t]+)spec = reply_pipeline\((?:[^()]|\([^()]*\))*\)\n", re.M)
REPLY_HOOK = ("{i}spec = __import__('exvius_language').reply_hook(spec, reply_id)"
              "   # FFBE-Forever language option\n")
# The in-game web pages the server builds (the summon drop rates) are sent through this line.
PAGE_LINE = re.compile(r"^(?P<i>[ \t]+)data = html\.encode\('utf-8'\)\n", re.M)
PAGE_HOOK = ("{i}html = __import__('exvius_language').localize_page(html)   # FFBE-Forever language option\n")
SIGNATURE = re.compile(r'^META-INF/(MANIFEST\.MF|[^/]+\.(SF|RSA|DSA|EC))$')


def insert_after(text, anchor, addition, name):
    if text.count(anchor) != 1:
        raise SystemExit(f'{name}: expected exactly one anchor {anchor!r}, found {text.count(anchor)}')
    return text.replace(anchor, anchor + addition, 1)


def patch_bundle(old):
    """The new app.imy bytes and a list of what changed."""
    notes = []
    source = zipfile.ZipFile(io.BytesIO(old))
    names = set(source.namelist())
    replaced = {}
    for name in ('capture_server.py', 'android_game.py'):
        if name not in names:
            raise SystemExit(f'{name} is not in the APK bundle (compiled or missing); cannot add hooks.')
    server = source.read('capture_server.py').decode('utf-8')
    if "handle_http(self)" not in server:
        server = insert_after(server, GET_ANCHOR, GET_HOOK, 'capture_server.py do_GET')
        server = insert_after(server, POST_ANCHOR, POST_HOOK, 'capture_server.py do_POST')
        notes.append('capture_server.py: /language and /api/language routes')
    if 'inject_settings(' not in server:
        found = SETTINGS_LINE.findall(server)
        if len(found) != 1:
            raise SystemExit(f'capture_server.py: expected one settings page line, found {len(found)}')
        server = SETTINGS_LINE.sub(lambda m: SETTINGS_HOOK.format(**m.groupdict()), server, count=1)
        notes.append('capture_server.py: Language category on the settings page')
    if 'reply_hook(' not in server:
        found = REPLY_LINE.findall(server)
        if len(found) != 1:
            raise SystemExit(f'capture_server.py: expected one reply_pipeline statement, found {len(found)}')
        server = REPLY_LINE.sub(lambda m: m.group(0) + REPLY_HOOK.format(i=m['i']), server, count=1)
        notes.append('capture_server.py: announcement and mail text in the chosen language')
    if 'localize_page(' not in server:
        found = PAGE_LINE.findall(server)
        if len(found) != 1:
            raise SystemExit(f'capture_server.py: expected one local page line, found {len(found)}')
        server = PAGE_LINE.sub(lambda m: PAGE_HOOK.format(i=m['i']) + m.group(0), server, count=1)
        notes.append('capture_server.py: summon drop-rate pages in the chosen language')
    replaced['capture_server.py'] = server.encode('utf-8')
    game = source.read('android_game.py').decode('utf-8')
    if 'exvius_language' not in game:
        game = insert_after(game, BOOT_ANCHOR, BOOT_HOOK, 'android_game.py start()')
        notes.append('android_game.py: start-up repair hook')
    replaced['android_game.py'] = game.encode('utf-8')
    if 'settings_ui.py' in names:
        page = source.read('settings_ui.py').decode('utf-8')
        if '/language' not in page and page.count(LINK_ANCHOR) == 1:
            page = page.replace(LINK_ANCHOR, LINK, 1)
            notes.append('settings_ui.py: Game Language link card')
        elif '/language' not in page:
            notes.append('settings_ui.py: no anchor, open http://localhost:8080/language directly')
        replaced['settings_ui.py'] = page.encode('utf-8')
    for name in NEW_FILES:
        replaced[name] = (SERVER / name).read_bytes()
        notes.append(('updated ' if name in names else 'added ') + name)
    # Compile-check every Python file we write, before it reaches a phone.
    for name, data in replaced.items():
        if name.endswith('.py'):
            compile(data, name, 'exec')
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as target:
        for info in source.infolist():
            if info.filename in replaced or info.filename[:-1] in replaced:   # x.py or x.pyc
                continue
            target.writestr(info, source.read(info.filename))
        for name, data in replaced.items():
            info = zipfile.ZipInfo(name, date_time=(2000, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            target.writestr(info, data)
    return out.getvalue(), notes


def build(base, unsigned):
    with zipfile.ZipFile(base) as apk:
        bundle, notes = patch_bundle(apk.read('assets/chaquopy/app.imy'))
        build_json = json.loads(apk.read('assets/chaquopy/build.json'))
        build_json['assets']['app.imy'] = hashlib.sha1(bundle).hexdigest()
        with zipfile.ZipFile(unsigned, 'w') as out:
            for info in apk.infolist():
                if SIGNATURE.match(info.filename):
                    continue
                if info.filename == 'assets/chaquopy/app.imy':
                    data = bundle
                elif info.filename == 'assets/chaquopy/build.json':
                    data = json.dumps(build_json, indent=4).encode('utf-8')
                else:
                    data = apk.read(info.filename)
                copy = zipfile.ZipInfo(info.filename, date_time=info.date_time)
                copy.compress_type = info.compress_type
                copy.external_attr = info.external_attr
                out.writestr(copy, data)
    return notes


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--base', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--zipalign')
    parser.add_argument('--apksigner')
    parser.add_argument('--keystore')
    parser.add_argument('--ks-alias', default='ffbe-language')
    args = parser.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    unsigned = args.out.with_name(args.out.stem + '-unsigned.apk')
    for note in build(args.base, unsigned):
        print('  +', note)
    if not (args.zipalign and args.apksigner and args.keystore):
        print('Unsigned APK (not installable until aligned and signed):', unsigned)
        return
    subprocess.run([args.zipalign, '-p', '-f', '4', str(unsigned), str(args.out)], check=True)
    unsigned.unlink()
    password = os.environ.get('KEYSTORE_PASSWORD')
    if not password:
        raise SystemExit('Set KEYSTORE_PASSWORD.')
    subprocess.run([args.apksigner, 'sign', '--ks', args.keystore, '--ks-key-alias', args.ks_alias,
                    '--ks-pass', 'env:KEYSTORE_PASSWORD', '--key-pass', 'env:KEYSTORE_PASSWORD', str(args.out)],
                   check=True)
    subprocess.run([args.apksigner, 'verify', '--print-certs', str(args.out)], check=True)
    print('Signed APK:', args.out)


if __name__ == '__main__':
    sys.exit(main())
