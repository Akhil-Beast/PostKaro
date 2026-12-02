"""Discovery, snapshot synchronization, dashboard telemetry, pipeline, and GDrive handlers."""

from . import dashboard, db, discovery, gdrive, hardware, pipeline
from .server_platforms import get_platform_statuses


def gdrive_clips(request, body):
    try:
        return {'clips': gdrive.list_clips(raise_on_error=True), 'folder_id': gdrive.folder_id()}
    except Exception as e:
        return {'clips': [], 'folder_id': gdrive.folder_id(), 'error': str(e)}


def gdrive_sync(request, body):
    return gdrive.sync_drive_to_batch()


def gdrive_save_token(request, body):
    """Store a refreshed Google Drive token in the vault so cloud workers can use it immediately."""
    from . import vault
    rt = (body or {}).get('refresh_token')
    if not rt:
        return {'status': 'error', 'message': 'refresh_token is required'}
    info = {
        'refresh_token': rt,
        'client_id': body.get('client_id'),
        'client_secret': body.get('client_secret'),
        'token_uri': body.get('token_uri') or 'https://oauth2.googleapis.com/token',
        'scopes': body.get('scopes') or gdrive.SCOPES,
    }
    vault.put('app:gdrive', info)
    return {'status': 'ok', 'has_refresh_token': True}


def youtube_videos(request, body):
    """List every video currently uploaded on the connected YouTube channel."""
    from .platforms import youtube
    acc = db.active_account('youtube')
    if not acc:
        return {'error': 'YouTube account not connected', 'videos': []}
    return {'videos': youtube.list_channel_videos(acc)}


def youtube_delete(request, body):
    """Delete duplicate/specified video IDs from YouTube and mark matching DB posts cancelled."""
    from .platforms import youtube
    acc = db.active_account('youtube')
    if not acc:
        return {'error': 'YouTube account not connected', 'deleted': []}
    ids = list((body or {}).get('ids') or [])
    if (body or {}).get('id'):
        ids.append(body['id'])
    deleted, errors = [], {}
    for vid in ids:
        try:
            ok = youtube.delete_channel_video(acc, vid)
            deleted.append({'id': vid, 'deleted': ok})
            db.run(
                "UPDATE posts SET state='cancelled', enabled=0, remote_id=NULL, url=NULL, error=NULL "
                "WHERE platform='youtube' AND (remote_id=? OR url LIKE ?)",
                (vid, f"%{vid}%"),
            )
        except Exception as e:
            errors[vid] = str(e)
    return {'deleted': deleted, 'errors': errors}


def discovery_search(request, body):
    query = body.get('query') or ''
    res = discovery.search_or_extract(query, max_results=10)
    res['results'] = res.get('videos', [])
    return res


def discovery_queue(request, body):
    videos = body.get('videos') or ([body['video']] if 'video' in body else [])
    topic = body.get('topic') or ''
    queued = []
    for v in videos:
        res = db.add_video_task({
            'source_type': 'url' if v.get('url') else 'topic',
            'topic': topic or v.get('topic', ''),
            'url': v.get('url', ''),
            'video_id': v.get('video_id', ''),
            'title': v.get('title', ''),
            'thumbnail': v.get('thumbnail', ''),
            'channel': v.get('channel', ''),
            'views': v.get('views', 0),
            'duration': v.get('duration', 0),
            'reason': v.get('reason', ''),
            'score': v.get('score', 0),
            'stage': 'queued',
        })
        queued.append(res)
    pipeline.start_background_pipeline()
    return {'queued': len(queued), 'tasks': queued}


