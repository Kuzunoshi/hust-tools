"""分集、实际档位、授权状态和异步界面。全部使用本地模拟数据。"""
import os
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import Mock, patch

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMenu
from yt_dlp import YoutubeDL
from yt_dlp.extractor.bilibili import BiliBiliIE

from access_ui import ScanDialog
from app import Window, make_app
from bili_account import Account, AccountStore, LoginExpired, identity, scan, validate
from bili_video import (Episode, Quality, QualityChanged, catalog, check_episode, exact_selector,
                        inspect_episode, qualities)
from engine import DownloadOptions, parse_link, verify_video
from test_media import BV, LINK, make_job

PARTS = {"bvid": BV, "title": "两个分 P", "pages": [
    {"page": 1, "duration": 87, "part": "第一节"},
    {"page": 2, "duration": 3923, "part": "第二节"}]}
USER = Account("示例账号", False, "42", (("SESSDATA", "offline-only", ".bilibili.com", "/", None),))
VIP = replace(USER, vip=True)
LOW = Quality("64", 1280, 720, 30, 64, "SDR", True, "avc1")
HIGH = Quality("116", 1920, 1080, 60, 116, "SDR", True, "avc1")
QR = {"url": "https://passport.bilibili.com/example", "qrcode_key": "offline"}


class AccountTests(unittest.TestCase):
    @patch("bili_account.api")
    def test_identity_and_session_scope(self, api):
        api.return_value = {"mid": 42, "isLogin": True, "uname": "示例账号", "vip": {"status": 1}}
        with USER.session() as session:
            session.cookies.set("ignored", "no-export", domain="fakebilibili.com")
            self.assertEqual(identity(session), VIP)
            self.assertNotIn("offline-only", repr(VIP))
        with self.assertRaises(LoginExpired):
            validate(replace(USER, uid="99"))
        api.return_value = {"isLogin": False}
        with self.assertRaises(LoginExpired):
            validate(USER)

    def test_scan_confirm_expire_cancel(self):
        stop = Mock()
        stop.wait.return_value = stop.is_set.return_value = False
        progress = []
        states = [QR, {"code": 86101}, {"code": 86090}, {"code": 0}]
        with patch("bili_account.api", side_effect=states), patch("bili_account.identity", return_value=VIP):
            self.assertEqual(scan(stop, progress.append), VIP)
        self.assertIsInstance(progress[0][0][0], bool)
        self.assertIn("手机", progress[1])
        with patch("bili_account.api", side_effect=[QR, {"code": 86038}]):
            with self.assertRaisesRegex(RuntimeError, "已过期"):
                scan(stop, progress.append)
        stop.is_set.return_value = True
        with patch("bili_account.api", return_value=QR):
            self.assertIsNone(scan(stop, progress.append))
        with patch("bili_account.api", return_value=dict(QR, url="https://fakebilibili.com/")):
            with self.assertRaisesRegex(RuntimeError, "获取失败"):
                scan(stop, progress.append)

    def test_exit_does_not_reuse_legacy(self):
        with TemporaryDirectory() as tmp:
            store = AccountStore(Path(tmp))
            store.legacy.parent.mkdir()
            legacy = "#HttpOnly_.bilibili.com\tTRUE\t/\tTRUE\t0\tSESSDATA\toffline-only\n"
            store.legacy.write_text(legacy, encoding="utf8")
            self.assertEqual(store.load().cookies, USER.cookies)
            store.save()
            self.assertFalse(store.load().cookies)
            self.assertEqual(store.legacy.read_text(encoding="utf8"), legacy)
            with patch("bili_account.protect", side_effect=OSError):
                with self.assertRaises(OSError):
                    store.save(VIP)
            self.assertFalse(store.file.read_bytes())

    @unittest.skipUnless(os.name == "nt", "Windows DPAPI")
    def test_protected_storage(self):
        with TemporaryDirectory() as tmp:
            store = AccountStore(Path(tmp))
            store.save(VIP)
            self.assertNotIn(b"offline-only", store.file.read_bytes())
            self.assertEqual(store.load().cookies, VIP.cookies)
            self.assertFalse(store.load().signed_in)  # 仍须在线验证


