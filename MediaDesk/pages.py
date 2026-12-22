"""两个工作页，所有用户输入在启动任务前快照。"""
from pathlib import Path

from PyQt6.QtCore import QEvent, QProcess, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPalette
from PyQt6.QtWidgets import (QApplication, QComboBox, QDialog, QFileDialog, QFrame, QLineEdit,
                             QListWidget, QSizePolicy, QStyledItemDelegate, QWidget)

from bili_account import Account
from engine import (AudioOptions, CODECS, DownloadOptions, LOSSLESS, auto_rate,
                    ffmpeg_path, parse_link, source_info)
from widgets import BLUE, INK, MUTED, SOFT, Banner, Tile, button, face, glyph, label, row

ORANGE = ("#fff1e3", "#ec812b")
VIOLET = ("#f1ecff", "#8252eb")
AZURE = ("#dfe9ff", BLUE)
FOLLOW = "跟随原文件"


class Field(QFrame):
    def __init__(self, path=False):
        super().__init__()
        self.setObjectName("path" if path else "input")
        self.setFixedHeight(52)
        line = row(self, 12, (16, 0, 11, 0))
        graphic = label("")
        graphic.setPixmap(glyph("folder" if path else "link", BLUE if path else MUTED, 21))
        line.addWidget(graphic)
        self.edit = QLineEdit()
        self.edit.setFont(face(14))
        self.edit.setClearButtonEnabled(not path)
        self.edit.setAccessibleName("保存位置" if path else "视频链接")
        self.edit.setPlaceholderText("请选择保存文件夹" if path else "在这里输入视频链接或 BV 号")
        palette = self.edit.palette()
        palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(SOFT))
        self.edit.setPalette(palette)
        self.edit.installEventFilter(self)
        line.addWidget(self.edit, 1)
        rule = QFrame()
        rule.setObjectName("separator")
        rule.setFixedSize(1, 20)
        line.addWidget(rule)
        self.action = button("更改目录" if path else "粘贴", None if path else "paste", bold=True)
        line.addWidget(self.action)
        if not path:
            self.action.clicked.connect(self.paste)

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Type.FocusIn, QEvent.Type.FocusOut):
            self.setProperty("active", event.type() == QEvent.Type.FocusIn)
            self.style().unpolish(self)
            self.style().polish(self)
        return super().eventFilter(obj, event)

    def paste(self):
        text = QApplication.clipboard().text().strip()
        if text:
            self.edit.setText(text)
        self.edit.setFocus()


class Page(QWidget):
    changed = pyqtSignal()

    def __init__(self, audio):
        super().__init__()
        self.audio = audio
        self.banner = Banner(audio)
        self.body = row(self, vertical=True)
        self.body.addWidget(self.banner)
        head = self.banner.content
        head.addWidget(label("音频转换器" if audio else "B 站下载器", 26, INK, True))
        head.addSpacing(6)
        self.sub = label("将音频文件拖到窗口，或点击下方按钮选择文件" if audio else
                         "支持视频链接、分享短链、BV 号和 av 号", 14, "#596b8b")
        head.addWidget(self.sub)
        head.addSpacing(19)
        self.body.addSpacing(21)
        header = row(gap=13)
        header.addWidget(label("转换参数" if audio else "下载内容", 17, INK, True))
        self.hint = label("按文件分别处理" if audio else "可多选", 13, MUTED)
        header.addWidget(self.hint)
        header.addStretch()
        self.extra = button("恢复默认" if audio else "全选", "reset" if audio else None)
        header.addWidget(self.extra)
        self.body.addLayout(header)
        self.body.addSpacing(9)
        self.tiles = row(gap=16)
        self.body.addLayout(self.tiles)

    def add_cards(self, cards):
        for card in cards:
            self.tiles.addWidget(card, 1)
            card.changed.connect(self.refresh)
        self.banner.content.addStretch()
        self.refresh()


