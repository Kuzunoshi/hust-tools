"""离线回归测试。使用临时素材，通过 yt-dlp 和 FFmpeg 的真实处理链。"""
from __future__ import annotations

import io
import itertools
import subprocess
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QImage
from PyQt6.QtTest import QTest
from yt_dlp import YoutubeDL
from yt_dlp.networking.common import Response

from app import Window, make_app
from bili_account import AccountStore
from bili_video import Quality, catalog
from engine import (AudioOptions, CODECS, Cancelled, DownloadOptions, Job, encode_args, ffmpeg_path,
                    parse_link, resolve_link, source_bitrate)

BV = "BV1xx411c7mD"
LINK = "https://www.bilibili.com/video/" + BV
TEST_QUALITY = Quality("v", 96, 64, 12, 0, "SDR", True, "avc1")


def make_job(folder):
    return Job(folder, threading.Event(), lambda *args: None)


def ff(*args):
    proc = subprocess.run([ffmpeg_path(), "-hide_banner", "-nostdin", *map(str, args)],
                          capture_output=True)
    if proc.returncode:
        raise RuntimeError(proc.stderr.decode("utf8", "replace")[-450:])
    return proc.stderr.decode("utf8", "replace")


def probe(path):
    return ff("-i", path, "-f", "null", "-").split("Stream mapping:")[0]


class LinkTests(unittest.TestCase):
    def test_mp3_limits(self):
        with self.assertRaises(ValueError):
            encode_args("mp3", AudioOptions(hz=96000), 192)
        with self.assertRaises(ValueError):
            encode_args("mp3", AudioOptions(kbps=320, hz=16000), 0)
        self.assertIn("320k", encode_args("mp3", AudioOptions(), 1411))

    def test_id_and_part(self):
        self.assertEqual(parse_link(BV), LINK)
        self.assertEqual(parse_link("【视频】 " + LINK + "/?p=2&spm_id_from=x"), LINK+"?p=2")
        self.assertEqual(parse_link("av12345"), "https://www.bilibili.com/video/av12345")
        self.assertEqual(parse_link("https://b23.tv/A123?share=private"), "https://b23.tv/A123")

    def test_invalid(self):
        for link in ["", "no link", "https://example.com/video/"+BV,
                     "https://notbilibili.com/video/"+BV, "BV123"]:
            with self.assertRaises(ValueError):
                parse_link(link)

    @patch("engine.requests.get")
    def test_redirect(self, get):
        response = get.return_value.__enter__.return_value
        response.headers = {"Location": LINK+"?p=4"}
        self.assertEqual(resolve_link("b23.tv/test"), LINK+"?p=4")
        response.headers = {"Location": "https://example.com/video/"+BV}
        with self.assertRaises(ValueError):
            resolve_link("b23.tv/test")


class PipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = TemporaryDirectory()
        cls.base = Path(cls.tmp.name)
        cls.wav = cls.base / "测试 音频.wav"
        ff("-f", "lavfi", "-i", "sine=frequency=440:duration=1.5",
           "-ac", "2", "-metadata", "title=Demo", cls.wav)
        ff("-i", cls.wav, "-c:a", "aac", "-b:a", "128k", cls.base / "audio.m4a")
        ff("-f", "lavfi", "-i", "color=c=blue:s=96x64:r=12:d=1.5", "-an",
           "-c:v", "libx264", cls.base / "video.mp4")
        pic = QImage(48, 27, QImage.Format.Format_RGB32)
        pic.fill(Qt.GlobalColor.blue)
        assert pic.save(str(cls.base/"cover.png"))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.tmpdir = TemporaryDirectory(dir=self.base)
        self.addCleanup(self.tmpdir.cleanup)
        self.folder = Path(self.tmpdir.name)
        self.job = make_job(self.folder)

    def test_all_codecs(self):
        for ext in CODECS:
            with self.subTest(ext=ext):
                job = make_job(self.folder)
                job.convert([self.wav], AudioOptions(ext, 192, 48000))
                self.assertEqual(job.errors, [])
                self.assertEqual(job.outputs[0].suffix, "."+ext)
                detail = probe(job.outputs[0])
                self.assertIn("48000 Hz", detail)
                self.assertIn("Demo", detail)
                if ext == "mp3":
                    self.assertIn("192 kb/s", detail)
        self.assertEqual(len(list(self.folder.iterdir())), 6)

    def test_follow_rate_and_hz(self):
        self.job.convert([self.base/"audio.m4a"], AudioOptions("mp3"))
        self.assertFalse(self.job.errors)
        self.assertIn("44100 Hz", probe(self.job.outputs[0]))
        self.assertEqual(source_bitrate(ffmpeg_path(), self.job.outputs[0]), 128)

    def test_copy_and_collision(self):
        self.job.convert([self.wav, self.wav], AudioOptions())
        self.assertFalse(self.job.errors)
        first, second = self.job.outputs
        self.assertEqual(first.read_bytes(), self.wav.read_bytes())
        self.assertEqual(second.name, self.wav.stem+" (2).wav")
        self.assertEqual(second.read_bytes(), first.read_bytes())

    def test_one_fault_does_not_abort_batch(self):
        self.job.convert([self.folder/"不存在.wav", self.wav], AudioOptions("mp3", 192))
        self.assertEqual(len(self.job.errors), 1)
        self.assertEqual(len(self.job.outputs), 1)
        self.assertEqual(len(list(self.folder.iterdir())), 1)

    def test_stop_or_invalid_choice(self):
        with self.assertRaises(ValueError):
            self.job.download(DownloadOptions(BV, video=False))
        self.job.stop.set()
        with self.assertRaises(Cancelled):
            self.job.convert([self.wav], AudioOptions())
        with self.assertRaises(Cancelled):
            self.job.download(DownloadOptions(BV))
        self.assertEqual(list(self.folder.iterdir()), [])

    def simulate(self, options, broken_cover=False):
        """仅替换站点元数据和网络读入，仍走真实的格式选择、下载、合并和转码。"""
        requests = []
        def extract(ydl, url, download=True, **kwargs):
            info = {
                "id": BV, "title": "测试 / 媒体", "extractor": "bilibili",
                "extractor_key": "BiliBili", "webpage_url": LINK,
                "formats": [
                    {"format_id": "v", "ext": "mp4", "vcodec": "avc1", "acodec": "none",
                     "width": 96, "height": 64, "quality": 0, "fps": 12,
                     "dynamic_range": "SDR", "url": "https://media.invalid/video.mp4"},
                    {"format_id": "a", "ext": "m4a", "acodec": "mp4a", "vcodec": "none",
                     "url": "https://media.invalid/audio.m4a"},
                ],
            }
            return ydl.process_ie_result(info, download=download)

        def read_stream(ydl, request):
            name = request.url.split("/")[-1]
            requests.append(name)
            data = (self.base/name).read_bytes()
            return Response(io.BytesIO(data), request.url, {"Content-Length":str(len(data))})

        data = {"title": "测试 / 媒体", "bvid": BV, "pic": "https://i0.hdslb.com/cover.png"}
        picture = Mock(content=(self.base/"cover.png").read_bytes())
        with patch("engine.metadata", return_value={} if broken_cover else data) as meta, \
                patch("engine.requests.get", return_value=picture) as get, \
                patch.object(Path, "home", return_value=self.base), \
                patch.object(YoutubeDL, "extract_info", extract), \
                patch.object(YoutubeDL, "urlopen", read_stream):
            self.job.download(options)
            self.assertEqual(meta.call_count, int(options.cover))
            self.assertEqual(get.call_count, int(options.cover and not broken_cover))
        return requests

    def test_seven_download_selections(self):
        for cover, audio, video in itertools.product([False, True], repeat=3):
            if not (cover or audio or video):
                continue
            with self.subTest(cover=cover, audio=audio, video=video):
                choices = (cover, audio, video)
                sub = self.folder / "".join(str(int(x)) for x in choices)
                self.job = make_job(sub)
                requested = self.simulate(DownloadOptions(BV, cover, "m4a" if audio else "", video,
                                                           TEST_QUALITY if video else None))
                self.assertEqual(self.job.errors, [])
                want = {ext for ext, yes in zip((".jpg", ".m4a", ".mp4"), choices) if yes}
                self.assertEqual({p.suffix for p in sub.iterdir()}, want)
                self.assertEqual(len(list(sub.iterdir())), len(want))
                self.assertEqual(requested.count("video.mp4"), int(video))
                self.assertEqual(requested.count("audio.m4a"), int(audio or video))
                for item in self.job.outputs:
                    if item.suffix == ".jpg":
                        self.assertTrue(item.read_bytes().startswith(b"\xff\xd8\xff"))
                    else:
                        streams = probe(item)
                        self.assertIn("Audio:", streams)
                        self.assertEqual("Video:" in streams, item.suffix == ".mp4")

    def test_mp3_and_partial_failure(self):
        self.simulate(DownloadOptions(BV, True, "mp3", False), broken_cover=True)
        self.assertEqual(len(self.job.errors), 1)
        self.assertEqual(self.job.outputs[0].suffix, ".mp3")
        self.assertIn("192 kb/s", probe(self.job.outputs[0]))


