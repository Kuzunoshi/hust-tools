"""HUST Tools · MediaDesk 桌面入口。"""
from __future__ import annotations

import sys
import threading
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QStandardPaths, QThread, QTimer, QUrl, Qt, QSize, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QIcon, QKeySequence, QShortcut
from PyQt6.QtWidgets import (QApplication, QButtonGroup, QDialog, QFileDialog, QFrame, QMenu,
                             QProgressBar, QScrollArea, QSizePolicy, QStackedWidget, QWidget)

from access_ui import Request, ScanDialog
from bili_account import Account, AccountStore, LoginExpired, validate
from bili_video import QualityChanged, catalog, inspect_episode, metadata
from engine import Cancelled, DownloadOptions, Job, description, parse_link, resolve_link
from pages import ConvertPage, DownloadPage, Field
from widgets import ART, BLUE, CENTER, INK, MUTED, SOFT, button, face, glyph, icon, label, row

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
        self.issue = None

    def run(self):
        try:
            if self.kind == "下载":
                self.task.download(self.options)
            else:
                self.task.convert(self.files, self.options)
        except Cancelled:
            self.cancelled = True
        except Exception as exc:
            self.issue = exc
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
    extra = f"  ·  {work.task.actual_video}" if work.task.actual_video else ""
    return f"{work.kind}完成，已保存 {n} 个文件{extra}", "#118061"


