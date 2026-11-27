"""Paths shared by the story translation scripts. Intermediate files go to work/ (or $STORY_MT_WORK)."""
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(REPO / 'source' / 'server'))
import exvius_language as L  # noqa: E402

WORK = Path(os.environ.get('STORY_MT_WORK', HERE / 'work'))
WORK.mkdir(parents=True, exist_ok=True)
GLOSSARY = HERE / 'glossary.json'   # English => 繁體中文, official names first: the reference for every batch
ACCEPTED = HERE / 'accepted.json'   # reviewed lines that keep Latin letters on purpose: {English: translation}
TABLE = L.STORY_TABLE_FILE          # the shipped story_zh.json.gz
