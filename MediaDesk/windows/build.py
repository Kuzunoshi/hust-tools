"""在 Windows x64 生成独立的 MediaDesk.exe。只打包清单中的程序和运行依赖。"""
import hashlib
import io
import os
import subprocess
import sys
import sysconfig
from importlib.metadata import distribution
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

HERE = Path(__file__).resolve().parent
APP = HERE.parent
PY = Path(sys.base_prefix)
LIB = PY / "Lib"
SITE = Path(sysconfig.get_path("purelib"))
QT = SITE / "PyQt6"
ABI = f"python{sys.version_info.major}{sys.version_info.minor}"

APP_FILES = (
    "启动界面.pyw", "app.py", "access_ui.py", "bili_account.py", "bili_video.py",
    "engine.py", "pages.py", "widgets.py", "style.qss",
    "art/MediaDesk.ico", "art/audio.svg", "art/download.svg",
)
PURE = ("yt_dlp", "qrcode", "colorama", "idna", "requests", "urllib3")
SEPARATE = ("charset_normalizer", "certifi")


def python_zip():
    """标准库和纯 Python 依赖集中保存，减少首次启动时的磁盘写入。"""
    buf = io.BytesIO()
    with ZipFile(buf, "w", ZIP_DEFLATED, compresslevel=5) as archive:
        for name in sorted(sys.stdlib_module_names - {"idlelib", "tkinter", "ensurepip", "venv"}):
            module = LIB / (name + ".py")
            if module.is_file():
                archive.write(module, module.name)
            for file in sorted((LIB / name).rglob("*.py")):
                if not {"test", "tests"} & set(file.relative_to(LIB).parts):
                    archive.write(file, file.relative_to(LIB))
        for name in PURE:
            for file in sorted((SITE / name).rglob("*.py")):
                if not {"tests", "test", "__pyinstaller"} & set(file.relative_to(SITE).parts):
                    archive.write(file, file.relative_to(SITE))
    return buf.getvalue()


def components():
    for name in APP_FILES:
        yield "MediaDesk/" + name, APP / name
    for name in ("pythonw.exe", "python3.dll", ABI + ".dll", "vcruntime140.dll", "vcruntime140_1.dll"):
        yield name, PY / name
    yield ABI + "._pth", (ABI + ".zip\nDLLs\n.\nLib\\site-packages\nMediaDesk\n").encode("ascii")
    yield ABI + ".zip", python_zip()
    for file in sorted((PY / "DLLs").iterdir()):
        if file.suffix in {".pyd", ".dll"} and not file.name.startswith((
                "_test", "_tkinter", "_ctypes_test", "tcl", "_remote_debugging")):
            yield "DLLs/" + file.name, file

    for name in SEPARATE:
        for file in sorted((SITE / name).rglob("*")):
            if file.suffix in {".py", ".pyd", ".pem"}:
                yield "Lib/site-packages/" + file.relative_to(SITE).as_posix(), file

    qt_files = [QT / "__init__.py", next(QT.glob("sip*.pyd"))]
    qt_bin = QT / "Qt6" / "bin"
    for name in ("QtCore", "QtGui", "QtSvg", "QtWidgets"):
        qt_files += [QT / (name + ".pyd"), qt_bin / (name.replace("Qt", "Qt6") + ".dll")]
    for name in ("Qt6Network", "Qt6DBus", "Qt6OpenGL", "concrt140", "d3dcompiler_47", "vcruntime140_threads"):
        file = qt_bin / (name + ".dll")
        if file.is_file():
            qt_files.append(file)
    qt_files += sorted(qt_bin.glob("msvcp140*.dll"))
    for plugin in ("platforms/qwindows", "imageformats/qico", "imageformats/qjpeg", "imageformats/qwebp"):
        qt_files.append(QT / "Qt6/plugins" / (plugin + ".dll"))
    for file in qt_files:
        yield "Lib/site-packages/PyQt6/" + file.relative_to(QT).as_posix(), file
    yield "qt.conf", b"[Paths]\nPrefix=Lib/site-packages/PyQt6/Qt6\nPlugins=plugins\n"
    yield "bin/ffmpeg.exe", next((SITE / "imageio_ffmpeg/binaries").glob("ffmpeg-win-x86_64-*.exe"))

    yield "licenses/Python.txt", PY / "LICENSE.txt"
    versions = []
    for package in (*PURE, *SEPARATE, "PyQt6", "PyQt6-Qt6", "PyQt6-sip", "imageio-ffmpeg"):
        dist = distribution(package)
        versions.append(f"{package} {dist.version}")
        for file in dist.files or ():
            if ".." not in file.parts and any(
                    key in file.name.lower() for key in ("license", "licence", "copying", "notice")):
                yield f"licenses/{package}/{file.as_posix()}", Path(dist.locate_file(file))
    versions.extend(["https://ffmpeg.org/download.html", "https://github.com/imageio/imageio-ffmpeg",
                     "https://download.qt.io/archive/qt/", "https://www.riverbankcomputing.com/software/pyqt/"])
    yield "licenses/components.txt", "\n".join(versions).encode("utf-8")


def build():
    if sys.platform != "win32" or sys.maxsize <= 2**32:
        raise SystemExit("请在 Windows x64 上使用 64 位 Python 构建。")
    compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    out = APP / "dist"
    out.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=out) as tmp:
        work = Path(tmp)
        lines = []
        with ZipFile(work / "runtime.zip", "w", ZIP_DEFLATED) as bundle:
            for name, source in components():
                data = source.read_bytes() if isinstance(source, Path) else source
                method = ZIP_STORED if name.endswith((".zip", ".ico")) else ZIP_DEFLATED
                bundle.writestr(name, data, compress_type=method)
                lines.append(hashlib.sha256(data).hexdigest() + " " + name + "\n")
        (work / "runtime.files").write_bytes("".join(lines).encode())
        subprocess.run([
            compiler, "/nologo", "/platform:x64", "/codepage:65001", "/target:winexe", "/optimize+",
            "/r:System.Windows.Forms.dll", "/r:System.Drawing.dll", "/r:System.IO.Compression.dll",
            f"/win32manifest:{HERE / 'MediaDesk.manifest'}", f"/win32icon:{APP / 'art/MediaDesk.ico'}",
            "/resource:runtime.files,MediaDesk.files", "/resource:runtime.zip,MediaDesk.payload",
            "/out:MediaDesk.exe", HERE / "MediaDesk.cs",
        ], cwd=work, check=True)
        exe = work / "MediaDesk.exe"
        # 自检使用临时目录，避免读取实际账号或残留运行缓存。
        env = dict(os.environ, LOCALAPPDATA=tmp, USERPROFILE=tmp)
        subprocess.run([exe, "--self-test"], cwd=work, env=env, check=True, timeout=150)
        exe.replace(out / exe.name)
    print("已生成 dist/MediaDesk.exe")


if __name__ == "__main__":
    build()