def _apply_cloud_snapshot(snapshot):
    """Upsert batches, clips, and posts mirrored from the Local PC Agent inside one SQLite transaction."""
    if not isinstance(snapshot, dict):
        return
    con = db.connect()
    try:
        batch_map = {}
        for b in snapshot.get('batches', []):
            kit_val = b.get('kit')
            if not kit_val:
                continue
            row = con.execute("SELECT id FROM batches WHERE kit=?", (kit_val,)).fetchone()
            if row:
                bid = row['id']
            else:
                cur = con.execute(
                    "INSERT INTO batches (kit, project, title, channel, channel_url, source_url, created) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (kit_val, b.get('project'), b.get('title'), b.get('channel'),
                     b.get('channel_url'), b.get('source_url'), b.get('created')),
                )
                bid = cur.lastrowid
            batch_map[b.get('id')] = bid

        clip_map = {}
        for c in snapshot.get('clips', []):
            cbid = batch_map.get(c.get('batch_id'))
            if not cbid:
                continue
            row = con.execute(
                "SELECT id, file, cover FROM clips WHERE batch_id=? AND (file=? OR no=?)",
                (cbid, c.get('file'), c.get('no')),
            ).fetchone()
            if row:
                cid = row['id']
                upd_f = c.get('file') if str(c.get('file') or '').startswith('gdrive:') else row['file']
                upd_cov = c.get('cover') if c.get('cover') else row['cover']
                if upd_f != row['file'] or upd_cov != row['cover']:
                    con.execute(
                        "UPDATE clips SET file=?, cover=?, cover_kind=COALESCE(?, cover_kind) WHERE id=?",
                        (upd_f, upd_cov, c.get('cover_kind'), cid),
                    )
            else:
                cur = con.execute(
                    "INSERT INTO clips (batch_id, no, file, duration, size, score, title, caption, note, deep, "
                    "removed, cover, cover_kind) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)",
                    (cbid, c.get('no'), c.get('file'), c.get('duration'), c.get('size'), c.get('score'),
                     c.get('title'), c.get('caption'), c.get('note'), int(bool(c.get('deep'))),
                     c.get('cover'), c.get('cover_kind')),
                )
                cid = cur.lastrowid
            clip_map[c.get('id')] = cid

        for p in snapshot.get('posts', []):
            ccid = clip_map.get(p.get('clip_id'))
            plat = p.get('platform')
            if not ccid or not plat:
                continue
            row = con.execute("SELECT id, state FROM posts WHERE clip_id=? AND platform=?", (ccid, plat)).fetchone()
            if not row:
                con.execute(
                    "INSERT INTO posts (clip_id, platform, enabled, title, body, when_utc, state, account, url, "
                    "error, posted_at, updated) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (ccid, plat, int(bool(p.get('enabled'))), p.get('title') or '', p.get('body') or '',
                     p.get('when_utc'), p.get('state') or 'draft', p.get('account'), p.get('url'),
                     p.get('error'), p.get('posted_at'), p.get('updated')),
                )
            else:
                cur_st = row['state']
                loc_st = p.get('state')
                if (loc_st == 'live' and cur_st != 'live') or (
                    cur_st == 'draft' and loc_st in ('scheduled', 'waiting', 'live')
                ) or (
                    loc_st == 'cancelled' and cur_st in ('draft', 'scheduled', 'waiting', 'failed', 'missed')
                ):
                    con.execute(
                        "UPDATE posts SET state=?, when_utc=COALESCE(?, when_utc), url=COALESCE(?, url), "
                        "posted_at=COALESCE(?, posted_at), updated=COALESCE(?, updated), enabled=? WHERE id=?",
                        (loc_st, p.get('when_utc'), p.get('url'), p.get('posted_at'), p.get('updated'),
                         int(bool(p.get('enabled'))), row['id']),
                    )
        con.commit()
    finally:
        con.close()


