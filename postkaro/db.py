"""The queue and history (SQLite, one file in the data folder). No logins in here."""
import json

from .db_core import _ready, connect, iso, now, one, parse, rows, run
from .db_schema import ADDED, SCHEMA, ensure_schema  # noqa: F401
from .db_tasks import (  # noqa: F401
    add_video_task,
    get_active_video_task,
    get_resumable_tasks,
    get_video_task,
    list_video_tasks,
    update_video_task,
)

ACTIVE = ('scheduled', 'uploading', 'processing', 'waiting', 'publishing')
DONE = ('live', 'failed', 'cancelled')


def post(pid):
    p = one('SELECT * FROM posts WHERE id=?', (pid,))
    if p:
        p['remote'] = json.loads(p.get('remote') or '{}')
    return p


def update_post(pid, **f):
    if 'remote' in f and not isinstance(f['remote'], str):
        f['remote'] = json.dumps(f['remote'])
    f['updated'] = iso(now())
    cols = ', '.join(f'{k}=?' for k in f)
    run(f'UPDATE posts SET {cols} WHERE id=?', (*f.values(), pid))


def log(pid, text):
    run('INSERT INTO events (post_id, at, text) VALUES (?, ?, ?)', (pid, iso(now()), text))


def post_full(pid):
    """A post with its clip and batch fields (what a platform needs to upload it)."""
    p = post(pid)
    if not p:
        return None
    c = one('SELECT * FROM clips WHERE id=?', (p['clip_id'],))
    b = one('SELECT * FROM batches WHERE id=?', (c['batch_id'],))
    p['clip'], p['batch'] = c, b
    return p


def accounts(platform=None):
    sql, args = 'SELECT * FROM accounts', ()
    if platform:
        sql, args = sql + ' WHERE platform=?', (platform,)
    out = rows(sql + ' ORDER BY platform, name', args)
    for a in out:
        a['extra'] = json.loads(a.get('extra') or '{}')
    return out


def active_account(platform):
    for a in accounts(platform):
        if a['active']:
            return a
    return None


def post_account(p):
    """The account a post goes to: picked account, else platform's default."""
    if p.get('account'):
        return next((a for a in accounts(p['platform']) if a['account_id'] == p['account']), None)
    return active_account(p['platform'])


def save_account(platform, account_id, name, extra=None, expires=None, active=True):
    if active:
        run('UPDATE accounts SET active=0 WHERE platform=?', (platform,))
    run('INSERT INTO accounts (platform, account_id, name, extra, connected, expires, checked, status, problem, '
        'active) VALUES (?, ?, ?, ?, ?, ?, ?, "ok", NULL, ?) ON CONFLICT (platform, account_id) DO UPDATE SET '
        'name=excluded.name, extra=excluded.extra, connected=excluded.connected, expires=excluded.expires, '
        'checked=excluded.checked, status="ok", problem=NULL, active=excluded.active',
        (platform, account_id, name, json.dumps(extra or {}), iso(now()), expires, iso(now()), int(active)))
    run("UPDATE posts SET state='scheduled', error=NULL, attempts=0, next_try=NULL "
        "WHERE platform=? AND state='failed' AND (account=? OR account IS NULL OR account='') "
        "AND (error LIKE '%Reconnect%' OR error LIKE '%login%' OR error LIKE '%wrong key%')",
        (platform, account_id))
