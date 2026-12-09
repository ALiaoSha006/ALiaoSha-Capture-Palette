# -*- coding: utf-8 -*-
"""
ALiaoSha-Capture-Palette
一款轻量的屏幕取色与截图工具：支持单点/区域平均取色、色卡记录与双色对比、框选截图与标注，截图保存并复制到剪贴板。
"""

import sys
import os
import ast
import math
import time
import ctypes
import hashlib
import getpass
from datetime import datetime

try:
    import winreg
except ImportError:
    winreg = None

try:
    import winsound
except ImportError:
    winsound = None

from PIL import ImageGrab
from PyQt5.QtCore import (
    Qt, pyqtSignal, QSettings, QPoint, QMimeData, QTimer, QRect, QSize,
    QObject, QAbstractNativeEventFilter
)
from PyQt5.QtGui import (
    QColor, QFont, QFontMetrics, QPainter, QPen, QBrush, QPolygon, QPixmap, QImage,
    QCursor, QPainterPath, QDrag, QIcon, QKeySequence, QMouseEvent
)
from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QDialog, QVBoxLayout, QHBoxLayout,
    QGridLayout, QGroupBox, QPushButton, QLabel, QSpinBox, QSlider, QFrame,
    QColorDialog, QCheckBox, QAction, QStatusBar, QFormLayout,
    QComboBox, QSizePolicy, QShortcut, QKeySequenceEdit, QInputDialog,
    QToolButton, QMessageBox, QLineEdit, QFileDialog,
    QSystemTrayIcon, QMenu
)
from PyQt5.QtNetwork import QLocalServer, QLocalSocket

APP_NAME = "ALiaoSha-Capture-Palette"
APP_VERSION = "1.2.0"
AUTHOR = "ALiaoSha"
MIME_COLOR = "application/x-aliaosha-color"
SWATCH_COLS = 6
SWATCH_PX = 60
SHOT_FOLDER = os.path.join(os.path.expanduser("~"), "Pictures", "ALS_PIC")
DEFAULT_SHOT_HOTKEY = "Alt+Z"
DEFAULT_QUICK_SHOT_HOTKEY = "F12"
# 单实例：同一用户下所有进程共用一个本地服务名，避免多开
SINGLE_INSTANCE_KEY = "ALiaoSha-Capture-Palette-" + hashlib.md5(
    getpass.getuser().encode("utf-8", "ignore")
).hexdigest()[:16]


def resolve_shot_folder(settings=None):
    """读取截图保存路径；支持 ~ 与 %环境变量%（环境变量，例如 %USERPROFILE%）。"""
    folder = SHOT_FOLDER
    if settings is not None:
        folder = settings.value("captureSaveDir", SHOT_FOLDER, type=str).strip()
    if not folder:
        folder = SHOT_FOLDER
    return os.path.expandvars(os.path.expanduser(folder))


def resource_path(relative):
    """兼容源码运行与 PyInstaller 打包后的资源路径。"""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, relative)


# ============================================================
# 开机自启（Windows 注册表 Run 项）
# ============================================================

AUTOSTART_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_NAME = "ALiaoSha-Capture-Palette"


def autostart_command():
    """生成开机自启命令：打包后用 exe 自身，源码运行用 pythonw + main.py。"""
    if getattr(sys, "frozen", False):
        return '"{}"'.format(os.path.abspath(sys.executable))
    script = os.path.abspath(__file__)
    python = sys.executable
    # pythonw.exe 无控制台窗口，适合后台自启
    pythonw = os.path.join(os.path.dirname(python), "pythonw.exe")
    if os.path.exists(pythonw):
        python = pythonw
    return '"{}" "{}"'.format(python, script)


def is_autostart_enabled():
    """读取当前是否设置了开机自启。"""
    if winreg is None or sys.platform != "win32":
        return False
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY, 0, winreg.KEY_READ)
        try:
            value, _ = winreg.QueryValueEx(key, AUTOSTART_NAME)
            return bool(value)
        finally:
            winreg.CloseKey(key)
    except OSError:
        return False


def set_autostart(enabled):
    """设置或取消开机自启，返回 (是否成功, 错误信息)。"""
    if winreg is None or sys.platform != "win32":
        return False, "仅支持 Windows 系统"
    try:
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, AUTOSTART_KEY, 0, winreg.KEY_SET_VALUE
        )
        try:
            if enabled:
                winreg.SetValueEx(
                    key, AUTOSTART_NAME, 0, winreg.REG_SZ, autostart_command()
                )
            else:
                try:
                    winreg.DeleteValue(key, AUTOSTART_NAME)
                except OSError:
                    pass  # 本来就不存在，视为成功
        finally:
            winreg.CloseKey(key)
        return True, ""
    except OSError as exc:
        return False, str(exc)


# ============================================================
# 颜色工具函数
# ============================================================

def rgb_to_hsl(r, g, b):
    r, g, b = r / 255.0, g / 255.0, b / 255.0
    mx, mn = max(r, g, b), min(r, g, b)
    l = (mx + mn) / 2.0
    if mx == mn:
        h = s = 0.0
    else:
        d = mx - mn
        s = d / (2.0 - mx - mn) if l > 0.5 else d / (mx + mn)
        if mx == r:
            h = ((g - b) / d) % 6
        elif mx == g:
            h = (b - r) / d + 2
        else:
            h = (r - g) / d + 4
        h /= 6.0
    return (round(h * 360), round(s * 100), round(l * 100))


def rgb_to_hex(r, g, b):
    return "#{:02X}{:02X}{:02X}".format(int(r), int(g), int(b))


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


def annotation_font(size):
    """截图文字标注统一字体。"""
    return QFont("Microsoft YaHei", size, QFont.Bold)


def annotation_text_height(size):
    """按字体实际行高计算高度，避免中/大字号底部被裁。"""
    return QFontMetrics(annotation_font(size)).height() + 8


# ---- Windows 全局快捷键：切到别的软件也能触发 ----
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312

WIN_VK_MAP = {
    int(Qt.Key_Space): 0x20,
    int(Qt.Key_Return): 0x0D, int(Qt.Key_Enter): 0x0D,
    int(Qt.Key_Escape): 0x1B, int(Qt.Key_Tab): 0x09,
    int(Qt.Key_Backspace): 0x08, int(Qt.Key_Delete): 0x2E,
    int(Qt.Key_Insert): 0x2D, int(Qt.Key_Home): 0x24,
    int(Qt.Key_End): 0x23, int(Qt.Key_PageUp): 0x21,
    int(Qt.Key_PageDown): 0x22, int(Qt.Key_Left): 0x25,
    int(Qt.Key_Up): 0x26, int(Qt.Key_Right): 0x27,
    int(Qt.Key_Down): 0x28, int(Qt.Key_Semicolon): 0xBA,
    int(Qt.Key_Equal): 0xBB, int(Qt.Key_Comma): 0xBC,
    int(Qt.Key_Minus): 0xBD, int(Qt.Key_Period): 0xBE,
    int(Qt.Key_Slash): 0xBF, int(Qt.Key_BracketLeft): 0xDB,
    int(Qt.Key_Backslash): 0xDC, int(Qt.Key_BracketRight): 0xDD,
    int(Qt.Key_QuoteLeft): 0xC0,
}
for _i in range(1, 13):
    WIN_VK_MAP[int(getattr(Qt, "Key_F%d" % _i))] = 0x6F + _i


def qkeysequence_to_win(sequence):
    """把 QKeySequence（快捷键序列）转成 Windows 修饰键 + 虚拟键码。"""
    if isinstance(sequence, str):
        sequence = QKeySequence(sequence)
    if sequence is None or sequence.isEmpty():
        return 0, None
    key = int(sequence[0])
    qt_mod_mask = int(
        Qt.ShiftModifier | Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier
    )
    qt_mods = key & qt_mod_mask
    code = key & ~qt_mod_mask
    win_mods = 0
    if qt_mods & int(Qt.ShiftModifier):
        win_mods |= MOD_SHIFT
    if qt_mods & int(Qt.ControlModifier):
        win_mods |= MOD_CONTROL
    if qt_mods & int(Qt.AltModifier):
        win_mods |= MOD_ALT
    if qt_mods & int(Qt.MetaModifier):
        win_mods |= MOD_WIN
    vk = WIN_VK_MAP.get(code)
    if vk is None and 0x30 <= code <= 0x5A:  # 数字 0-9 / 大写字母 A-Z
        vk = code
    return win_mods, vk


class MSG(ctypes.Structure):
    """Windows 消息结构，用于接收 WM_HOTKEY。"""
    _fields_ = [
        ("hwnd", ctypes.c_void_p),
        ("message", ctypes.c_uint32),
        ("wParam", ctypes.c_size_t),
        ("lParam", ctypes.c_ssize_t),
        ("time", ctypes.c_uint32),
        ("pt", ctypes.c_long * 2),
    ]


class NativeHotkeyFilter(QAbstractNativeEventFilter):
    """只负责把 Windows 的 WM_HOTKEY 消息取出来交给回调。"""

    def __init__(self, callback):
        super().__init__()
        self.callback = callback

    def nativeEventFilter(self, eventType, message):
        # PyQt 传进来的可能是 bytes，也可能是 QByteArray（str 会带 b'...' 前缀）
        if isinstance(eventType, bytes):
            etype = eventType.decode("utf-8", "ignore")
        else:
            try:
                etype = bytes(eventType).decode("utf-8", "ignore")
            except Exception:
                etype = str(eventType)
        # Qt 在 Windows 下可能传 windows / windows_generic_MSG / windows_dispatcher_MSG
        if etype and not etype.startswith("windows"):
            return False, 0
        try:
            ptr = int(message)
        except Exception:
            try:
                ptr = ctypes.addressof(message)
            except Exception:
                return False, 0
        try:
            msg = ctypes.cast(ptr, ctypes.POINTER(MSG)).contents
        except Exception:
            return False, 0
        if msg.message == WM_HOTKEY:
            return self.callback(int(msg.wParam))
        return False, 0


class HotkeyManager(QObject):
    """注册系统级热键；注册成功时禁用窗口内的 QShortcut，避免重复触发。"""

    hotkeyTriggered = pyqtSignal(int)  # 快捷键 ID：1=取色，2=截图，3=急速全屏截图
    hotkeyStatusChanged = pyqtSignal(int, bool)  # 快捷键注册状态变化

    def __init__(self, parent=None):
        super().__init__(parent)
        self.user32 = ctypes.windll.user32
        self._registered = {}
        self._desired = {}  # 记住想要的快捷键，失败后定时重试
        self._filter = NativeHotkeyFilter(self._on_hotkey_message)
        self._filter_installed = False
        self._retry_timer = QTimer(self)
        self._retry_interval = 2000
        self._retry_timer.setInterval(self._retry_interval)
        self._retry_timer.timeout.connect(self._retry_failed)

    def install(self):
        app = QApplication.instance()
        if app is not None and not self._filter_installed:
            app.installNativeEventFilter(self._filter)
            self._filter_installed = True

    def register(self, hotkey_id, sequence):
        self.install()
        self._desired[hotkey_id] = sequence
        old = self._registered.get(hotkey_id)
        self.unregister(hotkey_id)
        mods, vk = qkeysequence_to_win(sequence)
        if vk is None:
            ok = False
        else:
            ok = bool(self.user32.RegisterHotKey(
                None, hotkey_id, mods | MOD_NOREPEAT, vk
            ))
        self._registered[hotkey_id] = ok
        # 首次注册失败也要发信号：否则启动时快捷键就被占用时，
        # 右下角气泡不会提示，用户会在关键时刻毫不知情。
        if (old is None and not ok) or (old is not None and old != ok):
            self.hotkeyStatusChanged.emit(hotkey_id, ok)
        self._update_retry()
        return ok

    def disable(self, hotkey_id):
        """不再需要这个热键（例如关闭截图功能）。"""
        self._desired[hotkey_id] = None
        self.unregister(hotkey_id)
        self._update_retry()

    def unregister(self, hotkey_id):
        if hotkey_id in self._registered:
            if self._registered[hotkey_id]:
                self.user32.UnregisterHotKey(None, hotkey_id)
            del self._registered[hotkey_id]

    def unregister_all(self):
        self._retry_timer.stop()
        self._desired.clear()
        for hotkey_id in list(self._registered):
            self.unregister(hotkey_id)
        app = QApplication.instance()
        if app is not None and self._filter_installed:
            app.removeNativeEventFilter(self._filter)
            self._filter_installed = False

    def _update_retry(self):
        """仅在有注册失败的快捷键时开启重试；全部成功后停表，省性能。"""
        failed = [
            hid for hid, seq in self._desired.items()
            if seq is not None and not self._registered.get(hid, False)
        ]
        if failed:
            if not self._retry_timer.isActive():
                # 从 2 秒起，每轮失败翻倍到 30 秒上限，避免持续空转占用资源
                self._retry_interval = 2000
                self._retry_timer.setInterval(self._retry_interval)
                self._retry_timer.start()
        else:
            self._retry_timer.stop()

    def _retry_failed(self):
        """被别的软件临时占用时，退避间隔重试注册，成功后由 _update_retry 停表。"""
        for hotkey_id, sequence in list(self._desired.items()):
            if sequence is not None and not self._registered.get(hotkey_id, False):
                self.register(hotkey_id, sequence)
        # 若仍有失败项，增大下次间隔（指数退避，封顶 30 秒）
        still_failed = [
            hid for hid, seq in self._desired.items()
            if seq is not None and not self._registered.get(hid, False)
        ]
        if still_failed and self._retry_timer.isActive():
            self._retry_interval = min(self._retry_interval * 2, 30000)
            self._retry_timer.setInterval(self._retry_interval)

    def _on_hotkey_message(self, hotkey_id):
        if hotkey_id in self._registered:
            self.hotkeyTriggered.emit(hotkey_id)
            return True, 0
        return False, 0


def screen_size():
    user32 = ctypes.windll.user32
    return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)


def force_foreground(widget):
    """强制把窗口置到 Windows 前台（Qt 的 activateWindow 有时不生效）。"""
    try:
        hwnd = int(widget.winId())
        user32 = ctypes.windll.user32
        user32.ShowWindow(hwnd, 9)          # SW_RESTORE
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        widget.raise_()
        widget.activateWindow()
    except Exception:
        pass


def average_color(img):
    return img.convert("RGB").resize((1, 1)).getpixel((0, 0))


def sample_at(x, y, size):
    sw, sh = screen_size()
    half = size // 2
    x0 = clamp(x - half, 0, sw - 1)
    y0 = clamp(y - half, 0, sh - 1)
    x1 = clamp(x0 + size, 1, sw)
    y1 = clamp(y0 + size, 1, sh)
    return average_color(ImageGrab.grab(bbox=(x0, y0, x1, y1)))


def grab_neighborhood(x, y, radius):
    sw, sh = screen_size()
    x0 = clamp(x - radius, 0, sw - 1)
    y0 = clamp(y - radius, 0, sh - 1)
    x1 = clamp(x + radius + 1, 1, sw)
    y1 = clamp(y + radius + 1, 1, sh)
    return ImageGrab.grab(bbox=(x0, y0, x1, y1)).convert("RGB"), (x0, y0)


def text_color_for(r, g, b):
    lum = 0.299 * r + 0.587 * g + 0.114 * b
    return "#000000" if lum > 150 else "#FFFFFF"


