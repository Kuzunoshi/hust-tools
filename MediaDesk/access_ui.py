"""可取消的后台请求与扫码窗口。登录必须由用户在手机端确认。"""
import os
from threading import Event

from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPixmap
from PyQt6.QtWidgets import QCheckBox, QDialog, QLabel

from bili_account import scan
from engine import description
from widgets import BLUE, CENTER, INK, MUTED, button, face, label, row


class Request(QThread):
    update = pyqtSignal(object)

    def __init__(self, action, parent):
        super().__init__(parent)
        self.stop = Event()
        self.action = action
        self.value = None
        self.error = None

    def run(self):
        try:
            self.value = self.action(self.stop, self.update.emit)
        except Exception as exc:
            self.error = exc


class ScanDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("登录哔哩哔哩")
        self.setFixedSize(388, 480)
        self.request = None
        self.account = None
        body = row(self, 10, (24, 22, 24, 18), True)
        title = label("扫码登录 B 站", 21, INK, True)
        title.setAlignment(CENTER)
        body.addWidget(title)
        help_text = label("打开哔哩哔哩客户端，用扫一扫确认登录", 13, MUTED)
        help_text.setAlignment(CENTER)
        body.addWidget(help_text)
        self.picture = QLabel()
        self.picture.setAlignment(CENTER)
        self.picture.setFixedSize(240, 240)
        self.picture.setStyleSheet("background:white;border-radius:14px;color:#667593")
        body.addWidget(self.picture, 0, CENTER)
        self.info = label("", 13, BLUE)
        self.info.setAlignment(CENTER)
        self.info.setWordWrap(True)
        self.info.setFixedHeight(42)
        body.addWidget(self.info)
        self.remember = QCheckBox("在本机记住登录")
        self.remember.setToolTip("使用 Windows 当前用户保护登录信息，退出本机登录时清除。")
        self.remember.setStyleSheet("color:#33415e")
        self.remember.setFont(face(13))
        self.remember.setChecked(os.name == "nt")
        self.remember.setVisible(os.name == "nt")
        body.addWidget(self.remember, 0, CENTER)
        buttons = row(gap=12)
        buttons.addStretch()
        dismiss = button("取消", kind="small")
        dismiss.clicked.connect(self.reject)
        buttons.addWidget(dismiss)
        self.retry = button("刷新二维码", "reset", "white", kind="main")
        self.retry.setFixedHeight(38)
        self.retry.clicked.connect(self.start_scan)
        buttons.addWidget(self.retry)
        buttons.addStretch()
        body.addLayout(buttons)
        self.start_scan()

    def start_scan(self):
        if self.request:
            self.request.stop.set()
        self.picture.setText("正在获取二维码…")
        self.info.setText("请稍候")
        self.retry.setEnabled(False)
        self.request = self.parent().background(scan, self.complete, self.progress)

    def progress(self, data):
        if not self.request or self.sender() is not self.request or self.request.stop.is_set():
            return
        if isinstance(data, str):
            self.info.setText(data)
            return
        # 按整数像素绘制，避免缩放模糊。矩阵已包含四周的留白。
        unit = max(1, 232 // len(data))
        side = unit * len(data)
        image = QPixmap(side, side)
        image.fill(Qt.GlobalColor.white)
        painter = QPainter(image)
        for y, cells in enumerate(data):
            for x, black in enumerate(cells):
                if black:
                    painter.fillRect(x*unit, y*unit, unit, unit, QColor("#101827"))
        painter.end()
        self.picture.setPixmap(image)
        self.info.setText("等待扫码")
        self.retry.setEnabled(True)

    def complete(self, request):
        if request is not self.request:
            return
        self.request = None
        if request.error or not request.value:
            self.picture.setText("请刷新二维码")
            self.info.setText(description(request.error) if request.error else "登录未完成")
            self.retry.setEnabled(True)
            return
        self.account = request.value
        self.accept()

    def done(self, code):
        if self.request:
            self.request.stop.set()
            self.request = None
        self.picture.clear()
        super().done(code)
