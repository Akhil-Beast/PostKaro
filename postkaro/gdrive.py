"""Google Drive integration for PostKaro.

Enables PostKaro to fetch, stream, and manage short-form video clips directly from
the user's Google Drive folder ('ClipKaro Clips' / 1ZR0GzM9uIQsjbI4zI7gMuOEU6Ju-WC1T)
when running in cloud environments like Render.
"""
import io
import os
import sys
from pathlib import Path

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload

from . import db, paths, settings, vault

SCOPES = ['https://www.googleapis.com/auth/drive.file']
DEFAULT_FOLDER_ID = '1ZR0GzM9uIQsjbI4zI7gMuOEU6Ju-WC1T'


def folder_id():
    return os.environ.get('GDRIVE_FOLDER_ID') or DEFAULT_FOLDER_ID


def get_credentials():
    # 1. Vault credentials first (allows UI Replace / remote token sync to override env vars)
    app = vault.get('app:google') or {}
    client_id = app.get('client_id') or os.environ.get('GOOGLE_CLIENT_ID')
    client_secret = app.get('client_secret') or os.environ.get('GOOGLE_CLIENT_SECRET')
    refresh_token = os.environ.get('GDRIVE_REFRESH_TOKEN')

    gdrive_vault = vault.get('app:gdrive') or {}
    if gdrive_vault.get('refresh_token'):
        return Credentials(
            token=None,
            refresh_token=gdrive_vault['refresh_token'],
            token_uri=gdrive_vault.get('token_uri') or 'https://oauth2.googleapis.com/token',
            client_id=gdrive_vault.get('client_id') or client_id,
            client_secret=gdrive_vault.get('client_secret') or client_secret,
            scopes=gdrive_vault.get('scopes') or SCOPES,
        )

    # 2. Check unified YouTube account token if drive scope was granted
    for row in db.accounts('youtube'):
        acc_vault = vault.get('youtube:' + row['account_id']) or {}
        scopes = acc_vault.get('scopes') or []
        if acc_vault.get('refresh_token') and any('drive' in str(sc) for sc in scopes):
            return Credentials(
                token=None,
                refresh_token=acc_vault['refresh_token'],
                token_uri=acc_vault.get('token_uri') or 'https://oauth2.googleapis.com/token',
                client_id=client_id or acc_vault.get('client_id'),
                client_secret=client_secret or acc_vault.get('client_secret'),
                scopes=scopes,
            )

    # 3. Check for local token file
    token_file = Path(__file__).resolve().parent.parent / 'gdrive_token.json'
    if not token_file.exists():
        alt = Path(__file__).resolve().parent.parent.parent / 'clipkaro' / 'gdrive_token.json'
        if alt.exists():
            token_file = alt

    if token_file.exists():
        try:
            return Credentials.from_authorized_user_file(str(token_file), SCOPES)
        except Exception:
            pass

    if refresh_token and client_id and client_secret:
        return Credentials(
            token=None,
            refresh_token=refresh_token,
            token_uri='https://oauth2.googleapis.com/token',
            client_id=client_id,
            client_secret=client_secret,
            scopes=SCOPES
        )

    # 4. Fallback to any youtube refresh token
    for row in db.accounts('youtube'):
        acc_vault = vault.get('youtube:' + row['account_id']) or {}
        if acc_vault.get('refresh_token'):
            return Credentials(
                token=None,
                refresh_token=acc_vault['refresh_token'],
                token_uri='https://oauth2.googleapis.com/token',
                client_id=client_id or acc_vault.get('client_id'),
                client_secret=client_secret or acc_vault.get('client_secret'),
                scopes=SCOPES
            )

    return None


def get_service():
    creds = get_credentials()
    if not creds:
        return None
    try:
        return build('drive', 'v3', credentials=creds)
    except Exception as e:
        print(f"Error building Drive service: {e}")
        return None


def list_clips(target_folder_id=None, raise_on_error=False):
    fid = target_folder_id or folder_id()
    service = get_service()
    if not service:
        if raise_on_error:
            raise RuntimeError("Google Drive credentials unavailable")
        return []

    try:
        res = service.files().list(
            q=f"'{fid}' in parents and trashed = false",
            fields="files(id, name, size, mimeType, modifiedTime, webViewLink, thumbnailLink)"
        ).execute()
        return [f for f in res.get('files', []) if f['name'].lower().endswith(('.mp4', '.mov'))]
    except Exception as e:
        print(f"Error listing Google Drive clips: {e}")
        if raise_on_error:
            raise
        return []