# ============================================================
# 吸管放大镜预览窗口
# ============================================================

class PickerPreview(QWidget):
    """跟随鼠标的信息卡：像素放大 + 十字轴 + 坐标/色值/RGB/HSL，支持 Ctrl+C 复制。"""

    def __init__(self, zoom_px=8, radius=5):
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        # 记住基础网格与倍率：滚轮调取样范围时，网格跟着扩大、
        # 倍率相应缩小，使放大镜窗口大小基本不变、取样框始终完整可见。
        self.base_zoom = zoom_px
        self.base_radius = radius
        self.zoom_px = zoom_px
        self.radius = radius
        self.sample_size = 1
        self._apply_geometry()
        self.pixels = None
        self.center_color = (255, 255, 255)
        self.center_hsl = (0, 0, 100)
        self.cursor_pos = (0, 0)
        self.copied_flash = False

    def _apply_geometry(self):
        """按当前网格与倍率设置窗口尺寸（信息区为 6 行文字留足高度）。"""
        side = (2 * self.radius + 1) * self.zoom_px
        self.setFixedSize(side + 20, side + 124)

    def set_sample_size(self, size):
        """滚轮调节取样范围：网格放大到能装下取样框，倍率自动缩小。"""
        size = max(1, int(size))
        radius = max(self.base_radius, size // 2 + 1)
        grid = 2 * radius + 1
        zoom = max(3, int(round((2 * self.base_radius + 1) * self.base_zoom / grid)))
        self.radius = radius
        self.zoom_px = zoom
        self.sample_size = size
        self._apply_geometry()
        self.update()

    def update_data(self, x, y, size, color=None):
        """独立抓屏更新（供截图/外部调用）。"""
        img, (x0, y0) = grab_neighborhood(x, y, self.radius)
        self.update_data_from_img(x, y, size, img, (x0, y0), color)

    def update_data_from_img(self, x, y, size, img, origin, sample_color=None):
        """用外部已抓取的画面更新，避免重复抓屏。"""
        x0, y0 = origin
        r = self.radius
        cx = clamp(x - x0, 0, img.width - 1)
        cy = clamp(y - y0, 0, img.height - 1)
        bx0, by0 = clamp(cx - r, 0, img.width - 1), clamp(cy - r, 0, img.height - 1)
        bx1 = clamp(bx0 + 2 * r + 1, 1, img.width)
        by1 = clamp(by0 + 2 * r + 1, 1, img.height)
        self.pixels = img.crop((bx0, by0, bx1, by1))
        if sample_color is None:
            sample_color = img.getpixel((cx, cy))
        self.center_color = sample_color
        self.center_hsl = rgb_to_hsl(*sample_color)
        self.sample_size = size
        self.cursor_pos = (x, y)
        self.update()
        self._follow_cursor()

    def flash_copied(self):
        self.copied_flash = True
        self.update()
        QTimer.singleShot(1200, self._clear_flash)

    def _clear_flash(self):
        self.copied_flash = False
        self.update()

    def _follow_cursor(self):
        pos = QCursor.pos()
        screen = QApplication.desktop().screenGeometry(pos)
        sx, sy = pos.x() + 26, pos.y() + 24
        if sx + self.width() > screen.right():
            sx = pos.x() - self.width() - 26
        if sy + self.height() > screen.bottom():
            sy = pos.y() - self.height() - 24
        self.move(sx, sy)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        # 浅色圆角信息卡
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(250, 250, 252, 240))
        p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 8, 8)
        p.setPen(QPen(QColor("#00BFA5"), 2))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 8, 8)

        z = self.zoom_px
        ox = oy = 10
        p.setRenderHint(QPainter.Antialiasing, False)
        if self.pixels is not None:
            for row in range(self.pixels.height):
                for col in range(self.pixels.width):
                    c = self.pixels.getpixel((col, row))
                    p.setPen(Qt.NoPen)
                    p.setBrush(QColor(*c))
                    p.drawRect(ox + col * z, oy + row * z, z, z)

            mid_col = self.pixels.width // 2
            mid_row = self.pixels.height // 2
            cx = ox + mid_col * z + z // 2
            cy = oy + mid_row * z + z // 2
            p.setPen(QPen(QColor("#FFFFFF"), 1, Qt.DashLine))
            p.drawLine(ox, cy, ox + self.pixels.width * z, cy)
            p.drawLine(cx, oy, cx, oy + self.pixels.height * z)
            p.setPen(QPen(QColor("#FF4081"), 2))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(cx - 4, cy - 4, 8, 8)

            half = self.sample_size // 2
            hx = ox + (mid_col - half) * z
            hy = oy + (mid_row - half) * z
            p.setPen(QPen(QColor("#FFEB3B"), 2))
            p.drawRect(hx, hy, self.sample_size * z, self.sample_size * z)

        r, g, b = self.center_color
        h, s, l = self.center_hsl
        x, y = self.cursor_pos
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(QColor("#222222"))
        p.setFont(QFont("Consolas", 8))
        ty = oy + (2 * self.radius + 1) * z + 16
        p.drawText(10, ty, "坐标  {}, {}".format(x, y))
        p.drawText(10, ty + 14, "范围  {}×{}（滚轮调节）".format(
            self.sample_size, self.sample_size))
        p.drawText(10, ty + 28, "色值  " + rgb_to_hex(r, g, b))
        p.drawText(10, ty + 42, "RGB  R{} G{} B{}".format(r, g, b))
        p.drawText(10, ty + 56, "HSL  H{}° S{}% L{}%".format(h, s, l))
        p.setFont(QFont("Microsoft YaHei", 7))
        p.setPen(QColor("#00A78E") if self.copied_flash else QColor("#888888"))
        p.drawText(10, ty + 71, "已复制色值 ✓" if self.copied_flash else "按 Ctrl+C 复制色值")
        p.end()


# ============================================================
# 全屏吸管遮罩
# ============================================================

