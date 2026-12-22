"""MediaDesk 的文件、FFmpeg 与 B 站任务。所有耗时操作均在工作线程执行。"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from typing import Callable
from urllib.parse import parse_qs, urljoin, urlsplit

import requests

from bili_account import Account, HEADERS, validate
from bili_video import Quality, QualityChanged, check_episode, client, exact_selector, metadata

CODECS = {"mp3": "libmp3lame", "m4a": "aac", "ogg": "libvorbis",
          "flac": "flac", "wav": "pcm_s16le", "wma": "wmav2"}
LOSSLESS = {"flac", "wav"}
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
IDENTIFIER = r"(?:BV[0-9a-zA-Z]{10}|av[0-9]{1,16})"


@dataclass(frozen=True)
class AudioOptions:
    # 空值表示按每个原文件分别选择
    fmt: str = ""
    kbps: int = 0
    hz: int = 0


@dataclass(frozen=True)
class DownloadOptions:
    link: str
    cover: bool = False
    audio: str = ""
    video: bool = True
    quality: Quality | None = None
    account: Account = Account()


class Cancelled(Exception):
    pass


def ffmpeg_path() -> str:
    binary = shutil.which("ffmpeg")
    if binary:
        return binary
    try:
        from imageio_ffmpeg import get_ffmpeg_exe
        return get_ffmpeg_exe()
    except (ImportError, RuntimeError) as exc:
        raise RuntimeError("找不到 FFmpeg，请先安装 imageio-ffmpeg。") from exc


def publish(src: Path, folder: Path, name: str) -> Path:
    """在同一文件系统发布已完成的文件，避开重名和检查后被占用的情况。"""
    base = Path(name)
    for index in range(1, 10001):
        dest = folder / (name if index == 1 else f"{base.stem} ({index}){base.suffix}")
        try:
            if os.name == "nt":
                src.rename(dest)  # Windows 的 rename 遇到目标已存在会失败
            else:
                os.link(src, dest)
                src.unlink()
            return dest
        except FileExistsError:
            continue
    raise RuntimeError("同名文件过多，请选择其他保存目录。")


def parse_link(text: str) -> str:
    """只接受普通投稿、分 P 和 b23.tv 短链。去除分享文案和追踪参数。"""
    text = text.strip()
    match = re.search(r"(?i)(?<![\w./-])(?:https?://)?(?:(?:www\.|m\.)?bilibili\.com/video/|b23\.tv/)[a-z0-9]+(?:/?\?[^\s#]*)?", text)
    part = ""
    if match:
        link = match.group()
        url = urlsplit(link if "://" in link else "https://" + link)
        if url.hostname == "b23.tv":
            return "https://b23.tv" + url.path.rstrip("/")
        key = url.path.rstrip("/").split("/")[-1]
        page = parse_qs(url.query, keep_blank_values=True).get("p", [None])[0]
        if page is not None:
            if not page.isdecimal() or len(page) > 5 or int(page) <= 0:
                raise ValueError("分 P 编号无效，请检查链接中的 p 参数。")
            part = f"?p={int(page)}"
    else:
        key = text
    if not re.fullmatch(IDENTIFIER, key, re.I):
        raise ValueError("请填写有效的 B 站视频链接、分享短链、BV 号或 av 号。")
    key = ("BV" if key[:2].lower() == "bv" else "av") + key[2:]
    return f"https://www.bilibili.com/video/{key}{part}"


def resolve_link(text: str) -> str:
    link = parse_link(text)
    if urlsplit(link).hostname == "b23.tv":
        with requests.get(link, headers=HEADERS, timeout=12, stream=True,
                          allow_redirects=False) as resp:
            resp.raise_for_status()
            target = urljoin(link, resp.headers.get("Location", ""))
        if urlsplit(target).hostname not in {"www.bilibili.com", "m.bilibili.com", "bilibili.com"}:
            raise ValueError("短链没有指向普通 B 站视频，请复制视频页链接。")
        link = parse_link(target)
    return link


def source_info(stderr: bytes) -> tuple[int, int]:
    text = stderr.decode("utf-8", "replace")
    audio = next((line for line in text.splitlines() if "Stream #" in line and "Audio:" in line), "")
    rate = re.search(r"(\d+) kb/s", audio) or re.search(r"bitrate: (\d+) kb/s", text)
    hz = re.search(r"(\d+) Hz", audio)
    return int(rate[1]) if rate else 0, int(hz[1]) if hz else 0


def source_bitrate(ffmpeg: str, src: Path) -> int:
    """优先取第一条音轨，只有总码率时才回退。不要求另外安装 ffprobe。"""
    result = subprocess.run([ffmpeg, "-nostdin", "-hide_banner", "-i", str(src)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                            timeout=20, creationflags=NO_WINDOW)
    return source_info(result.stderr)[0]


def auto_rate(fmt: str, source_kbps: int, hz: int = 0) -> int:
    if not source_kbps or fmt in LOSSLESS:
        return 0
    rate = min(320, max(32, source_kbps))
    if fmt == "mp3":
        rates = (32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320)
        if 0 < hz < 32000:
            rate = min(rate, 160)
        return min(rates, key=lambda r: abs(r - rate))
    if fmt == "ogg":
        return min(192, rate)
    return rate


def encode_args(fmt: str, options: AudioOptions, source_kbps: int) -> list[str]:
    args = ["-c:a", CODECS[fmt]]
    if options.hz:
        args += ["-ar", str(options.hz)]
    if fmt in LOSSLESS:
        return args
    if fmt == "mp3" and options.hz > 48000:
        raise ValueError("MP3 采样率最高为 48,000 Hz，请降低采样率。")
    if fmt == "mp3" and 0 < options.hz < 32000 and options.kbps > 160:
        raise ValueError("低采样率 MP3 请选择不高于 160 kbps 的码率。")
    rate = options.kbps or auto_rate(fmt, source_kbps, options.hz)
    if rate:
        args += ["-b:a", f"{rate}k"]
    elif fmt == "ogg":
        args += ["-q:a", "5"]
    elif fmt == "m4a":
        args += ["-q:a", "0.5"]
    if fmt == "mp3":
        args += ["-id3v2_version", "3", "-write_id3v1", "1"]
    return args


def description(exc: Exception) -> str:
    if isinstance(exc, requests.RequestException):
        return "网络请求失败，请检查连接或稍后重试。"
    if isinstance(exc, PermissionError):
        return "无法访问文件或写入目录，请检查权限和文件占用。"
    if isinstance(exc, FileNotFoundError):
        return "找不到输入文件或所需程序，请检查路径。"
    # 不向记录写入带签名的媒体地址。
    return re.sub(r"https?://\S+", "（链接）", str(exc)).strip()[:450] or "处理失败，请重试。"


class Job:
    """每次任务使用独立临时目录。发布成功的输出不受其他项目失败或取消影响。"""

    def __init__(self, folder: Path, stop: Event, progress: Callable[[str, int], None]):
        self.folder = folder
        self.stop = stop
        self.progress = progress
        self.outputs: list[Path] = []
        self.errors: list[str] = []
        self.actual_video = ""

    def check(self):
        if self.stop.is_set():
            raise Cancelled

    def save(self, path: Path, name: str):
        self.check()
        if not path.is_file() or not path.stat().st_size:
            raise RuntimeError("没有生成有效的输出文件。")
        self.outputs.append(publish(path, self.folder, name))

    def transcode(self, binary: str, src: Path, dest: Path, args: list[str]):
        cmd = [binary, "-nostdin", "-hide_banner", "-loglevel", "error", "-n", "-i", str(src),
               "-map", "0:a:0", "-vn", "-map_metadata", "0", "-map_metadata", "0:s:a:0",
               *args, str(dest)]
        self.check()
        with subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                              creationflags=NO_WINDOW) as process:
            while True:
                try:
                    _, err = process.communicate(timeout=0.2)
                    break
                except subprocess.TimeoutExpired:
                    if self.stop.is_set():
                        process.kill()
                        process.communicate()
                        raise Cancelled
            if process.returncode:
                details = err.decode("utf-8", "replace").strip()[:220]
                raise RuntimeError(f"转换失败，请检查音轨、码率和采样率。\n{details}")

    def convert(self, files: list[Path], options: AudioOptions):
        if not files:
            raise ValueError("请先添加音频文件。")
        self.folder.mkdir(parents=True, exist_ok=True)
        for i, src in enumerate(files):
            self.check()
            self.progress(f"正在转换 {i+1}/{len(files)}  ·  {src.name}", i * 100 // len(files))
            try:
                ext = src.suffix.lower()[1:]
                fmt = options.fmt or ext
                if ext not in CODECS or fmt not in CODECS:
                    raise ValueError("不支持的音频格式。")
                with TemporaryDirectory(dir=self.folder, prefix=".media-") as tmp:
                    target = Path(tmp) / f"out.{fmt}"
                    if fmt == ext and not options.hz and (not options.kbps or fmt in LOSSLESS):
                        shutil.copyfile(src, target)
                    else:
                        ffmpeg = ffmpeg_path()
                        rate = 0 if options.kbps or fmt in LOSSLESS else source_bitrate(ffmpeg, src)
                        self.transcode(ffmpeg, src, target, encode_args(fmt, options, rate))
                    self.save(target, f"{src.stem}.{fmt}")
            except Cancelled:
                raise
            except Exception as exc:
                self.errors.append(f"{src.name}  ·  {description(exc)}")

    def cover(self, link: str, tmp: Path, account: Account):
        """独立获取投稿封面，不调用任何音视频下载器或 FFmpeg。"""
        from PyQt6.QtGui import QImage
        self.progress("正在获取封面", -1)
        key = urlsplit(link).path.split("/")[-1]
        data = metadata(link, account)
        picture = data.get("pic", "")
        if picture.startswith("//"):
            picture = "https:" + picture
        if not picture or not (urlsplit(picture).hostname or "").endswith(".hdslb.com"):
            raise RuntimeError("未找到公开封面，请检查视频是否可访问。")
        self.check()
        response = requests.get(picture, headers=HEADERS, timeout=20)
        response.raise_for_status()
        raw = response.content
        image = QImage.fromData(raw)
        if image.isNull():
            raise RuntimeError("服务器没有返回有效的封面图片。")
        path = tmp / "cover.jpg"
        if raw.startswith(b"\xff\xd8\xff"):
            path.write_bytes(raw)
        elif not image.save(str(path), "JPG", 96):
            raise RuntimeError("封面保存失败。")
        self.save(path, title_for(data.get("title"), data.get("bvid") or key) + ".cover.jpg")

    def media(self, link: str, tmp: Path, options: DownloadOptions):
        from yt_dlp.utils import DownloadError
        self.check()
        self.progress("正在核对所选画质" if options.video else "正在读取音轨", -1)
        if options.video and not options.quality:
            raise QualityChanged("请先解析视频并选择可下载的画质。")

        def match(info, *, incomplete=False):
            if not incomplete:
                check_episode(link, info)

        settings = {
            "match_filter": match,
            "progress_hooks": [self.hook], "windowsfilenames": True,
            "outtmpl": str(tmp).replace("%", "%%") + "/source.%(ext)s",
            "format": exact_selector(options.quality) if options.video else "bestaudio[ext=m4a]",
            "merge_output_format": "mp4",
        }
        if options.video:
            settings["ffmpeg_location"] = ffmpeg_path()
        try:
            with client(options.account, **settings) as ydl:
                info = ydl.extract_info(link, download=True)
        except DownloadError as exc:
            self.check()
            if "requested format" in str(exc).lower():
                raise QualityChanged("所选画质或音轨已不可用，请重新解析。") from exc
            raise RuntimeError("下载失败，请检查网络及观看权限，再重新解析。") from exc
        self.check()
        stem = title_for(info.get("title"), info.get("id") or "Bilibili")
        media = tmp / ("source.mp4" if options.video else "source.m4a")
        if not media.is_file():
            raise RuntimeError("未获取到预期格式的媒体文件。")
        if options.video:
            self.progress("正在验证视频尺寸", -1)
            self.actual_video = verify_video(media, options.quality, settings["ffmpeg_location"])
        if options.audio:
            # 同时选视频和音频时复用已下载的音轨，无需再次联网。
            if options.video or options.audio == "mp3":
                audio = tmp / f"audio.{options.audio}"
                args = (["-c:a", "copy"] if options.audio == "m4a"
                        else encode_args("mp3", AudioOptions(kbps=192), 0))
                self.progress("正在导出独立音频", -1)
                try:
                    self.transcode(ffmpeg_path(), media, audio, args)
                    self.save(audio, stem + "." + options.audio)
                except Cancelled:
                    raise
                except Exception as exc:
                    self.errors.append("音频  ·  " + description(exc))
            else:
                self.save(media, stem + ".m4a")
        if options.video:
            self.save(media, stem + ".mp4")

    def hook(self, data):
        self.check()
        if data.get("status") == "finished":
            self.progress("正在整理媒体文件", -1)
        elif data.get("status") == "downloading":
            total = data.get("total_bytes") or data.get("total_bytes_estimate")
            size = data.get("downloaded_bytes") or 0
            percent = min(100, int(size * 100 / total)) if total else -1
            kind = "音轨" if data.get("info_dict", {}).get("vcodec") == "none" else "视频"
            self.progress(f"正在下载{kind}  ·  {size / 1048576:.1f} MB", percent)

    def download(self, options: DownloadOptions):
        if not (options.cover or options.audio or options.video):
            raise ValueError("请至少选择一种下载内容。")
        if options.audio not in ("", "mp3", "m4a"):
            raise ValueError("音频格式无效。")
        self.check()
        self.progress("正在检查链接", -1)
        link = resolve_link(options.link)
        if options.account.signed_in and (options.audio or options.video):
            self.progress("正在验证登录状态", -1)
            current = validate(options.account)
            if current.vip != options.account.vip:
                raise QualityChanged("会员状态已经变化，请刷新登录状态后重新解析。")
            options = replace(options, account=current)
        self.folder.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=self.folder, prefix=".media-") as directory:
            tmp = Path(directory)
            if options.cover:
                try:
                    self.cover(link, tmp, options.account)
                except Cancelled:
                    raise
                except Exception as exc:
                    self.errors.append("封面  ·  " + description(exc))
            if options.video or options.audio:
                self.media(link, tmp, options)


def title_for(title: str | None, identifier: str) -> str:
    clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", title or "Bilibili").strip(" .")[:88]
    code = re.sub(r"[^a-zA-Z0-9_-]", "", identifier)[:32]
    return f"{clean} [{code}]"


def verify_video(path: Path, wanted: Quality, binary: str) -> str:
    """检查实际成品，对分辨率、音轨或高帧率不符的文件停止发布。"""
    result = subprocess.run([binary, "-nostdin", "-hide_banner", "-i", str(path)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                            timeout=20, creationflags=NO_WINDOW)
    report = result.stderr.decode("utf-8", "replace")
    line = next((v for v in report.splitlines() if "Stream #" in v and "Video:" in v
                 and "attached pic" not in v), "")
    dims = re.search(r"\b(\d{2,5})x(\d{2,5})\b", line)
    if not dims or not re.search(r"Stream #.*Audio:", report):
        raise QualityChanged("视频或音轨不完整，已停止保存。请重新解析。")
    width, height = map(int, dims.groups())
    if (wanted.width and wanted.width != width) or (wanted.height and wanted.height != height):
        raise QualityChanged(f"实际视频为 {width} × {height}，与所选画质不符，未保存。")
    rate = re.search(r"([\d.]+) fps", line)
    expected = wanted.fps or (60 if wanted.qn in (116, 74) else 0)
    if expected >= 48 and (not rate or float(rate[1]) + 1 < expected):
        raise QualityChanged("无法确认成品达到所选帧率，未保存。请重新解析。")
    suffix = f" · {rate[1]} fps" if rate else ""
    return f"{width} × {height}" + suffix
