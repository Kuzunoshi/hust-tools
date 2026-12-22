"""供 Windows 双击启动。命令行调试可直接执行 python app.py。"""
import os
import sys


def launch():
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    from app import Window, make_app
    application = make_app()
    window = Window()
    window.show()
    return application.exec()


if __name__ == "__main__":
    try:
        sys.exit(launch())
    except Exception as exc:
        if sys.platform != "win32":
            raise
        import ctypes
        hint = ("请先完整解压，再用 Python 3.10 或更新版本打开。\n"
                "如缺少依赖，在终端运行以下命令\n\n"
                "python -m pip install PyQt6 yt-dlp requests imageio-ffmpeg\n\n"
                f"{type(exc).__name__}  {exc}")
        ctypes.windll.user32.MessageBoxW(None, hint, "HUST Tools 启动失败", 16)
        sys.exit(1)
