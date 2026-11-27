"""Step 1. Classify every story row of the phone's story packs (data-002..006 from data/latest.json, event and map
CPKs) as zh / jp / en, reading only TOCs and _sg members by HTTP range. Writes work/scan.json."""
import io, json, re, struct, urllib.request, zipfile, threading
from concurrent.futures import ThreadPoolExecutor
from common import L, WORK, REPO
latest = json.load(open(REPO / 'data' / 'latest.json', encoding='utf8'))
URLS = {p['id']: p['url'] for p in latest['packs']}

def rng(url, start, end):
    req = urllib.request.Request(url, headers={'Range': f'bytes={start}-{end}'})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read()
        except Exception:
            if attempt == 3: raise

class View(io.RawIOBase):
    """Seekable read-only view of [base, base+size) of a remote file, with a small block cache."""
    def __init__(self, url, base, size):
        self.url, self.base, self.size, self.pos, self.blocks = url, base, size, 0, {}
    def seekable(self): return True
    def readable(self): return True
    def tell(self): return self.pos
    def seek(self, off, whence=0):
        self.pos = {0: off, 1: self.pos + off, 2: self.size + off}[whence]; return self.pos
    def read(self, n=-1):
        if n is None or n < 0: n = self.size - self.pos
        n = max(0, min(n, self.size - self.pos))
        out = bytearray()
        B = 64 * 1024
        while n > 0:
            blk = self.pos // B
            if blk not in self.blocks:
                s = self.base + blk * B
                self.blocks[blk] = rng(self.url, s, min(self.base + self.size, s + B) - 1)
            data = self.blocks[blk]
            o = self.pos - blk * B
            take = data[o:o + n]
            out += take; self.pos += len(take); n -= len(take)
            if not take: break
        return bytes(out)
    def fileno(self): raise OSError
    def readinto(self, b):
        d = self.read(len(b)); b[:len(d)] = d; return len(d)

class Remote(io.RawIOBase):
    def __init__(self, url):
        self.url = urllib.request.urlopen(urllib.request.Request(url, headers={'Range': 'bytes=0-0'})).geturl()
        self.size = int(urllib.request.urlopen(urllib.request.Request(self.url, headers={'Range': 'bytes=0-0'})).headers['Content-Range'].split('/')[1])
        self.v = View(self.url, 0, self.size)
    def seekable(self): return True
    def readable(self): return True
    def tell(self): return self.v.pos
    def seek(self, o, w=0): return self.v.seek(o, w)
    def read(self, n=-1): return self.v.read(n)
    def readinto(self, b): return self.v.readinto(b)

HAN = re.compile('[\u3400-\u9fff]')
def classify(data):
    rows = []
    for line in data.decode('utf-8', 'replace').splitlines():
        parts = line.split('^')
        if len(parts) < 2 or not parts[1].strip(): continue
        en = parts[1]; zh = parts[2] if len(parts) > 2 else ''
        if zh.strip() and zh != en and not L.KANA.search(zh) and HAN.search(zh):
            kind = 'zh'
        elif L.KANA.search(zh) or L.KANA.search(en):
            kind = 'jp'
        else:
            kind = 'en'
        rows.append((parts[0], kind, en, zh))
    return rows

def scan_member(url, zinfo):
    head = rng(url, zinfo.header_offset, zinfo.header_offset + 29)
    nlen, xlen = struct.unpack('<HH', head[26:30])
    base = zinfo.header_offset + 30 + nlen + xlen
    view = View(url, base, zinfo.file_size)
    info = L.read_cpk(view)
    if info is None: return None
    out = {}
    for row in L.sg_members(info):
        name = str(info['table'].get(row, 'FileName'))
        off, length = info['table'].get(row, 'FileOffset'), info['table'].get(row, 'FileSize')
        view.seek(info['base'] + off)
        data = L.crilayla_decompress(view.read(length))
        out[name] = classify(data)
    return out

def main():
    results = {}
    lock = threading.Lock()
    for pack in ('data-002', 'data-003', 'data-004', 'data-005', 'data-006'):
        url = URLS[pack]
        z = zipfile.ZipFile(Remote(url))
        members = [i for i in z.infolist() if re.search(r'common_lang/sd/(event|map)\d?/', i.filename) and i.filename.endswith('.cpk')]
        print(pack, len(members), flush=True)
        if z.infolist()[0].compress_type != 0: print('compressed!', flush=True)
        final = z.fp.url
        def work(zi):
            try:
                r = scan_member(final, zi)
            except Exception as exc:
                r = {'error': repr(exc)}
            with lock:
                results[zi.filename] = r
        with ThreadPoolExecutor(12) as ex:
            list(ex.map(work, members))
        json.dump(results, open(WORK / 'scan.json', 'w', encoding='utf8'), ensure_ascii=False)
    print('done', len(results), flush=True)

url_final = {}
if __name__ == '__main__':
    main()
