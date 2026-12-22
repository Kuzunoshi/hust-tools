"""B 站扫码登录。只向相应 B 站域名发送会话，不读取浏览器数据。"""
from __future__ import annotations

import ctypes
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

import requests

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
           "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
           "Referer": "https://www.bilibili.com/"}
NAV = "https://api.bilibili.com/x/web-interface/nav"
QR_BASE = "https://passport.bilibili.com/x/passport-login/web/qrcode/"
TIMEOUT = (6, 12)


class LoginExpired(RuntimeError):
    pass


def bili_domain(host):
    domain = (host or "").lower().lstrip(".")
    return domain == "bilibili.com" or domain.endswith(".bilibili.com")


def export_cookies(jar):
    return tuple((c.name, c.value, c.domain, c.path, c.expires)
                 for c in jar if bili_domain(c.domain) and not c.is_expired() and c.value)


def apply_cookies(jar, records):
    for name, value, domain, path, expires in records:
        if bili_domain(domain) and (not expires or expires > time.time()):
            jar.set_cookie(requests.cookies.create_cookie(
                name, value, domain=domain, path=path or "/", secure=True, expires=expires or None))


@dataclass(frozen=True)
class Account:
    name: str = ""
    vip: bool = False
    uid: str = ""
    cookies: tuple = field(default=(), repr=False)

    @property
    def signed_in(self):
        return bool(self.cookies and self.uid)

    def session(self):
        session = requests.Session()
        session.headers.update(HEADERS)
        apply_cookies(session.cookies, self.cookies)
        return session


def api(session, url, **parameters):
    response = session.get(url, params=parameters, timeout=TIMEOUT, allow_redirects=False)
    response.raise_for_status()
    try:
        body = response.json()
    except ValueError:
        raise RuntimeError("B 站没有返回有效数据，请稍后再试。") from None
    if body.get("code") == -101:
        raise LoginExpired("登录已过期，请重新扫码。")
    if body.get("code") != 0 or not isinstance(body.get("data"), dict):
        raise RuntimeError(f"B 站请求未成功（{body.get('code', '未知')}），请检查链接或稍后重试。")
    return body["data"]


def identity(session):
    data = api(session, NAV)
    if data.get("isLogin") is not True:
        raise LoginExpired("登录已过期，请重新扫码。")
    vip = data.get("vip") or {}
    active = int(data.get("vipStatus") or vip.get("status") or 0) == 1
    cookies = export_cookies(session.cookies)
    if not data.get("mid") or not any(c[0] == "SESSDATA" for c in cookies):
        raise LoginExpired("未取得有效的登录状态，请重新扫码。")
    return Account(str(data.get("uname") or "已登录"), active, str(data["mid"]), cookies)


def validate(account):
    if not account.cookies:
        return Account()
    with account.session() as session:
        current = identity(session)
    if account.uid and account.uid != current.uid:
        raise LoginExpired("登录账号已变化，请重新扫码。")
    return current


def scan(stop, notify):
    """二维码和轮询参数只在内存中传递，关闭窗口后丢弃结果。"""
    try:
        import qrcode
    except ImportError:
        raise RuntimeError("缺少扫码组件，请运行 python -m pip install qrcode") from None
    with Account().session() as session:
        data = api(session, QR_BASE + "generate")
        url, key = data.get("url", ""), data.get("qrcode_key")
        parts = urlsplit(url)
        if not key or parts.scheme != "https" or not bili_domain(parts.hostname):
            raise RuntimeError("二维码获取失败，请刷新。")
        qr = qrcode.QRCode(border=4)
        qr.add_data(url)
        qr.make(fit=True)
        if stop.is_set():
            return None
        notify(qr.get_matrix())
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline and not stop.wait(2):
            result = api(session, QR_BASE + "poll", qrcode_key=key, source="main-fe-header")
            if stop.is_set():
                return None
            code = result.get("code")
            if code == 0:
                notify("正在验证账号…")
                return identity(session)
            if code == 86038:
                break
            if code == 86090:
                notify("已扫码，请在手机上确认登录")
            elif code != 86101:
                raise RuntimeError("未能确认扫码状态，请刷新二维码。")
        if not stop.is_set():
            raise RuntimeError("二维码已过期，请刷新。")


def protect(raw: bytes, *, decrypt=False):
    """使用 Windows 当前用户的 DPAPI。不可用时不回退到明文。"""
    if os.name != "nt":
        raise OSError("此系统仅支持本次登录。")

    class Blob(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]

    buf = ctypes.create_string_buffer(raw)
    source, dest = Blob(len(raw), ctypes.addressof(buf)), Blob()
    fn = (ctypes.windll.crypt32.CryptUnprotectData if decrypt else
          ctypes.windll.crypt32.CryptProtectData)
    if not fn(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(dest)):
        raise OSError("Windows 无法读写此用户的登录信息。")
    try:
        return ctypes.string_at(dest.data, dest.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(dest.data))


class AccountStore:
    def __init__(self, home=None):
        home = home or Path.home()
        self.file = home / ".mediadesk" / "account.dat"
        self.legacy = home / ".bilidown" / "cookies.txt"

    def load(self):
        if self.file.exists():
            raw = self.file.read_bytes()
            if not raw:
                return Account()
            try:
                return Account(cookies=tuple(tuple(c) for c in json.loads(protect(raw, decrypt=True))))
            except (OSError, ValueError, TypeError):
                raise LoginExpired("无法读取已保存的登录信息，请重新扫码。") from None
        # 兼容原 bilidown 的 Netscape 文件。仅导入 B 站域名，不修改原文件。
        if not self.legacy.is_file():
            return Account()
        rows = []
        for line in self.legacy.read_text(encoding="utf-8-sig").splitlines():
            cols = line.removeprefix("#HttpOnly_").split("\t")
            if len(cols) == 7 and bili_domain(cols[0]) and cols[4].isdigit():
                rows.append((cols[5], cols[6], cols[0], cols[2], int(cols[4]) or None))
        return Account(cookies=tuple(rows))

    def save(self, account=None):
        # 空文件表示用户已主动退出，避免下次启动时再次导入旧版会话。
        raw = protect(json.dumps(account.cookies).encode()) if account and account.signed_in else b""
        self.file.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=self.file.parent, delete=False) as tmp:
            path = Path(tmp.name)
            tmp.write(raw)
        try:
            path.replace(self.file)
        finally:
            path.unlink(missing_ok=True)