def ensure_local_file(file_ref):
    """
    Given a clip file path or 'gdrive:<file_id>:<filename>', returns a local Path
    where the file is available, downloading it from Drive if necessary.
    """
    p = Path(file_ref)
    if p.exists():
        return p

    target_name = p.name
    if str(file_ref).startswith('gdrive:'):
        parts = str(file_ref).split(':', 2)
        target_name = parts[2] if len(parts) > 2 else f"{parts[1]}.mp4"

    if os.name == 'nt':
        clipkaro_out = Path('D:/clipkaro/output')
        if clipkaro_out.exists():
            for cand in clipkaro_out.rglob(target_name):
                if cand.is_file() and cand.stat().st_size > 0:
                    return cand

    clips_cache = paths.data_dir() / 'clips'
    clips_cache.mkdir(parents=True, exist_ok=True)
    cached = clips_cache / target_name
    if cached.exists() and cached.stat().st_size > 0:
        return cached

    service = get_service()
    if not service:
        return None

    file_id = None
    target_name = p.name

    if str(file_ref).startswith('gdrive:'):
        parts = str(file_ref).split(':', 2)
        file_id = parts[1]
        target_name = parts[2] if len(parts) > 2 else f"{file_id}.mp4"
    else:
        # Search by filename in Google Drive folder
        clips = list_clips()
        for c in clips:
            if c['name'] == p.name:
                file_id = c['id']
                target_name = c['name']
                break

    if not file_id:
        return None

    local_dest = clips_cache / target_name
    if local_dest.exists() and local_dest.stat().st_size > 0:
        return local_dest

    # Download from Google Drive
    from google.auth.exceptions import RefreshError
    from .platforms.base import PlatformError
    print(f"Downloading clip from Google Drive: {target_name} ({file_id})...")
    try:
        req = service.files().get_media(fileId=file_id)
        with open(local_dest, 'wb') as fh:
            downloader = MediaIoBaseDownload(fh, req, chunksize=10 * 1024 * 1024)
            done = False
            while not done:
                status, done = downloader.next_chunk()
                if status:
                    print(f"Download progress: {int(status.progress() * 100)}%")
    except RefreshError:
        if local_dest.exists():
            local_dest.unlink(missing_ok=True)
        err = PlatformError('Google Drive authorization expired or revoked. Reconnect YouTube / Google Drive to resume cloud downloads.', retry=True)
        err.patient = True
        raise err
    except Exception as e:
        if local_dest.exists():
            local_dest.unlink(missing_ok=True)
        if 'invalid_grant' in str(e):
            err = PlatformError('Google Drive authorization expired or revoked. Reconnect YouTube / Google Drive to resume cloud downloads.', retry=True)
            err.patient = True
            raise err
        raise

    print(f"Downloaded successfully to {local_dest}")
    return local_dest


def sync_drive_to_batch():
    """
    Inspects Google Drive folder, registers any new video clips in PostKaro's
    batches and clips database so they appear in the UI ready to schedule.
    """
    clips = list_clips()
    if not clips:
        return {'imported': 0, 'total': 0, 'message': 'No clips found in Google Drive folder.'}

    # Find or create a Google Drive batch
    batch = db.one("SELECT id FROM batches WHERE project='Google Drive Clips'")
    if not batch:
        batch_id = db.run(
            "INSERT INTO batches (kit, project, title, created) VALUES (?, ?, ?, ?)",
            ('gdrive:' + folder_id(), 'Google Drive Clips', 'Clips from Google Drive', db.iso(db.now()))
        )
    else:
        batch_id = batch['id']

    all_clips = db.rows("SELECT file, title, size FROM clips WHERE removed=0")
    existing_files = {r['file'] for r in all_clips}
    existing_basenames = {Path(str(r['file'] or '').split(':', 2)[-1]).name.lower() for r in all_clips if r['file']}
    existing_sizes = {int(r['size']) for r in all_clips if int(r['size'] or 0) > 0}
    existing_titles = {r['title'] for r in all_clips}

    imported = 0
    next_no = db.one("SELECT COALESCE(MAX(no), 0) + 1 AS n FROM clips WHERE batch_id=?", (batch_id,))['n']

    for c in clips:
        ref = f"gdrive:{c['id']}:{c['name']}"
        raw_name = c['name'].rsplit('.', 1)[0].replace('_', ' ').replace('-', ' ')
        title = raw_name.title()

        thumb = c.get('thumbnailLink')
        if thumb:
            thumb = thumb.replace('=s220', '=s720')
            db.run("UPDATE clips SET cover=?, cover_kind='gdrive' WHERE (file=? OR file LIKE ?) AND (cover IS NULL OR cover='')",
                   (thumb, ref, f"%{c['name']}"))

        size = int(c.get('size', 0))
        bname = c['name'].lower().strip()
        if (ref in existing_files or bname in existing_basenames or title in existing_titles
                or (size > 0 and size in existing_sizes)):
            continue
        existing_files.add(ref)
        existing_basenames.add(bname)
        existing_titles.add(title)
        if size > 0:
            existing_sizes.add(size)
        clip_id = db.run(
            "INSERT INTO clips (batch_id, no, file, duration, size, score, title, caption, cover, cover_kind) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (batch_id, next_no, ref, 30.0, size, 8.5, title, f"{title} #Shorts #Reels", thumb, 'gdrive' if thumb else None)
        )
        next_no += 1

        s = settings.load()
        for plat in ('youtube', 'instagram', 'facebook'):
            plat_enabled = 1 if plat == 'youtube' else int(bool(s.get(f"{plat}_enabled", False)))
            db.run(
                "INSERT INTO posts (clip_id, platform, enabled, title, body, state) VALUES (?, ?, ?, ?, ?, 'draft')",
                (clip_id, plat, plat_enabled, title, f"{title}\n\n#Shorts #Viral #Gaming")
            )
        imported += 1

    if batch_id:
        auto_plan_batch(batch_id)

    return {
        'imported': imported,
        'total': len(clips),
        'batch_id': batch_id,
        'message': f"Synced with Google Drive: {imported} new clip(s) imported, {len(clips)} total in Drive."
    }


def auto_plan_batch(batch_id):
    """Auto-assign scheduled 3:00 AM release times to all un-scheduled clips in the batch."""
    s = settings.load()
    from . import planner
    todo = db.rows(
        "SELECT p.id, p.platform, c.score, c.no FROM posts p JOIN clips c ON c.id=p.clip_id "
        "WHERE c.batch_id=? AND c.removed=0 AND p.enabled=1 AND (p.when_utc IS NULL OR p.when_utc='')",
        (batch_id,)
    )
    if todo:
        taken = planner.queue_taken()
        times = planner.plan(todo, s, taken=taken)
        for pid, when_dt in times.items():
            db.update_post(pid, when_utc=db.iso(when_dt))
            db.log(pid, f"Auto-scheduled slot assigned: {db.iso(when_dt)}")
