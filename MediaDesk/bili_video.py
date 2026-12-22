"""普通视频、分 P 和投稿合集。画质来自当前账号实际返回的视频流。"""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

from bili_account import Account, api, apply_cookies

VIEW = "https://api.bilibili.com/x/web-interface/view"


@dataclass(frozen=True)
class Episode:
    url: str
    title: str
    seconds: int = 0

    @property
    def duration(self):
        if not self.seconds:
            return ""
        minutes, seconds = divmod(self.seconds, 60)
        hours, minutes = divmod(minutes, 60)
        return (f"{hours}:" if hours else "") + f"{minutes:02d}:{seconds:02d}"


@dataclass(frozen=True)
class Catalog:
    title: str
    parts: tuple[Episode, ...]
    selected: int


def metadata(link, account):
    key = urlsplit(link).path.rstrip("/").split("/")[-1]
    params = {"bvid": key} if key.startswith("BV") else {"aid": key[2:]}
    with account.session() as session:
        return api(session, VIEW, **params)


def catalog(link: str, data: dict) -> Catalog:
    key = data.get("bvid") or urlsplit(link).path.rstrip("/").split("/")[-1]
    page_no = int(parse_qs(urlsplit(link).query).get("p", [1])[0])
    title = data.get("title") or key
    collection = data.get("ugc_season") or {}
    pages = data.get("pages") or []
    entries = []
    seen = set()

    def add(bvid, episode_title, seconds, number=1, multi=False):
        if not re.fullmatch(r"BV[a-zA-Z0-9]{10}|av[0-9]+", bvid or ""):
            return
        mark = (bvid, number)
        if mark in seen:
            return
        seen.add(mark)
        url = f"https://www.bilibili.com/video/{bvid}" + (f"?p={number}" if multi else "")
        entries.append((mark, Episode(url, episode_title or bvid, int(seconds or 0))))

    def add_current():
        if not pages:
            add(key, title, data.get("duration"))
        for index, part in enumerate(pages, 1):
            number = int(part.get("page") or index)
            name = part.get("part") or title
            add(key, f"P{number}  {name}" if len(pages) > 1 else title,
                part.get("duration"), number, len(pages) > 1)

    for section in collection.get("sections") or []:
        for entry in section.get("episodes") or []:
            arc = entry.get("arc") or {}
            code = entry.get("bvid") or arc.get("bvid")
            if code == key or (entry.get("aid") and entry.get("aid") == data.get("aid")):
                add_current()
                continue
            if not code and entry.get("aid"):
                code = f"av{entry['aid']}"
            name = entry.get("title") or arc.get("title") or code
            children = entry.get("pages") or [entry.get("page") or {}]
            for i, child in enumerate(children, 1):
                if not isinstance(child, dict):
                    child = {}
                n = int(child.get("page") or i)
                multi = len(children) > 1 or n != 1
                caption = f"{name} · P{n} {child.get('part', '')}" if multi else name
                add(code, caption, child.get("duration") or arc.get("duration"), n, multi)
    add_current()
    index = next((i for i, (mark, _) in enumerate(entries) if mark == (key, page_no)), None)
    if index is None:
        raise ValueError("链接指定的分 P 不存在，请检查链接中的 p 参数。")
    return Catalog(collection.get("title") or title, tuple(item for _, item in entries), index)


class QualityChanged(RuntimeError):
    pass


def check_episode(link, info):
    """下载前核对解析器返回的 BV 号和分 P，避免重定向到其他视频。"""
    parsed = urlsplit(link)
    key = parsed.path.rstrip("/").split("/")[-1]
    number = int(parse_qs(parsed.query).get("p", [1])[0])
    match = re.fullmatch(r"(BV[a-zA-Z0-9]{10})(?:_p(\d+))?", str(info.get("id", "")))
    if (not match or (key.startswith("BV") and match[1] != key)
            or int(match[2] or 1) != number):
        raise QualityChanged("播放信息与所选分集不一致，请重新解析。")


@dataclass(frozen=True)
class Quality:
    fmt: str
    width: int
    height: int
    fps: int
    qn: int
    dynamic: str
    split: bool
    codec: str

    @property
    def label(self):
        size = min(self.width or self.height, self.height or self.width)
        label = {127: "8K", 126: "杜比视界", 125: "HDR", 120: "4K", 116: "1080P",
                 112: "1080P 高码率", 80: "1080P", 74: "720P", 64: "720P",
                 32: "480P", 16: "360P", 6: "240P"}.get(self.qn)
        if not label:
            label = {2160: "4K", 4320: "8K"}.get(size, f"{size}P" if size else f"档位 {self.fmt}")
        if self.qn in (125, 126) and size:
            label = f"{size}P {label}"
        elif self.dynamic not in ("", "SDR") and self.dynamic not in label:
            label += " " + self.dynamic
        fps = self.fps or (60 if self.qn in (116, 74) else 0)
        if fps >= 48:
            label += f" {fps}帧"
        return label

    @property
    def detail(self):
        dim = f"{self.width} × {self.height}" if self.width and self.height else ""
        return "  ·  ".join(x for x in (dim, f"{self.fps} fps" if self.fps else "", self.codec) if x)


