"""Step 2. Download the retail copy of every story pack in scan.json (event + map), keeping only the _sg rows as JSON."""
import json, sys, threading
from concurrent.futures import ThreadPoolExecutor
from common import L, WORK

SCAN = WORK / 'scan.json'
OUT = WORK / 'retail'
index = json.loads(L.INDEX_FILE.read_text(encoding='utf-8'))
stories = index['story']
scan = json.load(open(SCAN, encoding='utf-8'))

jobs = {}
for path in scan:
    rel = path.split('native/', 1)[1]
    key = L.LanguageManager.story_key(rel)
    if key in stories:
        jobs[key] = stories[key]
print('jobs', len(jobs), 'MB', sum(v[1] for v in jobs.values()) // 2**20, flush=True)

lock = threading.Lock()
done = [0, 0]


def work(item):
    key, (name, size) = item
    target = OUT / (key + '.json')
    if target.is_file():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    pack = target.with_suffix('.cpk')
    try:
        L.archive_fetch(index, 'common_lang/sd/' + name, pack, size)
        with open(pack, 'rb') as stream:
            rows = {n: L.sg_rows(d) for n, d in L.read_sg_members(stream).items()}
        L._write_json(target, rows)
    except Exception as exc:
        with lock:
            done[1] += 1
        print('fail', key, repr(exc)[:200], flush=True)
    finally:
        pack.unlink(missing_ok=True)
    with lock:
        done[0] += 1
        if done[0] % 100 == 0:
            print('done', done[0], 'failed', done[1], flush=True)


# events first (small), maps after
order = sorted(jobs.items(), key=lambda kv: (kv[0].startswith('map'), kv[0]))
with ThreadPoolExecutor(int(sys.argv[1]) if len(sys.argv) > 1 else 12) as ex:
    list(ex.map(work, order))
print('finished', done, flush=True)