def discovery_sync_tasks(request, body):
    local_tasks = body.get('tasks', [])
    for lt in local_tasks:
        tid = lt.get('task_id')
        if not tid:
            continue
        existing = db.one(
            "SELECT id, stage FROM video_tasks WHERE task_id=? OR (url=? AND url IS NOT NULL)",
            (tid, lt.get('url')),
        )
        if existing:
            db.update_video_task(
                tid,
                stage=lt.get('stage'),
                progress=lt.get('progress'),
                error=lt.get('error'),
                attempts=lt.get('attempts', 0),
                max_retries=lt.get('max_retries', 5),
                next_try=lt.get('next_try'),
                clips_count=lt.get('clips_count'),
                checkpoint=lt.get('checkpoint'),
            )
        else:
            db.add_video_task({
                'task_id': tid,
                'source_type': lt.get('source_type', 'youtube'),
                'topic': lt.get('topic', 'General'),
                'url': lt.get('url'),
                'video_id': lt.get('video_id'),
                'title': lt.get('title'),
                'thumbnail': lt.get('thumbnail'),
                'channel': lt.get('channel'),
                'views': lt.get('views', 0),
                'duration': lt.get('duration', 0),
                'reason': lt.get('reason'),
                'score': lt.get('score', 8.5),
                'stage': lt.get('stage', 'queued'),
                'progress': lt.get('progress', 0.0),
                'clips_count': lt.get('clips_count', 0),
                'attempts': lt.get('attempts', 0),
                'max_retries': lt.get('max_retries', 5),
                'next_try': lt.get('next_try'),
                'batch_id': lt.get('batch_id'),
                'checkpoint': lt.get('checkpoint'),
            })
    snapshot = body.get('snapshot')
    if snapshot:
        _apply_cloud_snapshot(snapshot)
    cloud_tasks = db.list_video_tasks(stage='queued', limit=50)
    return {'status': 'synced', 'cloud_queued': cloud_tasks}


def discovery_update_task(request, body):
    task_id = body.get('task_id')
    kwargs = {}
    for k in ('stage', 'progress', 'error', 'clips_count', 'attempts', 'max_retries', 'next_try'):
        if k in body:
            kwargs[k] = body[k]
    if task_id:
        db.update_video_task(task_id, **kwargs)
        return {'status': 'updated'}
    return {'status': 'error', 'message': 'missing task_id'}


def discovery_tasks(request, body):
    stage = request.query_params.get('stage')
    topic = request.query_params.get('topic')
    tasks = db.list_video_tasks(stage=stage, topic=topic, limit=100)
    return {'tasks': tasks}


def dashboard_stats(request, body):
    stats = dashboard.get_stats()
    try:
        charts = dashboard.get_charts()
        stats.update({
            'daily_uploads': charts.get('daily', []),
            'platforms': charts.get('platforms', {}),
            'status_breakdown': charts.get('status_breakdown', {}),
            'platform_controls': get_platform_statuses(),
        })
    except Exception:
        pass
    return stats


def dashboard_charts(request, body):
    return dashboard.get_charts()


def dashboard_tasks(request, body):
    params = request.query_params
    tasks = dashboard.get_tasks_table(
        topic=params.get('topic'),
        platform=params.get('platform'),
        status=params.get('status'),
        search=params.get('search'),
    )
    topics_rows = db.rows("SELECT DISTINCT topic FROM video_tasks WHERE topic != '' AND topic IS NOT NULL")
    topics = [r['topic'] for r in topics_rows]
    return {'tasks': tasks, 'topics': topics}


def dashboard_live(request, body):
    return dashboard.get_live_monitor()


def pipeline_action(request, body):
    action = request.path_params.get('action')
    if action == 'start':
        pipeline.set_paused(False)
        pipeline.start_background_pipeline()
        return {'status': 'started'}
    if action == 'pause':
        pipeline.set_paused(True)
        return {'status': 'paused'}
    if action == 'resume':
        pipeline.set_paused(False)
        pipeline.start_background_pipeline()
        return {'status': 'resumed'}
    if action == 'retry':
        task_id = body.get('task_id')
        if task_id:
            db.update_video_task(task_id, stage='queued', progress=0.0, attempts=0, next_try=None, error=None)
            pipeline.set_paused(False)
            pipeline.start_background_pipeline()
            return {'status': 'retried'}
    return {'status': 'unknown'}


def hardware_status(request, body):
    active = db.get_active_video_task()
    return hardware.get_telemetry(active_task=active)