def audio_formats(formats):
    return [f for f in formats if f.get("vcodec") == "none" and f.get("ext") == "m4a"
            and f.get("acodec") != "none" and not f.get("has_drm")]


def as_quality(f):
    return Quality(str(f.get("format_id") or ""), int(f.get("width") or 0),
                   int(f.get("height") or 0), round(f.get("fps") or 0),
                   int(f.get("quality") or 0), str(f.get("dynamic_range") or ""),
                   f.get("acodec") == "none", str(f.get("vcodec") or "").split(".")[0])


def qualities(formats):
    audio = bool(audio_formats(formats))
    by_tier = {}
    for f in formats:
        if (f.get("ext") != "mp4" or f.get("vcodec") == "none" or f.get("has_drm")
                or (f.get("acodec") == "none" and not audio)):
            continue
        q = as_quality(f)
        if not q.fmt:
            continue
        # 同一档位的不同编码优先选择通用的 H.264，再参考码率。
        priority = (q.codec.startswith(("avc", "h264")), f.get("tbr") or 0)
        if q.label not in by_tier or priority > by_tier[q.label][0]:
            by_tier[q.label] = priority, q
    return tuple(sorted((q for _, q in by_tier.values()),
                        key=lambda q: (q.qn, q.height, q.fps), reverse=True))


def exact_selector(wanted):
    """按解析时的完整流标识选择，失效时报错，不选择同高度的其他档位。"""
    def select(context):
        formats = context["formats"]
        video = next((f for f in formats if f.get("ext") == "mp4" and not f.get("has_drm")
                      and f.get("vcodec") != "none" and as_quality(f) == wanted), None)
        if not video:
            raise QualityChanged("所选画质已不可用，请检查登录状态并重新解析。")
        if not wanted.split:
            yield video
            return
        audio = audio_formats(formats)
        if not audio:
            raise QualityChanged("未找到与所选画质匹配的音轨，请重新解析。")
        track = audio[-1]
        yield {"format_id": wanted.fmt + "+" + track["format_id"], "ext": "mp4",
               "requested_formats": [video, track],
               "protocol": video["protocol"] + "+" + track["protocol"]}
    return select


class QuietLogger:
    def debug(self, msg):
        pass

    warning = error = debug


def client(account: Account, **settings):
    from yt_dlp import YoutubeDL
    options = {"noplaylist": True, "quiet": True, "no_warnings": True, "noprogress": True,
               "logger": QuietLogger(), "cachedir": False, "socket_timeout": 12,
               "extractor_retries": 1, "retries": 2, "fragment_retries": 2, **settings}
    ydl = YoutubeDL(options)
    apply_cookies(ydl.cookiejar, account.cookies)
    return ydl


def declared_tiers(info, account):
    """保留播放响应里声明的档位。声明本身不代表有可供下载的流。"""
    tiers = {}
    labels = dict(zip(info.get("accept_quality") or [], info.get("accept_description") or []))
    for item in info.get("support_formats") or []:
        if not isinstance(item, dict) or not item.get("quality"):
            continue
        code = item["quality"]
        name = item.get("new_description") or item.get("display_desc") or labels.get(code)
        if name:
            if item.get("need_vip") and not account.vip:
                why = "需大会员"
            elif item.get("need_login") and not account.signed_in:
                why = "需登录"
            else:
                why = "当前不可用"
            tiers[code] = f"{name}  ·  {why}"
    for code, name in labels.items():
        if name:
            tiers.setdefault(code, f"{name}  ·  当前不可用")
    return {int(code): text for code, text in tiers.items() if str(code).isdecimal()}


def inspect_episode(episode, account):
    from yt_dlp.extractor.bilibili import BiliBiliIE
    from yt_dlp.utils import DownloadError
    declared = {}

    # 只在本次解析的 yt-dlp 实例上补充站点提供的不可用档位，不额外请求媒体。
    class InspectBiliIE(BiliBiliIE):
        @classmethod
        def ie_key(cls):
            return BiliBiliIE.ie_key()

        def extract_formats(self, play_info):
            if isinstance(play_info, dict):
                declared.update(declared_tiers(play_info, account))
            return super().extract_formats(play_info)

    try:
        with client(account, skip_download=True, format="bestvideo/best/bestaudio") as ydl:
            ydl.add_info_extractor(InspectBiliIE())
            info = ydl.extract_info(episode.url, download=False)
    except DownloadError as exc:
        raise RuntimeError("无法读取此集的播放信息，请检查网络、观看权限或更新 yt-dlp。") from exc
    if not info or info.get("_type") in ("playlist", "multi_video"):
        raise RuntimeError("这类视频暂不支持，请尝试普通投稿或分 P 链接。")
    check_episode(episode.url, info)
    formats = info.get("formats") or []
    available = qualities(formats)
    unavailable = tuple(declared[n] for n in sorted(declared.keys() - {q.qn for q in available}, reverse=True))
    return available, bool(audio_formats(formats)), unavailable
