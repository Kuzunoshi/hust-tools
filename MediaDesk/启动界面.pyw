"""供 Windows 双击启动。命令行调试可直接执行 python app.py。"""
import os
import sys
from pathlib import Path


def check_install(app, window_class):
    """检查独立版的关键组件，使用空账号目录，不访问网络。"""
    import ssl
    import subprocess
    from tempfile import TemporaryDirectory

    import certifi
    import qrcode
    from yt_dlp.extractor.bilibili import BiliBiliIE
    from PyQt6.QtCore import Qt

    from bili_account import AccountStore
    from engine import ffmpeg_path

    ssl.create_default_context(cafile=certifi.where())
    code = qrcode.QRCode()
    code.add_data("offline")
    if not code.get_matrix() or not BiliBiliIE.ie_key():
        raise RuntimeError("二维码或视频解析组件不可用。")
    subprocess.run([ffmpeg_path(), "-version"], capture_output=True, check=True, timeout=15,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    with TemporaryDirectory() as tmp:
        window = window_class(AccountStore(Path(tmp)))
        window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        window.show()
        app.processEvents()
        if window.windowIcon().pixmap(32, 32).isNull() or window.account.signed_in:
            raise RuntimeError("图标或账号初始化异常。")
        window.switch(1)
        app.processEvents()
        window.close()
    return 0


def launch():
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    from app import Window, make_app
    application = make_app()
    if sys.argv[1:] == ["--self-test"]:
        return check_install(application, Window)
    window = Window()
    window.show()
    return application.exec()


if __name__ == "__main__":
    try:
        sys.exit(launch())
    except Exception as exc:
        if sys.argv[1:] == ["--self-test"]:
            import traceback
            traceback.print_exc()
            sys.exit(1)
        if sys.platform != "win32":
            raise
        import ctypes
        hint = ("请用 Python 3.10 或更新版本打开。\n"
                "如缺少依赖，在终端运行以下命令\n\n"
                "python -m pip install PyQt6 yt-dlp requests imageio-ffmpeg qrcode\n\n"
                f"{type(exc).__name__}  {exc}")
        if sys.flags.isolated:
            hint = f"运行组件加载失败，请重新打开程序。\n{type(exc).__name__}  {exc}"
        ctypes.windll.user32.MessageBoxW(None, hint, "HUST Tools 启动失败", 16)
        sys.exit(1)
