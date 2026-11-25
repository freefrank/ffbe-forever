"""Index the public Global CDN archive for the in-game language option.

The archive is "Final Fantasy Brave Exvius FFBE (End of Service) Content Server Archive" on
archive.org (item `ffbe-eos-contentserver-archive`, file `ffbe_gl_contentserver_archive.rar`).
archive.org lists the RAR members and serves each one on its own, so a phone only downloads the
files of the language it needs. This script turns that listing into the small index the server
ships (`source/server/content/language_archive_index.json`):

* `text[lang][token]`  -> newest `localized_texts/<lang>/Ver<N>_<token>.dat` and its size;
* `sd[lang][dir/base]` -> newest `<lang>/sd/<dir>/Ver<N>_<base>` (or an unversioned name) and its size;
* `en_sd[dir/name]`    -> size of each original English `en/sd` file, so the device can tell an
  untouched retail English image from one this project repaired or added (those are kept).

usage: build_language_index.py [--listing saved.html] [--output path]
"""
import argparse
import html
import json
from pathlib import Path
import re
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
ITEM = 'https://archive.org/download/ffbe-eos-contentserver-archive/ffbe_gl_contentserver_archive.rar/'
PREFIX = 'FFBE_GL/d3syu63yncawjw.cloudfront.net/lapis-static-prod/dlc_assets_prod/'
LANGUAGES = ('zh', 'ko', 'fr', 'de', 'es', 'th', 'id')
ROW = re.compile(r'<td>(?:<a [^>]*>)?(FFBE_GL/[^<]+?)(?:</a>)?(?:<td>[^<]*)*?<td id="size">(\d*)')
VERSIONED = re.compile(r'^Ver(\d+)_(.+)$')


def rows(listing):
    for match in ROW.finditer(listing):
        path = html.unescape(match[1])
        if path.startswith(PREFIX) and match[2]:
            yield path[len(PREFIX):], int(match[2])


def build(listing):
    text = {lang: {} for lang in LANGUAGES}
    sd = {lang: {} for lang in LANGUAGES}
    en_sd = {}
    newest = {}
    for relative, size in rows(listing):
        parts = relative.split('/')
        if parts[0] == 'localized_texts' and len(parts) == 3 and parts[1] in text:
            match = re.fullmatch(r'Ver(\d+)_([A-Za-z0-9]{8})\.dat', parts[2])
            if match:
                key = ('text', parts[1], match[2])
                if int(match[1]) >= newest.get(key, -1):
                    newest[key] = int(match[1])
                    text[parts[1]][match[2]] = [parts[2], size]
        elif len(parts) >= 4 and parts[1] == 'sd' and (parts[0] == 'en' or parts[0] in sd):
            inner = '/'.join(parts[2:])
            if parts[0] == 'en':
                en_sd[inner] = size
                continue
            directory, name = '/'.join(parts[2:-1]), parts[-1]
            match = VERSIONED.match(name)
            version, base = (int(match[1]), match[2]) if match else (-1, name)
            key = ('sd', parts[0], directory, base)
            if version >= newest.get(key, -2):
                newest[key] = version
                sd[parts[0]][directory + '/' + base] = [inner, size]
    return {'source': {'url': ITEM, 'prefix': PREFIX,
                       'item': 'https://archive.org/details/ffbe-eos-contentserver-archive'},
            'text': text, 'sd': sd, 'en_sd': en_sd}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--listing', type=Path, help='Saved archive.org member listing (HTML).')
    parser.add_argument('--output', type=Path, default=ROOT / 'source/server/content/language_archive_index.json')
    args = parser.parse_args()
    if args.listing:
        listing = args.listing.read_text(encoding='utf-8', errors='replace')
    else:
        with urllib.request.urlopen(ITEM, timeout=600) as response:
            listing = response.read().decode('utf-8', 'replace')
    index = build(listing)
    if not index['en_sd'] or not all(index['text'].values()):
        raise ValueError('The archive listing did not contain the expected language folders.')
    args.output.write_text(json.dumps(index, ensure_ascii=False, separators=(',', ':'), sort_keys=True) + '\n',
                           encoding='utf-8')
    print(json.dumps({lang: {'text': len(index['text'][lang]), 'sd': len(index['sd'][lang])}
                      for lang in LANGUAGES}), f'en_sd {len(index["en_sd"])}', '->', args.output)


if __name__ == '__main__':
    main()
