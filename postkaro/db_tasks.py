"""Video discovery & pipeline checkpoint task persistence helpers."""

import json
import uuid

from .db_core import iso, now, one, rows, run


def _decode_checkpoint(row):
    if not row:
        return row
    row = dict(row)
    try:
        row['checkpoint'] = json.loads(row.get('checkpoint') or '{}')
    except Exception:
        row['checkpoint'] = {}
    return row


def add_video_task(t):
    """Insert a new video task to be processed by the local hardware agent."""
    tid = t.get('task_id') or str(uuid.uuid4())
    cp = json.dumps(t.get('checkpoint') or {})
    rid = run(
        "INSERT INTO video_tasks (task_id, source_type, topic, url, video_id, title, thumbnail, channel, "
        "views, duration, reason, score, stage, progress, clips_count, batch_id, error, checkpoint, "
        "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (tid, t.get('source_type', 'topic'), t.get('topic', ''), t.get('url', ''), t.get('video_id', ''),
         t.get('title', ''), t.get('thumbnail', ''), t.get('channel', ''), int(t.get('views', 0)),
         float(t.get('duration', 0.0)), t.get('reason', ''), float(t.get('score', 0.0)),
         t.get('stage', 'queued'), float(t.get('progress', 0.0)), int(t.get('clips_count', 0)),
         t.get('batch_id'), t.get('error'), cp, iso(now()), iso(now()))
    )
    return {'id': rid, 'task_id': tid}


def update_video_task(tid_or_id, **fields):
    """Update fields of a task, ensuring checkpoint serialization and updated_at refresh."""
    if 'checkpoint' in fields and not isinstance(fields['checkpoint'], str):
        fields['checkpoint'] = json.dumps(fields['checkpoint'])
    fields['updated_at'] = iso(now())
    cols = ', '.join(f'{k}=?' for k in fields)
    if isinstance(tid_or_id, int) or str(tid_or_id).isdigit():
        run(f'UPDATE video_tasks SET {cols} WHERE id=?', (*fields.values(), int(tid_or_id)))
    else:
        run(f'UPDATE video_tasks SET {cols} WHERE task_id=?', (*fields.values(), str(tid_or_id)))


def get_video_task(tid_or_id):
    if isinstance(tid_or_id, int) or str(tid_or_id).isdigit():
        row = one('SELECT * FROM video_tasks WHERE id=?', (int(tid_or_id),))
    else:
        row = one('SELECT * FROM video_tasks WHERE task_id=?', (str(tid_or_id),))
    return _decode_checkpoint(row)


def list_video_tasks(stage=None, topic=None, limit=100):
    sql = 'SELECT * FROM video_tasks'
    clauses = []
    args = []
    if stage:
        clauses.append('stage=?')
        args.append(stage)
    if topic:
        clauses.append('topic LIKE ?')
        args.append(f'%{topic}%')
    if clauses:
        sql += ' WHERE ' + ' AND '.join(clauses)
    sql += ' ORDER BY id DESC LIMIT ?'
    args.append(limit)
    return [_decode_checkpoint(r) for r in rows(sql, tuple(args))]


def get_active_video_task():
    """Return the task currently being processed by the local hardware agent, if any."""
    row = one(
        "SELECT * FROM video_tasks WHERE stage IN ('downloading', 'transcribing', 'picking_moments', 'rendering') ORDER BY id ASC"
    )
    return _decode_checkpoint(row)


def get_resumable_tasks():
    """Return all unfinished tasks that need to be processed or resumed after reboot."""
    cur_iso = iso(now())
    out = rows(
        "SELECT * FROM video_tasks "
        "WHERE stage NOT IN ('completed', 'failed') "
        "  AND (next_try IS NULL OR next_try <= ?) "
        "ORDER BY id ASC",
        (cur_iso,)
    )
    return [_decode_checkpoint(r) for r in out]