class PartPicker(QComboBox):
    def __init__(self):
        super().__init__()
        self.arrow = glyph("down", MUTED, 18, 2.1)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.count() > 1:
            painter = QPainter(self)
            painter.drawPixmap(self.width() - 27, (self.height() - 18) // 2, self.arrow)


class DownloadPage(Page):
    def __init__(self):
        super().__init__(False)
        self.catalog = None
        self.tiers = ()
        self.has_audio = False
        self.inspected = False
        self.link = Field()
        inputs = row(gap=10)
        inputs.addWidget(self.link, 1)
        self.parse = button("解析", kind="analyze", bold=True)
        self.parse.setToolTip("读取分集和当前账号可用的画质")
        self.parse.setFixedSize(86, 52)
        inputs.addWidget(self.parse)
        self.banner.content.addLayout(inputs)
        self.strip = QFrame()
        self.strip.setFixedHeight(58)
        pick = row(self.strip, 12, (0, 12, 0, 0))
        self.count = label("分集", 14, INK, True)
        pick.addWidget(self.count)
        self.parts = PartPicker()
        self.parts.setCursor(Qt.CursorShape.PointingHandCursor)
        self.parts.setAccessibleName("选择分集")
        self.parts.setItemDelegate(QStyledItemDelegate(self.parts))
        self.parts.setFont(face(14))
        self.parts.setFixedHeight(42)
        self.parts.setMaxVisibleItems(10)
        self.parts.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.parts.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        pick.addWidget(self.parts, 1)
        self.summary = label("", 13, MUTED)
        pick.addWidget(self.summary)
        self.body.insertWidget(1, self.strip)
        self.strip.hide()
        self.cover = Tile("封面", "image", ORANGE, [("JPG   ·   原始尺寸", "jpg")], True)
        self.sound = Tile("音频", "note", VIOLET,
                          [("M4A   ·   原生音轨", "m4a"), ("MP3   ·   192 kbps", "mp3")], True)
        self.video = Tile("视频", "video", AZURE, [("解析后选择画质", "")], True)
        self.video.setChecked(True)
        self.video.setToolTip("视频包含声音。解析后点击下方选择当前分集的实际画质。")
        self.sound.setToolTip("单独导出音轨。点击下方格式可切换 M4A 或 MP3。")
        self.cover.setToolTip("仅勾选封面时不会下载音视频。")
        self.cards = [self.cover, self.sound, self.video]
        self.add_cards(self.cards)
        self.extra.clicked.connect(self.toggle_all)
        self.link.edit.textChanged.connect(self.clear_result)

    def clear_result(self):
        self.catalog = None
        self.strip.hide()
        self.parts.blockSignals(True)
        self.parts.clear()
        self.parts.blockSignals(False)
        self.sub.setText("支持视频链接、分享短链、BV 号和 av 号")
        self.sub.setToolTip("")
        self.set_tiers()
        self.changed.emit()

    def set_catalog(self, catalog):
        self.catalog = catalog
        self.sub.setText(self.sub.fontMetrics().elidedText(
            catalog.title, Qt.TextElideMode.ElideRight, max(320, self.sub.width()-8)))
        self.sub.setToolTip(catalog.title)
        count = len(catalog.parts)
        self.count.setText(f"分集 · 共 {count} 集" if count > 1 else "当前视频")
        self.parts.blockSignals(True)
        self.parts.clear()
        for i, part in enumerate(catalog.parts):
            title = part.title
            if count > 1 and not title.startswith("P"):
                title = f"{i+1:02d}  {title}"
            if part.duration:
                title += "    ·    " + part.duration
            self.parts.addItem(title)
            self.parts.setItemData(i, title, Qt.ItemDataRole.ToolTipRole)
        self.parts.setCurrentIndex(catalog.selected)
        self.parts.blockSignals(False)
        self.parts.setEnabled(count > 1)
        self.strip.show()
        self.set_tiers()
        self.changed.emit()

    @property
    def current(self):
        index = self.parts.currentIndex()
        return self.catalog.parts[index] if self.catalog and index >= 0 else None

    @property
    def selected_quality(self):
        return next((q for q in self.tiers if q.fmt == self.video.value), None)

    def set_tiers(self, tiers=(), has_audio=False, unavailable=(), *, inspected=False, fetching=False):
        self.tiers, self.has_audio, self.inspected = tiers, has_audio, inspected
        empty = "正在读取画质…" if fetching else ("暂无可用画质" if inspected else "解析后选择画质")
        self.video.items = [(f"MP4  ·  {q.label}", q.fmt) for q in tiers] or [(empty, "")]
        self.video.unavailable = unavailable
        self.video.value = self.video.items[0][1]
        self.video.sync_name()
        total = len(tiers) + len(unavailable)
        desc = f"画质 {len(tiers)}/{total} 档可用" if unavailable else f"可用画质 {len(tiers)} 档"
        self.summary.setText("读取画质中…" if fetching else (desc if inspected else ""))
        self.summary.setToolTip("\n".join([f"{q.label}    {q.detail}" for q in tiers] + list(unavailable)))
        self.parts.setToolTip(self.parts.currentText())

    def needs_analysis(self):
        return not self.catalog or (not self.inspected and (self.video.isChecked() or self.sound.isChecked()))

    def toggle_all(self):
        select = not all(c.isChecked() for c in self.cards)
        for card in self.cards:
            card.setChecked(select)

    def refresh(self):
        count = sum(card.isChecked() for card in self.cards)
        self.extra.setText("取消全选" if count == 3 else "全选")
        self.hint.setText(f"已选 {count} 项，可多选" if count else "请至少选择一项")
        self.changed.emit()

    def options(self, account=Account()):
        if self.needs_analysis():
            raise ValueError("请先解析链接，确认分集与画质。")
        video = self.video.isChecked()
        if video and not self.selected_quality:
            raise ValueError("本集没有可用的视频画质，请检查登录状态或切换分集。")
        if self.sound.isChecked() and not video and not self.has_audio:
            raise ValueError("本集没有可单独下载的音轨。")
        return DownloadOptions(self.current.url, self.cover.isChecked(),
                               self.sound.value if self.sound.isChecked() else "", video,
                               self.selected_quality if video else None, account)


class ConvertPage(Page):
    def __init__(self):
        super().__init__(True)
        self.files = []
        self.probe = None
        self.source_rate = self.source_hz = 0
        picks = row(gap=14)
        self.pick = button("添加文件", "plus", bold=True, kind="pick")
        self.pick.setFixedSize(132, 46)
        self.pick.clicked.connect(self.browse)
        picks.addWidget(self.pick)
        self.types = label("MP3、M4A、OGG、FLAC、WAV、WMA", 13, "#685da0")
        self.types.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        picks.addWidget(self.types, 1)
        self.list_button = button("查看列表")
        self.list_button.clicked.connect(self.show_files)
        picks.addWidget(self.list_button)
        self.clear = button("清空", "close")
        self.clear.clicked.connect(self.empty)
        picks.addWidget(self.clear)
        picks.addStretch(0)
        self.banner.content.addLayout(picks)
        self.fmt = Tile("目标格式", "disk", AZURE,
                        [(FOLLOW, "")] + [(ext.upper(), ext) for ext in CODECS])
        self.rate = Tile("码率", "bitrate", ORANGE,
                         [(FOLLOW, 0)] + [(f"{n} kbps", n) for n in (64, 96, 128, 160, 192, 224, 256, 320)])
        self.hz = Tile("采样率", "wave", VIOLET,
                       [(FOLLOW, 0)] + [(f"{n:,} Hz", n) for n in (16000, 22050, 24000, 32000, 44100, 48000, 88200, 96000)])
        self.add_cards([self.fmt, self.rate, self.hz])
        self.extra.clicked.connect(self.reset)
        self.sync_files()

    def reset(self):
        self.fmt.set_value("")
        self.rate.set_value(0)
        self.hz.set_value(0)

    def refresh(self):
        fmt = self.fmt.value
        lossless = fmt in LOSSLESS or (not fmt and self.files and
                                       all(p.suffix.lower()[1:] in LOSSLESS for p in self.files))
        self.rate.locked = "自动（无损格式）" if lossless else ""
        self.rate.setToolTip("此格式的码率由编码器决定。" if lossless else
                             "跟随原文件时按目标编码器支持的码率自动匹配。")
        self.rate.sync_name()
        self.fmt.sync_name()
        self.hz.sync_name()
        if len(self.files) == 1:
            target = fmt or self.files[0].suffix[1:].lower()
            rate = auto_rate(target, self.source_rate, self.hz.value or self.source_hz)
            if not self.rate.value and rate and rate != self.source_rate and (fmt or self.hz.value):
                self.rate.detail = f"{rate} kbps  ·  自动"
                self.rate.setAccessibleDescription(self.rate.detail)
            if not self.hz.value and target == "mp3" and self.source_hz > 48000:
                self.hz.detail = "48,000 Hz  ·  自动"
                self.hz.setAccessibleDescription(self.hz.detail)
        self.rate.setEnabled(not lossless)
        self.rate.setFocusPolicy(Qt.FocusPolicy.NoFocus if lossless else Qt.FocusPolicy.StrongFocus)
        self.changed.emit()

    def add(self, paths):
        valid = [Path(p) for p in paths if Path(p).suffix.lower()[1:] in CODECS and Path(p).is_file()]
        self.files = list(dict.fromkeys(self.files + valid))
        self.sync_files()
        return len(paths) - len(valid)

    def browse(self):
        names, _ = QFileDialog.getOpenFileNames(self, "添加音频", "",
                                                 "音频文件 (" + " ".join("*." + f for f in CODECS) + ")")
        if names:
            self.add(names)

    def sync_files(self):
        n = len(self.files)
        self.list_button.setVisible(n > 0)
        self.clear.setVisible(n > 0)
        self.types.setVisible(n == 0)
        self.list_button.setText(f"查看列表 ({n})")
        self.stop_probe()
        self.source_rate = self.source_hz = 0
        for tile in (self.fmt, self.hz, self.rate):
            tile.original = ""
        self.sub.setToolTip("")
        if n == 1:
            src = self.files[0]
            self.sub.setText(self.sub.fontMetrics().elidedText(src.name, Qt.TextElideMode.ElideMiddle, 370))
            self.sub.setToolTip(str(src))
            self.fmt.original = src.suffix[1:].upper()
            self.probe_file(src)
        else:
            self.sub.setText(f"已添加 {n} 个音频文件，可继续拖入或添加" if n
                             else "将音频文件拖到窗口，或点击下方按钮选择文件")
        self.refresh()

    def stop_probe(self):
        proc, self.probe = self.probe, None
        if proc:
            proc.kill()
            proc.waitForFinished(1000)
            proc.deleteLater()

    def probe_file(self, src):
        try:
            binary = ffmpeg_path()
        except RuntimeError:
            return
        proc = self.probe = QProcess(self)

        def result():
            if self.probe is not proc:
                return
            rate, hz = source_info(bytes(proc.readAllStandardError()))
            self.source_rate, self.source_hz = rate, hz
            self.rate.original = f"{rate} kbps" if rate else ""
            self.hz.original = f"{hz:,} Hz" if hz else ""
            self.refresh()
            self.probe = None
            proc.deleteLater()

        proc.finished.connect(result)
        proc.start(binary, ["-hide_banner", "-nostdin", "-i", str(src)])

    def empty(self):
        self.files = []
        self.sync_files()

    def show_files(self):
        dialog = QDialog(self)
        dialog.resize(540, 395)
        dialog.setWindowTitle("音频列表")
        body = row(dialog, 14, (22, 20, 22, 20), True)
        listing = QListWidget()
        listing.setFont(face(14))
        listing.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        for i, file in enumerate(self.files):
            listing.addItem(file.name)
            listing.item(i).setToolTip(str(file))
        body.addWidget(listing)
        actions = row()
        remove = button("移除所选", "close")
        def remove_files():
            selected = {index.row() for index in listing.selectedIndexes()}
            self.files = [file for i, file in enumerate(self.files) if i not in selected]
            for index in sorted(selected, reverse=True):
                listing.takeItem(index)
            self.sync_files()
            if not self.files:
                dialog.accept()
        remove.clicked.connect(remove_files)
        actions.addWidget(remove)
        actions.addStretch()
        done = button("完成", kind="small")
        done.clicked.connect(dialog.accept)
        actions.addWidget(done)
        body.addLayout(actions)
        dialog.exec()
        dialog.deleteLater()

    def options(self):
        if not self.files:
            raise ValueError("请先添加需要转换的音频文件。")
        return AudioOptions(self.fmt.value, 0 if self.rate.locked else self.rate.value, self.hz.value)
