"""MediaDesk 的矢量图标、选择卡和通用控件。"""
from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QByteArray, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QIcon, QPainter, QPen, QPixmap
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import (QAbstractButton, QFrame, QHBoxLayout, QLabel, QMenu,
                             QPushButton, QVBoxLayout, QWidget, QSizePolicy)

BLUE = "#395cf1"
INK = "#182443"
MUTED = "#667593"
SOFT = "#8591ab"
ART = Path(__file__).resolve().parent / "art"
POINTER = Qt.CursorShape.PointingHandCursor
CENTER = Qt.AlignmentFlag.AlignCenter
LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
ICONS = {
    "account": "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0ZM15 9a3 3 0 1 1-6 0 3 3 0 0 1 6 0ZM6 18q1.6-4 6-4t6 4",
    "download": "M12 3v12m-5-5 5 5 5-5M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4",
    "wave": "M3 10v4m4.5-9v14M12 2v20M16.5 7v10M21 9v6",
    "history": "M3 5v5h5M3.3 10a9 9 0 1 1 2 8M12 7v5l3 2",
    "link": "M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7L12 5M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7L12 19",
    "paste": "M8 5H6a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-2M9 3h6q1 0 1 1v2q0 1-1 1H9Q8 7 8 6V4Q8 3 9 3ZM8 12h8m-8 4h5",
    "image": "M6 3.5h12q3 0 3 3v11q0 3-3 3H6q-3 0-3-3v-11q0-3 3-3ZM3 17l5.5-5.5a1.5 1.5 0 0 1 2 0L16 17m-2-2 2-2a1.5 1.5 0 0 1 2 0l3 3M16 8.3a1.3 1.3 0 1 1-2.6 0 1.3 1.3 0 1 1 2.6 0",
    "note": "M9 17.5a3.3 2.7 0 1 1-6.6 0 3.3 2.7 0 1 1 6.6 0Zm0 0V6l12-3v12M9 10l12-3m0 8a3.3 2.7 0 1 1-6.6 0 3.3 2.7 0 1 1 6.6 0Z",
    "video": "M6 4h12q3 0 3 3v10q0 3-3 3H6q-3 0-3-3V7q0-3 3-3ZM10 9l5 3-5 3Z",
    "folder": "M3 8V6q0-2 2-2h5l3 3h6q2 0 2 2v9q0 2-2 2H5q-2 0-2-2V8ZM3 10h18",
    "open": "M3 18V6q0-2 2-2h5l3 3h6q2 0 2 2M3 19l2.5-7q.4-1 1.5-1h14q1.5 0 1 1.6L20 19q-.3 1-1.5 1H4q-1 0-1-1Z",
    "check": "M5 12l4.5 4.5L19 7",
    "down": "M6 9l6 6 6-6",
    "close": "M6 6l12 12M6 18 18 6",
    "reset": "M3 5v5h5M3.3 10a9 9 0 1 1 2 8",
    "info": "M21.3 12a9.3 9.3 0 1 1-18.6 0 9.3 9.3 0 1 1 18.6 0ZM12 11v5m0-9v.4",
    "plus": "M12 5v14M5 12h14",
    "change": "M3 8h17l-4-4m5 12H4l4 4",
    "disk": "M21.5 12a9.5 9.5 0 1 1-19 0 9.5 9.5 0 0 1 19 0ZM15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0Zm-9-1q1-4 5-5",
    "bitrate": "M4 19v-4m5.3 4V11m5.4 8V7M20 19V3",
    "cancel": "M7 6h10q1 0 1 1v10q0 1-1 1H7q-1 0-1-1V7q0-1 1-1Z",
    "arrow": "M5 12h14m-6-6 6 6-6 6",
}


def face(size, bold=False, latin=False):
    f = QFont()
    f.setFamilies(["Segoe UI", "Microsoft YaHei UI"] if latin else
                  ["Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC"])
    f.setPixelSize(size)
    f.setWeight(QFont.Weight.Bold if bold else QFont.Weight.Normal)
    return f


def svg(data, w, h=None):
    h = h or w
    pm = QPixmap(w * 2, h * 2)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    QSvgRenderer(QByteArray(data.encode("utf-8"))).render(painter)
    painter.end()
    pm.setDevicePixelRatio(2)
    return pm


def glyph(name, color=MUTED, size=20, weight=1.85):
    return svg(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="24" height="24">'
               f'<path fill="none" stroke="{color}" stroke-width="{weight}" stroke-linecap="round" '
               f'stroke-linejoin="round" d="{ICONS[name]}"/></svg>', size)


def icon(name, color=MUTED, size=20):
    return QIcon(glyph(name, color, size))


def row(widget=None, gap=0, margins=(0, 0, 0, 0), vertical=False):
    layout = QVBoxLayout(widget) if vertical else QHBoxLayout(widget)
    layout.setContentsMargins(*margins)
    layout.setSpacing(gap)
    return layout


def label(text, size=14, color=INK, bold=False):
    item = QLabel(text)
    item.setTextFormat(Qt.TextFormat.PlainText)
    item.setFont(face(size, bold))
    item.setStyleSheet(f"color:{color};background:transparent;border:none;")
    return item


