"""HUST Tools · MediaDesk 桌面入口。"""
from __future__ import annotations

import sys
import threading
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QStandardPaths, QThread, QTimer, QUrl, Qt, QSize, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QIcon, QKeySequence, QShortcut
from PyQt6.QtWidgets import (QApplication, QButtonGroup, QDialog, QFileDialog, QFrame,
                             QProgressBar, QScrollArea, QSizePolicy, QStackedWidget, QWidget)

from engine import Cancelled, DownloadOptions, Job, description
from pages import ConvertPage, DownloadPage, Field
from widgets import (BLUE, CENTER, INK, LOGO, MUTED, SOFT, button, face, glyph, icon,
                     label, row, svg)

APP_TITLE = "B站下载器和音频转换器"


class Worker(QThread):
    progress = pyqtSignal(str, int)

    def __init__(self, folder, options, files):
        super().__init__()
        self.abort = threading.Event()
        self.task = Job(folder, self.abort, self.progress.emit)
        self.options = options
        self.files = files
        self.kind = "下载" if isinstance(options, DownloadOptions) else "转换"
        self.cancelled = False

    def run(self):
        try:
            if self.kind == "下载":
                self.task.download(self.options)
            else:
                self.task.convert(self.files, self.options)
        except Cancelled:
            self.cancelled = True
        except Exception as exc:
            self.task.errors.append(description(exc))


def show_folder(folder: Path):
    return QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))


def message_for(work):
    n = len(work.task.outputs)
    if work.cancelled:
        return f"已停止{work.kind}，已保存 {n} 个文件", MUTED
    if work.task.errors:
        if n:
            return f"已保存 {n} 个文件，部分失败。点击查看详情", "#bf6116"
        return work.kind + "失败，点击查看详情", "#ba3347"
    return f"{work.kind}完成，已保存 {n} 个文件", "#118061"


