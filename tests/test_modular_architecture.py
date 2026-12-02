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

    def test_gdrive_vault_and_youtube_unified_scopes(self):
        from postkaro import gdrive, vault
        from postkaro.platforms import youtube

        self.assertIn('https://www.googleapis.com/auth/drive.file', youtube.CONNECT_SCOPES)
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

    def test_server_routes_and_platform_status_wiring(self):
        route_paths = {r.path for r in server.routes()}
        self.assertIn("/api/platform/status", route_paths)
        self.assertIn("/api/discovery/sync_tasks", route_paths)
        self.assertIn("/api/dashboard/stats", route_paths)
        self.assertIn("/api/gdrive/token", route_paths)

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

    def test_gdrive_vault_and_youtube_unified_scopes(self):
        from postkaro import gdrive, vault
        from postkaro.platforms import youtube

        self.assertIn('https://www.googleapis.com/auth/drive.file', youtube.CONNECT_SCOPES)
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


if __name__ == "__main__":
    unittest.main()