def button(text, symbol=None, color=BLUE, size=14, bold=False, kind="link"):
    item = QPushButton((" " if symbol else "") + text)
    item.setObjectName(kind)
    item.setFont(face(size, bold))
    item.setCursor(POINTER)
    if symbol:
        item.setIcon(icon(symbol, color, size + 4))
        item.setIconSize(QSize(size + 4, size + 4))
    item.setMinimumHeight(32)
    return item


class Banner(QFrame):
    def __init__(self, audio):
        super().__init__()
        self.setFixedHeight(188)
        name = "audio" if audio else "download"
        self.art = svg((ART / f"{name}.svg").read_text(encoding="utf-8"), 320, 188)
        self.audio = audio
        self.setObjectName(name)
        self.content = row(self, 0, (30, 0, 10, 0), vertical=True)
        self.content.addStretch()

    def resizeEvent(self, event):
        self.content.setContentsMargins(30, 0, min(324, int(self.width() * .365)), 0)
        super().resizeEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        w = min(320, int(self.width() * .36))
        h = round(w * 188 / 320)
        p.drawPixmap(self.width() - w - 5, (self.height() - h) // 2, w, h, self.art)


class Tile(QAbstractButton):
    """上方勾选输出，下方选择格式。参数卡整张都可以点开。"""
    changed = pyqtSignal()

    def __init__(self, title, symbol, colors, items, toggle=False):
        super().__init__()
        self.setText(title)
        self.setCheckable(toggle)
        self.setAccessibleName(title)
        self.setFixedHeight(122)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(POINTER)
        self.bg, self.fg = colors
        self.picture = glyph(symbol, self.fg, 24, 2)
        self.tick = glyph("check", "white", 16, 3)
        self.arrow = glyph("down", MUTED, 18, 2.1)
        self.items = items
        self.unavailable = ()
        self.value = items[0][1]
        self.locked = ""
        self.original = ""
        self.toggled.connect(self.changed)
        if not toggle:
            self.clicked.connect(self.choose)
        self.sync_name()

    def sync_name(self):
        self.detail = self.locked or next(t for t, v in self.items if v == self.value)
        if self.original and not self.value and not self.locked:
            self.detail = self.original + "  ·  原文件"
        self.setAccessibleDescription(self.detail)
        self.update()

    def set_value(self, value):
        self.value = value
        self.sync_name()
        self.changed.emit()

    def has_choices(self):
        return not self.locked and (len(self.items) > 1 or bool(self.unavailable))

    def choose(self):
        if not self.has_choices():
            return
        menu = QMenu(self)
        menu.setMinimumWidth(self.width())
        menu.setFont(face(14))
        for title, value in self.items:
            action = menu.addAction(title)
            if not value and self.unavailable:
                action.setEnabled(False)
            elif value == self.value:
                action.setIcon(icon("check", BLUE, 16))
            action.setData(value)
        if self.unavailable:
            menu.addSeparator()
            for title in self.unavailable:
                menu.addAction(title.replace("&", "&&")).setEnabled(False)
        chosen = menu.exec(self.mapToGlobal(self.rect().bottomLeft()))
        if chosen and any(v == chosen.data() for _, v in self.items):
            if self.isCheckable():
                self.setChecked(True)
            self.set_value(chosen.data())
        menu.deleteLater()

    def mouseReleaseEvent(self, event):
        if (self.isCheckable() and event.button() == Qt.MouseButton.LeftButton and
                self.rect().contains(event.pos()) and event.pos().y() >= 70 and self.has_choices()):
            self.setDown(False)
            self.choose()
        else:
            super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Down):
            if self.has_choices():
                self.choose()
            elif self.isCheckable():
                self.click()
        else:
            super().keyPressEvent(event)

    def enterEvent(self, event):
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        w = self.width()
        active = self.isChecked()
        hot = self.isEnabled() and (self.underMouse() or self.hasFocus())
        p.setPen(QPen(QColor("#4766fa" if active else "#9caffc" if hot else "#dce2ee"),
                      1.7 if active else 1))
        p.setBrush(QColor("#f0f4ff" if active else "#fafbff" if hot else "white"))
        p.drawRoundedRect(QRectF(1, 1, w-2, self.height()-2), 14, 14)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(self.bg))
        p.drawRoundedRect(QRectF(18, 16, 40, 40), 12, 12)
        p.drawPixmap(26, 24, self.picture)
        p.setPen(QColor(INK))
        p.setFont(face(16, True))
        p.drawText(70, 14, w-100, 44, LEFT, self.text())
        if self.isCheckable():
            p.setBrush(QColor(BLUE if active else "white"))
            p.setPen(QPen(QColor(BLUE if active else "#bfcbdf"), 1.4))
            p.drawRoundedRect(QRectF(w-39, 26, 19, 19), 5, 5)
            if active:
                p.drawPixmap(w-37, 28, self.tick)
        p.setPen(QColor("#d9e2ff" if active else "#ecf0f7"))
        p.drawLine(19, 71, w-19, 71)
        p.setPen(QColor(SOFT if self.locked else BLUE if active else MUTED if self.isCheckable() else INK))
        p.setFont(face(14))
        text = p.fontMetrics().elidedText(self.detail, Qt.TextElideMode.ElideRight, w-61)
        p.drawText(20, 71, w-60, 49, LEFT, text)
        if self.has_choices():
            p.drawPixmap(w-37, 87, self.arrow)