class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("desk")
        self.setWindowTitle(APP_TITLE)
        self.setWindowIcon(QIcon(svg(LOGO, 64)))
        self.setAcceptDrops(True)
        self.worker = None
        self.closing = False
        self.records = []
        self.folders = [str(Path(QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.DownloadLocation) or Path.home()) / "HUST Tools")] * 2
        self.setMinimumSize(762, 486)
        self.resize(974, min(700, max(500, self.screen().availableGeometry().height()-55)))
        outer = row(self, vertical=True)
        outer.addWidget(self.make_header())
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(scroll, 1)
        canvas = QWidget()
        scroll.setWidget(canvas)
        center = row(canvas)
        self.panel = QWidget()
        self.panel.setMaximumWidth(1160)
        center.addWidget(self.panel)
        body = row(self.panel, 0, (38, 24, 38, 24), True)
        body.addStretch()
        self.pages = QStackedWidget()
        self.download = DownloadPage()
        self.convert = ConvertPage()
        for pg in (self.download, self.convert):
            self.pages.addWidget(pg)
            pg.changed.connect(self.refresh)
        self.pages.setFixedHeight(372)
        body.addWidget(self.pages)
        body.addSpacing(17)
        destination = row()
        destination.addWidget(label("保存位置", 17, INK, True))
        destination.addStretch()
        self.open = button("打开目录", "open")
        self.open.clicked.connect(self.open_directory)
        destination.addWidget(self.open)
        body.addLayout(destination)
        body.addSpacing(9)
        self.folder = Field(path=True)
        self.folder.action.clicked.connect(self.browse)
        self.folder.edit.setText(self.folders[0])
        self.folder.edit.textEdited.connect(self.refresh)
        body.addWidget(self.folder)
        body.addSpacing(25)
        line = QFrame()
        line.setObjectName("separator")
        line.setFixedHeight(1)
        body.addWidget(line)
        body.addSpacing(20)
        body.addLayout(self.make_footer())
        body.addStretch()
        self.group.idClicked.connect(self.switch)
        self.switch(0)
        self.download.link.edit.returnPressed.connect(self.start)
        self.folder.edit.returnPressed.connect(self.start)
        self.shortcuts = []
        for key, callback in (("Ctrl+1", lambda: self.switch(0)),
                              ("Ctrl+2", lambda: self.switch(1)),
                              ("Ctrl+Return", self.start), ("Ctrl+H", self.history)):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(callback)
            self.shortcuts.append(shortcut)

    def make_header(self):
        panel = QFrame()
        panel.setObjectName("header")
        panel.setFixedHeight(70)
        line = row(panel, 0, (36, 0, 36, 0))
        brand = QWidget()
        left = row(brand, 11, (0, 0, 14, 0))
        mark = label("")
        mark.setPixmap(svg(LOGO, 36))
        left.addWidget(mark)
        left.addWidget(label(APP_TITLE, 18, INK, True))
        left.addStretch()
        line.addWidget(brand, 1)
        self.group = QButtonGroup(self)
        self.tabs = []
        for i, title in enumerate(("媒体下载", "音频转换")):
            tab = button(" " + title, kind="tab", size=15, bold=True)
            tab.setCheckable(True)
            tab.setFixedSize(133, 69)
            tab.setIconSize(QSize(20, 20))
            self.group.addButton(tab, i)
            self.tabs.append(tab)
            if i:
                line.addSpacing(20)
            line.addWidget(tab)
        right = QWidget()
        actions = row(right)
        actions.addStretch()
        self.log = button("任务记录", "history", MUTED, kind="history")
        self.log.setFixedHeight(38)
        self.log.clicked.connect(self.history)
        actions.addWidget(self.log)
        line.addWidget(right, 1)
        return panel

    def make_footer(self):
        actions = row(gap=10)
        self.mark = label("")
        actions.addWidget(self.mark)
        self.status = label("", 13, MUTED)
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.details = button("查看任务记录", "arrow")
        self.details.clicked.connect(self.history)
        info = row(gap=7, vertical=True)
        info.addWidget(self.status)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        info.addWidget(self.bar)
        actions.addLayout(info, 1)
        actions.addWidget(self.details)
        actions.addSpacing(12)
        self.primary = button("开始下载", "download", "white", 16, True, "main")
        self.primary.setFixedSize(181, 50)
        self.primary.setIconSize(QSize(21, 21))
        self.primary.clicked.connect(self.start)
        actions.addWidget(self.primary)
        self.stop = button("停止任务", "cancel", "#b62f42", 15, True, "stop")
        self.stop.setFixedSize(162, 50)
        self.stop.clicked.connect(self.cancel)
        self.stop.hide()
        actions.addWidget(self.stop)
        return actions

    def switch(self, index):
        if self.worker:
            return
        self.folders[self.pages.currentIndex()] = self.folder.edit.text()
        self.pages.setCurrentIndex(index)
        self.tabs[index].setChecked(True)
        self.folder.edit.setText(self.folders[index])
        for i, tab in enumerate(self.tabs):
            tab.setIcon(icon(("download", "wave")[i], BLUE if index == i else MUTED, 20))
            tab.setFont(face(15, i == index))
        self.primary.setText(" 开始转换" if index else " 开始下载")
        self.primary.setIcon(icon("change" if index else "download", "white", 21))
        self.refresh()

    def say(self, text, color=MUTED, symbol="info", details=False):
        self.status.setText(text)
        self.status.setToolTip(text)
        self.status.setStyleSheet(f"color:{color};background:transparent;")
        self.mark.setPixmap(glyph(symbol, SOFT if color == MUTED else color, 17))
        self.bar.hide()
        self.details.setVisible(details)

    def refresh(self):
        if self.worker:
            return
        convert = self.pages.currentIndex() == 1
        checked = any(c.isChecked() for c in self.download.cards)
        self.primary.setEnabled(convert or checked)
        if convert:
            pg = self.convert
            if pg.files and not pg.fmt.value and not pg.rate.value and not pg.hz.value:
                self.say("所有参数跟随原文件时，将直接复制，避免重复编码。")
            else:
                self.say("保留原文件，同名文件自动编号。")
        elif not checked:
            self.say("请至少选择一项下载内容。", "#b85d19")
        elif self.download.video.isChecked():
            self.say("视频已含声音，勾选音频可额外保存一份音轨。")
        else:
            self.say("只保存选中的内容，同名文件自动编号。")

    def destination(self):
        value = self.folder.edit.text().strip().strip('"')
        if not value:
            raise ValueError("请选择保存目录。")
        path = Path(value).expanduser()
        if not path.is_absolute() or (path.exists() and not path.is_dir()):
            raise ValueError("请填写有效的文件夹绝对路径。")
        return path

    def browse(self):
        folder = QFileDialog.getExistingDirectory(self, "选择保存位置", self.folder.edit.text())
        if folder:
            self.folder.edit.setText(str(Path(folder)))
            self.refresh()

    def open_directory(self):
        try:
            folder = self.destination()
            folder.mkdir(parents=True, exist_ok=True)
            if not show_folder(folder):
                raise ValueError("无法打开此文件夹，请检查路径。")
        except (OSError, ValueError) as exc:
            self.say(description(exc), "#ba3347")

    def dragEnterEvent(self, event):
        if not self.worker and event.mimeData().hasUrls() and any(u.isLocalFile() for u in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        if self.worker:
            return
        self.switch(1)
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        bad = self.convert.add(paths)
        if bad:
            self.say(f"已忽略 {bad} 项，请添加支持的音频文件。", "#ac601b")
        event.acceptProposedAction()

    def busy(self, active):
        for item in (*self.tabs, self.pages, self.folder, self.open):
            item.setEnabled(not active)
        self.primary.setVisible(not active)
        self.stop.setVisible(active)
        self.stop.setEnabled(True)
        self.stop.setText(" 停止任务")

    def start(self):
        if self.worker or not self.primary.isEnabled():
            return
        try:
            options = self.pages.currentWidget().options()
            target = self.destination()
        except (ValueError, OSError, RuntimeError) as exc:
            self.say(description(exc), "#ba3347")
            return
        self.worker = Worker(target, options, self.convert.files.copy())
        self.busy(True)
        self.say("正在准备任务…", BLUE)
        self.worker.progress.connect(self.progress)
        self.worker.finished.connect(self.finish)
        self.worker.start()

    def progress(self, text, percent):
        self.bar.setRange(0, 0 if percent < 0 else 100)
        self.bar.setValue(max(0, percent))
        self.bar.show()
        self.status.setText(text + (f"   {percent}%" if percent >= 0 else ""))
        self.status.setToolTip(text)

    def cancel(self):
        if self.worker:
            self.worker.abort.set()
            self.stop.setText(" 正在停止…")
            self.stop.setEnabled(False)
            self.status.setText("将在当前操作结束后停止。")

    def finish(self):
        worker = self.worker
        worker.wait()
        self.worker = None
        text, color = message_for(worker)
        task = worker.task
        self.records.insert(0, (datetime.now().strftime("%H:%M:%S"), worker.kind, text, color,
                                task.folder, task.outputs.copy(), task.errors.copy()))
        self.records = self.records[:50]
        worker.deleteLater()
        self.busy(False)
        self.refresh()
        self.say(text.replace("点击查看详情", "请查看任务记录"), color,
                 "info" if task.errors or worker.cancelled else "check", True)
        if self.closing:
            QTimer.singleShot(0, self.close)

    def closeEvent(self, event):
        if self.worker:
            self.closing = True
            self.cancel()
            event.ignore()
        else:
            self.convert.stop_probe()
            event.accept()

    def history(self):
        dialog = QDialog(self)
        dialog.resize(584, 455)
        dialog.setWindowTitle("任务记录")
        content = row(dialog, 14, (23, 21, 23, 20), True)
        content.addWidget(label("任务记录", 20, INK, True))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        box = QWidget()
        rows = row(box, 12, (0, 0, 8, 0), True)
        scroll.setWidget(box)
        content.addWidget(scroll, 1)
        if not self.records:
            blank = label("本次打开后还没有结束的任务。", 14, MUTED)
            blank.setAlignment(CENTER)
            rows.addStretch()
            rows.addWidget(blank)
        for time, kind, text, color, folder, outputs, errors in self.records:
            card = QFrame()
            card.setObjectName("record")
            group = row(card, 6, (14, 12, 14, 12), True)
            top = row()
            top.addWidget(label(f"{time}    {text.split('，点击')[0].split('。点击')[0]}", 14, color, True))
            top.addStretch()
            if folder.is_dir():
                show = button("打开目录", "open")
                show.clicked.connect(lambda _, f=folder: show_folder(f))
                top.addWidget(show)
            group.addLayout(top)
            for value in [str(folder)] + [p.name for p in outputs] + errors:
                info = label(value, 13, "#a93f45" if value in errors else MUTED)
                info.setWordWrap(True)
                info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                group.addWidget(info)
            rows.addWidget(card)
        rows.addStretch()
        last = row()
        last.addWidget(label("仅显示本次打开后结束的最近 50 个任务。", 12, MUTED))
        last.addStretch()
        done = button("关闭", kind="small")
        done.clicked.connect(dialog.accept)
        last.addWidget(done)
        content.addLayout(last)
        dialog.exec()
        dialog.deleteLater()


def make_app():
    app = QApplication(sys.argv)
    app.setApplicationName(APP_TITLE)
    app.setStyle("Fusion")
    app.setFont(face(14))
    app.setStyleSheet(Path(__file__).with_name("style.qss").read_text(encoding="utf-8"))
    return app


if __name__ == "__main__":
    application = make_app()
    window = Window()
    window.show()
    sys.exit(application.exec())