class PickerOverlay(QWidget):
    colorPicked = pyqtSignal(tuple)
    pickingCancelled = pyqtSignal()
    sampleSizeChanged = pyqtSignal(int)  # 滚轮调节取样范围后同步回主界面

    def __init__(self, sample_size, show_magnifier=True):
        super().__init__()
        self.sample_size = sample_size
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setMouseTracking(True)
        self.setCursor(Qt.CrossCursor)
        self.preview = PickerPreview() if show_magnifier else None
        self.cross_pos = QCursor.pos()
        self.current_color = (255, 255, 255)
        self._pending_pos = None
        # 抓屏节流：25 帧/秒，避免鼠标高频事件导致卡顿
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._refresh)
        self.showFullScreen()

        # 十字准星用两条独立细线子窗口：移动时只 move，不重绘整屏，保证跟手
        self.vline = QWidget(self)
        self.hline = QWidget(self)
        for line in (self.vline, self.hline):
            line.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            line.setStyleSheet("background-color:#00E676;")
        self._resize_crosshair()
        self._move_crosshair(self.cross_pos)

        # 强制捕获鼠标键盘；配合 paintEvent 极低 alpha 填充杜绝穿透
        self.grabMouse()
        self.grabKeyboard()
        self.activateWindow()
        self.setFocus()
        if self.preview:
            self.preview.show()
        self._refresh()
        self._timer.start()

    def _resize_crosshair(self):
        self.vline.setGeometry(0, 0, 2, self.height())
        self.hline.setGeometry(0, 0, self.width(), 2)

    def _move_crosshair(self, pos):
        g = self.geometry()
        x = clamp(pos.x() - g.x(), 0, self.width() - 2)
        y = clamp(pos.y() - g.y(), 0, self.height() - 2)
        self.vline.move(x, 0)
        self.hline.move(0, y)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "vline"):
            self._resize_crosshair()
            self._move_crosshair(self.cross_pos)

    def paintEvent(self, event):
        # 极低不透明度填充：既几乎看不见，又让整窗「有像素」，
        # 避免全透明区域让鼠标事件穿透到下层软件
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(0, 0, 0, 1))
        p.end()

    def mouseMoveEvent(self, event):
        # 鼠标事件只移动细线准星，抓屏交给定时器节流
        self.cross_pos = event.globalPos()
        self._pending_pos = self.cross_pos
        self._move_crosshair(self.cross_pos)

    def wheelEvent(self, event):
        """滚轮调节取样范围：向上扩大、向下缩小，奇数步进保持中心像素对称。"""
        delta = event.angleDelta().y()
        if delta == 0:
            return
        step = 2 if delta > 0 else -2
        new_size = clamp(self.sample_size + step, 1, 49)  # 奇数上限，保持中心像素对称
        if new_size == self.sample_size:
            return
        self.sample_size = new_size
        if self.preview:
            self.preview.set_sample_size(new_size)
        self.sampleSizeChanged.emit(new_size)
        self._refresh()
        event.accept()

    def _refresh(self):
        """一次抓屏，同时算出取样色和放大镜像素。"""
        # 以系统光标真实位置为准校正准星：即使透明窗口鼠标事件穿透，
        # 准星也能跟手（与信息卡同用 QCursor.pos() 来源）
        cursor = QCursor.pos()
        if cursor != self.cross_pos:
            self.cross_pos = cursor
            self._pending_pos = cursor
            self._move_crosshair(cursor)
        pos = self._pending_pos if self._pending_pos is not None else self.cross_pos
        x, y = pos.x(), pos.y()
        radius = max(self.preview.radius, self.sample_size // 2 + 1) if self.preview else (self.sample_size // 2 + 1)
        img, (x0, y0) = grab_neighborhood(x, y, radius)
        cx = clamp(x - x0, 0, img.width - 1)
        cy = clamp(y - y0, 0, img.height - 1)
        # 区域平均色（1×1 即中心像素）
        half = self.sample_size // 2
        sx0, sy0 = clamp(cx - half, 0, img.width - 1), clamp(cy - half, 0, img.height - 1)
        sx1 = clamp(sx0 + self.sample_size, 1, img.width)
        sy1 = clamp(sy0 + self.sample_size, 1, img.height)
        self.current_color = average_color(img.crop((sx0, sy0, sx1, sy1)))
        if self.preview:
            self.preview.update_data_from_img(x, y, self.sample_size, img, (x0, y0), self.current_color)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._refresh()  # 取色瞬间再抓一次，保证精确
            self.colorPicked.emit(self.current_color)
            self._cleanup()
        elif event.button() == Qt.RightButton:
            self._cleanup()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.pickingCancelled.emit()
            self._cleanup()
        elif event.key() == Qt.Key_C and (event.modifiers() & Qt.ControlModifier):
            QApplication.clipboard().setText(rgb_to_hex(*self.current_color))
            if self.preview:
                self.preview.flash_copied()

    def closeEvent(self, event):
        self._release_input()
        super().closeEvent(event)

    def _release_input(self):
        try:
            self.releaseMouse()
        except Exception:
            pass
        try:
            self.releaseKeyboard()
        except Exception:
            pass

    def _cleanup(self):
        self._timer.stop()
        self._release_input()
        if self.preview:
            self.preview.close()
        self.close()


# ============================================================
# 屏幕截图：选区 + 标注编辑（仿微信截图）
# ============================================================

def grab_fullscreen_pixmap():
    """抓取主屏，返回 Qt 像素图（尺寸与逻辑坐标一致）。"""
    screen = QApplication.primaryScreen()
    return screen.grabWindow(0) if screen is not None else QPixmap()


def find_window_rect_at(point, exclude_hwnd=0, dpr=1.0, include_fullscreen=False):
    """返回屏幕点下方最顶层可见窗口的矩形（Qt 逻辑坐标），找不到返回 None。

    仿微信截图：按 Z 序从顶到底枚举顶层窗口，跳过截图遮罩自身以及
    桌面、任务栏等壳窗口，取第一个包含该点的可见窗口。
    include_fullscreen=False 时还会跳过铺满整屏的窗口（例如远程桌面客户端），
    避免只能选中全屏而选不到它下面的窗口；需要整屏时按住 Shift 即可。
    """
    if sys.platform != "win32":
        return None
    try:
        user32 = ctypes.windll.user32
        screen = QApplication.primaryScreen()
        if screen is not None:
            sw = int(screen.geometry().width() * dpr)
            sh = int(screen.geometry().height() * dpr)
        else:
            sw = sh = 0

        class RECT(ctypes.Structure):
            _fields_ = [
                ("left", ctypes.c_long),
                ("top", ctypes.c_long),
                ("right", ctypes.c_long),
                ("bottom", ctypes.c_long),
            ]

        px = int(round(point.x() * dpr))
        py = int(round(point.y() * dpr))
        found = {"rect": None}
        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        shell_classes = {
            "Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
            "Windows.UI.Core.CoreWindow",
        }

        def cb(hwnd, _):
            h = int(hwnd)
            if h == exclude_hwnd or not user32.IsWindowVisible(h):
                return True
            r = RECT()
            if not user32.GetWindowRect(h, ctypes.byref(r)):
                return True
            if not (r.left <= px <= r.right and r.top <= py <= r.bottom):
                return True
            w, ht = r.right - r.left, r.bottom - r.top
            if w < 60 or ht < 60:
                return True
            # 默认跳过铺满整屏的窗口（远程桌面客户端等），否则永远只能选中它
            if (not include_fullscreen and sw and sh
                    and w >= sw * 0.95 and ht >= sh * 0.95):
                return True
            buf = ctypes.create_unicode_buffer(64)
            user32.GetClassNameW(h, buf, 64)
            if buf.value in shell_classes:
                return True
            found["rect"] = QRect(
                int(round(r.left / dpr)), int(round(r.top / dpr)),
                int(round(w / dpr)), int(round(ht / dpr)),
            )
            return False

        user32.EnumWindows(WNDENUMPROC(cb), 0)
        return found["rect"]
    except Exception:
        return None


def draw_arrow(p, start, end, head=14):
    """画带箭头的方向线。"""
    p.drawLine(start, end)
    angle = math.atan2(end.y() - start.y(), end.x() - start.x())
    for delta in (-0.42, 0.42):
        a = end - QPoint(int(head * math.cos(angle + delta)),
                         int(head * math.sin(angle + delta)))
        p.drawLine(end, a)


def mosaic_image(pixmap, rect, block=8):
    """把矩形内的像素分块取平均，实现马赛克（打码）。"""
    img = pixmap.toImage()
    x0, y0, x1, y1 = rect.normalized().getRect()
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(img.width(), x1), min(img.height(), y1)
    for by in range(y0, y1, block):
        for bx in range(x0, x1, block):
            bw, bh = min(block, x1 - bx), min(block, y1 - by)
            r = g = b = n = 0
            for yy in range(by, by + bh):
                for xx in range(bx, bx + bw):
                    c = img.pixelColor(xx, yy)
                    r += c.red()
                    g += c.green()
                    b += c.blue()
                    n += 1
            if n:
                avg = QColor(r // n, g // n, b // n)
                for yy in range(by, by + bh):
                    for xx in range(bx, bx + bw):
                        img.setPixelColor(xx, yy, avg)
    return QPixmap.fromImage(img)


def save_shot(pixmap, folder=None):
    """自动保存 PNG（图片格式）到指定文件夹并复制到剪贴板。"""
    folder = folder or SHOT_FOLDER
    os.makedirs(folder, exist_ok=True)
    # 精确到毫秒，避免同一秒内连续截图（如急速连拍）互相覆盖
    name = "ALIAOSHA_{}.png".format(
        datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
    )
    path = os.path.join(folder, name)
    pixmap.save(path, "PNG")
    QApplication.clipboard().setImage(pixmap.toImage())
    return path


def play_shutter_sound():
    """急速截图后播放“叮”提示音（异步，不阻塞）；失败则静默降级。"""
    if winsound is None or sys.platform != "win32":
        return
    wav = resource_path("ding.wav")
    if not os.path.exists(wav):
        return
    try:
        winsound.PlaySound(wav, winsound.SND_FILENAME | winsound.SND_ASYNC)
    except Exception:
        pass


def mosaic_stamp(img, center, radius=12, block=8):
    """增量式马赛克：只处理笔刷圆内覆盖的小块，直接修改 QImage，避免整图转换。"""
    cx, cy = center.x(), center.y()
    w, h = img.width(), img.height()
    r2 = radius * radius
    x0, y0 = max(0, cx - radius), max(0, cy - radius)
    x1, y1 = min(w, cx + radius + 1), min(h, cy + radius + 1)
    for by in range(y0, y1, block):
        for bx in range(x0, x1, block):
            # 块中心落在笔刷圆内才处理
            bcx, bcy = bx + block // 2, by + block // 2
            if (bcx - cx) ** 2 + (bcy - cy) ** 2 > r2:
                continue
            bw = min(block, x1 - bx)
            bh = min(block, y1 - by)
            total_r = total_g = total_b = n = 0
            for yy in range(by, by + bh):
                for xx in range(bx, bx + bw):
                    c = img.pixelColor(xx, yy)
                    total_r += c.red()
                    total_g += c.green()
                    total_b += c.blue()
                    n += 1
            if not n:
                continue
            avg = QColor(total_r // n, total_g // n, total_b // n)
            for yy in range(by, by + bh):
                for xx in range(bx, bx + bw):
                    img.setPixelColor(xx, yy, avg)


HANDLE_NAMES = ("tl", "t", "tr", "r", "br", "b", "bl", "l")
HANDLE_SIZE = 9

# 标注预设颜色（仿微信截图色板）
PRESET_COLORS = [
    "#000000", "#FFFFFF", "#F24822", "#FF7A00", "#FFCD29", "#14AE5C",
    "#3385FF", "#722ED1", "#8C8C8C",
]
# 线宽档位（像素）
WIDTH_LEVELS = [2, 4, 7]
# 字号档位（点）
FONT_LEVELS = [16, 26, 40]
# 马赛克笔刷半径档位（像素）
MOSAIC_LEVELS = [8, 14, 22]


class InlineTextEdit(QLineEdit):
    """画面内直接输入的文字框：透明底、所见即所得；回车提交、Esc 取消、失焦提交。"""

    def __init__(self, parent, color, font_size):
        super().__init__(parent)
        self.color = QColor(color)
        self.font_size = font_size
        self.submitted = False
        r, g, b = self.color.red(), self.color.green(), self.color.blue()
        hex_c = self.color.name()
        self.setFont(annotation_font(font_size))
        # 背景全透明；文字颜色、字号直接沿用当前标注设置，输入时就是最终效果
        self.setAutoFillBackground(False)
        self.setStyleSheet(
            "QLineEdit{background:transparent;"
            "border:1px dashed rgba(%d, %d, %d, 170);"
            "padding:0px 2px;color:%s;"
            "selection-background-color:rgba(%d, %d, %d, 90);"
            "selection-color:%s;}"
            "QLineEdit::placeholder{color:rgba(140,140,140,170);}"
            % (r, g, b, hex_c, r, g, b, hex_c)
        )
        self.setFixedHeight(annotation_text_height(font_size))
        self.setPlaceholderText("输入文字，回车确定")
        self.returnPressed.connect(self.commit)
        self.setFocus()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.submitted = True
            self.hide()
            self.deleteLater()
            parent = self.parentWidget()
            if parent is not None:
                parent.cancel_inline_text(self)
            return
        super().keyPressEvent(event)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        if not self.submitted:
            self.commit()

    def commit(self):
        if self.submitted:
            return
        self.submitted = True
        text = self.text()
        pos = self.pos()
        self.hide()
        self.deleteLater()
        parent = self.parentWidget()
        if parent is not None and text.strip():
            parent.commit_inline_text(text, pos)


def draw_size_badge(p, r, text=None):
    """在选区左上角画实时分辨率标签（带底色，始终显示真实像素数）。"""
    w, h = r.width(), r.height()
    if text is None:
        text = "{} x {}".format(w, h)
    font = QFont("Consolas", 10)
    font.setBold(True)
    p.setFont(font)
    fm = QFontMetrics(font)
    tw, th = fm.width(text), fm.height()
    pad_x, pad_y = 7, 3
    bw, bh = tw + pad_x * 2, th + pad_y
    # 优先贴框内左上角；框太小时退到框外上方，仍在左上角附近
    if w >= bw + 8 and h >= bh + 8:
        bx, by = r.x() + 4, r.y() + 4
    else:
        bx = r.x()
        by = r.y() - bh - 4
        if by < 0:
            by = r.y() + 4
    badge = QRect(bx, by, bw, bh)
    p.fillRect(badge, QColor(0, 0, 0, 175))
    p.setPen(QPen(QColor("#00E676"), 1))
    p.setBrush(Qt.NoBrush)
    p.drawRect(badge.adjusted(0, 0, -1, -1))
    p.setPen(QColor("#FFFFFF"))
    p.drawText(badge, Qt.AlignCenter, text)


class CaptureOverlay(QWidget):
    """全屏选区窗口：拖拽框选、八个控制点缩放、选区内拖动平移。"""
    regionSelected = pyqtSignal(QPixmap, QRect)
    captureCancelled = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setCursor(Qt.CrossCursor)
        self.setMouseTracking(True)
        self.bg = grab_fullscreen_pixmap()
        self.dark = QPixmap(QApplication.primaryScreen().size())
        self.dark.fill(QColor(0, 0, 0, 110))
        self.rect = QRect()
        self.drag_mode = None
        self.anchor = QPoint()
        self.orig_rect = QRect()
        self.handle = None
        # 窗口自动识别（仿微信截图）：悬停高亮、单击选中整个窗口
        screen = QApplication.primaryScreen()
        self.dpr = screen.devicePixelRatio() if screen is not None else 1.0
        self.own_hwnd = 0
        self.detected_rect = QRect()
        self.selected = False
        self._press_rect = QRect()
        self._last_detect = 0.0
        self.setGeometry(QApplication.primaryScreen().geometry())
        self.show()
        self.raise_()
        self.activateWindow()
        if sys.platform == "win32":
            self.own_hwnd = int(self.winId())
        self.grabMouse()
        self.grabKeyboard()

    def paintEvent(self, event):
        p = QPainter(self)
        if not self.bg.isNull():
            p.drawPixmap(0, 0, self.bg)
        p.drawPixmap(0, 0, self.dark)
        # 悬停窗口高亮（仿微信截图）
        if not self.selected and not self.drag_mode and self.detected_rect.isValid():
            r = self.detected_rect
            p.fillRect(r, QColor(0, 230, 118, 40))
            p.setPen(QPen(QColor("#00E676"), 2))
            p.setBrush(Qt.NoBrush)
            p.drawRect(r.adjusted(0, 0, -1, -1))
            p.setPen(QColor("#FFFFFF"))
            p.setFont(QFont("Microsoft YaHei", 9))
            label = "点击选中窗口  {} x {}   （Shift 可选整屏）".format(r.width(), r.height())
            ty = r.y() - 6 if r.y() > 24 else r.bottom() + 18
            p.drawText(r.x(), ty, label)
        if self.rect.width() > 1 and self.rect.height() > 1:
            if not self.bg.isNull():
                p.drawPixmap(self.rect, self.bg, self.rect)
            p.setPen(QPen(QColor("#00E676"), 1))
            p.setBrush(Qt.NoBrush)
            p.drawRect(self.rect.adjusted(0, 0, -1, -1))
            for name in HANDLE_NAMES:
                hp = self._handle_pos(name)
                p.fillRect(QRect(hp.x() - HANDLE_SIZE // 2, hp.y() - HANDLE_SIZE // 2,
                                 HANDLE_SIZE, HANDLE_SIZE), QColor("#00E676"))
            draw_size_badge(p, self.rect)
            if self.selected:
                p.setFont(QFont("Microsoft YaHei", 9))
                hint = "双击 / 回车确定 · 拖动边框可调整"
                hy = self.rect.bottom() + 18
                if hy > self.height() - 8:
                    hy = self.rect.bottom() - 8
                p.drawText(self.rect.x(), hy, hint)
        p.end()

    def _handle_pos(self, name):
        r = self.rect
        if name == "tl":
            return QPoint(r.left(), r.top())
        if name == "t":
            return QPoint(r.center().x(), r.top())
        if name == "tr":
            return QPoint(r.right(), r.top())
        if name == "r":
            return QPoint(r.right(), r.center().y())
        if name == "br":
            return QPoint(r.right(), r.bottom())
        if name == "b":
            return QPoint(r.center().x(), r.bottom())
        if name == "bl":
            return QPoint(r.left(), r.bottom())
        return QPoint(r.left(), r.center().y())

    def _hit_handle(self, pos):
        if self.rect.width() < 8 or self.rect.height() < 8:
            return None
        for name in HANDLE_NAMES:
            hp = self._handle_pos(name)
            if abs(pos.x() - hp.x()) <= 8 and abs(pos.y() - hp.y()) <= 8:
                return name
        return None

    def mousePressEvent(self, event):
        pos = event.globalPos() if hasattr(event, "globalPos") else event.pos()
        if event.button() == Qt.RightButton:
            self._cleanup()
            self.captureCancelled.emit()
            return
        if event.button() != Qt.LeftButton:
            return
        self.anchor = QPoint(pos)
        h = self._hit_handle(pos)
        if h:
            self.drag_mode, self.handle = "resize", h
            self.orig_rect = QRect(self.rect)
        elif self.rect.contains(pos):
            self.drag_mode = "move"
            self.orig_rect = QRect(self.rect)
        elif (not self.selected and self.detected_rect.isValid()
              and self.detected_rect.contains(pos)):
            # 单击检测到的窗口：松开后选中整个窗口，再等待确认
            self.drag_mode = "window_press"
            self._press_rect = QRect(self.detected_rect)
        else:
            self.drag_mode = "new"
            self.selected = False
            self.detected_rect = QRect()
            self.rect = QRect(pos, pos)

    def mouseMoveEvent(self, event):
        pos = event.globalPos() if hasattr(event, "globalPos") else event.pos()
        if self.drag_mode == "window_press":
            # 按下后若移动超过阈值，视为重新框选而不是点击窗口
            if (pos - self.anchor).manhattanLength() >= 6:
                self.drag_mode = "new"
                self.selected = False
                self.detected_rect = QRect()
                self.rect = QRect(self.anchor, pos).normalized()
            else:
                self.update()
                return
        if self.drag_mode == "new":
            self.rect = QRect(self.anchor, pos).normalized()
        elif self.drag_mode == "move":
            r = QRect(self.orig_rect)
            r.translate(pos.x() - self.anchor.x(), pos.y() - self.anchor.y())
            r.setLeft(max(0, r.left()))
            r.setTop(max(0, r.top()))
            r.setRight(min(self.width() - 1, r.right()))
            r.setBottom(min(self.height() - 1, r.bottom()))
            self.rect = r
        elif self.drag_mode == "resize":
            r = QRect(self.orig_rect)
            if "l" in self.handle:
                r.setLeft(min(pos.x(), r.right() - 8))
            if "r" in self.handle:
                r.setRight(max(pos.x(), r.left() + 8))
            if "t" in self.handle:
                r.setTop(min(pos.y(), r.bottom() - 8))
            if "b" in self.handle:
                r.setBottom(max(pos.y(), r.top() + 8))
            r = r.normalized()
            r.setLeft(max(0, r.left()))
            r.setTop(max(0, r.top()))
            r.setRight(min(self.width() - 1, r.right()))
            r.setBottom(min(self.height() - 1, r.bottom()))
            self.rect = r
        else:
            h = self._hit_handle(pos)
            if h in ("tl", "br"):
                self.setCursor(Qt.SizeFDiagCursor)
            elif h in ("tr", "bl"):
                self.setCursor(Qt.SizeBDiagCursor)
            elif h in ("l", "r"):
                self.setCursor(Qt.SizeHorCursor)
            elif h in ("t", "b"):
                self.setCursor(Qt.SizeVerCursor)
            elif self.rect.contains(pos):
                self.setCursor(Qt.SizeAllCursor)
            else:
                # 节流检测鼠标下的顶层窗口（仿微信）
                now = time.monotonic()
                if not self.selected and now - self._last_detect >= 0.05:
                    self._last_detect = now
                    include_full = bool(
                        QApplication.keyboardModifiers() & Qt.ShiftModifier
                    )
                    self.detected_rect = (
                        find_window_rect_at(
                            pos, self.own_hwnd, self.dpr, include_full
                        ) or QRect()
                    )
                if (self.detected_rect.isValid()
                        and self.detected_rect.contains(pos)):
                    self.setCursor(Qt.PointingHandCursor)
                else:
                    self.setCursor(Qt.CrossCursor)
        self.update()

    def mouseReleaseEvent(self, event):
        mode = self.drag_mode
        if mode == "window_press":
            # 单击检测到的窗口：直接采用整个窗口范围进入标注
            self.rect = QRect(self._press_rect)
            self.drag_mode = None
            self._confirm_selection()
            return
        if (mode in ("new", "move", "resize")
                and self.rect.width() >= 10 and self.rect.height() >= 10):
            # 框选松开即进入标注；选区大小可在标注窗口里继续调整
            self.drag_mode = None
            self._confirm_selection()
            return
        self.drag_mode = None
        self.update()

    def _confirm_selection(self):
        if self.rect.width() >= 10 and self.rect.height() >= 10:
            pix = self.bg.copy(self.rect)
            self._cleanup()
            self.regionSelected.emit(pix, QRect(self.rect))

    def mouseDoubleClickEvent(self, event):
        if self.selected:
            self._confirm_selection()
        else:
            super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self._cleanup()
            self.captureCancelled.emit()
        elif event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self._confirm_selection()

    def closeEvent(self, event):
        self._release_input()
        super().closeEvent(event)

    def _release_input(self):
        for fn in (self.releaseMouse, self.releaseKeyboard):
            try:
                fn()
            except Exception:
                pass

    def _cleanup(self):
        self._release_input()
        self.close()


class CaptureEditor(QWidget):
    """选中区域后的标注编辑窗口：白色圆角工具栏，仿微信截图。"""
    captureSaved = pyqtSignal(str)
    captureCancelled = pyqtSignal()

    @property
    def width_px(self):
        return WIDTH_LEVELS[self.width_level]

    @property
    def font_size(self):
        return FONT_LEVELS[self.font_level]

    @property
    def mosaic_radius(self):
        return MOSAIC_LEVELS[self.mosaic_level]

    def __init__(self, full_pixmap, rect, save_dir=None):
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setMouseTracking(True)
        self.bg = full_pixmap
        self.rect = QRect(rect)
        self.save_dir = save_dir or SHOT_FOLDER
        self._rebuild_backdrop()
        self.base = full_pixmap.copy(self.rect)
        self.work = self.base
        self.snapshot = self.work
        self.before = None
        self._mosaic_img = None
        self.undo_stack = []
        self.tool = "rect"
        self.color = QColor("#F24822")
        # 参数档位：线宽/字号/马赛克粗细，默认中档
        self.width_level = 1
        self.font_level = 1
        self.mosaic_level = 1
        self.fill_shape = False
        self.text_editor = None
        self.drawing = False
        self.start = QPoint()
        self.last = QPoint()
        self.prev = QPoint()
        self.pinned = False
        self.pinned_window = None
        self.screen_rect = QApplication.primaryScreen().geometry()
        # 标注阶段调整选区用
        self.edge_drag = None
        self.edge_anchor = QPoint()
        self.edge_orig_rect = QRect()
        self.edge_orig_work = None
        # 用普通窗口铺满屏幕：showFullScreen() 要走系统全屏切换，实测慢约 0.35 秒
        self.setGeometry(self.screen_rect)
        self.show()
        self.raise_()
        self._build_toolbar()
        force_foreground(self)
        # 延迟再置前一次：Windows 下新建顶层窗口首次激活常被系统忽略
        QTimer.singleShot(60, lambda: force_foreground(self))
        # 不 grabMouse/grabKeyboard：工具栏按钮与颜色/文字对话框需要正常接收输入。
        # 全窗已绘制不透明背景，鼠标不会穿透到下层软件。

    def _build_toolbar(self):
        self.bar = QFrame(self)
        self.bar.setObjectName("captureBar")
        self.bar.setStyleSheet(
            "QFrame#captureBar{background:#FFFFFF;border-radius:16px;}"
            "QToolButton{background:transparent;border:none;color:#555;}"
            "QToolButton:hover{background:#EDEDED;border-radius:7px;}"
            "QToolButton:checked{background:#DCC9F5;color:#7B3FC6;border-radius:7px;}"
        )
        bl = QHBoxLayout(self.bar)
        bl.setContentsMargins(8, 5, 8, 5)
        bl.setSpacing(2)
        self.tool_buttons = {}
        tools = [
            ("rect", "□", "矩形"), ("ellipse", "○", "圆形"),
            ("arrow", "↗", "方向箭头"), ("pen", "✎", "绘画"),
            ("mosaic", "▦", "马赛克"), ("text", "T", "文字"),
        ]
        for key, symbol, tip in tools:
            b = QToolButton(self.bar)
            b.setText(symbol)
            b.setToolTip(tip)
            b.setFixedSize(34, 32)
            b.setFont(QFont("Segoe UI Symbol", 15))
            b.setCheckable(True)
            b.setChecked(key == self.tool)
            b.clicked.connect(lambda _, k=key: self.set_tool(k))
            bl.addWidget(b)
            self.tool_buttons[key] = b

        sep = QFrame(self.bar)
        sep.setFixedSize(1, 22)
        sep.setStyleSheet("background:#DDD;")
        bl.addWidget(sep)

        self.btn_undo = QToolButton(self.bar)
        self.btn_undo.setText("↶")
        self.btn_undo.setFixedSize(30, 32)
        self.btn_undo.setFont(QFont("Segoe UI Symbol", 15))
        self.btn_undo.setToolTip("撤销一步")
        self.btn_undo.clicked.connect(self.undo)
        bl.addWidget(self.btn_undo)

        sep2 = QFrame(self.bar)
        sep2.setFixedSize(1, 22)
        sep2.setStyleSheet("background:#DDD;")
        bl.addWidget(sep2)

        self.btn_pin = QToolButton(self.bar)
        self.btn_pin.setText("置顶")
        self.btn_pin.setFixedSize(42, 32)
        self.btn_pin.setFont(QFont("Microsoft YaHei", 9))
        self.btn_pin.setToolTip("把截图钉在屏幕最前")
        self.btn_pin.setCheckable(True)
        self.btn_pin.toggled.connect(self.toggle_pin)
        bl.addWidget(self.btn_pin)

        self.btn_exit = QToolButton(self.bar)
        self.btn_exit.setText("✕")
        self.btn_exit.setFixedSize(32, 32)
        self.btn_exit.setFont(QFont("Segoe UI Symbol", 14))
        self.btn_exit.setToolTip("退出（不保存）")
        self.btn_exit.clicked.connect(self.cancel_edit)
        bl.addWidget(self.btn_exit)

        self.btn_ok = QToolButton(self.bar)
        self.btn_ok.setText("✓")
        self.btn_ok.setFixedSize(34, 32)
        self.btn_ok.setFont(QFont("Segoe UI Symbol", 17, QFont.Bold))
        self.btn_ok.setToolTip("确定（保存并复制）")
        self.btn_ok.setStyleSheet("color:#12B76A;font-weight:bold;")
        self.btn_ok.clicked.connect(self.accept)
        bl.addWidget(self.btn_ok)

        self.bar.adjustSize()
        # 参数栏：选中工具后显示粗细/填充/颜色/字号等附加参数
        self.param_bar = QFrame(self)
        self.param_bar.setObjectName("captureBar")
        self.param_bar.setStyleSheet(self.bar.styleSheet())
        self.param_layout = QHBoxLayout(self.param_bar)
        self.param_layout.setContentsMargins(8, 3, 8, 3)
        self.param_layout.setSpacing(3)
        self.param_widgets = {}
        self._rebuild_params()
        self._place_bar()
        # 父窗口已经显示，新建的子控件必须显式 show()，否则工具栏不可见
        self.bar.show()
        self.bar.raise_()
        self.param_bar.show()
        self.param_bar.raise_()

    def _clear_layout(self, layout):
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)  # 立即移出父控件，避免旧按钮占位影响尺寸计算
                w.deleteLater()

    def _make_param_button(self, text, tip, width=26, font_size=12):
        b = QToolButton(self.param_bar)
        b.setText(text)
        b.setToolTip(tip)
        b.setFixedSize(width, 26)
        b.setFont(QFont("Microsoft YaHei", font_size))
        b.setCheckable(True)
        return b

    def _rebuild_params(self):
        """按当前工具重建参数栏：线宽/字号/马赛克粗细 + 填充 + 颜色。"""
        self._clear_layout(self.param_layout)
        self.param_widgets = {}
        tool = self.tool

        if tool == "mosaic":
            self._add_level_buttons("mosaic", "马赛克粗细",
                                    ["细", "中", "粗"], self.mosaic_level)
        elif tool == "text":
            self._add_level_buttons("font", "文字粗细（字号）",
                                    ["小", "中", "大"], self.font_level)
        else:
            self._add_level_buttons("width", "线条粗细",
                                    ["细", "中", "粗"], self.width_level)
            if tool in ("rect", "ellipse"):
                fill = self._make_param_button("填充", "填充形状（再点一次取消）", 30, 9)
                fill.setChecked(self.fill_shape)
                fill.toggled.connect(self.toggle_fill)
                self.param_layout.addWidget(fill)
                self.param_widgets["fill"] = fill
            sep = QFrame(self.param_bar)
            sep.setFixedSize(1, 18)
            sep.setStyleSheet("background:#DDD;")
            self.param_layout.addWidget(sep)
            # 预设色板：点击即选色
            for hexc in PRESET_COLORS:
                b = QToolButton(self.param_bar)
                b.setText("●")
                b.setFixedSize(20, 24)
                b.setFont(QFont("Segoe UI Symbol", 13))
                b.setStyleSheet("color:{};".format(hexc))
                b.setToolTip("选择颜色 " + hexc)
                b.clicked.connect(lambda _, c=hexc: self.set_color(c))
                self.param_layout.addWidget(b)
            more = self._make_param_button("+", "更多颜色（自定义）", 22, 14)
            more.setCheckable(False)
            more.clicked.connect(self.choose_color)
            self.param_layout.addWidget(more)

        # 显式 resize 到布局尺寸提示：adjustSize() 在父窗口已显示时不可靠
        self.param_layout.activate()
        self.param_bar.resize(self.param_bar.sizeHint())
        self.param_bar.show()
        self._place_bar()

    def _add_level_buttons(self, group, tip, labels, current):
        for idx, label in enumerate(labels):
            b = self._make_param_button(label, tip + "：" + label, 24, 9)
            b.setChecked(idx == current)
            b.clicked.connect(lambda _, g=group, i=idx: self.set_level(g, i))
            self.param_layout.addWidget(b)
            self.param_widgets[group + str(idx)] = b

    def set_level(self, group, idx):
        if group == "width":
            self.width_level = idx
        elif group == "font":
            self.font_level = idx
        elif group == "mosaic":
            self.mosaic_level = idx
        for i in range(3):
            w = self.param_widgets.get(group + str(i))
            if w is not None:
                w.setChecked(i == idx)

    def toggle_fill(self, checked):
        self.fill_shape = checked

    def set_color(self, hexc):
        self.color = QColor(hexc)

    def choose_color(self):
        c = QColorDialog.getColor(self.color, self, "选择标注颜色")
        if c.isValid():
            self.color = c

    def _place_bar(self):
        padding = 8
        bw, bh = self.bar.width(), self.bar.height()
        pw, ph = (self.param_bar.width(), self.param_bar.height()) if hasattr(self, "param_bar") else (0, 0)
        total_h = bh + (ph + 4 if ph else 0)
        x = self.rect.center().x() - bw // 2
        x = max(4, min(x, self.screen_rect.width() - bw - 4))
        y = self.rect.bottom() + 14
        if y + total_h > self.screen_rect.height() - 4:
            y = self.rect.top() - total_h - 14
        y = max(4, y)
        self.bar.move(x, y)
        if ph:
            px = self.rect.center().x() - pw // 2
            px = max(4, min(px, self.screen_rect.width() - pw - 4))
            self.param_bar.move(px, y + bh + 4)

    def set_tool(self, key):
        self.tool = key
        for k, b in self.tool_buttons.items():
            b.setChecked(k == key)
        # 切换工具时取消未提交的输入
        if self.text_editor is not None:
            self.text_editor.submitted = True
            self.text_editor.hide()
            self.text_editor.deleteLater()
            self.text_editor = None
        self._rebuild_params()
        # 延迟一帧再次校准参数栏尺寸（切工具后布局提示更新有延迟）
        QTimer.singleShot(0, self._relayout_params)
        self.bar.raise_()
        self.param_bar.raise_()

    def _relayout_params(self):
        self.param_layout.activate()
        self.param_bar.resize(self.param_bar.sizeHint())
        self._place_bar()

    def undo(self):
        if not self.undo_stack:
            return
        self.work = self.undo_stack.pop()
        self.snapshot = self.work
        self.update()

    def toggle_pin(self, checked):
        self.pinned = checked
        self.setWindowFlag(Qt.WindowStaysOnTopHint, checked)
        self.show()
        self.raise_()

    def _local(self, gp):
        return QPoint(gp.x() - self.rect.x(), gp.y() - self.rect.y())

    def _draw_shape(self, p, start, end, preview=False):
        p.setRenderHint(QPainter.Antialiasing, True)
        if self.tool == "mosaic":
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(150, 150, 150, 150))
            p.drawRect(QRect(start, end).normalized())
            return
        p.setPen(QPen(self.color, self.width_px, Qt.SolidLine, Qt.RoundCap))
        if self.tool in ("rect", "ellipse") and self.fill_shape:
            p.setBrush(QBrush(self.color))
        else:
            p.setBrush(Qt.NoBrush)
        if self.tool == "rect":
            p.drawRect(QRect(start, end).normalized())
        elif self.tool == "ellipse":
            p.drawEllipse(QRect(start, end).normalized())
        elif self.tool == "arrow":
            draw_arrow(p, start, end)
        elif self.tool == "pen":
            p.drawLine(start, end)

    def _paint_text(self, p, pos, text):
        p.setFont(annotation_font(self.font_size))
        p.setPen(QPen(self.color))
        height = annotation_text_height(self.font_size)
        p.drawText(QRect(pos, QSize(1200, height)), Qt.AlignLeft | Qt.AlignTop, text)

    def commit_inline_text(self, text, pos):
        """画面内输入完成后把文字画到图像上。"""
        self.text_editor = None
        local = pos - self.rect.topLeft()
        pm = QPainter(self.work)
        self._paint_text(pm, local, text)
        pm.end()
        self._commit()
        self.update()

    def cancel_inline_text(self, editor=None):
        """Esc 取消文字输入：清掉引用，不写入画面。"""
        if self.text_editor is editor or editor is None:
            self.text_editor = None

    def _rebuild_backdrop(self):
        """按当前选区重画遮罩与边框（拖动边缘调整大小后调用）。"""
        self.backdrop = QPixmap(self.bg)
        bp = QPainter(self.backdrop)
        shade = QBrush(QColor(0, 0, 0, 110))
        bw, bh = self.backdrop.width(), self.backdrop.height()
        r = self.rect
        if r.top() > 0:
            bp.fillRect(QRect(0, 0, bw, r.top()), shade)
        if r.bottom() + 1 < bh:
            bp.fillRect(QRect(0, r.bottom() + 1, bw, bh - r.bottom() - 1), shade)
        if r.left() > 0:
            bp.fillRect(QRect(0, r.top(), r.left(), r.height()), shade)
        if r.right() + 1 < bw:
            bp.fillRect(QRect(r.right() + 1, r.top(), bw - r.right() - 1, r.height()), shade)
        bp.setPen(QPen(QColor("#FFFFFF"), 1))
        bp.setBrush(Qt.NoBrush)
        bp.drawRect(r.adjusted(-1, -1, 1, 1))
        # 四条边中点画小手柄，提示可拖动调整选区大小
        bp.setBrush(QBrush(QColor("#FFFFFF")))
        bp.setPen(Qt.NoPen)
        for hx, hy in (
            (r.left(), (r.top() + r.bottom()) // 2),
            (r.right(), (r.top() + r.bottom()) // 2),
            ((r.left() + r.right()) // 2, r.top()),
            ((r.left() + r.right()) // 2, r.bottom()),
        ):
            bp.drawRect(QRect(hx - 3, hy - 3, 6, 6))
        bp.end()

    def _refit_work(self):
        """选区变大/变小后，重新裁切原图并把已有标注对齐到新范围。"""
        old = self.edge_orig_rect
        new = self.rect
        old_work = self.edge_orig_work
        base = QPixmap(self.bg.copy(new))
        p = QPainter(base)
        # 旧标注相对旧选区的位置，映射到新选区（内容跟着画面走）
        p.drawPixmap(old.x() - new.x(), old.y() - new.y(), old_work)
        p.end()
        self.base = QPixmap(self.bg.copy(new))
        self.work = base
        self.snapshot = self.work
        # 撤销栈里的图像尺寸已失效，清空避免错乱
        self.undo_stack = []
        self.before = None

    def _hit_edge(self, gp):
        """判断鼠标是否落在选区边框上（四条边，可扩选/缩小），返回边名或 None。"""
        r = self.rect
        tol = 8
        if not (r.left() - tol <= gp.x() <= r.right() + tol
                and r.top() - tol <= gp.y() <= r.bottom() + tol):
            return None
        # 四角不算，避免和调整标注冲突
        if abs(gp.x() - r.left()) <= tol and r.top() + tol <= gp.y() <= r.bottom() - tol:
            return "l"
        if abs(gp.x() - r.right()) <= tol and r.top() + tol <= gp.y() <= r.bottom() - tol:
            return "r"
        if abs(gp.y() - r.top()) <= tol and r.left() + tol <= gp.x() <= r.right() - tol:
            return "t"
        if abs(gp.y() - r.bottom()) <= tol and r.left() + tol <= gp.x() <= r.right() - tol:
            return "b"
        return None

    def paintEvent(self, event):
        p = QPainter(self)
        # 用预合成的背景，一次绘制即可（原来每帧要画两张全屏大图）
        p.drawPixmap(0, 0, self.backdrop)
        need_shape = self.drawing and self.tool in ("rect", "ellipse", "arrow")
        preview = QPixmap(self.snapshot) if need_shape else self.snapshot
        if need_shape:
            pm = QPainter(preview)
            self._draw_shape(pm, self.start, self.last, preview=True)
            pm.end()
        p.drawPixmap(self.rect.topLeft(), preview)
        # 标注阶段也实时显示当前选区分辨率（拖边调整时随 work 尺寸更新）
        draw_size_badge(p, self.rect, "{} x {}".format(self.work.width(), self.work.height()))
        p.end()

    def mousePressEvent(self, event):
        if event.button() == Qt.RightButton:
            self.cancel_edit()
            return
        if event.button() != Qt.LeftButton:
            return
        gp = event.globalPos() if hasattr(event, "globalPos") else event.pos()
        edge = self._hit_edge(gp)
        if edge is not None:
            # 拖动选区边框：扩选 / 缩小
            self.edge_drag = edge
            self.edge_anchor = QPoint(gp)
            self.edge_orig_rect = QRect(self.rect)
            self.edge_orig_work = QPixmap(self.work)
            return
        if not self.rect.contains(gp):
            return
        self.start = self._local(gp)
        self.last = QPoint(self.start)
        self.prev = QPoint(self.start)
        self.before = QPixmap(self.work)  # 仅在落笔时复制一次用于撤销
        self.snapshot = self.work
        self.drawing = True
        if self.tool == "mosaic":
            # 按下即生效（原来要求拖动超过 3px 才处理，单击没反应）
            self._mosaic_img = self.work.toImage()
            mosaic_stamp(self._mosaic_img, self.start, self.mosaic_radius)
            self.work = QPixmap.fromImage(self._mosaic_img)
            self.snapshot = self.work
            self.prev = QPoint(self.start)
        elif self.tool == "text":
            # 直接在画面上输入，不弹额外窗口
            if self.text_editor is not None:
                self.text_editor.submitted = True
                self.text_editor.hide()
                self.text_editor.deleteLater()
            self.drawing = False
            self.text_editor = InlineTextEdit(self, self.color, self.font_size)
            self.text_editor.move(self.rect.left() + self.start.x(),
                                  self.rect.top() + self.start.y())
            self.text_editor.show()
            self.text_editor.raise_()
            self.text_editor.setFocus()
            self.update()

    def mouseMoveEvent(self, event):
        gp = event.globalPos() if hasattr(event, "globalPos") else event.pos()
        if self.edge_drag is not None:
            r = QRect(self.edge_orig_rect)
            dx = gp.x() - self.edge_anchor.x()
            dy = gp.y() - self.edge_anchor.y()
            if "l" in self.edge_drag:
                r.setLeft(min(gp.x(), r.right() - 20))
            if "r" in self.edge_drag:
                r.setRight(max(gp.x(), r.left() + 20))
            if "t" in self.edge_drag:
                r.setTop(min(gp.y(), r.bottom() - 20))
            if "b" in self.edge_drag:
                r.setBottom(max(gp.y(), r.top() + 20))
            r.setLeft(max(0, r.left()))
            r.setTop(max(0, r.top()))
            r.setRight(min(self.bg.width() - 1, r.right()))
            r.setBottom(min(self.bg.height() - 1, r.bottom()))
            if r != self.rect:
                self.rect = r
                self._refit_work()
                self._rebuild_backdrop()
                self._place_bar()
                self.update()
            return
        if not self.drawing:
            edge = self._hit_edge(gp)
            if edge in ("l", "r"):
                self.setCursor(Qt.SizeHorCursor)
            elif edge in ("t", "b"):
                self.setCursor(Qt.SizeVerCursor)
            else:
                self.setCursor(Qt.ArrowCursor)
            return
        self.last = self._local(gp)
        if self.tool == "pen":
            pm = QPainter(self.work)
            pm.setPen(QPen(self.color, self.width_px, Qt.SolidLine, Qt.RoundCap))
            pm.drawLine(self.prev, self.last)
            pm.end()
            self.prev = QPoint(self.last)
            self.snapshot = self.work
        elif self.tool == "mosaic" and self._mosaic_img is not None:
            # 沿移动路径补点，快速拖动也不会漏；只处理笔刷覆盖的小块
            dx, dy = self.last.x() - self.prev.x(), self.last.y() - self.prev.y()
            steps = max(1, int(math.hypot(dx, dy) / 6))
            for i in range(1, steps + 1):
                t = i / float(steps)
                pt = QPoint(int(self.prev.x() + dx * t), int(self.prev.y() + dy * t))
                mosaic_stamp(self._mosaic_img, pt, self.mosaic_radius)
            self.prev = QPoint(self.last)
            self.work = QPixmap.fromImage(self._mosaic_img)
            self.snapshot = self.work
        self.update()

    def mouseReleaseEvent(self, event):
        if self.edge_drag is not None:
            self.edge_drag = None
            self.edge_orig_work = None
            self.setCursor(Qt.ArrowCursor)
            self.update()
            return
        if not self.drawing:
            return
        self.drawing = False
        if self.tool == "mosaic":
            # 涂抹已在 mousePress/Move 实时完成，这里只提交一次撤销点
            self._mosaic_img = None
            self._commit()
        elif self.tool in ("rect", "ellipse", "arrow"):
            pm = QPainter(self.work)
            self._draw_shape(pm, self.start, self.last)
            pm.end()
            self._commit()
        elif self.tool == "pen":
            self._commit()
        self.update()

    def _commit(self):
        if self.before is not None:
            self.undo_stack.append(self.before)
        if len(self.undo_stack) > 20:
            self.undo_stack.pop(0)
        self.snapshot = self.work

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.cancel_edit()
        elif event.key() == Qt.Key_Z and (event.modifiers() & Qt.ControlModifier):
            self.undo()

    def accept(self):
        path = save_shot(self.work, self.save_dir)
        was_pinned = self.pinned
        self._release_input()
        self.close()
        if was_pinned:
            self.pinned_window = PinnedCapture(self.work)
            self.pinned_window.show()
        self.captureSaved.emit(path)

    def cancel_edit(self):
        self._release_input()
        self.close()
        self.captureCancelled.emit()

    def closeEvent(self, event):
        self._release_input()
        super().closeEvent(event)

    def _release_input(self):
        for fn in (self.releaseMouse, self.releaseKeyboard):
            try:
                fn()
            except Exception:
                pass


class PinnedCapture(QWidget):
    """置顶截图：OK 后把截图钉在屏幕最前，可拖动，右键/双击关闭。"""

    def __init__(self, pixmap):
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.original_pixmap = pixmap
        max_w, max_h = 720, 540
        self.scale = min(1.0, max_w / max(1, pixmap.width()), max_h / max(1, pixmap.height()))
        self._apply_scale()
        self.setWindowOpacity(0.94)
        self.setToolTip("鼠标滚轮缩放 · 可拖动 · 右键或双击关闭")
        pos = QCursor.pos()
        self.move(pos.x() + 12, pos.y() + 12)
        self._drag = None

        # 右上角可见的关闭按钮
        self.btn_close = QToolButton(self)
        self.btn_close.setText("✕")
        self.btn_close.setFixedSize(26, 26)
        self.btn_close.setFont(QFont("Segoe UI Symbol", 12, QFont.Bold))
        self.btn_close.setStyleSheet(
            "QToolButton{background:#FFFFFF;color:#333333;border-radius:13px;}"
            "QToolButton:hover{background:#FF5252;color:#FFFFFF;}"
        )
        self.btn_close.setToolTip("关闭置顶截图")
        self.btn_close.clicked.connect(self.close)
        self.btn_close.move(self.width() - 32, 6)
        self.btn_close.show()
        self.btn_close.raise_()

    def _apply_scale(self):
        """按当前缩放比例重采样图片并调整窗口尺寸，保持宽高比。"""
        w = max(1, int(round(self.original_pixmap.width() * self.scale)))
        h = max(1, int(round(self.original_pixmap.height() * self.scale)))
        self.pixmap = self.original_pixmap.scaled(
            w, h, Qt.KeepAspectRatio, Qt.SmoothTransformation
        )
        self.setFixedSize(self.pixmap.width(), self.pixmap.height())
        if hasattr(self, "btn_close"):
            self.btn_close.move(self.width() - 32, 6)
        self.update()

    def wheelEvent(self, event):
        """鼠标悬停置顶图滚动滚轮缩放：向上放大，向下缩小。"""
        dy = event.angleDelta().y()
        if dy == 0:
            return
        factor = 1.15 if dy > 0 else 1.0 / 1.15
        new_scale = max(0.05, min(10.0, self.scale * factor))
        if abs(new_scale - self.scale) < 0.0001:
            return
        # 以鼠标位置为锚点：缩放前后鼠标下的图像内容尽量保持不动
        pos = event.pos()
        rx = pos.x() / max(1, self.width())
        ry = pos.y() / max(1, self.height())
        old_x, old_y = self.x(), self.y()
        self.scale = new_scale
        self._apply_scale()
        nx = old_x + int(pos.x() - rx * self.width())
        ny = old_y + int(pos.y() - ry * self.height())
        screen = QApplication.primaryScreen().availableGeometry()
        nx = max(screen.left(), min(nx, screen.right() - self.width()))
        ny = max(screen.top(), min(ny, screen.bottom() - self.height()))
        self.move(nx, ny)
        event.accept()

    def paintEvent(self, event):
        p = QPainter(self)
        p.drawPixmap(0, 0, self.pixmap)
        p.setPen(QPen(QColor("#7B3FC6"), 2))
        p.setBrush(Qt.NoBrush)
        p.drawRect(0, 0, self.width() - 1, self.height() - 1)
        p.end()

    def mousePressEvent(self, event):
        if event.button() == Qt.RightButton:
            self.close()
        elif event.button() == Qt.LeftButton:
            # Windows 滚轮消息发给焦点窗口，点一下置顶图后滚轮缩放才稳定生效
            self.activateWindow()
            self.raise_()
            self._drag = event.globalPos() - self.pos()

    def mouseMoveEvent(self, event):
        if self._drag is not None:
            self.move(event.globalPos() - self._drag)

    def mouseReleaseEvent(self, event):
        self._drag = None

    def mouseDoubleClickEvent(self, event):
        self.close()


# ============================================================
# 关于窗口
# ============================================================

class AboutDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("关于 " + APP_NAME)
        self.setWindowIcon(QIcon(resource_path("logo.png")))
        self.setFixedSize(440, 560)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        self.init_ui()

    def init_ui(self):
        root = QVBoxLayout(self)
        root.setAlignment(Qt.AlignCenter)
        root.setContentsMargins(36, 24, 36, 24)
        root.setSpacing(8)

        logo = QLabel()
        logo.setPixmap(QPixmap(resource_path("about_logo.png")).scaled(
            170, 170, Qt.KeepAspectRatio, Qt.SmoothTransformation
        ))
        logo.setAlignment(Qt.AlignCenter)
        root.addWidget(logo)

        title = QLabel(APP_NAME)
        title.setFont(QFont("Microsoft YaHei", 17, QFont.Bold))
        title.setAlignment(Qt.AlignCenter)
        root.addWidget(title)

        ver = QLabel(APP_VERSION)
        ver.setFont(QFont("Microsoft YaHei", 10))
        ver.setStyleSheet("color: #777;")
        ver.setAlignment(Qt.AlignCenter)
        root.addWidget(ver)

        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setStyleSheet("color: #DDD;")
        root.addWidget(line)

        info = QLabel(
            "作者：" + AUTHOR + "\n\n"
            "一款轻量的屏幕取色与截图工具：\n"
            "支持单点/区域平均取色；\n"
            "有色卡记录功能，可做双色对比；\n"
            "框选截图，可标注；\n"
            "截图保存并复制到剪贴板。"
        )
        info.setFont(QFont("Microsoft YaHei", 10))
        info.setAlignment(Qt.AlignCenter)
        info.setWordWrap(True)
        root.addWidget(info)

        root.addStretch()
        btn = QPushButton("关闭")
        btn.setFixedWidth(110)
        btn.clicked.connect(self.close)
        root.addWidget(btn, alignment=Qt.AlignCenter)

    def make_logo(self):
        pix = QPixmap(130, 130)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing)
        purple = QColor("#7B3FC6")

        path = QPainterPath()
        path.moveTo(42, 65)
        path.cubicTo(62, 30, 102, 30, 116, 65)
        path.cubicTo(102, 100, 62, 100, 42, 65)
        p.fillPath(path, QBrush(purple))

        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(purple))
        p.drawPolygon(QPolygon([
            QPoint(46, 65), QPoint(18, 40), QPoint(28, 65), QPoint(18, 90)
        ]))
        p.drawPolygon(QPolygon([
            QPoint(70, 38), QPoint(82, 18), QPoint(88, 40)
        ]))

        p.setBrush(QBrush(Qt.white))
        p.drawEllipse(96, 56, 11, 11)
        p.setBrush(QBrush(QColor("#2B1B4D")))
        p.drawEllipse(99, 59, 5, 5)

        p.setPen(QPen(QColor("#B08BE0"), 2))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(30, 28, 8, 8)
        p.drawEllipse(20, 16, 5, 5)
        p.end()
        return pix


# ============================================================
# 设置窗口
# ============================================================

class SettingsDialog(QDialog):
    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("设置")
        self.setWindowIcon(QIcon(resource_path("logo.png")))
        self.setFixedSize(560, 730)
        self.settings = settings
        self.init_ui()
        self.load()

    def init_ui(self):
        root = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(14)

        self.cb_top = QCheckBox("窗口始终置顶")
        form.addRow(self.cb_top)

        self.cb_autostart = QCheckBox("开机自动启动（登录后自动在后台运行）")
        self.cb_autostart.setToolTip("写入 Windows 注册表 Run 项，取消勾选即移除")
        form.addRow(self.cb_autostart)

        self.cb_stay_tray = QCheckBox("关闭窗口时驻留后台（点 X 隐藏到通知区域，右键图标退出）")
        self.cb_stay_tray.setToolTip("关闭后程序继续运行，可随时用快捷键取色/截图")
        form.addRow(self.cb_stay_tray)

        self.cb_clipboard = QCheckBox("取色后自动复制 HEX 到剪贴板")
        form.addRow(self.cb_clipboard)

        self.cb_magnifier = QCheckBox("吸管时显示跟随鼠标的信息卡与放大镜")
        form.addRow(self.cb_magnifier)

        self.cb_hide_window = QCheckBox("取色时关闭主窗口（取色后自动恢复）")
        form.addRow(self.cb_hide_window)

        self.cb_screenshot = QCheckBox("启用屏幕截图功能")
        form.addRow(self.cb_screenshot)

        self.cb_hide_capture = QCheckBox("截图时关闭主窗口（截图后自动恢复）")
        form.addRow(self.cb_hide_capture)

        self.edit_save_dir = QLineEdit()
        self.edit_save_dir.setPlaceholderText(SHOT_FOLDER)
        self.edit_save_dir.setToolTip("支持 %USERPROFILE% 等环境变量")
        self.edit_save_dir.setMinimumWidth(280)
        btn_browse = QPushButton("浏览...")
        btn_browse.clicked.connect(self.browse_save_dir)
        btn_default = QPushButton("默认")
        btn_default.setToolTip("恢复为 C:\\Users\\用户名\\Pictures\\ALS_PIC")
        btn_default.clicked.connect(self.reset_save_dir)
        dir_row = QHBoxLayout()
        dir_row.addWidget(QLabel("截图保存路径："))
        dir_row.addWidget(self.edit_save_dir, 1)
        dir_row.addWidget(btn_browse)
        dir_row.addWidget(btn_default)
        form.addRow(dir_row)

        self.edit_hotkey = QKeySequenceEdit()
        self.edit_hotkey.setToolTip("点击后按下想要的快捷键组合，例如 Alt+C")
        form.addRow("取色快捷键：", self.edit_hotkey)

        self.edit_shotkey = QKeySequenceEdit()
        self.edit_shotkey.setToolTip("点击后按下想要的快捷键组合，例如 Alt+Z")
        form.addRow("截图快捷键：", self.edit_shotkey)

        line_quick = QFrame()
        line_quick.setFrameShape(QFrame.HLine)
        line_quick.setStyleSheet("color:#DDD;")
        form.addRow(line_quick)

        self.cb_quickshot = QCheckBox("启用急速全屏截图（类似 Steam F12，一键截图并自动保存）")
        self.cb_quickshot.setToolTip("按下快捷键立即截取整个屏幕并保存，游戏等紧急场景适用")
        form.addRow(self.cb_quickshot)

        self.edit_quickkey = QKeySequenceEdit()
        self.edit_quickkey.setToolTip("点击后按下想要的快捷键组合，例如 F12")
        form.addRow("急速截图快捷键：", self.edit_quickkey)

        self.cb_shutter_sound = QCheckBox("急速截图后播放“叮”提示音")
        form.addRow(self.cb_shutter_sound)

        self.spin_default = QSpinBox()
        self.spin_default.setRange(1, 30)
        form.addRow("默认取样范围 (px)：", self.spin_default)

        self.combo_rows = QComboBox()
        self.combo_rows.addItems(["2 行（12 个）", "3 行（18 个）", "4 行（24 个）"])
        form.addRow("色卡行数（每行固定 6 个）：", self.combo_rows)

        self.cb_lock = QCheckBox("锁定色卡（只增不减，不自动覆盖旧颜色）")
        form.addRow(self.cb_lock)

        hint = QLabel("提示：勾选“驻留后台”后，点 X 只是隐藏到通知区域，程序继续运行；\n"
                      "右键通知区域图标可退出，双击图标可恢复窗口。\n"
                      "删除颜色：把色块拖到右上角垃圾桶；截图确认后自动保存并复制到剪贴板。")
        hint.setFont(QFont("Microsoft YaHei", 8))
        hint.setStyleSheet("color:#888;")
        hint.setWordWrap(True)
        form.addRow(hint)

        root.addLayout(form)
        root.addStretch()

        btns = QHBoxLayout()
        btns.addStretch()
        save = QPushButton("保存")
        save.clicked.connect(self.accept)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        btns.addWidget(save)
        btns.addWidget(cancel)
        root.addLayout(btns)

    def browse_save_dir(self):
        start = self.edit_save_dir.text().strip() or SHOT_FOLDER
        folder = QFileDialog.getExistingDirectory(self, "选择截图保存文件夹", start)
        if folder:
            self.edit_save_dir.setText(folder)

    def reset_save_dir(self):
        self.edit_save_dir.setText(SHOT_FOLDER)

    def load(self):
        s = self.settings
        self.cb_top.setChecked(s.value("alwaysOnTop", False, type=bool))
        self.cb_autostart.setChecked(is_autostart_enabled())
        self.cb_stay_tray.setChecked(s.value("stayInTray", True, type=bool))
        self.cb_clipboard.setChecked(s.value("autoCopy", True, type=bool))
        self.cb_magnifier.setChecked(s.value("magnifier", True, type=bool))
        self.cb_hide_window.setChecked(s.value("hideOnPick", True, type=bool))
        self.cb_screenshot.setChecked(s.value("screenshotEnabled", True, type=bool))
        self.cb_hide_capture.setChecked(s.value("hideOnCapture", True, type=bool))
        self.edit_save_dir.setText(resolve_shot_folder(s))
        self.edit_hotkey.setKeySequence(QKeySequence(s.value("hotkey", "Alt+C", type=str)))
        self.edit_shotkey.setKeySequence(QKeySequence(s.value("shotHotkey", DEFAULT_SHOT_HOTKEY, type=str)))
        self.cb_quickshot.setChecked(s.value("quickShotEnabled", True, type=bool))
        self.edit_quickkey.setKeySequence(
            QKeySequence(s.value("quickShotHotkey", DEFAULT_QUICK_SHOT_HOTKEY, type=str))
        )
        self.cb_shutter_sound.setChecked(s.value("shutterSound", True, type=bool))
        self.spin_default.setValue(s.value("defaultSize", 1, type=int))
        rows = clamp(s.value("swatchRows", 2, type=int), 2, 4)
        self.combo_rows.setCurrentIndex(rows - 2)
        self.cb_lock.setChecked(s.value("lockSwatches", False, type=bool))

    def accept(self):
        s = self.settings
        s.setValue("alwaysOnTop", self.cb_top.isChecked())
        s.setValue("stayInTray", self.cb_stay_tray.isChecked())
        ok, err = set_autostart(self.cb_autostart.isChecked())
        if not ok:
            QMessageBox.warning(
                self, "开机自启设置失败",
                "无法修改开机自启（可能需要管理员权限）：\n{}".format(err)
            )
        s.setValue("autoCopy", self.cb_clipboard.isChecked())
        s.setValue("magnifier", self.cb_magnifier.isChecked())
        s.setValue("hideOnPick", self.cb_hide_window.isChecked())
        s.setValue("screenshotEnabled", self.cb_screenshot.isChecked())
        s.setValue("hideOnCapture", self.cb_hide_capture.isChecked())
        folder = self.edit_save_dir.text().strip() or SHOT_FOLDER
        folder = os.path.expandvars(os.path.expanduser(folder))
        try:
            os.makedirs(folder, exist_ok=True)
        except Exception as exc:
            QMessageBox.warning(
                self, "路径无效",
                "无法创建截图保存文件夹：\n{}\n{}".format(folder, exc)
            )
            return
        s.setValue("captureSaveDir", folder)
        seq = self.edit_hotkey.keySequence().toString()
        s.setValue("hotkey", seq if seq else "Alt+C")
        shot_seq = self.edit_shotkey.keySequence().toString()
        s.setValue("shotHotkey", shot_seq if shot_seq else DEFAULT_SHOT_HOTKEY)
        s.setValue("quickShotEnabled", self.cb_quickshot.isChecked())
        quick_seq = self.edit_quickkey.keySequence().toString()
        s.setValue("quickShotHotkey", quick_seq if quick_seq else DEFAULT_QUICK_SHOT_HOTKEY)
        s.setValue("shutterSound", self.cb_shutter_sound.isChecked())
        s.setValue("defaultSize", self.spin_default.value())
        s.setValue("swatchRows", self.combo_rows.currentIndex() + 2)
        s.setValue("lockSwatches", self.cb_lock.isChecked())
        super().accept()


# ============================================================
# 可拖拽的色卡按钮
# ============================================================

class SwatchButton(QPushButton):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.color = None
        self._press_pos = None
        self.setFixedSize(SWATCH_PX, SWATCH_PX)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)

    def mousePressEvent(self, e):
        self._press_pos = e.pos()
        super().mousePressEvent(e)
        e.accept()

    def mouseMoveEvent(self, e):
        if (self._press_pos is not None and self.color is not None
                and (e.pos() - self._press_pos).manhattanLength() >= QApplication.startDragDistance()):
            self._press_pos = None
            drag = QDrag(self)
            mime = QMimeData()
            mime.setData(MIME_COLOR, repr(self.color).encode("utf-8"))
            mime.setText(rgb_to_hex(*self.color))
            drag.setMimeData(mime)
            pix = QPixmap(SWATCH_PX, SWATCH_PX)
            pix.fill(QColor(*self.color))
            drag.setPixmap(pix)
            drag.setHotSpot(QPoint(SWATCH_PX // 2, SWATCH_PX // 2))
            drag.exec_(Qt.CopyAction)
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        self._press_pos = None
        super().mouseReleaseEvent(e)


# ============================================================
# 可接收颜色拖拽的按钮（对比框 / 垃圾桶）
# ============================================================

class ColorDropButton(QPushButton):
    colorDropped = pyqtSignal(tuple)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setCursor(Qt.PointingHandCursor)

    def dragEnterEvent(self, e):
        if e.mimeData().hasFormat(MIME_COLOR):
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        if e.mimeData().hasFormat(MIME_COLOR):
            e.acceptProposedAction()
        else:
            e.ignore()

    def dropEvent(self, e):
        try:
            raw = bytes(e.mimeData().data(MIME_COLOR)).decode("utf-8")
            color = ast.literal_eval(raw)
            if isinstance(color, (tuple, list)) and len(color) == 3:
                self.colorDropped.emit(tuple(int(c) for c in color))
                e.acceptProposedAction()
                return
        except Exception:
            pass
        e.ignore()


# ============================================================
# 主窗口
# ============================================================

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon(resource_path("logo.png")))
        self.settings = QSettings("ALIAOSHA", "ColorPicker")
        self.current_color = (255, 255, 255)
        self.sample_size = self.settings.value("defaultSize", 1, type=int)
        self.swatch_rows = clamp(self.settings.value("swatchRows", 2, type=int), 2, 4)
        self.swatch_count = self.swatch_rows * SWATCH_COLS
        self.swatches = self._load_swatches()
        self.lock_swatches = self.settings.value("lockSwatches", False, type=bool)
        self.color_a = (255, 255, 255)
        self.color_b = (255, 0, 0)
        self.overlay = None
        self.shot_overlay = None
        self.shot_editor = None
        self._capture_hidden = False
        self._capture_starting = False
        # 设置/关于窗口改为非模态，保存引用以便截图/取色时临时隐藏、结束后恢复
        self.settings_dialog = None
        self.about_dialog = None
        self._hidden_dialogs = []
        self.last_deleted = None
        self._migrate_shot_hotkey()
        self.hotkeys = HotkeyManager(self)
        self.hotkeys.hotkeyTriggered.connect(self.on_global_hotkey)
        self.hotkeys.hotkeyStatusChanged.connect(self.on_hotkey_status)
        self._hotkey_conflict = False
        self.statusbar_ready = False
        self._tray_tip_shown = False
        # 急速截图气泡防抖：连按时只保留最后一条，停手 1 秒后才弹出，
        # 避免系统托盘把一串通知排队堆在右下角。
        self._quick_notify_timer = QTimer(self)
        self._quick_notify_timer.setSingleShot(True)
        self._quick_notify_timer.timeout.connect(self._flush_quick_notify)
        self._pending_notify = None

        self.init_ui()
        self.init_single_instance()
        self.init_tray()
        self.apply_settings()
        self.apply_hotkey()
        self.set_current_color(self.current_color)
        self.rebuild_swatches()
        self.update_comparison()
        self.setStatusBar(QStatusBar(self))
        self.statusbar_ready = True
        self.statusBar().showMessage(
            "「吸取屏幕颜色」取色；Alt+Z 截图选区（可标注）；色卡可拖到对比区，拖到垃圾桶可删除"
        )
        if self._hotkey_conflict:
            self.statusBar().showMessage(
                "快捷键被其他软件占用，暂时只在本窗口有效；可在设置里更换", 6000
            )

    def init_ui(self):
        # 顶部菜单：关于 / 设置（仅此一处，无工具栏重复项）
        menubar = self.menuBar()
        act_settings = QAction("设置", self)
        act_settings.triggered.connect(self.show_settings)
        act_about = QAction("关于", self)
        act_about.triggered.connect(self.show_about)
        menubar.addAction(act_settings)
        menubar.addAction(act_about)

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(12, 10, 12, 12)
        root.setSpacing(8)

        # ---- 区域 1 ----
        g1 = QGroupBox("① 取色设置")
        g1l = QVBoxLayout(g1)
        g1l.setSpacing(7)

        self.btn_pick = QPushButton("◉  吸取屏幕颜色")
        self.btn_pick.setFixedHeight(38)
        self.btn_pick.setFont(QFont("Microsoft YaHei", 11, QFont.Bold))
        self.btn_pick.setStyleSheet(
            "QPushButton{background:#7B3FC6;color:white;border-radius:6px;}"
            "QPushButton:hover{background:#6A34AE;}"
            "QPushButton:pressed{background:#582A92;}"
        )
        self.btn_pick.clicked.connect(self.start_picking)
        g1l.addWidget(self.btn_pick)

        row = QHBoxLayout()
        row.addWidget(QLabel("取样范围："))
        for label, val in [("1×1", 1), ("3×3", 3), ("10×10", 10)]:
            b = QPushButton(label)
            b.setFixedWidth(58)
            b.clicked.connect(lambda _, v=val: self.set_sample_size(v))
            row.addWidget(b)
        row.addStretch()
        g1l.addLayout(row)

        row2 = QHBoxLayout()
        row2.addWidget(QLabel("手动输入："))
        self.spin_size = QSpinBox()
        self.spin_size.setRange(1, 50)
        self.spin_size.setFixedWidth(76)
        self.spin_size.valueChanged.connect(self.on_size_changed)
        row2.addWidget(self.spin_size)
        row2.addWidget(QLabel("滑动调节："))
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(1, 30)
        self.slider.valueChanged.connect(self.on_size_changed)
        row2.addWidget(self.slider, 1)
        g1l.addLayout(row2)
        root.addWidget(g1)

        # ---- 区域 2 ----
        g2 = QGroupBox("② 当前颜色")
        g2l = QHBoxLayout(g2)
        g2l.setSpacing(14)

        self.color_square = QLabel()
        self.color_square.setFixedSize(100, 100)
        g2l.addWidget(self.color_square)

        info = QVBoxLayout()
        info.setSpacing(3)
        self.lbl_rgb = QLabel()
        self.lbl_hsl = QLabel()
        self.lbl_hex = QLabel()
        self.lbl_rgb.setFont(QFont("Consolas", 11))
        self.lbl_hsl.setFont(QFont("Consolas", 11))
        self.lbl_hex.setFont(QFont("Consolas", 12, QFont.Bold))

        info.addWidget(QLabel("RGB 值："))
        info.addWidget(self.lbl_rgb)
        info.addWidget(QLabel("HSL 值："))
        info.addWidget(self.lbl_hsl)

        hexrow = QHBoxLayout()
        hexrow.setSpacing(8)
        hexrow.addWidget(self.lbl_hex)
        self.btn_copy_hex = QPushButton("复制")
        self.btn_copy_hex.setFixedSize(52, 24)
        self.btn_copy_hex.setFont(QFont("Microsoft YaHei", 9))
        self.btn_copy_hex.clicked.connect(self.copy_hex)
        hexrow.addWidget(self.btn_copy_hex)
        hexrow.addStretch()
        info.addLayout(hexrow)
        g2l.addLayout(info, 1)
        root.addWidget(g2)

        # ---- 区域 3 ----
        g3 = QGroupBox("③ 色卡")
        g3l = QVBoxLayout(g3)
        g3l.setSpacing(6)

        hdr = QHBoxLayout()
        self.lbl_swatch_title = QLabel("最近 12 个，最新在前")
        self.lbl_swatch_title.setFont(QFont("Microsoft YaHei", 9))
        hdr.addWidget(self.lbl_swatch_title)
        hdr.addStretch()
        trash_hint = QLabel("色块拖入垃圾桶删除")
        trash_hint.setFont(QFont("Microsoft YaHei", 8))
        trash_hint.setStyleSheet("color:#888;")
        hdr.addWidget(trash_hint)
        self.btn_trash = ColorDropButton()
        self.btn_trash.setText("🗑")
        self.btn_trash.setFixedSize(42, 34)
        self.btn_trash.setFont(QFont("Segoe UI Emoji", 17))
        self.btn_trash.setToolTip("把色块拖到这里删除；垃圾桶会变成最后删除的颜色")
        self.btn_trash.colorDropped.connect(self.on_trash_drop)
        hdr.addWidget(self.btn_trash)
        g3l.addLayout(hdr)

        self.swatch_grid = QGridLayout()
        self.swatch_grid.setSpacing(8)
        self.swatch_grid.setAlignment(Qt.AlignCenter)
        g3l.addLayout(self.swatch_grid)
        root.addWidget(g3)

        # ---- 区域 4 ----
        g4 = QGroupBox("④ 颜色对比（色卡拖到框内，左 → 右如何调整）")
        g4l = QVBoxLayout(g4)
        g4l.setSpacing(8)

        row3 = QHBoxLayout()
        row3.setAlignment(Qt.AlignCenter)
        row3.setSpacing(24)

        self.btn_color_a = ColorDropButton()
        self.btn_color_a.setFixedSize(64, 64)
        self.btn_color_a.colorDropped.connect(lambda c: self.set_compare_color("a", c))
        self.btn_color_a.clicked.connect(self.choose_color_a)

        self.btn_color_b = ColorDropButton()
        self.btn_color_b.setFixedSize(64, 64)
        self.btn_color_b.colorDropped.connect(lambda c: self.set_compare_color("b", c))
        self.btn_color_b.clicked.connect(self.choose_color_b)

        arrow = QLabel("→")
        arrow.setFont(QFont("Arial", 22, QFont.Bold))
        arrow.setStyleSheet("color:#7B3FC6;")
        arrow.setToolTip("从左边颜色调整为右边颜色")
        row3.addWidget(self.btn_color_a)
        row3.addWidget(arrow)
        row3.addWidget(self.btn_color_b)
        g4l.addLayout(row3)

        self.lbl_diff_rgb = QLabel()
        self.lbl_diff_hsl = QLabel()
        for lbl in (self.lbl_diff_rgb, self.lbl_diff_hsl):
            lbl.setFont(QFont("Consolas", 11))
            lbl.setAlignment(Qt.AlignCenter)
        g4l.addWidget(self.lbl_diff_rgb)
        g4l.addWidget(self.lbl_diff_hsl)
        root.addWidget(g4)

        self._resize_for_swatches()

    def _resize_for_swatches(self):
        self.setFixedSize(560, 620 + self.swatch_rows * 68)

    def set_sample_size(self, value):
        self.spin_size.setValue(value)
        self.slider.setValue(value)

    def on_size_changed(self, value):
        self.sample_size = value
        for widget in (self.spin_size, self.slider):
            if widget.value() != value:
                widget.blockSignals(True)
                widget.setValue(value)
                widget.blockSignals(False)

    def _hide_aux_windows(self, hide):
        """按设置决定截图/取色时是否隐藏设置、关于窗口。

        hide=True（勾选了「关闭主窗口」）时一起隐藏，结束后恢复；
        hide=False（未勾选）时保持显示，方便直接截图这两个窗口本身。
        """
        self._hidden_dialogs = []
        if not hide:
            return
        for dlg in (self.settings_dialog, self.about_dialog):
            if dlg is not None and dlg.isVisible():
                dlg.hide()
                self._hidden_dialogs.append(dlg)

    def _restore_aux_windows(self):
        """截图/取色结束后恢复之前临时隐藏的设置、关于窗口。"""
        for dlg in getattr(self, "_hidden_dialogs", []):
            dlg.show()
            dlg.raise_()
        self._hidden_dialogs = []

    def start_capture(self):
        """按截图快捷键进入全屏选区；按设置决定是否隐藏主窗口。"""
        if not self.settings.value("screenshotEnabled", True, type=bool):
            return
        if self.shot_overlay is not None or self.shot_editor is not None:
            return
        if self._capture_starting:
            return
        self._capture_starting = True
        self._hide_aux_windows(
            self.settings.value("hideOnCapture", True, type=bool)
        )
        # 记录截图开始时窗口是否真的可见；只有"本来可见、且设置要求隐藏"，
        # 才在结束后恢复显示。若窗口已驻留托盘（隐藏），截图后继续保持隐藏，
        # 不会误把托盘状态的主窗口打开。
        self._capture_hidden = (
            self.isVisible()
            and self.settings.value("hideOnCapture", True, type=bool)
        )
        if self._capture_hidden:
            self.hide()
        self.statusBar().showMessage(
            "截图选区中：拖拽框选，八个绿点可调整，右键/Esc 取消"
        )
        QTimer.singleShot(220 if self._capture_hidden else 40, self._begin_selection)

    def _restore_after_capture(self):
        """截图结束/失败时恢复主窗口（仅当截图开始时隐藏过它）。"""
        if getattr(self, "_capture_hidden", False):
            self.show()
        self._capture_hidden = False
        self._restore_aux_windows()

    def _begin_selection(self):
        self._capture_starting = False
        try:
            self.shot_overlay = CaptureOverlay()
            self.shot_overlay.regionSelected.connect(self.on_region_selected)
            self.shot_overlay.captureCancelled.connect(self.on_capture_cancelled)
        except Exception as exc:
            self.shot_overlay = None
            self._restore_after_capture()
            QMessageBox.warning(self, "截图失败", "无法启动选区：{}".format(exc))

    def on_region_selected(self, pixmap, rect):
        old = self.shot_overlay
        try:
            self.shot_editor = CaptureEditor(
                old.bg, rect, resolve_shot_folder(self.settings)
            )
            self.shot_editor.captureSaved.connect(self.on_capture_saved)
            self.shot_editor.captureCancelled.connect(self.on_capture_cancelled)
            force_foreground(self.shot_editor)
        except Exception as exc:
            self.shot_editor = None
            self._restore_after_capture()
            QMessageBox.warning(self, "截图失败", "无法打开标注窗口：{}".format(exc))
            return
        finally:
            self.shot_overlay = None
        self.statusBar().showMessage(
            "标注中：矩形/圆形/箭头/绘画/马赛克/文字；Esc 退出，Ctrl+Z 撤销，✓ 保存并复制"
        )

    def on_capture_cancelled(self):
        self.shot_overlay = None
        self.shot_editor = None
        self._capture_starting = False
        self._restore_after_capture()
        self.statusBar().showMessage("已取消截图", 3000)

    def on_capture_saved(self, path):
        self.shot_editor = None
        self._capture_starting = False
        self._restore_after_capture()
        self.statusBar().showMessage("截图已保存：" + path + "（已复制到剪贴板）", 8000)

    def quick_fullscreen_shot(self):
        """急速全屏截图：按下即抓取整屏保存，无需框选/标注（类似 Steam F12）。"""
        if not self.settings.value("quickShotEnabled", True, type=bool):
            return
        # 按下即响：先播提示音再抓屏写盘，让使用者立刻知道截图已经开始。
        if self.settings.value("shutterSound", True, type=bool):
            play_shutter_sound()
        pixmap = grab_fullscreen_pixmap()
        if pixmap.isNull():
            self._notify_quick_shot("急速截图失败：无法抓取屏幕", False)
            return
        try:
            path = save_shot(pixmap, resolve_shot_folder(self.settings))
        except Exception as exc:
            self._notify_quick_shot("急速截图保存失败：{}".format(exc), False)
            return
        self._notify_quick_shot("急速截图已保存：" + path, True)

    def _notify_quick_shot(self, message, ok):
        """急速截图结果提示：气泡防抖 + 状态栏即时显示。

        连按时不逐条弹气泡（系统托盘会把它们排队堆在右下角），
        只记录最后一条；停手 1 秒后才弹出这一个汇总气泡。
        状态栏保持即时更新，被新消息覆盖，不会堆积。
        """
        self._pending_notify = (message, ok)
        self._quick_notify_timer.start(1000)  # 每次触发都重新计时，实现防抖
        if getattr(self, "statusbar_ready", False):
            self.statusBar().showMessage(message, 5000)

    def _flush_quick_notify(self):
        """防抖结束：弹出最后一条急速截图结果气泡。"""
        pending = getattr(self, "_pending_notify", None)
        if not pending:
            return
        self._pending_notify = None
        message, ok = pending
        if getattr(self, "tray", None) is not None:
            self.tray.showMessage(
                APP_NAME, message,
                QSystemTrayIcon.Information if ok else QSystemTrayIcon.Warning,
                3000,
            )

    def start_picking(self):
        if self.overlay is not None:
            return
        self._hide_aux_windows(
            self.settings.value("hideOnPick", True, type=bool)
        )
        show_mag = self.settings.value("magnifier", True, type=bool)
        self.overlay = PickerOverlay(self.sample_size, show_mag)
        self.overlay.colorPicked.connect(self.on_color_picked)
        self.overlay.pickingCancelled.connect(self.on_picking_cancelled)
        self.overlay.sampleSizeChanged.connect(self.set_sample_size)
        # 按设置决定是否关闭（隐藏）主窗口，取色结束后自动恢复
        if self.settings.value("hideOnPick", True, type=bool):
            self.hide()
        self.statusBar().showMessage(
            "取色中：滚轮调节取样范围，左键确认，右键/Esc 取消，Ctrl+C 复制色值"
        )

    def on_color_picked(self, color):
        self.set_current_color(color)
        self.add_swatch(color)
        if self.settings.value("autoCopy", True, type=bool):
            QApplication.clipboard().setText(rgb_to_hex(*color))
        self.overlay = None
        self.showNormal()
        self.activateWindow()
        self._restore_aux_windows()
        self.statusBar().showMessage("已取色 " + rgb_to_hex(*color) + "（已复制 HEX）")

    def on_picking_cancelled(self):
        self.overlay = None
        self.showNormal()
        self.activateWindow()
        self._restore_aux_windows()
        self.statusBar().showMessage("已取消取色")

    def set_current_color(self, color):
        self.current_color = color
        r, g, b = color
        h, s, l = rgb_to_hsl(r, g, b)
        self.color_square.setStyleSheet(
            "background-color: rgb({}, {}, {}); border: 2px solid #BBB; border-radius: 6px;".format(r, g, b)
        )
        self.lbl_rgb.setText("红R: {:>3}   绿G: {:>3}   蓝B: {:>3}".format(r, g, b))
        self.lbl_hsl.setText("色相H: {:>3}°  饱和S: {:>3}%  亮度L: {:>3}%".format(h, s, l))
        self.lbl_hex.setText(rgb_to_hex(r, g, b))

    def copy_hex(self):
        QApplication.clipboard().setText(rgb_to_hex(*self.current_color))
        self.statusBar().showMessage("已复制 " + rgb_to_hex(*self.current_color))

    def _load_swatches(self):
        """启动时读取上次关闭时保存的色卡，最新在前。"""
        raw = self.settings.value("swatchColors", "", type=str)
        colors = []
        for token in raw.split(","):
            token = token.strip().lstrip("#")
            if len(token) != 6:
                continue
            try:
                color = (int(token[0:2], 16), int(token[2:4], 16), int(token[4:6], 16))
            except ValueError:
                continue
            if color not in colors:
                colors.append(color)
        return colors[:self.swatch_count]

    def _save_swatches(self):
        """每次色卡变化后写入设置，关闭软件再打开仍能恢复。"""
        self.settings.setValue(
            "swatchColors",
            ",".join(rgb_to_hex(*c) for c in self.swatches[:self.swatch_count]),
        )

    def rebuild_swatches(self):
        while self.swatch_grid.count():
            item = self.swatch_grid.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
        self.swatch_buttons = []
        for i in range(self.swatch_count):
            b = SwatchButton()
            b.clicked.connect(lambda _, idx=i: self.on_swatch_clicked(idx))
            self.swatch_buttons.append(b)
            self.swatch_grid.addWidget(b, i // SWATCH_COLS, i % SWATCH_COLS, Qt.AlignCenter)
        self.lbl_swatch_title.setText(
            "最近 {} 个（{} 行 × 6），最新在前{}".format(
                self.swatch_count, self.swatch_rows,
                "（已锁定）" if self.lock_swatches else ""
            )
        )
        self.update_swatches()

    def add_swatch(self, color):
        if self.lock_swatches:
            if color not in self.swatches and len(self.swatches) < self.swatch_count:
                self.swatches.insert(0, color)
        else:
            if color in self.swatches:
                self.swatches.remove(color)
            self.swatches.insert(0, color)
            self.swatches = self.swatches[:self.swatch_count]
        self.update_swatches()
        self._save_swatches()

    def update_swatches(self):
        for i, btn in enumerate(self.swatch_buttons):
            if i < len(self.swatches):
                r, g, b = self.swatches[i]
                btn.color = (r, g, b)
                btn.setStyleSheet(
                    "background-color: rgb({}, {}, {}); border: 2px solid #999; border-radius: 4px;".format(r, g, b)
                )
                btn.setToolTip("{}  RGB({}, {}, {})\n拖到对比框或垃圾桶".format(rgb_to_hex(r, g, b), r, g, b))
            else:
                btn.color = None
                btn.setStyleSheet(
                    "background-color: #F5F5F5; border: 2px dashed #CCC; border-radius: 4px;"
                )
                btn.setToolTip("")

    def on_swatch_clicked(self, idx):
        if idx < len(self.swatches):
            self.set_current_color(self.swatches[idx])
            self.statusBar().showMessage("已选择 " + rgb_to_hex(*self.swatches[idx]))

    def on_trash_drop(self, color):
        if color in self.swatches:
            self.swatches.remove(color)
        self.last_deleted = color
        self._refresh_trash()
        self.update_swatches()
        self._save_swatches()
        self.statusBar().showMessage("已删除色块 " + rgb_to_hex(*color))

    def _refresh_trash(self):
        if self.last_deleted:
            r, g, b = self.last_deleted
            fg = text_color_for(r, g, b)
            self.btn_trash.setStyleSheet(
                "QPushButton{{background-color: rgb({}, {}, {}); color: {}; "
                "border: 2px solid #666; border-radius: 4px;}}".format(r, g, b, fg)
            )
            self.btn_trash.setToolTip("拖色块到这里删除｜最后删除 " + rgb_to_hex(r, g, b))
        else:
            self.btn_trash.setStyleSheet(
                "QPushButton{border: 2px solid #999; border-radius: 4px; background: #F5F5F5;}"
            )
            self.btn_trash.setToolTip("把色块拖到这里删除；垃圾桶会变成最后删除的颜色")

    def set_compare_color(self, which, color):
        if which == "a":
            self.color_a = color
        else:
            self.color_b = color
        self.update_comparison()
        self.statusBar().showMessage(
            "已拖入 " + rgb_to_hex(*color) + (" 到颜色 A" if which == "a" else " 到颜色 B")
        )

    def choose_color_a(self):
        c = QColorDialog.getColor(QColor(*self.color_a), self, "选择颜色 A")
        if c.isValid():
            self.color_a = (c.red(), c.green(), c.blue())
            self.update_comparison()

    def choose_color_b(self):
        c = QColorDialog.getColor(QColor(*self.color_b), self, "选择颜色 B")
        if c.isValid():
            self.color_b = (c.red(), c.green(), c.blue())
            self.update_comparison()

    def update_comparison(self):
        r1, g1, b1 = self.color_a
        r2, g2, b2 = self.color_b
        # 有方向的调整量：右边 − 左边，带正负号，表示"怎么调整变成右边的颜色"
        dr, dg, db = r2 - r1, g2 - g1, b2 - b1
        h1, s1, l1 = rgb_to_hsl(r1, g1, b1)
        h2, s2, l2 = rgb_to_hsl(r2, g2, b2)
        dh = (h2 - h1 + 180) % 360 - 180  # 色相走最短路径，带方向
        ds, dl = s2 - s1, l2 - l1

        for btn, color, border in (
            (self.btn_color_a, self.color_a, "#7B3FC6"),
            (self.btn_color_b, self.color_b, "#FF9800"),
        ):
            btn.setStyleSheet(
                "background-color: rgb({}, {}, {}); border: 3px solid {}; border-radius: 6px;".format(
                    color[0], color[1], color[2], border
                )
            )
        self.btn_color_a.setToolTip("颜色 A " + rgb_to_hex(r1, g1, b1) + "\n可点击选色，或从色卡拖入")
        self.btn_color_b.setToolTip("颜色 B " + rgb_to_hex(r2, g2, b2) + "\n可点击选色，或从色卡拖入")

        self.lbl_diff_rgb.setText("调整量 RGB：  红R {:+4d}   绿G {:+4d}   蓝B {:+4d}".format(dr, dg, db))
        self.lbl_diff_hsl.setText(
            "调整量 HSL：  色相H {:+4d}°  饱和S {:+4d}%  亮度L {:+4d}%".format(dh, ds, dl)
        )

    def show_about(self):
        # 非模态：模态窗口会拦截全屏截图/取色窗口的输入，且会吃掉 Esc
        if self.about_dialog is None:
            self.about_dialog = AboutDialog(self)
        self.about_dialog.show()
        self.about_dialog.raise_()
        self.about_dialog.activateWindow()

    def show_settings(self):
        # 非模态：模态窗口会拦截全屏截图/取色窗口的输入，且会吃掉 Esc
        if self.settings_dialog is None:
            self.settings_dialog = SettingsDialog(self.settings, self)
            self.settings_dialog.accepted.connect(self.on_settings_applied)
        else:
            # 重新打开时载入最新设置，避免显示上次未保存的旧值
            self.settings_dialog.load()
        self.settings_dialog.show()
        self.settings_dialog.raise_()
        self.settings_dialog.activateWindow()

    def on_settings_applied(self):
        """设置窗口点「保存」后应用新设置（非模态，由 accepted 信号触发）。"""
        new_rows = clamp(self.settings.value("swatchRows", 2, type=int), 2, 4)
        new_count = new_rows * SWATCH_COLS
        self.lock_swatches = self.settings.value("lockSwatches", False, type=bool)
        if new_rows != self.swatch_rows:
            self.swatch_rows = new_rows
            self.swatch_count = new_count
            if len(self.swatches) > new_count:
                self.swatches = self.swatches[:new_count]
            self._resize_for_swatches()
        self.rebuild_swatches()
        self._save_swatches()
        self.apply_settings()
        self.apply_hotkey()
        if self._hotkey_conflict:
            self.statusBar().showMessage(
                "设置已保存，但快捷键被其他软件占用，暂时只在本窗口有效", 6000
            )
        else:
            self.statusBar().showMessage("设置已保存")

    def _migrate_shot_hotkey(self):
        """旧版本遗留的截图快捷键（Alt+A / Alt+X）一次性升级为 Alt+Z。"""
        if self.settings.value("shotHotkeyMigrated", False, type=bool):
            return
        current = self.settings.value("shotHotkey", DEFAULT_SHOT_HOTKEY, type=str)
        if not current or current in ("Alt+A", "Alt+X"):
            self.settings.setValue("shotHotkey", DEFAULT_SHOT_HOTKEY)
        self.settings.setValue("shotHotkeyMigrated", True)

    def apply_hotkey(self):
        """注册/更新取色与截图快捷键：优先系统级全局热键，失败时退回窗口内快捷键。"""
        seq = QKeySequence(self.settings.value("hotkey", "Alt+C", type=str))
        if seq.isEmpty():
            seq = QKeySequence("Alt+C")
        if not hasattr(self, "shortcut_pick"):
            self.shortcut_pick = QShortcut(seq, self)
            self.shortcut_pick.activated.connect(self.start_picking)
        else:
            self.shortcut_pick.setKey(seq)
        pick_global = self.hotkeys.register(1, seq)
        # 全局热键成功时禁用窗口内快捷键，避免同一次按键触发两次
        self.shortcut_pick.setEnabled(not pick_global)

        shot_seq = QKeySequence(self.settings.value("shotHotkey", DEFAULT_SHOT_HOTKEY, type=str))
        if shot_seq.isEmpty():
            shot_seq = QKeySequence(DEFAULT_SHOT_HOTKEY)
        if not hasattr(self, "shortcut_shot"):
            self.shortcut_shot = QShortcut(shot_seq, self)
            self.shortcut_shot.activated.connect(self.start_capture)
        else:
            self.shortcut_shot.setKey(shot_seq)
        shot_enabled = self.settings.value("screenshotEnabled", True, type=bool)
        shot_global = False
        if shot_enabled:
            shot_global = self.hotkeys.register(2, shot_seq)
        else:
            self.hotkeys.disable(2)
        self.shortcut_shot.setEnabled(shot_enabled and not shot_global)

        quick_enabled = self.settings.value("quickShotEnabled", True, type=bool)
        quick_seq = QKeySequence(
            self.settings.value("quickShotHotkey", DEFAULT_QUICK_SHOT_HOTKEY, type=str)
        )
        if quick_seq.isEmpty():
            quick_seq = QKeySequence(DEFAULT_QUICK_SHOT_HOTKEY)
        if not hasattr(self, "shortcut_quick"):
            self.shortcut_quick = QShortcut(quick_seq, self)
            self.shortcut_quick.activated.connect(self.quick_fullscreen_shot)
        else:
            self.shortcut_quick.setKey(quick_seq)
        quick_global = False
        if quick_enabled:
            quick_global = self.hotkeys.register(3, quick_seq)
        else:
            self.hotkeys.disable(3)
        self.shortcut_quick.setEnabled(quick_enabled and not quick_global)

        self._hotkey_conflict = (
            (not pick_global)
            or (shot_enabled and not shot_global)
            or (quick_enabled and not quick_global)
        )
        if self._hotkey_conflict and getattr(self, "statusbar_ready", False):
            self.statusBar().showMessage(
                "快捷键被其他软件占用，暂时只在本窗口有效；可在设置里更换", 6000
            )

    @staticmethod
    def hotkey_name(hotkey_id):
        return {1: "取色", 2: "截图", 3: "急速截图"}.get(hotkey_id, "快捷键")

    def on_global_hotkey(self, hotkey_id):
        """系统级热键触发：即使焦点在其他软件也执行。"""
        if hotkey_id == 1:
            self.start_picking()
        elif hotkey_id == 2 and self.settings.value("screenshotEnabled", True, type=bool):
            self.start_capture()
        elif hotkey_id == 3 and self.settings.value("quickShotEnabled", True, type=bool):
            self.quick_fullscreen_shot()

    def on_hotkey_status(self, hotkey_id, ok):
        name = self.hotkey_name(hotkey_id)
        if ok:
            if getattr(self, "statusbar_ready", False):
                self.statusBar().showMessage(name + "快捷键已生效（后台可用）", 4000)
        else:
            # 右下角气泡提示：关键时候不让用户掉链子
            if getattr(self, "tray", None) is not None:
                self.tray.showMessage(
                    APP_NAME,
                    "{}快捷键被其他软件占用，暂不可用；稍后自动重试，或到设置里更换。".format(name),
                    QSystemTrayIcon.Warning,
                    6000,
                )
            if getattr(self, "statusbar_ready", False):
                self.statusBar().showMessage(
                    name + "快捷键被其他软件占用，稍后自动重试", 5000
                )

    def init_single_instance(self):
        """启动本地服务；再次打开程序时由新进程发消息唤醒本窗口，不再多开。"""
        self._instance_server = QLocalServer(self)
        self._instance_server.newConnection.connect(self._on_instance_connection)
        # 先直接监听：成功说明没有别的实例，也避免误删刚启动的对方服务。
        if self._instance_server.listen(SINGLE_INSTANCE_KEY):
            return
        # 监听失败：要么已有实例刚启动（竞态），要么上次异常退出留下残留。
        # 先试着连接对方；连得上说明对方活着，唤醒它并让本进程退出。
        if _try_activate_running_instance():
            self._quitting = True
            return
        # 连不上才说明是残留服务，清理后重试监听。
        QLocalServer.removeServer(SINGLE_INSTANCE_KEY)
        self._instance_server.listen(SINGLE_INSTANCE_KEY)

    def _on_instance_connection(self):
        """收到新进程的唤醒请求：恢复并显示主窗口。

        用“连接建立”本身作为唤醒信号，不再依赖数据传输——
        二次启动的进程会立刻退出，若等数据写入完成再断开，
        服务端常常还没来得及收到，唤醒就失效了。
        """
        conn = self._instance_server.nextPendingConnection()
        if conn is None:
            return
        # 先回一个确认，让新进程知道本实例已收到唤醒请求；
        # 否则新进程可能太快退出，服务端还没处理完连接。
        try:
            conn.write(b"OK")
            conn.flush()
        except Exception:
            pass
        self.restore_from_tray()

    def init_tray(self):
        """创建系统托盘图标：点 X 后驻留后台，右键菜单可退出。"""
        self.tray = QSystemTrayIcon(QIcon(resource_path("logo.png")), self)
        self.tray.setToolTip(APP_NAME + "（右键菜单可退出）")

        menu = QMenu()
        act_show = QAction("显示主窗口", self)
        act_show.triggered.connect(self.restore_from_tray)
        menu.addAction(act_show)
        menu.addSeparator()

        act_settings = QAction("设置", self)
        act_settings.triggered.connect(self.show_settings)
        menu.addAction(act_settings)

        act_about = QAction("关于", self)
        act_about.triggered.connect(self.show_about)
        menu.addAction(act_about)
        menu.addSeparator()

        act_quit = QAction("退出", self)
        act_quit.triggered.connect(self.quit_app)
        menu.addAction(act_quit)
        self.tray.setContextMenu(menu)

        self.tray.activated.connect(self.on_tray_activated)
        self.tray.show()

    def on_tray_activated(self, reason):
        """双击托盘图标恢复主窗口。"""
        if reason == QSystemTrayIcon.DoubleClick:
            self.restore_from_tray()

    def restore_from_tray(self):
        self.show()
        self.raise_()
        self.activateWindow()

    def quit_app(self):
        """真正退出程序：注销全局热键、关闭单实例服务并隐藏托盘图标。"""
        self.hotkeys.unregister_all()
        server = getattr(self, "_instance_server", None)
        if server is not None:
            server.close()
            QLocalServer.removeServer(SINGLE_INSTANCE_KEY)
        if getattr(self, "tray", None) is not None:
            self.tray.hide()
        self._quitting = True
        QApplication.instance().quit()

    def closeEvent(self, event):
        """点 X 时驻留后台（若设置开启），否则正常退出。"""
        stay = self.settings.value("stayInTray", True, type=bool)
        if stay and QSystemTrayIcon.isSystemTrayAvailable() and not getattr(self, "_quitting", False):
            event.ignore()
            self.hide()
            if getattr(self, "tray", None) is not None:
                self.tray.show()
            if not self._tray_tip_shown:
                self._tray_tip_shown = True
                if getattr(self, "tray", None) is not None:
                    self.tray.showMessage(
                        APP_NAME,
                        "程序已驻留在通知区域，可随时用 Alt+C 取色 / Alt+Z 截图；右键图标可退出。",
                        QSystemTrayIcon.Information,
                        4000,
                    )
            return
        self.hotkeys.unregister_all()
        server = getattr(self, "_instance_server", None)
        if server is not None:
            server.close()
            QLocalServer.removeServer(SINGLE_INSTANCE_KEY)
        if getattr(self, "tray", None) is not None:
            self.tray.hide()
        self._quitting = True
        super().closeEvent(event)
        # 应用设置了 setQuitOnLastWindowClosed(False)，窗口关闭不会自动结束进程；
        # 取消托盘驻留后必须显式退出，否则会留下无窗口的僵尸进程。
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def apply_settings(self):
        top = self.settings.value("alwaysOnTop", False, type=bool)
        flags = self.windowFlags()
        if top:
            flags |= Qt.WindowStaysOnTopHint
        else:
            flags &= ~Qt.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.show()


# 唤醒用的 socket 必须保持存活到进程退出；若作为局部变量，
# 函数一返回就被回收、连接提前断开，服务端会漏掉这次唤醒。
_wakeup_socket = None


def _try_activate_running_instance():
    """若已有实例在运行，连接它触发唤醒并返回 True（本进程应退出）。"""
    global _wakeup_socket
    socket = QLocalSocket()
    socket.connectToServer(SINGLE_INSTANCE_KEY)
    if not socket.waitForConnected(1000):
        return False
    # 写点数据确保服务端收到通知，同时保持引用到进程退出，
    # 避免连接提前断开导致服务端漏掉唤醒。
    try:
        socket.write(b"SHOW")
        socket.flush()
        # 等服务端回确认（它收到连接后写回 OK），确保本进程退出前
        # 服务端已经处理完唤醒请求；否则进程太快退出会漏掉唤醒。
        socket.waitForBytesWritten(1000)
        socket.waitForReadyRead(1500)
    except Exception:
        pass
    _wakeup_socket = socket
    return True


if __name__ == "__main__":
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    # 应用级图标：任务栏/最小化时使用，避免显示默认的 Python 图标
    app.setWindowIcon(QIcon(resource_path("logo.png")))
    # 主窗口隐藏到托盘后，不让 Qt 因“最后一个窗口关闭”而退出应用
    app.setQuitOnLastWindowClosed(False)
    # 单实例：已有进程在跑就只唤醒它，不再启动第二个
    if _try_activate_running_instance():
        # os._exit 立即结束进程：sys.exit 只抛异常，若 QApplication 已初始化，
        # 事件循环可能让进程残留，导致看起来仍然多开。
        os._exit(0)
    window = MainWindow()
    if getattr(window, "_quitting", False):
        # 竞态：另一个实例刚好先启动，本进程只唤醒它，不再显示窗口。
        sys.exit(0)
    window.show()
    sys.exit(app.exec_())