class Window(QWidget):
    def __init__(self, account_store=None):
        super().__init__()
        self.setObjectName("desk")
        self.setWindowTitle(APP_TITLE)
        self.setWindowIcon(QApplication.windowIcon())
        self.setAcceptDrops(True)
        self.worker = None
        self.closing = False
        self.records = []
        self.store = account_store or AccountStore()
        self.account = Account()
        self.account_state = "未登录"
        self.requests = {}
        self.lookup = None
        self.checking = None
        self.folders = [str(Path(QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.DownloadLocation) or Path.home()) / "HUST Tools")] * 2
        self.setMinimumSize(762, 486)
        self.resize(1000, min(758, max(500, self.screen().availableGeometry().height()-55)))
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
        self.download.link.edit.returnPressed.connect(self.analyze)
        self.download.parse.clicked.connect(self.analyze)
        self.download.link.edit.textChanged.connect(self.invalidate)
        self.download.parts.currentIndexChanged.connect(self.read_part)
        self.folder.edit.returnPressed.connect(self.start)
        self.shortcuts = []
        for key, callback in (("Ctrl+1", lambda: self.switch(0)),
                              ("Ctrl+2", lambda: self.switch(1)),
                              ("Ctrl+Return", self.start), ("Ctrl+H", self.history)):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(callback)
            self.shortcuts.append(shortcut)
        self.render_account()
        if self.store.file.exists() or self.store.legacy.exists():
            self.check_account()

    def make_header(self):
        panel = QFrame()
        panel.setObjectName("header")
        panel.setFixedHeight(70)
        line = row(panel, 0, (24, 0, 24, 0))
        brand = QWidget()
        left = row(brand, 11, (0, 0, 14, 0))
        mark = label("")
        mark.setPixmap(self.windowIcon().pixmap(QSize(36, 36), self.devicePixelRatioF()))
        left.addWidget(mark)
        left.addWidget(label(APP_TITLE, 18, INK, True))
        left.addStretch()
        line.addWidget(brand, 1)
        self.group = QButtonGroup(self)
        self.tabs = []
        for i, title in enumerate(("媒体下载", "音频转换")):
            tab = button(" " + title, kind="tab", size=15, bold=True)
            tab.setCheckable(True)
            tab.setFixedSize(124, 69)
            tab.setIconSize(QSize(20, 20))
            self.group.addButton(tab, i)
            self.tabs.append(tab)
            if i:
                line.addSpacing(10)
            line.addWidget(tab)
        right = QWidget()
        actions = row(right, 6)
        actions.addStretch()
        self.log = button("任务记录", "history", MUTED, kind="history")
        self.log.setToolTip("任务记录 (Ctrl+H)")
        self.log.setFixedHeight(38)
        self.log.clicked.connect(self.history)
        actions.addWidget(self.log)
        self.login = button(" 未登录 · 登录", "account", BLUE, 13, True, "account")
        self.login.setFixedHeight(38)
        self.login.setMaximumWidth(156)
        self.login.clicked.connect(self.account_menu)
        actions.addWidget(self.login)
        line.addWidget(right, 1)
        return panel

    def resizeEvent(self, event):
        if hasattr(self, "log"):
            self.log.setText(" 任务记录" if self.width() >= 895 else "")
        super().resizeEvent(event)

    def background(self, action, callback, progress=None):
        task = Request(action, self)
        self.requests[task] = callback
        task.finished.connect(self.request_finished)
        if progress:
            task.update.connect(progress)
        task.start()
        return task

    def request_finished(self):
        task = self.sender()
        task.wait()
        done = self.requests.pop(task)
        if not task.stop.is_set() and not self.closing:
            done(task)
        task.deleteLater()
        if self.closing and not self.requests and not self.worker:
            QTimer.singleShot(0, self.close)

    def render_account(self):
        online = self.account.signed_in
        if online:
            tag = "大会员" if self.account.vip else "已登录"
            name = self.login.fontMetrics().elidedText(self.account.name, Qt.TextElideMode.ElideRight, 58)
            text = f"{name} · {tag}"
            self.login.setToolTip(f"{self.account.name}  ·  {tag}\n点击切换账号、刷新状态或退出登录。")
        else:
            text = self.account_state
            if text in ("未登录", "登录失效"):
                text += " · 扫码登录"
            elif text == "验证失败":
                text += " · 重试登录"
            self.login.setToolTip("点击使用哔哩哔哩客户端扫码登录")
        self.login.setText(" " + text.replace("&", "&&"))
        self.login.setProperty("online", online)
        self.login.setIcon(icon("account", "#087c66" if online else BLUE, 18))
        self.login.style().unpolish(self.login)
        self.login.style().polish(self.login)

    def set_account(self, account, state="未登录"):
        self.account = account
        self.account_state = state
        self.render_account()

    def check_account(self):
        if self.worker or self.checking or self.lookup:
            return
        previous = self.account
        self.set_account(Account(), "验证中…")
        self.checking = self.background(
            lambda stop, notify: validate(previous if previous.signed_in else self.store.load()),
            self.checked_account)
        self.refresh()

    def checked_account(self, task):
        self.checking = None
        if task.error:
            state = "登录失效" if isinstance(task.error, LoginExpired) else "验证失败"
            self.set_account(Account(), state)
            self.download.clear_result()
            self.refresh()
            self.say("未能验证账号，可点击右上角重试或扫码登录。当前按未登录状态使用。", "#a55a13")
            return
        self.set_account(task.value)
        self.refresh_after_login()

    def refresh_after_login(self):
        self.refresh()
        if self.download.catalog:
            self.read_part()
        elif self.pages.currentIndex() == 0 and self.download.link.edit.text().strip():
            self.analyze()

    def account_menu(self):
        if self.worker or self.lookup or self.checking:
            return
        if self.account.signed_in or self.account_state == "验证失败":
            menu = QMenu(self)
            menu.setFont(face(14))
            if self.account.signed_in:
                menu.addAction(self.account.name.replace("&", "&&")).setEnabled(False)
                menu.addSeparator()
            refresh = menu.addAction("刷新登录状态")
            scan = menu.addAction("切换账号" if self.account.signed_in else "扫码登录")
            logout = menu.addAction("退出本机登录")
            choice = menu.exec(self.login.mapToGlobal(self.login.rect().bottomLeft()))
            menu.deleteLater()
            if choice is refresh:
                self.check_account()
                return
            if choice is logout:
                self.set_account(Account())
                try:
                    self.store.save()
                except OSError:
                    self.download.clear_result()
                    self.say("已退出本次登录，但未能清除本机登录记录，请检查目录权限。", "#ba3347")
                    return
                self.refresh_after_login()
                return
            if choice is not scan:
                return
        dialog = ScanDialog(self)
        if dialog.exec() and dialog.account:
            self.set_account(dialog.account)
            try:
                self.store.save(self.account if dialog.remember.isChecked() else None)
            except OSError:
                from PyQt6.QtWidgets import QMessageBox
                QMessageBox.warning(self, "登录状态", "已登录，但无法更新本机登录记录。下次启动请核对账号。")
            self.refresh_after_login()
        dialog.deleteLater()

    def invalidate(self):
        if self.lookup:
            self.lookup.stop.set()
            self.lookup = None
        self.refresh()

    def analyze(self):
        if self.worker or self.lookup or self.checking:
            return
        page = self.download
        try:
            link = parse_link(page.link.edit.text())
        except ValueError as exc:
            self.say(str(exc), "#ba3347")
            page.link.edit.setFocus()
            return
        account = self.account
        previous = page.current.url if page.current else None
        page.clear_result()

        def resolve(stop, notify):
            url = resolve_link(link)
            current = validate(account)
            if stop.is_set():
                return None
            return current, catalog(url, metadata(url, current))

        def resolved(task):
            self.lookup = None
            if task.error:
                self.analysis_failed(task.error)
                return
            current, data = task.value
            self.set_account(current, self.account_state if not current.signed_in else "已登录")
            page.set_catalog(data)
            if previous:
                index = next((i for i, part in enumerate(data.parts) if part.url == previous), data.selected)
                page.parts.blockSignals(True)
                page.parts.setCurrentIndex(index)
                page.parts.blockSignals(False)
            self.read_part()

        self.lookup = self.background(resolve, resolved)
        self.refresh()

    def read_part(self, index=None):
        self.invalidate()
        page = self.download
        episode = page.current
        if not episode:
            return
        page.set_tiers()
        if page.cover.isChecked() and not page.video.isChecked() and not page.sound.isChecked():
            self.refresh()
            return
        page.set_tiers(fetching=True)
        account = self.account

        def inspect(stop, notify):
            current = validate(account) if index is not None else account
            if not stop.is_set():
                return current, inspect_episode(episode, current)

        def inspected(task):
            self.lookup = None
            if task.error:
                page.set_tiers()
                self.analysis_failed(task.error)
                return
            current, streams = task.value
            if current != account:
                self.set_account(current)
            page.set_tiers(*streams, inspected=True)
            self.refresh()

        self.lookup = self.background(inspect, inspected)
        self.refresh()

    def analysis_failed(self, error):
        if isinstance(error, LoginExpired):
            self.set_account(Account(), "登录失效")
            self.download.set_tiers()
        self.refresh()
        if self.pages.currentIndex() == 0:
            self.say(description(error), "#ba3347")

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
        page = self.download
        checked = any(c.isChecked() for c in page.cards)
        waiting = bool(self.lookup or self.checking)
        self.pages.setFixedHeight(430 if not convert and page.catalog else 372)
        page.parse.setEnabled(not waiting)
        page.parts.setEnabled(not self.checking and page.parts.count() > 1)
        page.parse.setText("解析中…" if self.lookup else ("重新解析" if page.catalog else "解析"))
        self.login.setEnabled(not self.checking and not self.lookup)
        analyze = page.needs_analysis()
        ready = ((not page.video.isChecked() or bool(page.selected_quality)) and
                 (not page.sound.isChecked() or page.video.isChecked() or page.has_audio))
        self.primary.setEnabled(convert or (not waiting and checked and (analyze or ready)))
        if not convert:
            self.primary.setText(" 解析视频" if analyze else " 开始下载")
            self.primary.setIcon(icon("link" if analyze else "download", "white", 21))
        if convert:
            pg = self.convert
            if pg.files and not pg.fmt.value and not pg.rate.value and not pg.hz.value:
                self.say("所有参数跟随原文件时，将直接复制，避免重复编码。")
            else:
                self.say("保留原文件，同名文件自动编号。")
        elif waiting:
            self.say("正在验证登录状态…" if self.checking else "正在读取分集和可用画质…", BLUE)
        elif not checked:
            self.say("请至少选择一项下载内容。", "#b85d19")
        elif analyze:
            self.say("先解析链接，再选择分集与画质。登录后可查看账号有权下载的画质。")
        elif not ready:
            self.say("该分集没有所选的画质或音轨，请检查登录状态或调整勾选。", "#b85d19")
        elif page.video.isChecked():
            detail = page.selected_quality.detail
            tip = "已含声音" if self.account.signed_in else "未登录，可扫码刷新画质"
            self.say("   ·   ".join(x for x in (detail, tip) if x))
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
        for item in (*self.tabs, self.pages, self.folder, self.open, self.login):
            item.setEnabled(not active)
        self.primary.setVisible(not active)
        self.stop.setVisible(active)
        self.stop.setEnabled(True)
        self.stop.setText(" 停止任务")

    def start(self):
        if self.worker or not self.primary.isEnabled():
            return
        download = self.pages.currentIndex() == 0
        if download and self.download.needs_analysis():
            self.analyze()
            return
        try:
            options = self.download.options(self.account) if download else self.convert.options()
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
        if isinstance(worker.issue, LoginExpired):
            self.set_account(Account(), "登录失效")
            self.download.clear_result()
        elif isinstance(worker.issue, QualityChanged):
            self.download.set_tiers()
        self.refresh()
        if isinstance(worker.issue, (LoginExpired, QualityChanged)):
            text = description(worker.issue)
        self.say(text.replace("点击查看详情", "请查看任务记录"), color,
                 "info" if task.errors or worker.cancelled else "check", True)
        if self.closing:
            QTimer.singleShot(0, self.close)

    def closeEvent(self, event):
        if self.worker or self.requests:
            self.closing = True
            for task in self.requests:
                task.stop.set()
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
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("HUSTTools.MediaDesk")
    app = QApplication(sys.argv)
    app.setApplicationName(APP_TITLE)
    app.setWindowIcon(QIcon(str(ART / "MediaDesk.ico")))
    app.setStyle("Fusion")
    app.setFont(face(14))
    app.setStyleSheet(Path(__file__).with_name("style.qss").read_text(encoding="utf-8"))
    return app


if __name__ == "__main__":
    application = make_app()
    window = Window()
    window.show()
    sys.exit(application.exec())
