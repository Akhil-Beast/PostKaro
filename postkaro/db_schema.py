"""SQLite schema definition and additive release column migrations."""

SCHEMA = """
CREATE TABLE IF NOT EXISTS batches (
    id INTEGER PRIMARY KEY, kit TEXT UNIQUE, project TEXT, title TEXT, channel TEXT, channel_url TEXT,
    source_url TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS clips (
    id INTEGER PRIMARY KEY, batch_id INTEGER, no INTEGER, file TEXT, duration REAL, size INTEGER,
    score REAL, title TEXT, caption TEXT, note TEXT, deep INTEGER DEFAULT 0, removed INTEGER DEFAULT 0,
    UNIQUE (batch_id, no));
CREATE TABLE IF NOT EXISTS posts (
    id INTEGER PRIMARY KEY, clip_id INTEGER, platform TEXT, enabled INTEGER DEFAULT 1,
    title TEXT DEFAULT '', body TEXT DEFAULT '', when_utc TEXT, state TEXT DEFAULT 'draft', account TEXT,
    remote_id TEXT, remote TEXT DEFAULT '{}', url TEXT, error TEXT, attempts INTEGER DEFAULT 0,
    next_try TEXT, prepared_at TEXT, posted_at TEXT, updated TEXT,
    UNIQUE (clip_id, platform));
CREATE TABLE IF NOT EXISTS accounts (
    platform TEXT, account_id TEXT, name TEXT, extra TEXT DEFAULT '{}', connected TEXT, expires TEXT,
    checked TEXT, status TEXT DEFAULT 'ok', problem TEXT, active INTEGER DEFAULT 1,
    PRIMARY KEY (platform, account_id));
CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, post_id INTEGER, at TEXT, text TEXT);
CREATE TABLE IF NOT EXISTS video_tasks (
    id INTEGER PRIMARY KEY,
    task_id TEXT UNIQUE,
    source_type TEXT DEFAULT 'topic',
    topic TEXT DEFAULT '',
    url TEXT DEFAULT '',
    video_id TEXT DEFAULT '',
    title TEXT DEFAULT '',
    thumbnail TEXT DEFAULT '',
    channel TEXT DEFAULT '',
    views INTEGER DEFAULT 0,
    duration REAL DEFAULT 0,
    reason TEXT DEFAULT '',
    score REAL DEFAULT 0,
    stage TEXT DEFAULT 'queued',
    progress REAL DEFAULT 0.0,
    clips_count INTEGER DEFAULT 0,
    batch_id INTEGER,
    error TEXT,
    attempts INTEGER DEFAULT 0,
    max_retries INTEGER DEFAULT 5,
    next_try TEXT,
    checkpoint TEXT DEFAULT '{}',
    created_at TEXT,
    updated_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_tasks_stage ON video_tasks(stage);

"""

ADDED = {
    'clips': [('cover', 'TEXT'), ('cover_kind', 'TEXT'), ('cover_ms', 'INTEGER'), ('cover_v', 'INTEGER')],
    'posts': [('note', 'TEXT')],
    'video_tasks': [('attempts', 'INTEGER DEFAULT 0'), ('max_retries', 'INTEGER DEFAULT 5'), ('next_try', 'TEXT')],
}


def ensure_schema(con):
    """Apply base schema, additive columns, and legacy account backfills on a SQLite connection."""
    con.execute('PRAGMA journal_mode=WAL')
    con.executescript(SCHEMA)
    for table, cols in ADDED.items():
        have = {r[1] for r in con.execute(f'PRAGMA table_info({table})')}
        for name, kind in cols:
            if name not in have:
                con.execute(f'ALTER TABLE {table} ADD COLUMN {name} {kind}')
    con.execute(
        "UPDATE posts SET account=(SELECT a.account_id FROM accounts a WHERE a.platform=posts.platform "
        "AND a.active=1) WHERE account IS NULL AND remote_id IS NOT NULL "
        "AND state IN ('processing', 'waiting', 'publishing')"
    )
    con.commit()
