"""Settings (config.json) and the SQLite database for drafts and stats."""
import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
MEDIA_DIR = DATA_DIR / "media"      # public: Instagram fetches from here
DRAFTS_DIR = DATA_DIR / "drafts"    # private: files of saved/scheduled posts
CONFIG_FILE = DATA_DIR / "config.json"
DB_FILE = DATA_DIR / "app.db"

for d in (MEDIA_DIR, DRAFTS_DIR):
    d.mkdir(parents=True, exist_ok=True)

DEFAULT_SETTINGS = {
    "profile": {"about": "", "audience": "", "voice": "", "language": "English",
                "faceless": True},   # never suggest showing face / talking on camera
    "conventions": [],      # {id, name, start, end, location, booth}
    "hashtag_sets": [],     # {id, name, text}
    "templates": [],        # {id, name, text}
}

_lock = threading.Lock()


# ---------------------------------------------------------------- config
def load_config() -> dict:
    if CONFIG_FILE.exists():
        return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    return {}


def save_config(cfg: dict):
    with _lock:
        tmp = CONFIG_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
        os.chmod(tmp, 0o600)
        tmp.replace(CONFIG_FILE)


def update_config(**changes):
    cfg = load_config()
    cfg.update(changes)
    save_config(cfg)
    return cfg


def get_settings() -> dict:
    s = json.loads(json.dumps(DEFAULT_SETTINGS))
    saved = load_config().get("settings", {})
    for k, v in saved.items():
        if isinstance(v, dict) and isinstance(s.get(k), dict):
            s[k].update(v)
        else:
            s[k] = v
    return s


def save_settings(settings: dict):
    cfg = load_config()
    cfg["settings"] = settings
    save_config(cfg)


# ---------------------------------------------------------------- database
SCHEMA = """
CREATE TABLE IF NOT EXISTS drafts (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,              -- image | carousel | reel
  caption TEXT DEFAULT '',
  files TEXT DEFAULT '[]',         -- json list of file names in drafts/<id>/
  tags TEXT DEFAULT '[]',          -- json list (single image only)
  fit TEXT DEFAULT 'pad-white',
  replace_id TEXT,                 -- delete this post after publishing
  scheduled_at TEXT,               -- UTC ISO, null = plain draft
  status TEXT DEFAULT 'draft',     -- draft | scheduled | publishing | published | failed
  result TEXT,
  media_id TEXT,
  permalink TEXT,
  created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
  updated_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE TABLE IF NOT EXISTS media_info (
  media_id TEXT PRIMARY KEY,
  timestamp TEXT, media_type TEXT, product_type TEXT,
  caption TEXT, permalink TEXT, thumb TEXT,
  latest TEXT DEFAULT '{}'         -- json of latest metrics
);
CREATE TABLE IF NOT EXISTS media_stats (
  media_id TEXT, date TEXT, data TEXT,
  PRIMARY KEY (media_id, date)
);
CREATE TABLE IF NOT EXISTS account_daily (
  date TEXT PRIMARY KEY, data TEXT
);
"""


def _connect():
    con = sqlite3.connect(DB_FILE, timeout=30)
    con.row_factory = sqlite3.Row
    return con


with _connect() as _c:
    _c.executescript(SCHEMA)


@contextmanager
def db():
    con = _connect()
    try:
        yield con
        con.commit()
    finally:
        con.close()


def rows(sql, *args) -> list[dict]:
    with db() as con:
        return [dict(r) for r in con.execute(sql, args).fetchall()]


def one(sql, *args):
    r = rows(sql, *args)
    return r[0] if r else None


def run(sql, *args):
    with db() as con:
        con.execute(sql, args)


def merge_account_day(date: str, data: dict):
    with db() as con:
        r = con.execute("SELECT data FROM account_daily WHERE date=?", (date,)).fetchone()
        cur = json.loads(r["data"]) if r else {}
        cur.update(data)
        con.execute("INSERT OR REPLACE INTO account_daily(date, data) VALUES (?,?)",
                    (date, json.dumps(cur)))