class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or make_app()

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.window = Window(AccountStore(Path(self.tmp.name)))
        self.window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.window.show()
        self.app.processEvents()
        self.addCleanup(self.window.close)

    def test_interaction(self):
        win = self.window
        self.assertFalse(win.windowIcon().isNull())
        self.assertFalse(win.windowIcon().pixmap(32, 32).isNull())
        page = win.download
        page.link.edit.setText(BV)
        with self.assertRaises(ValueError):
            page.options()
        page.set_catalog(catalog(LINK, {"title": "测试", "bvid": BV}))
        page.set_tiers([TEST_QUALITY], True, inspected=True)
        self.assertEqual(page.options(), DownloadOptions(LINK, quality=TEST_QUALITY))
        page.video.click()
        self.assertFalse(win.primary.isEnabled())
        page.cover.click()
        self.assertEqual(page.options(), DownloadOptions(LINK, True, "", False))
        self.assertTrue(win.primary.isEnabled())
        page.extra.click()
        self.assertTrue(all(c.isChecked() for c in page.cards))
        page.extra.click()
        self.assertFalse(any(c.isChecked() for c in page.cards))
        win.tabs[1].click()
        self.assertEqual(win.pages.currentIndex(), 1)
        win.convert.fmt.set_value("flac")
        self.assertFalse(win.convert.rate.isEnabled())
        win.convert.extra.click()
        self.assertTrue(win.convert.rate.isEnabled())
        win.primary.click()
        self.assertIn("请先添加", win.status.text())

    def test_real_window_task(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            src = folder/"测试.wav"
            ff("-f", "lavfi", "-i", "sine=frequency=330:duration=0.6", src)
            win = self.window
            win.switch(1)
            win.convert.add([src, src])
            self.assertEqual(win.convert.files, [src])
            for _ in range(60):
                if win.convert.probe is None:
                    break
                QTest.qWait(50)
            self.assertEqual(win.convert.source_hz, 44100)
            win.convert.fmt.set_value("mp3")
            self.assertIn("320 kbps", win.convert.rate.detail)
            win.convert.rate.set_value(192)
            win.convert.hz.set_value(48000)
            win.folder.edit.setText(str(folder))
            win.primary.click()
            for _ in range(200):
                if not win.worker:
                    break
                QTest.qWait(50)
            self.assertIsNone(win.worker)
            self.assertEqual(len(win.records), 1)
            self.assertIn("转换完成", win.status.text())
            self.assertIn("48000 Hz", probe(folder/"测试.mp3"))


if __name__ == "__main__":
    unittest.main()
