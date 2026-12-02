"""Tests for split db_schema/db_tasks/server_platforms/server_discovery modules and PlatformError contracts."""

import os
import tempfile
import unittest
from unittest import mock

from postkaro import db, db_schema, db_tasks, server, server_discovery, server_platforms
from postkaro.platforms.base import PlatformError


class TestPostKaroModularArchitecture(unittest.TestCase):
    def test_platform_error_flags(self):
        err = PlatformError("try later", retry=True, login=False, patient=True)
        self.assertEqual(str(err), "try later")
        self.assertTrue(err.retry)
        self.assertFalse(err.login)
        self.assertTrue(err.patient)

    def test_db_tasks_crud_and_schema(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"POSTKARO_HOME": tmp}):
            db._ready.clear()
            try:
                created = db_tasks.add_video_task({
                    "topic": "ai clips",
                    "url": "https://example.com/v1",
                    "title": "Demo",
                    "checkpoint": {"step": "fetch"},
                })
                self.assertIn("task_id", created)
                fetched = db.get_video_task(created["task_id"])
                self.assertEqual(fetched["checkpoint"], {"step": "fetch"})
                db.update_video_task(created["task_id"], stage="downloading", progress=0.5)
                active = db.get_active_video_task()
                self.assertEqual(active["task_id"], created["task_id"])
                self.assertIn("video_tasks", db_schema.ADDED)
            finally:
                db._ready.clear()

    def test_gdrive_vault_and_youtube_scopes(self):
        from postkaro import gdrive, vault
        from postkaro.platforms import youtube

        self.assertEqual(youtube.SCOPES, ['https://www.googleapis.com/auth/youtube'])

        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(
            os.environ, {"POSTKARO_HOME": tmp, "POSTKARO_VAULT": "file"}
        ):
            db._ready.clear()
            vault.forget_key_cache()
            try:
                res = server_discovery.gdrive_save_token(None, {
                    'refresh_token': 'rt_test_123',
                    'client_id': 'cid_1',
                    'client_secret': 'csec_1',
                })
                self.assertEqual(res['status'], 'ok')
                creds = gdrive.get_credentials()
                self.assertIsNotNone(creds)
                self.assertEqual(creds.refresh_token, 'rt_test_123')
            finally:
                vault.forget_key_cache()
                db._ready.clear()

    def test_duplicate_clip_prevention(self):
        from datetime import timedelta
        from postkaro import worker
        from postkaro.platforms.base import Platform

        class FakeYT(Platform):
            name = 'youtube'
            remote_schedule = True
            def __init__(self):
                self.uploads = []
            def upload(self, post, account, progress):
                self.uploads.append(post['id'])
                return {'id': f'vid_{post["id"]}', 'visibility': 'public', 'scheduled': True}
            def check(self, account):
                return {'ok': True, 'name': 'RiftWhisk', 'expires': None}

        fake = FakeYT()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(
            os.environ, {"POSTKARO_HOME": tmp, "POSTKARO_VAULT": "file"}
        ), mock.patch.object(worker, "platform", return_value=fake):
            db._ready.clear()
            try:
                f1 = os.path.join(tmp, 'clip_a.mp4')
                with open(f1, 'wb') as fh:
                    fh.write(b'video-bytes-12345')
                db.save_account('youtube', 'UC1', 'RiftWhisk')
                b1 = db.run("INSERT INTO batches (kit, project, title, created) VALUES ('k1', 'p1', 'B1', ?)", (db.iso(db.now()),))
                b2 = db.run("INSERT INTO batches (kit, project, title, created) VALUES ('k2', 'p2', 'B2', ?)", (db.iso(db.now()),))
                c1 = db.run("INSERT INTO clips (batch_id, no, file, duration, size, title) VALUES (?, 1, ?, 30, 17, 'Clip A')", (b1, f1))
                c2 = db.run("INSERT INTO clips (batch_id, no, file, duration, size, title) VALUES (?, 1, 'gdrive:id1:other_name.mp4', 30, 17, 'Copy Clip A')", (b2,))
                when = db.iso(db.now() + timedelta(hours=2))
                p1 = db.run("INSERT INTO posts (clip_id, platform, enabled, title, state, when_utc) VALUES (?, 'youtube', 1, 'Clip A', 'live', ?)", (c1, when))
                p2 = db.run("INSERT INTO posts (clip_id, platform, enabled, title, state, when_utc) VALUES (?, 'youtube', 1, 'Copy Clip A', 'scheduled', ?)", (c2, when))
                self.assertEqual(db.duplicate_clip_post(c2, 'youtube', exclude_post_id=p2)['id'], p1)
                worker.tick()
                self.assertEqual(fake.uploads, [])
                self.assertEqual(db.post(p2)['state'], 'cancelled')
            finally:
                db._ready.clear()

    def test_server_routes_and_platform_status_wiring(self):
        route_paths = {r.path for r in server.routes()}
        self.assertIn("/api/platform/status", route_paths)
        self.assertIn("/api/discovery/sync_tasks", route_paths)
        self.assertIn("/api/dashboard/stats", route_paths)
        self.assertIn("/api/gdrive/token", route_paths)
        self.assertIn("/api/youtube/videos", route_paths)
        self.assertIn("/api/youtube/delete", route_paths)

        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"POSTKARO_HOME": tmp}):
            db._ready.clear()
            try:
                with mock.patch.object(server_platforms, "safe_vault_get", return_value=None):
                    statuses = server_platforms.get_platform_statuses()
                self.assertIn("youtube", statuses)
                self.assertIn("instagram", statuses)
                self.assertIn("facebook", statuses)
                self.assertFalse(statuses["instagram"]["credentials_valid"])
                res = server_discovery.discovery_update_task(None, {})
                self.assertEqual(res["status"], "error")
            finally:
                db._ready.clear()

    def test_gdrive_vault_and_youtube_scopes(self):
        from postkaro import gdrive, vault
        from postkaro.platforms import youtube

        self.assertEqual(youtube.SCOPES, ['https://www.googleapis.com/auth/youtube'])

        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(
            os.environ, {"POSTKARO_HOME": tmp, "POSTKARO_VAULT": "file"}
        ):
            db._ready.clear()
            vault.forget_key_cache()
            try:
                res = server_discovery.gdrive_save_token(None, {
                    'refresh_token': 'rt_test_123',
                    'client_id': 'cid_1',
                    'client_secret': 'csec_1',
                })
                self.assertEqual(res['status'], 'ok')
                creds = gdrive.get_credentials()
                self.assertIsNotNone(creds)
                self.assertEqual(creds.refresh_token, 'rt_test_123')
            finally:
                vault.forget_key_cache()
                db._ready.clear()

    def test_duplicate_clip_prevention(self):
        from datetime import timedelta
        from postkaro import worker
        from postkaro.platforms.base import Platform

        class FakeYT(Platform):
            name = 'youtube'
            remote_schedule = True
            def __init__(self):
                self.uploads = []
            def upload(self, post, account, progress):
                self.uploads.append(post['id'])
                return {'id': f'vid_{post["id"]}', 'visibility': 'public', 'scheduled': True}
            def check(self, account):
                return {'ok': True, 'name': 'RiftWhisk', 'expires': None}

        fake = FakeYT()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(
            os.environ, {"POSTKARO_HOME": tmp, "POSTKARO_VAULT": "file"}
        ), mock.patch.object(worker, "platform", return_value=fake):
            db._ready.clear()
            try:
                f1 = os.path.join(tmp, 'clip_a.mp4')
                with open(f1, 'wb') as fh:
                    fh.write(b'video-bytes-12345')
                db.save_account('youtube', 'UC1', 'RiftWhisk')
                b1 = db.run("INSERT INTO batches (kit, project, title, created) VALUES ('k1', 'p1', 'B1', ?)", (db.iso(db.now()),))
                b2 = db.run("INSERT INTO batches (kit, project, title, created) VALUES ('k2', 'p2', 'B2', ?)", (db.iso(db.now()),))
                c1 = db.run("INSERT INTO clips (batch_id, no, file, duration, size, title) VALUES (?, 1, ?, 30, 17, 'Clip A')", (b1, f1))
                c2 = db.run("INSERT INTO clips (batch_id, no, file, duration, size, title) VALUES (?, 1, 'gdrive:id1:other_name.mp4', 30, 17, 'Copy Clip A')", (b2,))
                when = db.iso(db.now() + timedelta(hours=2))
                p1 = db.run("INSERT INTO posts (clip_id, platform, enabled, title, state, when_utc) VALUES (?, 'youtube', 1, 'Clip A', 'live', ?)", (c1, when))
                p2 = db.run("INSERT INTO posts (clip_id, platform, enabled, title, state, when_utc) VALUES (?, 'youtube', 1, 'Copy Clip A', 'scheduled', ?)", (c2, when))
                self.assertEqual(db.duplicate_clip_post(c2, 'youtube', exclude_post_id=p2)['id'], p1)
                worker.tick()
                self.assertEqual(fake.uploads, [])
                self.assertEqual(db.post(p2)['state'], 'cancelled')
            finally:
                db._ready.clear()


if __name__ == "__main__":
    unittest.main()