class CatalogTests(unittest.TestCase):
    def test_multipart_and_collection(self):
        other = "BV1xx411c7mE"
        data = dict(PARTS, ugc_season={"title": "课程", "sections": [
            {"episodes": [{"bvid": other, "title": "第一课"}, {"bvid": BV}]},
            {"episodes": [{"bvid": other}, {"aid": 123, "title": "第三课"}]}]})
        result = catalog(LINK + "?p=2", data)
        self.assertEqual((result.selected, len(result.parts)), (2, 4))
        self.assertEqual(result.parts[2].duration, "1:05:23")
        self.assertEqual(result.parts[2].url, LINK + "?p=2")
        self.assertEqual(result.parts[1].title, "P1  第一节")
        self.assertTrue(result.parts[-1].url.endswith("av123"))
        with self.assertRaises(ValueError):
            catalog(LINK + "?p=3", PARTS)
        with self.assertRaises(ValueError):
            parse_link(LINK + "?p=0")
        check_episode(LINK + "?p=2", {"id": BV + "_p2"})
        for key in (other + "_p2", BV, BV + "_p1"):
            with self.assertRaises(QualityChanged):
                check_episode(LINK + "?p=2", {"id": key})

    def test_play_response_and_real_extractor(self):
        # 只替换站点响应，使用实际的 B 站解析器、CookieJar 和 yt-dlp 格式处理。
        def extract(ie, url):
            info = {"support_formats": [
                {"quality": 116, "new_description": "1080P 60帧", "need_vip": True},
                {"quality": 64, "new_description": "720P"}],
                "dash": {"audio": [{"id": 30280, "mimeType": "audio/mp4", "codecs": "mp4a",
                                    "baseUrl": "https://example.invalid/a.m4s"}],
                         "video": [{"id": q.qn, "width": q.width, "height": q.height,
                                    "frameRate": str(q.fps), "mimeType": "video/mp4", "codecs": "avc1",
                                    "baseUrl": f"https://example.invalid/{q.fmt}.m4s"}
                                   for q in ((LOW, HIGH) if ie.is_logged_in else (LOW,))]}}
            return {"id": BV, "title": "示例", "formats": ie.extract_formats(info)}

        with patch.object(BiliBiliIE, "_real_extract", extract), \
                patch.object(YoutubeDL, "urlopen", side_effect=AssertionError("unexpected network")):
            tiers, audio, missing = inspect_episode(Episode(LINK, "示例"), Account())
            self.assertEqual([q.qn for q in tiers], [64])
            self.assertTrue(audio)
            self.assertIn("需大会员", missing[0])
            tiers, audio, missing = inspect_episode(Episode(LINK, "示例"), VIP)
            self.assertEqual([q.qn for q in tiers], [116, 64])
            self.assertEqual(missing, ())
            self.assertEqual(tiers[0].label, "1080P 60帧")
            self.assertEqual(tiers[0].detail, "1920 × 1080  ·  60 fps  ·  avc1")

    def test_no_downgrade_or_wrong_codec(self):
        video = dict(format_id="116", ext="mp4", vcodec="avc1", acodec="none", width=1920,
                     height=1080, fps=60, quality=116, dynamic_range="SDR", protocol="https")
        audio = dict(format_id="a", ext="m4a", vcodec="none", acodec="mp4a", protocol="https")
        alt = dict(video, format_id="alt", vcodec="hev1", tbr=9999)
        lower = dict(video, format_id="80", fps=30, quality=80)
        formats = [audio, lower, alt, video]
        self.assertEqual(qualities(formats)[0], HIGH)
        self.assertEqual(len(qualities(formats)), 2)
        self.assertEqual(qualities([video]), ())
        choose = exact_selector(HIGH)
        self.assertEqual(next(choose({"formats": formats}))["requested_formats"], [video, audio])
        for changed in ([video], [audio, alt, lower], [audio, dict(video, fps=30)],
                        [audio, dict(video, height=720)], [audio, dict(video, has_drm=True)]):
            with self.assertRaises(QualityChanged):
                list(choose({"formats": changed}))

    @patch("engine.subprocess.run")
    def test_wrong_output_not_published(self, run):
        for dims, fps in (("1280x720", "60"), ("1920x1080", "30")):
            run.return_value.stderr = (
                f"Stream #0:0: Video: h264, {dims}, {fps} fps\nStream #0:1: Audio: aac").encode()
            with self.assertRaises(QualityChanged):
                verify_video(Path("example.mp4"), HIGH, "ffmpeg")

    @patch("engine.validate")
    def test_recheck_before_download(self, validate_mock):
        with TemporaryDirectory() as root, patch("engine.client") as client:
            job = make_job(Path(root))
            options = DownloadOptions(LINK, quality=HIGH, account=VIP)
            validate_mock.return_value = USER
            with self.assertRaises(QualityChanged):
                job.download(options)
            validate_mock.side_effect = LoginExpired("已过期")
            with self.assertRaises(LoginExpired):
                job.download(options)
            client.assert_not_called()
            self.assertEqual(list(Path(root).iterdir()), [])


class AccessWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or make_app()

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.win = Window(AccountStore(Path(temp.name)))
        self.win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.win.show()
        self.page = self.win.download
        self.page.link.edit.setText(LINK + "?p=2")
        self.addCleanup(self.win.close)
        mock = patch("app.metadata", return_value=PARTS)
        mock.start()
        self.addCleanup(mock.stop)

    def wait_for_idle(self):
        for _ in range(300):
            if not self.win.requests:
                return
            QTest.qWait(10)
        self.fail("background request timeout")

    def test_account_changes_refresh_current_part(self):
        def inspect(part, acct):
            return ((HIGH, LOW), True, ()) if acct.vip else ((LOW,), True, ("1080P · 需大会员",))

        def run_dialog(dialog):
            self.wait_for_idle()
            return dialog.result()

        with patch("app.inspect_episode", side_effect=inspect), patch("access_ui.scan", return_value=VIP), \
                patch.object(ScanDialog, "exec", run_dialog), patch.object(self.win.store, "save") as save:
            self.assertIn("扫码登录", self.win.login.text())
            self.win.primary.click()
            self.wait_for_idle()
            self.assertEqual(self.page.parts.currentIndex(), 1)
            self.assertEqual(self.page.selected_quality, LOW)
            self.assertTrue(self.page.video.has_choices())
            self.win.login.click()
            self.wait_for_idle()
            self.assertIn("大会员", self.win.login.text())
            self.assertEqual(self.page.selected_quality, HIGH)
            self.assertEqual(self.page.options(self.win.account).link, LINK + "?p=2")
            self.page.video.set_value(LOW.fmt)
            self.assertEqual(self.page.options(self.win.account).quality, LOW)
            with patch.object(QMenu, "exec", lambda menu, *args: menu.actions()[-1]):
                self.win.login.click()
            self.wait_for_idle()
            self.assertFalse(self.win.account.signed_in)
            self.assertEqual(self.page.tiers, (LOW,))
            save.assert_called_with()

    def test_ignores_late_response_after_switch_and_edit(self):
        gate = Event()
        def inspect(part, acct):
            if part.url.endswith("=2"):
                gate.wait(1)
                return (HIGH,), True
            return (LOW,), True

        with patch("app.inspect_episode", side_effect=inspect):
            self.win.analyze()
            for _ in range(100):
                if self.page.catalog:
                    break
                QTest.qWait(10)
            self.page.parts.setCurrentIndex(0)
            gate.set()
            self.wait_for_idle()
            self.assertEqual(self.page.selected_quality, LOW)
            self.assertEqual(self.page.options().link, LINK + "?p=1")
            self.page.parts.setCurrentIndex(1)
            self.page.link.edit.setText("av123")
            self.wait_for_idle()
            self.assertIsNone(self.page.catalog)
            self.assertIsNone(self.page.selected_quality)

    @patch("app.inspect_episode")
    def test_cover_only_and_expired(self, inspect):
        self.page.video.click()
        self.page.cover.click()
        self.win.primary.click()
        self.wait_for_idle()
        self.assertTrue(self.page.options().cover)
        inspect.assert_not_called()
        self.win.set_account(USER)
        with patch("app.validate", side_effect=LoginExpired("登录已过期")):
            self.win.analyze()
            self.wait_for_idle()
        self.assertIn("登录失效", self.win.login.text())
        self.assertIsNone(self.page.catalog)
        self.assertFalse(self.win.account.signed_in)
