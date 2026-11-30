import sys
import os
import re
import json
import time
import asyncio
import threading
import ctypes
import ctypes.wintypes as wintypes
import subprocess
from dataclasses import dataclass
from typing import Optional
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PyQt6.QtCore import (
    Qt, QRect, QRectF, QPoint, QPointF, QTimer, QThread, pyqtSignal,
    QAbstractNativeEventFilter
)
from PyQt6.QtGui import (
    QColor, QFont, QFontMetrics, QGuiApplication, QIcon,
    QImage, QPainter, QPainterPath, QPen, QPixmap, QBrush,
    QCursor, QRegion, QAction, QPolygonF
)
from PyQt6.QtWidgets import (
    QApplication, QWidget, QMainWindow, QVBoxLayout, QHBoxLayout,
    QGridLayout, QLabel, QPushButton, QCheckBox, QComboBox,
    QSlider, QSpinBox, QTabWidget, QGroupBox, QRadioButton,
    QButtonGroup, QProgressBar, QColorDialog, QSystemTrayIcon,
    QMenu, QMessageBox, QFrame, QLineEdit, QProxyStyle, QStyle,
    QScrollArea
)

# =============================================================================
# КОНСТАНТЫ И КОНФИГУРАЦИЯ
# =============================================================================

APP_VERSION = "v3.0"
APP_NAME = f"ScreenTranslator Pro {APP_VERSION}"

BASE_DIR = (
    os.path.dirname(sys.executable)
    if getattr(sys, "frozen", False)
    else os.path.dirname(os.path.abspath(__file__))
)
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
DICT_CACHE_PATH = os.path.join(BASE_DIR, "dictionary_cache.json")

DEFAULT_CONFIG = {
    "theme": "dark",                 # "dark" или "light"
    "source_lang": "auto",
    "target_lang": "ru",
    "engine_mode": "auto",           # "auto", "online", "offline"
    "ocr_mode": "auto",              # "auto" (WinOCR+RapidOCR), "winocr", "rapidocr"
    "skip_target_lang": True,        # пропускать слова, уже написанные на целевом языке
    "font_size": 12,
    "text_color": "#FFFFFF",
    "bg_color": "#000000",
    "bg_opacity": 88,                # 0..100
    "compact_by_default": False,     # автоуменьшение шрифта под ширину кнопок (3ds Max)
    "auto_refresh": False,           # стартовое значение для новых областей (не сбрасывается!)
    "refresh_interval": 3,           # 1..60 сек
    "show_region_bar": True,
    "show_progress_bar": True,
    "border_color": "#00B4FF",
    "border_opacity": 75,            # 10..100
    "mod_brush": "ctrl",             # Пословный клик / Кисть
    "mod_area": "ctrl+shift",        # Прямоугольник или Лассо
    "mod_line": "ctrl+alt",          # Целые строки / предложения
    "area_select_shape": "rect",     # "rect" или "lasso"
    "close_after_copy": False,       # False = Вариант 2 (остаётся на экране)
    "dismiss_on_click": False,       # False = не скрывать при клике мимо (только Esc / X)
    "tray_action": "region",         # "region", "fullscreen", "last_region"
    "swap_tray_buttons": False,      # False: ЛКМ=перевод, ПКМ=контекстное меню
    "hotkey_region": "Alt+Q",
    "hotkey_screen": "Alt+W",
    "hotkey_autorefresh": "Alt+A",
    "hotkey_pin": "Alt+P",
    "hotkey_toggle_hide": "Alt+H",
}

LANGUAGES = [
    ("auto", "Автоопределение", "auto", "auto"),
    ("en", "Английский (EN)", "en", "en"),
    ("zh", "Китайский (ZH)", "zh-CN", "zh"),
    ("de", "Немецкий (DE)", "de", "de"),
    ("ru", "Русский (RU)", "ru", "ru"),
    ("ja", "Японский (JA)", "ja", "ja"),
    ("ko", "Корейский (KO)", "ko", "ko"),
    ("fr", "Французский (FR)", "fr", "fr"),
    ("es", "Испанский (ES)", "es", "es"),
    ("pl", "Польский (PL)", "pl", "pl"),
    ("uk", "Украинский (UK)", "uk", "uk"),
]

OFFLINE_PACK_OPTIONS = [
    ("en", "ru", "Английский → Русский (EN → RU)"),
    ("zh", "ru", "Китайский → Русский (ZH → RU)"),
    ("de", "ru", "Немецкий → Русский (DE → RU)"),
    ("ja", "ru", "Японский → Русский (JA → RU)"),
    ("fr", "ru", "Французский → Русский (FR → RU)"),
    ("es", "ru", "Испанский → Русский (ES → RU)"),
    ("ru", "en", "Русский → Английский (RU → EN)"),
]

MODIFIER_OPTIONS = [
    ("ctrl", "Ctrl"),
    ("shift", "Shift"),
    ("alt", "Alt"),
    ("ctrl+shift", "Ctrl + Shift"),
    ("ctrl+alt", "Ctrl + Alt"),
    ("shift+alt", "Shift + Alt"),
]


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                cfg.update(data)
        except Exception:
            pass
    cfg["refresh_interval"] = max(1, min(60, int(cfg.get("refresh_interval", 3))))
    return cfg


def save_config(cfg: dict) -> None:
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


# =============================================================================
# КАСТОМНЫЙ СТИЛЬ ДЛЯ ЧЁТКИХ ГАЛОЧЕК И РАДИОКНОПОК (ДЕНЬ / НОЧЬ)
# =============================================================================

class FluentIndicatorStyle(QProxyStyle):
    def __init__(self, base_style=None):
        super().__init__(base_style)
        self.is_dark = True

    def drawPrimitive(self, element, option, painter, widget=None):
        if element == QStyle.PrimitiveElement.PE_IndicatorCheckBox:
            r = option.rect.adjusted(1, 1, -1, -1)
            size = min(r.width(), r.height(), 16)
            box = QRect(
                r.x() + (r.width() - size) // 2,
                r.y() + (r.height() - size) // 2,
                size,
                size,
            )
            checked = bool(option.state & QStyle.StateFlag.State_On)
            hover = bool(option.state & QStyle.StateFlag.State_MouseOver)

            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            if checked:
                bg = QColor("#1A8CFF") if hover else QColor("#0078D7")
                border = QColor("#58B8FF")
            else:
                bg = QColor("#12161E") if self.is_dark else QColor("#FFFFFF")
                border = QColor("#58A6FF") if hover else (
                    QColor("#8B949E") if self.is_dark else QColor("#6E7781")
                )
            painter.setBrush(bg)
            painter.setPen(QPen(border, 1.8))
            painter.drawRoundedRect(QRectF(box), 3.5, 3.5)

            if checked:
                pen = QPen(QColor("#FFFFFF"), 2.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
                painter.setPen(pen)
                x, y, w, h = box.x(), box.y(), box.width(), box.height()
                painter.drawLine(QPointF(x + w * 0.22, y + h * 0.52), QPointF(x + w * 0.44, y + h * 0.74))
                painter.drawLine(QPointF(x + w * 0.44, y + h * 0.74), QPointF(x + w * 0.78, y + h * 0.28))
            painter.restore()
            return

        if element == QStyle.PrimitiveElement.PE_IndicatorRadioButton:
            r = option.rect.adjusted(1, 1, -1, -1)
            size = min(r.width(), r.height(), 16)
            circle = QRectF(
                r.x() + (r.width() - size) / 2.0,
                r.y() + (r.height() - size) / 2.0,
                size,
                size,
            )
            checked = bool(option.state & QStyle.StateFlag.State_On)
            hover = bool(option.state & QStyle.StateFlag.State_MouseOver)

            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            bg = QColor("#12161E") if self.is_dark else QColor("#FFFFFF")
            if checked:
                border = QColor("#3AA0FF")
            else:
                border = QColor("#58A6FF") if hover else (
                    QColor("#8B949E") if self.is_dark else QColor("#6E7781")
                )
            painter.setBrush(bg)
            painter.setPen(QPen(border, 2.0))
            painter.drawEllipse(circle)

            if checked:
                dot = circle.adjusted(4.0, 4.0, -4.0, -4.0)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor("#3AA0FF") if self.is_dark else QColor("#0078D7"))
                painter.drawEllipse(dot)
            painter.restore()
            return

        super().drawPrimitive(element, option, painter, widget)


# =============================================================================
# WINDOWS API (СКВОЗНЫЕ КЛИКИ, ЗАХВАТ ЭКРАНА, ХОТКЕИ В ЛЮБОЙ РАСКЛАДКЕ)
# =============================================================================

RU_TO_EN_KEY = {
    "Й": "Q", "Ц": "W", "У": "E", "К": "R", "Е": "T", "Н": "Y", "Г": "U",
    "Ш": "I", "Щ": "O", "З": "P", "Х": "[", "Ъ": "]", "Ф": "A", "Ы": "S",
    "В": "D", "А": "F", "П": "G", "Р": "H", "О": "J", "Л": "K", "Д": "L",
    "Ж": ";", "Э": "'", "Я": "Z", "Ч": "X", "С": "C", "М": "V", "И": "B",
    "Т": "N", "Ь": "M", "Б": ",", "Ю": ".", "Ё": "`",
}

VK_TO_NAME = {
    0x20: "Space", 0x09: "Tab", 0x0D: "Enter", 0x1B: "Esc", 0x08: "Backspace",
    0x2D: "Insert", 0x2E: "Delete", 0x24: "Home", 0x23: "End",
    0x21: "PgUp", 0x22: "PgDown", 0x26: "Up", 0x28: "Down", 0x25: "Left", 0x27: "Right",
    0xC0: "`", 0xBD: "-", 0xBB: "=", 0xDB: "[", 0xDD: "]", 0xBA: ";",
    0xDE: "'", 0xBC: ",", 0xBE: ".", 0xBF: "/", 0xDC: "\\",
}
for _i in range(1, 13):
    VK_TO_NAME[0x6F + _i] = f"F{_i}"
for _c in range(ord("A"), ord("Z") + 1):
    VK_TO_NAME[_c] = chr(_c)
for _d in range(ord("0"), ord("9") + 1):
    VK_TO_NAME[_d] = chr(_d)


class WinAPI:
    GWL_EXSTYLE = -20
    WS_EX_TRANSPARENT = 0x00000020
    WS_EX_LAYERED = 0x00080000
    WDA_NONE = 0x00000000
    WDA_EXCLUDEFROMCAPTURE = 0x00000011

    WM_HOTKEY = 0x0312
    MOD_ALT = 0x0001
    MOD_CONTROL = 0x0002
    MOD_SHIFT = 0x0004
    MOD_WIN = 0x0008
    MOD_NOREPEAT = 0x4000

    VK_LBUTTON = 0x01
    VK_RBUTTON = 0x02
    VK_MBUTTON = 0x04
    VK_SHIFT = 0x10
    VK_CONTROL = 0x11
    VK_MENU = 0x12
    VK_ESCAPE = 0x1B
    VK_C = 0x43

    _user32 = ctypes.windll.user32
    _user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.GetWindowLongW.restype = wintypes.LONG
    _user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.LONG]
    _user32.SetWindowLongW.restype = wintypes.LONG
    _user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
    _user32.SetWindowDisplayAffinity.restype = wintypes.BOOL
    _user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    _user32.GetAsyncKeyState.restype = ctypes.c_short
    _user32.RegisterHotKey.argtypes = [
        wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT
    ]
    _user32.RegisterHotKey.restype = wintypes.BOOL
    _user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.UnregisterHotKey.restype = wintypes.BOOL

    @classmethod
    def set_click_through(cls, hwnd: int, enabled: bool) -> None:
        if not hwnd:
            return
        style = cls._user32.GetWindowLongW(hwnd, cls.GWL_EXSTYLE)
        if enabled:
            new_style = style | cls.WS_EX_LAYERED | cls.WS_EX_TRANSPARENT
        else:
            new_style = (style | cls.WS_EX_LAYERED) & (~cls.WS_EX_TRANSPARENT)
        if new_style != style:
            cls._user32.SetWindowLongW(hwnd, cls.GWL_EXSTYLE, new_style)

    @classmethod
    def set_exclude_from_capture(cls, hwnd: int, exclude: bool) -> bool:
        if not hwnd:
            return False
        try:
            flag = cls.WDA_EXCLUDEFROMCAPTURE if exclude else cls.WDA_NONE
            return bool(cls._user32.SetWindowDisplayAffinity(hwnd, flag))
        except Exception:
            return False

    @classmethod
    def is_key_down(cls, vk: int) -> bool:
        return bool(cls._user32.GetAsyncKeyState(vk) & 0x8000)

    @classmethod
    def check_modifier_combo(cls, combo: str) -> bool:
        parts = [p.strip().lower() for p in combo.split("+") if p.strip()]
        if not parts:
            return False
        for p in parts:
            if p == "ctrl" and not cls.is_key_down(cls.VK_CONTROL):
                return False
            elif p == "shift" and not cls.is_key_down(cls.VK_SHIFT):
                return False
            elif p == "alt" and not cls.is_key_down(cls.VK_MENU):
                return False
        return True

    @classmethod
    def parse_hotkey(cls, seq: str) -> Optional[tuple[int, int]]:
        if not seq:
            return None
        parts = [p.strip() for p in seq.split("+") if p.strip()]
        if not parts:
            return None
        mods = cls.MOD_NOREPEAT
        key_part = parts[-1].upper()
        if key_part in RU_TO_EN_KEY:
            key_part = RU_TO_EN_KEY[key_part]

        for mod in parts[:-1]:
            m = mod.upper()
            if m in ("CTRL", "CONTROL"):
                mods |= cls.MOD_CONTROL
            elif m == "ALT":
                mods |= cls.MOD_ALT
            elif m == "SHIFT":
                mods |= cls.MOD_SHIFT
            elif m in ("META", "WIN"):
                mods |= cls.MOD_WIN

        name_to_vk = {v.upper(): k for k, v in VK_TO_NAME.items()}
        name_to_vk["RETURN"] = 0x0D
        name_to_vk["ESCAPE"] = 0x1B
        name_to_vk["INS"] = 0x2D
        name_to_vk["DEL"] = 0x2E
        name_to_vk["~"] = 0xC0

        vk = name_to_vk.get(key_part)
        if vk is None:
            return None
        return mods, vk

    @classmethod
    def register_hotkey(cls, hotkey_id: int, seq: str) -> bool:
        parsed = cls.parse_hotkey(seq)
        if not parsed:
            return False
        mods, vk = parsed
        return bool(cls._user32.RegisterHotKey(None, hotkey_id, mods, vk))

    @classmethod
    def unregister_hotkey(cls, hotkey_id: int) -> None:
        try:
            cls._user32.UnregisterHotKey(None, hotkey_id)
        except Exception:
            pass


class NativeHotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, callback):
        super().__init__()
        self._callback = callback

    def nativeEventFilter(self, eventType, message):
        try:
            if eventType in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == WinAPI.WM_HOTKEY:
                    self._callback(int(msg.wParam))
                    return True, 0
        except Exception:
            pass
        return False, 0


class HotkeyEdit(QLineEdit):
    """Поле ввода хоткеев, работающее по физическим VK-кодам (в любой раскладке RU/EN/DE)."""

    def __init__(self, initial: str = ""):
        super().__init__(initial)
        self.setReadOnly(True)
        self.setPlaceholderText("Нажми комбинацию клавиш...")
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete):
            self.setText("")
            return
        vk = int(event.nativeVirtualKey())
        # Игнорируем одиночные модификаторы
        if vk in (0x10, 0x11, 0x12, 0x5B, 0x5C, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0):
            return
        key_name = VK_TO_NAME.get(vk)
        if not key_name:
            return
        mods = event.modifiers()
        parts = []
        if mods & Qt.KeyboardModifier.ControlModifier:
            parts.append("Ctrl")
        if mods & Qt.KeyboardModifier.AltModifier:
            parts.append("Alt")
        if mods & Qt.KeyboardModifier.ShiftModifier:
            parts.append("Shift")
        if not parts and not key_name.startswith("F"):
            # Защита от случайного назначения одиночной буквы без модификатора
            return
        parts.append(key_name)
        self.setText("+".join(parts))


# =============================================================================
# ЗАХВАТ ЭКРАНА И ОПРЕДЕЛЕНИЕ ЯЗЫКА
# =============================================================================

def get_virtual_geometry() -> QRect:
    rect = QRect()
    for scr in QGuiApplication.screens():
        rect = rect.united(scr.geometry())
    return rect


def capture_virtual_rect(rect: QRect) -> tuple[np.ndarray, float]:
    screens = QGuiApplication.screens()
    max_dpr = 1.0
    for scr in screens:
        if scr.geometry().intersects(rect):
            max_dpr = max(max_dpr, float(scr.devicePixelRatio()))

    phys_w = max(1, int(round(rect.width() * max_dpr)))
    phys_h = max(1, int(round(rect.height() * max_dpr)))

    canvas = QImage(phys_w, phys_h, QImage.Format.Format_RGB888)
    canvas.fill(QColor(0, 0, 0))
    canvas.setDevicePixelRatio(max_dpr)

    painter = QPainter(canvas)
    for scr in screens:
        inter = rect.intersected(scr.geometry())
        if inter.isEmpty():
            continue
        local_x = inter.x() - scr.geometry().x()
        local_y = inter.y() - scr.geometry().y()
        pm = scr.grabWindow(0, local_x, local_y, inter.width(), inter.height())
        tx = inter.x() - rect.x()
        ty = inter.y() - rect.y()
        painter.drawPixmap(QRect(tx, ty, inter.width(), inter.height()), pm)
    painter.end()

    w, h = canvas.width(), canvas.height()
    bpl = canvas.bytesPerLine()
    ptr = canvas.constBits()
    ptr.setsize(h * bpl)
    arr = np.frombuffer(ptr, dtype=np.uint8).reshape((h, bpl))
    rgb = arr[:, : w * 3].reshape((h, w, 3)).copy()
    return rgb, max_dpr


def capture_virtual_pixmap(rect: QRect) -> QPixmap:
    rgb, dpr = capture_virtual_rect(rect)
    h, w, _ = rgb.shape
    img = QImage(rgb.data, w, h, w * 3, QImage.Format.Format_RGB888).copy()
    img.setDevicePixelRatio(dpr)
    return QPixmap.fromImage(img)


def images_differ(img1: Optional[np.ndarray], img2: np.ndarray, threshold: float = 1.3) -> bool:
    if img1 is None or img1.shape != img2.shape:
        return True
    step = 2 if img2.shape[0] > 300 and img2.shape[1] > 300 else 1
    diff = np.abs(
        img1[::step, ::step].astype(np.int16) - img2[::step, ::step].astype(np.int16)
    )
    return float(np.mean(diff)) >= threshold


def detect_script_lang(text: str) -> str:
    if not text:
        return "en"
    if re.search(r"[\u3040-\u30ff]", text):
        return "ja"
    if re.search(r"[\uac00-\ud7af]", text):
        return "ko"
    if re.search(r"[\u4e00-\u9fff]", text):
        return "zh"
    cyr = len(re.findall(r"[\u0400-\u04ff]", text))
    lat = len(re.findall(r"[A-Za-z]", text))
    if cyr > lat:
        if re.search(r"[іїєґІЇЄҐ]", text):
            return "uk"
        return "ru"
    if re.search(r"[äöüßÄÖÜ]", text):
        return "de"
    if re.search(r"[éèêëàâçùûôîïœ]", text, re.IGNORECASE):
        return "fr"
    if re.search(r"[ñ¡¿áíóú]", text, re.IGNORECASE):
        return "es"
    if re.search(r"[ąćęłńóśźż]", text, re.IGNORECASE):
        return "pl"
    return "en"


def is_pure_symbols_or_numbers(text: str) -> bool:
    letters = re.findall(r"[A-Za-z\u0400-\u04ff\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7afÀ-ÖØ-öø-ÿ]", text)
    return len(letters) == 0


def is_already_target_lang(text: str, target_lang: str) -> bool:
    if is_pure_symbols_or_numbers(text):
        return True
    cyr = len(re.findall(r"[\u0400-\u04ff]", text))
    lat = len(re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿ]", text))
    cjk = len(re.findall(r"[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]", text))
    total = cyr + lat + cjk
    if total == 0:
        return True
    if target_lang in ("ru", "uk"):
        return (cyr / total) >= 0.55
    if target_lang == "zh":
        return (cjk / total) >= 0.55
    if target_lang == "en":
        return detect_script_lang(text) == "en" and (lat / total) >= 0.85
    return False


def lang_code_for_google(code: str) -> str:
    for c, _, g, _ in LANGUAGES:
        if c == code:
            return g
    return code


def lang_code_for_argos(code: str) -> str:
    for c, _, _, a in LANGUAGES:
        if c == code:
            return a
    return code


# =============================================================================
# ПОСТОЯННЫЙ СЛОВАРЬ-КЭШ (dictionary_cache.json)
# =============================================================================

class DictionaryCache:
    def __init__(self, path: str):
        self.path = path
        self._lock = threading.Lock()
        self._data: dict[str, dict[str, str]] = {}
        self.load()

    def load(self):
        with self._lock:
            self._data = {}
            if os.path.exists(self.path):
                try:
                    with open(self.path, "r", encoding="utf-8") as f:
                        loaded = json.load(f)
                    if isinstance(loaded, dict):
                        self._data = loaded
                except Exception:
                    self._data = {}

    def _save_unlocked(self):
        try:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(self._data, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def get(self, text: str, src: str, tgt: str) -> Optional[str]:
        norm = text.strip()
        if not norm:
            return None
        detected = detect_script_lang(norm) if src == "auto" else src
        keys_to_check = [f"{detected}->{tgt}", f"auto->{tgt}"]
        with self._lock:
            for k in keys_to_check:
                bucket = self._data.get(k)
                if bucket and norm in bucket:
                    return bucket[norm]
        return None

    def put_many(self, pairs: list[tuple[str, str]], src: str, tgt: str):
        if not pairs:
            return
        changed = False
        with self._lock:
            for orig, tr in pairs:
                norm = orig.strip()
                tr_clean = tr.strip()
                if not norm or not tr_clean or norm == tr_clean:
                    continue
                detected = detect_script_lang(norm) if src == "auto" else src
                bucket_key = f"{detected}->{tgt}"
                bucket = self._data.setdefault(bucket_key, {})
                if bucket.get(norm) != tr_clean:
                    bucket[norm] = tr_clean
                    changed = True
            if changed:
                self._save_unlocked()

    def count(self) -> int:
        with self._lock:
            return sum(len(v) for v in self._data.values() if isinstance(v, dict))

    def clear(self):
        with self._lock:
            self._data = {}
            self._save_unlocked()


# =============================================================================
# ГИБРИДНЫЙ OCR (WINDOWS OCR + RAPIDOCR) И ПЕРЕВОДЧИК
# =============================================================================

@dataclass
class TranslatedBlock:
    region_id: int
    global_rect: QRect
    original_text: str
    translated_text: str
    compact: bool = False


@dataclass
class WordItem:
    global_idx: int
    block_idx: int
    region_id: int
    text: str
    local_rect: QRect
    font_size: int


class TranslationEngine:
    def __init__(self, cache: DictionaryCache):
        self.cache = cache
        self._rapid_ocr = None
        self._ocr_lock = threading.Lock()
        self._winocr_checked = False
        self._winocr_available = False
        self._winocr_langs: list[str] = []
        self._check_winocr()

    def _check_winocr(self):
        if self._winocr_checked:
            return
        self._winocr_checked = True
        try:
            from winrt.windows.media.ocr import OcrEngine
            langs = list(OcrEngine.available_recognizer_languages)
            self._winocr_langs = [l.language_tag.lower() for l in langs]
            self._winocr_available = len(self._winocr_langs) > 0
        except Exception:
            self._winocr_available = False
            self._winocr_langs = []

    def ocr_status_label(self) -> str:
        if self._winocr_available:
            tags = ", ".join(self._winocr_langs[:5])
            return f"Windows OCR ({tags}) + RapidOCR"
        return "RapidOCR (установи winrt через батник для лучшей кириллицы)"

    def _ensure_rapid_ocr(self):
        if self._rapid_ocr is None:
            from rapidocr_onnxruntime import RapidOCR
            self._rapid_ocr = RapidOCR()
        return self._rapid_ocr

    def _pick_winocr_tag(self, src_lang: str, tgt_lang: str) -> Optional[str]:
        if not self._winocr_available:
            return None
        preferred = []
        if src_lang != "auto":
            preferred.append(src_lang.lower())
        # Для режима "auto" при переводе на русский предпочитаем ru-профиль (чисто читает и RU, и EN!)
        if src_lang == "auto" and tgt_lang in ("ru", "uk"):
            preferred.extend(["ru", "en"])
        elif src_lang == "auto":
            preferred.extend(["en", "ru"])

        for pref in preferred:
            for tag in self._winocr_langs:
                if tag == pref or tag.startswith(pref + "-"):
                    return tag
        return self._winocr_langs[0] if self._winocr_langs else None

    def _recognize_winocr(
        self, rgb_img: np.ndarray, origin: QPoint, dpr: float,
        src_lang: str, tgt_lang: str, skip_target: bool
    ) -> list[tuple[QRect, str]]:
        from winrt.windows.media.ocr import OcrEngine
        from winrt.windows.globalization import Language
        from winrt.windows.graphics.imaging import SoftwareBitmap, BitmapPixelFormat
        from winrt.windows.storage.streams import DataWriter

        tag = self._pick_winocr_tag(src_lang, tgt_lang)

        async def _run():
            engine = (
                OcrEngine.try_create_from_language(Language(tag))
                if tag else OcrEngine.try_create_from_user_profile_languages()
            )
            if engine is None:
                engine = OcrEngine.try_create_from_user_profile_languages()
            if engine is None:
                return []

            h, w, _ = rgb_img.shape
            bgra = np.empty((h, w, 4), dtype=np.uint8)
            bgra[:, :, 0] = rgb_img[:, :, 2]
            bgra[:, :, 1] = rgb_img[:, :, 1]
            bgra[:, :, 2] = rgb_img[:, :, 0]
            bgra[:, :, 3] = 255

            writer = DataWriter()
            writer.write_bytes(bgra.tobytes())
            buf = writer.detach_buffer()
            bmp = SoftwareBitmap.create_copy_from_buffer(buf, BitmapPixelFormat.BGRA8, w, h)
            res = await engine.recognize_async(bmp)

            out = []
            for line in res.lines:
                words = list(line.words)
                if not words:
                    continue

                if skip_target:
                    # Группируем только иностранные сегменты строки, пропуская слова на целевом языке
                    cur_words = []
                    cur_rect: Optional[QRect] = None

                    def flush():
                        nonlocal cur_words, cur_rect
                        if cur_words and cur_rect is not None:
                            seg_text = " ".join(cur_words).strip()
                            if seg_text and not is_already_target_lang(seg_text, tgt_lang):
                                out.append((cur_rect, seg_text))
                        cur_words = []
                        cur_rect = None

                    for wd in words:
                        wtxt = str(wd.text).strip()
                        if not wtxt:
                            continue
                        br = wd.bounding_rect
                        wr = QRect(
                            int(round(br.x / dpr)) + origin.x(),
                            int(round(br.y / dpr)) + origin.y(),
                            max(8, int(round(br.width / dpr))),
                            max(12, int(round(br.height / dpr))),
                        )
                        if is_already_target_lang(wtxt, tgt_lang) and not is_pure_symbols_or_numbers(wtxt):
                            flush()
                        else:
                            # Проверяем большой горизонтальный разрыв (соседний столбец кнопок, как в 3ds Max!)
                            if cur_rect is not None and (wr.left() - cur_rect.right()) > max(22, int(wr.height() * 1.6)):
                                flush()
                            cur_words.append(wtxt)
                            cur_rect = wr if cur_rect is None else cur_rect.united(wr)
                    flush()
                else:
                    # Даже без пропуска разбиваем по большим горизонтальным промежуткам (столбцы кнопок)
                    cur_words = []
                    cur_rect = None
                    for wd in words:
                        wtxt = str(wd.text).strip()
                        if not wtxt:
                            continue
                        br = wd.bounding_rect
                        wr = QRect(
                            int(round(br.x / dpr)) + origin.x(),
                            int(round(br.y / dpr)) + origin.y(),
                            max(8, int(round(br.width / dpr))),
                            max(12, int(round(br.height / dpr))),
                        )
                        if cur_rect is not None and (wr.left() - cur_rect.right()) > max(22, int(wr.height() * 1.6)):
                            out.append((cur_rect, " ".join(cur_words)))
                            cur_words = []
                            cur_rect = None
                        cur_words.append(wtxt)
                        cur_rect = wr if cur_rect is None else cur_rect.united(wr)
                    if cur_words and cur_rect is not None:
                        out.append((cur_rect, " ".join(cur_words)))
            return out

        return asyncio.run(_run())

    def _recognize_rapid(
        self, rgb_img: np.ndarray, origin: QPoint, dpr: float,
        tgt_lang: str, skip_target: bool
    ) -> list[tuple[QRect, str]]:
        ocr = self._ensure_rapid_ocr()
        bgr_img = rgb_img[:, :, ::-1].copy()
        result, _ = ocr(bgr_img)
        if not result:
            return []
        items = []
        for entry in result:
            try:
                box, text, score = entry[0], str(entry[1]).strip(), float(entry[2])
            except Exception:
                continue
            if not text or score < 0.45:
                continue
            if skip_target and is_already_target_lang(text, tgt_lang):
                continue
            xs = [p[0] for p in box]
            ys = [p[1] for p in box]
            x = int(round(min(xs) / dpr)) + origin.x()
            y = int(round(min(ys) / dpr)) + origin.y()
            w = max(12, int(round((max(xs) - min(xs)) / dpr)))
            h = max(14, int(round((max(ys) - min(ys)) / dpr)))
            items.append((QRect(x, y, w, h), text))
        return items

    def recognize(
        self, rgb_img: np.ndarray, origin: QPoint, dpr: float, cfg: dict
    ) -> tuple[list[tuple[QRect, str]], str]:
        src = cfg["source_lang"]
        tgt = cfg["target_lang"]
        ocr_mode = cfg.get("ocr_mode", "auto")
        skip_target = bool(cfg.get("skip_target_lang", True))
        is_cjk = src in ("zh", "ja", "ko")

        with self._ocr_lock:
            if ocr_mode == "rapidocr" or (ocr_mode == "auto" and is_cjk):
                return self._recognize_rapid(rgb_img, origin, dpr, tgt, skip_target), "RapidOCR"

            if self._winocr_available and ocr_mode in ("auto", "winocr"):
                try:
                    items = self._recognize_winocr(rgb_img, origin, dpr, src, tgt, skip_target)
                    if items or ocr_mode == "winocr":
                        return items, "WinOCR"
                    # В режиме auto, если WinOCR не нашёл текста (например, китайские иероглифы) — пробуем RapidOCR
                    return self._recognize_rapid(rgb_img, origin, dpr, tgt, skip_target), "RapidOCR"
                except Exception:
                    if ocr_mode == "winocr":
                        raise
            return self._recognize_rapid(rgb_img, origin, dpr, tgt, skip_target), "RapidOCR"

    def _translate_online_chunked(
        self, texts: list[str], src: str, tgt: str, timeout: float = 5.0
    ) -> list[str]:
        """Умная пакетная отправка: 1-2 запроса вместо десятков, без бана от Google."""
        from deep_translator import GoogleTranslator

        g_src = lang_code_for_google(src)
        g_tgt = lang_code_for_google(tgt)

        # Разбиваем на чанки до ~2500 символов (обычно вся область помещается в 1 запрос)
        chunks: list[list[str]] = []
        cur_chunk: list[str] = []
        cur_len = 0
        for t in texts:
            clean = t.replace("\n", " ").strip()
            if cur_chunk and (cur_len + len(clean) + 12 > 2400 or len(cur_chunk) >= 35):
                chunks.append(cur_chunk)
                cur_chunk = []
                cur_len = 0
            cur_chunk.append(clean)
            cur_len += len(clean) + 12
        if cur_chunk:
            chunks.append(cur_chunk)

        results: list[str] = []

        def translate_chunk(ch: list[str]) -> list[str]:
            if len(ch) == 1:
                r = GoogleTranslator(source=g_src, target=g_tgt).translate(ch[0])
                return [r if r else ch[0]]
            # Пронумерованные маркеры, которые Google Translate сохраняет стабильно
            marked = "\n".join(f"⟦{i}⟧ {s}" for i, s in enumerate(ch))
            tr = GoogleTranslator(source=g_src, target=g_tgt).translate(marked)
            if tr:
                parsed: dict[int, str] = {}
                for m in re.finditer(r"⟦\s*(\d+)\s*⟧\s*([^\n⟦]*)", tr):
                    idx = int(m.group(1))
                    if 0 <= idx < len(ch):
                        parsed[idx] = m.group(2).strip()
                if len(parsed) == len(ch):
                    return [parsed[i] or ch[i] for i in range(len(ch))]
                # Вторая попытка: просто по строкам
                lines = [ln.strip() for ln in tr.splitlines() if ln.strip()]
                if len(lines) == len(ch):
                    return [re.sub(r"^⟦\s*\d+\s*⟧\s*", "", ln) for ln in lines]

            # Фоллбэк: мини-группы по 4 строки через обычные переносы (максимум 1 поток, без спама!)
            fallback_out = []
            for start in range(0, len(ch), 4):
                sub = ch[start:start + 4]
                sub_tr = GoogleTranslator(source=g_src, target=g_tgt).translate("\n".join(sub))
                sub_lines = [ln.strip() for ln in (sub_tr or "").splitlines() if ln.strip()]
                if len(sub_lines) == len(sub):
                    fallback_out.extend(sub_lines)
                else:
                    for item in sub:
                        one = GoogleTranslator(source=g_src, target=g_tgt).translate(item)
                        fallback_out.append(one if one else item)
                        time.sleep(0.08)
            return fallback_out

        with ThreadPoolExecutor(max_workers=1) as ex:
            for ch in chunks:
                fut = ex.submit(translate_chunk, ch)
                results.extend(fut.result(timeout=timeout))
        return results

    def _translate_offline_single(self, text: str, src: str, tgt: str) -> str:
        import argostranslate.translate as at

        a_tgt = lang_code_for_argos(tgt)
        a_src = detect_script_lang(text) if src == "auto" else lang_code_for_argos(src)
        if a_src == a_tgt:
            return text

        installed = at.get_installed_languages()
        lang_map = {lang.code: lang for lang in installed}
        if a_src not in lang_map or a_tgt not in lang_map:
            raise RuntimeError(f"Нет офлайн-пакета для {a_src.upper()} → {a_tgt.upper()}")

        direct = lang_map[a_src].get_translation(lang_map[a_tgt])
        if direct is not None:
            return direct.translate(text)

        if a_src != "en" and a_tgt != "en" and "en" in lang_map:
            t1 = lang_map[a_src].get_translation(lang_map["en"])
            t2 = lang_map["en"].get_translation(lang_map[a_tgt])
            if t1 is not None and t2 is not None:
                return t2.translate(t1.translate(text))

        raise RuntimeError(f"Не установлены пакеты для связки {a_src.upper()} → {a_tgt.upper()}")

    def translate_texts(
        self, texts: list[str], src: str, tgt: str, mode: str
    ) -> tuple[list[str], str, int]:
        if not texts:
            return [], mode, 0

        # 1. Проверяем словарь-кэш
        final_out: list[Optional[str]] = [None] * len(texts)
        missing_indices: list[int] = []
        missing_texts: list[str] = []
        cache_hits = 0

        for idx, t in enumerate(texts):
            cached = self.cache.get(t, src, tgt)
            if cached is not None:
                final_out[idx] = cached
                cache_hits += 1
            else:
                missing_indices.append(idx)
                missing_texts.append(t)

        if not missing_texts:
            return [x or "" for x in final_out], "Словарь-кэш (мгновенно)", cache_hits

        # 2. Переводим только отсутствующие в кэше строки
        used_mode = ""
        if mode == "online":
            translated_missing = self._translate_online_chunked(missing_texts, src, tgt, timeout=6.0)
            used_mode = "Онлайн"
        elif mode == "offline":
            translated_missing = [self._translate_offline_single(t, src, tgt) for t in missing_texts]
            used_mode = "Офлайн"
        else:
            try:
                translated_missing = self._translate_online_chunked(missing_texts, src, tgt, timeout=4.5)
                used_mode = "Онлайн (Авто)"
            except Exception as online_err:
                try:
                    translated_missing = [self._translate_offline_single(t, src, tgt) for t in missing_texts]
                    used_mode = "Офлайн (Авто-резерв)"
                except Exception as offline_err:
                    raise RuntimeError(
                        f"Онлайн недоступен ({online_err}), офлайн-пакеты не готовы ({offline_err})"
                    )

        # 3. Сохраняем новые переводы в словарь-кэш (онлайн-переводы приоритетнее, офлайн тоже кэшируем)
        new_pairs = []
        for idx, orig, tr in zip(missing_indices, missing_texts, translated_missing):
            final_out[idx] = tr
            new_pairs.append((orig, tr))
        self.cache.put_many(new_pairs, src, tgt)

        return [x or "" for x in final_out], used_mode, cache_hits


class TranslateWorker(QThread):
    finished_ok = pyqtSignal(int, list, str)
    finished_err = pyqtSignal(int, str)

    def __init__(
        self, region_id: int, engine: TranslationEngine,
        rgb_img: np.ndarray, origin: QPoint, dpr: float, cfg: dict, compact: bool
    ):
        super().__init__()
        self.region_id = region_id
        self.engine = engine
        self.rgb_img = rgb_img
        self.origin = origin
        self.dpr = dpr
        self.cfg = dict(cfg)
        self.compact = compact

    def run(self):
        try:
            ocr_items, ocr_name = self.engine.recognize(self.rgb_img, self.origin, self.dpr, self.cfg)
            if not ocr_items:
                self.finished_ok.emit(self.region_id, [], f"Текст не найден ({ocr_name})")
                return
            texts = [t for _, t in ocr_items]
            translated, used_mode, hits = self.engine.translate_texts(
                texts,
                self.cfg["source_lang"],
                self.cfg["target_lang"],
                self.cfg["engine_mode"],
            )
            blocks = [
                TranslatedBlock(self.region_id, rect, orig, tr, self.compact)
                for (rect, orig), tr in zip(ocr_items, translated)
            ]
            cache_note = f", из кэша: {hits}" if hits > 0 else ""
            self.finished_ok.emit(self.region_id, blocks, f"{used_mode} • {ocr_name}{cache_note}")
        except Exception as e:
            self.finished_err.emit(self.region_id, str(e))


class OfflineInstallerWorker(QThread):
    progress = pyqtSignal(int, str)
    finished_all = pyqtSignal(bool, str)

    def __init__(self, pairs: list[tuple[str, str]]):
        super().__init__()
        self.pairs = pairs

    def run(self):
        try:
            self.progress.emit(5, "Проверка офлайн-движка Argos Translate...")
            try:
                import argostranslate.package as ap
            except ImportError:
                if getattr(sys, "frozen", False):
                    self.finished_all.emit(
                        False,
                        "Офлайн-движок не включён в сборку EXE. Установите argostranslate перед сборкой."
                    )
                    return
                self.progress.emit(12, "Установка argostranslate (1-2 минуты)...")
                proc = subprocess.run(
                    [sys.executable, "-m", "pip", "install", "argostranslate"],
                    capture_output=True,
                    text=True,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                if proc.returncode != 0:
                    self.finished_all.emit(False, f"Ошибка установки argostranslate:\n{proc.stderr[-300:]}")
                    return
                import argostranslate.package as ap

            self.progress.emit(25, "Загрузка каталога языковых пакетов...")
            ap.update_package_index()
            available = ap.get_available_packages()
            installed = {(p.from_code, p.to_code) for p in ap.get_installed_packages()}

            def find_pkg(f_code, t_code):
                for p in available:
                    if p.from_code == f_code and p.to_code == t_code:
                        return p
                return None

            to_install = []
            seen = set()
            for src, tgt in self.pairs:
                direct = find_pkg(src, tgt)
                if direct is not None:
                    needed = [(src, tgt, direct)]
                else:
                    needed = []
                    p1 = find_pkg(src, "en")
                    p2 = find_pkg("en", tgt)
                    if p1:
                        needed.append((src, "en", p1))
                    if p2:
                        needed.append(("en", tgt, p2))
                for fc, tc, pkg in needed:
                    if (fc, tc) not in installed and (fc, tc) not in seen:
                        seen.add((fc, tc))
                        to_install.append(pkg)

            if not to_install:
                self.progress.emit(100, "Все выбранные пакеты уже установлены!")
                self.finished_all.emit(True, "Выбранные офлайн-пакеты уже установлены и готовы к работе.")
                return

            total = len(to_install)
            for idx, pkg in enumerate(to_install, start=1):
                pct_base = 30 + int((idx - 1) / total * 65)
                self.progress.emit(
                    pct_base,
                    f"Скачивание {pkg.from_code.upper()} → {pkg.to_code.upper()} ({idx}/{total})..."
                )
                path = pkg.download()
                self.progress.emit(
                    pct_base + int(30 / total),
                    f"Установка {pkg.from_code.upper()} → {pkg.to_code.upper()}..."
                )
                ap.install_from_path(path)

            self.progress.emit(100, "Готово! Офлайн-перевод активирован.")
            self.finished_all.emit(True, f"Успешно установлено пакетов: {total}.")
        except Exception as e:
            self.finished_all.emit(False, f"Ошибка загрузки пакетов: {e}")


# =============================================================================
# ВЫБОР ОБЛАСТИ, КОНТРАСТНАЯ КНОПКА КОПИРОВАНИЯ, РАМКА (РЕСАЙЗ) И МИНИ-ПАНЕЛЬ
# =============================================================================

class RegionSelector(QWidget):
    region_selected = pyqtSignal(QRect)
    cancelled = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self._origin: Optional[QPoint] = None
        self._current: Optional[QPoint] = None
        self._virtual_geo = get_virtual_geometry()

    def start(self):
        self._virtual_geo = get_virtual_geometry()
        self.setGeometry(self._virtual_geo)
        self._origin = None
        self._current = None
        self.show()
        self.raise_()
        self.activateWindow()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            self.cancelled.emit()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._origin = event.pos()
            self._current = event.pos()
            self.update()
        elif event.button() == Qt.MouseButton.RightButton:
            self.hide()
            self.cancelled.emit()

    def mouseMoveEvent(self, event):
        if self._origin is not None:
            self._current = event.pos()
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._origin is not None:
            local_rect = QRect(self._origin, event.pos()).normalized()
            self.hide()
            if local_rect.width() >= 12 and local_rect.height() >= 12:
                global_rect = QRect(
                    local_rect.x() + self._virtual_geo.x(),
                    local_rect.y() + self._virtual_geo.y(),
                    local_rect.width(),
                    local_rect.height(),
                )
                self.region_selected.emit(global_rect)
            else:
                self.cancelled.emit()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(0, 0, 0, 95))

        prim = QGuiApplication.primaryScreen().geometry()
        hint_x = prim.x() - self._virtual_geo.x() + prim.width() // 2 - 220
        hint_y = prim.y() - self._virtual_geo.y() + 28
        hint_rect = QRect(hint_x, hint_y, 440, 34)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(QColor(20, 24, 32, 230))
        painter.setPen(QPen(QColor(0, 180, 255, 220), 1.5))
        painter.drawRoundedRect(hint_rect, 8, 8)
        painter.setPen(QColor(255, 255, 255))
        painter.setFont(QFont("Segoe UI", 10, QFont.Weight.DemiBold))
        painter.drawText(
            hint_rect,
            Qt.AlignmentFlag.AlignCenter,
            "Выделите область для перевода  •  Esc / ПКМ — отмена",
        )

        if self._origin is not None and self._current is not None:
            sel = QRect(self._origin, self._current).normalized()
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
            painter.fillRect(sel, Qt.GlobalColor.transparent)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            painter.setPen(QPen(QColor(0, 195, 255), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(sel)

            size_txt = f"{sel.width()} × {sel.height()}"
            lbl_rect = QRect(sel.left(), max(4, sel.top() - 24), 104, 20)
            painter.fillRect(lbl_rect, QColor(0, 130, 215, 225))
            painter.setPen(QColor(255, 255, 255))
            painter.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
            painter.drawText(lbl_rect, Qt.AlignmentFlag.AlignCenter, size_txt)


class CopyPopupBar(QWidget):
    """Контрастная белая кнопка Копировать с жирным чёрным текстом возле первого выделенного слова."""
    copy_clicked = pyqtSignal()
    clear_clicked = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(4)

        self.btn_copy = QPushButton("Копировать")
        self.btn_copy.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_copy.clicked.connect(self.copy_clicked.emit)

        self.btn_clear = QPushButton("✕")
        self.btn_clear.setFixedSize(26, 26)
        self.btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clear.setToolTip("Снять выделение")
        self.btn_clear.clicked.connect(self.clear_clicked.emit)

        layout.addWidget(self.btn_copy)
        layout.addWidget(self.btn_clear)
        self._apply_default_style()

        self._flash_timer = QTimer(self)
        self._flash_timer.setSingleShot(True)
        self._flash_timer.timeout.connect(self._apply_default_style)

    def _apply_default_style(self):
        self.btn_copy.setStyleSheet(
            "QPushButton { background: #FFFFFF; color: #111111; border: 2px solid #0078D7; "
            "border-radius: 6px; padding: 3px 10px; font-weight: 800; font-size: 12px; }"
            "QPushButton:hover { background: #EBF5FF; border-color: #005A9E; }"
        )
        self.btn_clear.setStyleSheet(
            "QPushButton { background: #FFFFFF; color: #222222; border: 2px solid #444444; "
            "border-radius: 6px; padding: 0px; font-weight: bold; font-size: 12px; }"
            "QPushButton:hover { background: #D92D20; color: #FFFFFF; border-color: #D92D20; }"
        )

    def update_count(self, count: int):
        self.btn_copy.setText(f"Копировать ({count})")
        self.adjustSize()

    def flash_copied(self):
        self.btn_copy.setText("✓ Скопировано!")
        self.btn_copy.setStyleSheet(
            "QPushButton { background: #16A34A; color: #FFFFFF; border: 2px solid #FFFFFF; "
            "border-radius: 6px; padding: 3px 10px; font-weight: 800; font-size: 12px; }"
        )
        self.adjustSize()
        self._flash_timer.start(950)


class EyeToggleButton(QPushButton):
    """Кнопка-глаз: зажатие ЛКМ временно скрывает перевод, клик ПКМ фиксирует скрытие."""
    hold_started = pyqtSignal()
    hold_ended = pyqtSignal()
    toggle_clicked = pyqtSignal()

    def __init__(self):
        super().__init__("👁")
        self.setFixedSize(26, 22)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(
            "До / После:\n"
            "• Зажать ЛКМ — временно скрыть перевод (отпустить — вернуть и обновить)\n"
            "• Клик ПКМ — скрыть / показать с фиксацией"
        )
        self._holding = False
        self._toggled_off = False
        self._refresh_style()

    def set_toggled_state(self, is_hidden: bool):
        self._toggled_off = is_hidden
        self._refresh_style()

    def _refresh_style(self):
        if self._toggled_off or self._holding:
            self.setStyleSheet(
                "QPushButton { background: #D97706; color: #FFFFFF; border: 1px solid #FBBF24; "
                "border-radius: 4px; padding: 0px; font-size: 12px; font-weight: bold; }"
            )
        else:
            self.setStyleSheet(
                "QPushButton { background: #333A48; color: #FFFFFF; border: none; "
                "border-radius: 4px; padding: 0px; font-size: 12px; }"
                "QPushButton:hover { background: #0078D7; }"
            )

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._holding = True
            self._refresh_style()
            self.hold_started.emit()
            event.accept()
        elif event.button() == Qt.MouseButton.RightButton:
            self.toggle_clicked.emit()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._holding:
            self._holding = False
            self._refresh_style()
            self.hold_ended.emit()
            event.accept()
        else:
            super().mouseReleaseEvent(event)


class RegionFrameOverlay(QWidget):
    """Полая рамка вокруг области: края и углы меняют размер, центр 100% сквозной для кликов."""
    region_resizing = pyqtSignal(QRect)
    region_resized = pyqtSignal(QRect)

    BORDER_PAD = 7
    TOP_PAD = 9

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setMouseTracking(True)

        self._region = QRect()
        self._progress = 0.0
        self._loading_phase = 0.0
        self._is_loading = False
        self._show_progress = True
        self._border_color = QColor("#00B4FF")
        self._border_opacity = 75

        self._drag_edges = ""
        self._drag_start_pos = QPoint()
        self._drag_start_region = QRect()

    def configure(self, region: QRect, border_color: str, border_opacity: int, show_progress: bool):
        self._region = QRect(region)
        self._border_color = QColor(border_color)
        self._border_opacity = max(10, min(100, int(border_opacity)))
        self._show_progress = show_progress

        outer = self._region.adjusted(-self.BORDER_PAD, -self.TOP_PAD, self.BORDER_PAD, self.BORDER_PAD)
        self.setGeometry(outer)

        # Полая маска: активны только внешние 7px по периметру, внутри — сквозное отверстие!
        full_reg = QRegion(self.rect())
        hole = QRegion(self.BORDER_PAD, self.TOP_PAD, self._region.width(), self._region.height())
        self.setMask(full_reg.subtracted(hole))
        self.update()

    def set_progress(self, value: float):
        self._progress = max(0.0, min(1.0, value))
        self.update()

    def set_loading(self, loading: bool, phase: float = 0.0):
        self._is_loading = loading
        self._loading_phase = phase
        self.update()

    def _hit_edges(self, pos: QPoint) -> str:
        edges = ""
        margin = 14
        if pos.x() <= margin:
            edges += "L"
        elif pos.x() >= self.width() - margin:
            edges += "R"
        if pos.y() <= margin:
            edges += "T"
        elif pos.y() >= self.height() - margin:
            edges += "B"
        return edges

    def _cursor_for_edges(self, edges: str) -> Qt.CursorShape:
        if edges in ("LT", "RB"):
            return Qt.CursorShape.SizeFDiagCursor
        if edges in ("RT", "LB"):
            return Qt.CursorShape.SizeBDiagCursor
        if "L" in edges or "R" in edges:
            return Qt.CursorShape.SizeHorCursor
        if "T" in edges or "B" in edges:
            return Qt.CursorShape.SizeVerCursor
        return Qt.CursorShape.ArrowCursor

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            edges = self._hit_edges(event.pos())
            if edges:
                self._drag_edges = edges
                self._drag_start_pos = event.globalPosition().toPoint()
                self._drag_start_region = QRect(self._region)
                event.accept()

    def mouseMoveEvent(self, event):
        if self._drag_edges:
            delta = event.globalPosition().toPoint() - self._drag_start_pos
            r = QRect(self._drag_start_region)
            min_w, min_h = 60, 28
            if "L" in self._drag_edges:
                new_l = min(r.right() - min_w, r.left() + delta.x())
                r.setLeft(new_l)
            if "R" in self._drag_edges:
                new_r = max(r.left() + min_w, r.right() + delta.x())
                r.setRight(new_r)
            if "T" in self._drag_edges:
                new_t = min(r.bottom() - min_h, r.top() + delta.y())
                r.setTop(new_t)
            if "B" in self._drag_edges:
                new_b = max(r.top() + min_h, r.bottom() + delta.y())
                r.setBottom(new_b)
            self.configure(r, self._border_color.name(), self._border_opacity, self._show_progress)
            self.region_resizing.emit(r)
            event.accept()
        else:
            edges = self._hit_edges(event.pos())
            self.setCursor(self._cursor_for_edges(edges))

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._drag_edges:
            self._drag_edges = ""
            self.region_resized.emit(QRect(self._region))
            event.accept()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        alpha = int(self._border_opacity * 2.55)
        col = QColor(self._border_color)
        col.setAlpha(alpha)

        pen = QPen(col, 2)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        frame_rect = QRect(
            self.BORDER_PAD - 2,
            self.TOP_PAD - 2,
            self._region.width() + 3,
            self._region.height() + 3,
        )
        painter.drawRect(frame_rect)

        # Уголочки-маркеры для визуальной подсказки ресайза
        corner_col = QColor(self._border_color)
        corner_col.setAlpha(min(255, alpha + 55))
        painter.fillRect(QRect(frame_rect.left() - 2, frame_rect.top() - 2, 6, 6), corner_col)
        painter.fillRect(QRect(frame_rect.right() - 3, frame_rect.top() - 2, 6, 6), corner_col)
        painter.fillRect(QRect(frame_rect.left() - 2, frame_rect.bottom() - 3, 6, 6), corner_col)
        painter.fillRect(QRect(frame_rect.right() - 3, frame_rect.bottom() - 3, 6, 6), corner_col)

        bar_x = self.BORDER_PAD - 2
        bar_total_w = self._region.width() + 4
        if self._is_loading:
            # Анимированная полоска загрузки при распознавании/переводе
            painter.fillRect(QRect(bar_x, 1, bar_total_w, 5), QColor(20, 24, 32, 190))
            seg_w = max(28, int(bar_total_w * 0.30))
            pos = int((bar_total_w + seg_w) * (self._loading_phase % 1.0)) - seg_w
            draw_l = max(bar_x, bar_x + pos)
            draw_r = min(bar_x + bar_total_w, bar_x + pos + seg_w)
            if draw_r > draw_l:
                painter.fillRect(QRect(draw_l, 1, draw_r - draw_l, 5), QColor("#38BDF8"))
        elif self._show_progress:
            bg_bar = QColor(20, 20, 25, int(alpha * 0.65))
            painter.fillRect(QRect(bar_x, 1, bar_total_w, 4), bg_bar)
            bar_w = max(0, int(bar_total_w * self._progress))
            if bar_w > 0:
                prog_col = QColor(self._border_color)
                prog_col.setAlpha(min(255, alpha + 45))
                painter.fillRect(QRect(bar_x, 1, bar_w, 4), prog_col)


class RegionControlBar(QWidget):
    """Мини-панель управления областью: перетаскивание, Авто, интервал, Aa, Глаз, Камера, +, X."""
    auto_toggled = pyqtSignal(bool)
    interval_changed = pyqtSignal(int)
    compact_toggled = pyqtSignal(bool)
    eye_hold_started = pyqtSignal()
    eye_hold_ended = pyqtSignal()
    eye_toggle_clicked = pyqtSignal()
    screenshot_clicked = pyqtSignal()
    refresh_now = pyqtSignal()
    add_region_clicked = pyqtSignal()
    close_clicked = pyqtSignal()
    region_moving = pyqtSignal(QPoint)   # delta from drag start
    region_moved = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        self._dragging = False
        self._drag_start_global = QPoint()

        container = QFrame(self)
        container.setObjectName("barFrame")
        container.setStyleSheet(
            "#barFrame { background: rgba(24, 28, 36, 238); border: 1.5px solid #00B4FF; "
            "border-radius: 6px; }"
            "QCheckBox { color: #FFF; font-size: 11px; font-weight: bold; spacing: 4px; }"
            "QLabel { color: #DCE6F2; font-size: 11px; font-weight: bold; }"
            "QPushButton { background: #333A48; color: white; border: none; "
            "border-radius: 4px; padding: 0px; font-size: 11px; font-weight: bold; }"
            "QPushButton:hover { background: #0078D7; }"
            "QPushButton:checked { background: #0078D7; border: 1px solid #58C4FF; }"
        )

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(container)

        row = QHBoxLayout(container)
        row.setContentsMargins(6, 4, 6, 4)
        row.setSpacing(4)

        self.grip = QLabel("⠿")
        self.grip.setFixedSize(16, 22)
        self.grip.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.grip.setCursor(Qt.CursorShape.SizeAllCursor)
        self.grip.setToolTip("Перетащить область перевода")
        self.grip.setStyleSheet("color: #79C0FF; font-size: 14px;")

        self.chk_auto = QCheckBox("Авто")
        self.chk_auto.toggled.connect(self.auto_toggled.emit)

        self.btn_minus = QPushButton("−")
        self.btn_minus.setFixedSize(22, 22)
        self.btn_minus.clicked.connect(lambda: self._step(-1))

        self.lbl_sec = QLabel("3с")
        self.lbl_sec.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_sec.setMinimumWidth(26)

        self.btn_plus = QPushButton("+")
        self.btn_plus.setFixedSize(22, 22)
        self.btn_plus.clicked.connect(lambda: self._step(1))

        self.btn_compact = QPushButton("Aa")
        self.btn_compact.setCheckable(True)
        self.btn_compact.setFixedSize(26, 22)
        self.btn_compact.setToolTip("Компактный режим: автоуменьшение шрифта под ширину кнопок (3ds Max и т.д.)")
        self.btn_compact.toggled.connect(self.compact_toggled.emit)

        self.btn_eye = EyeToggleButton()
        self.btn_eye.hold_started.connect(self.eye_hold_started.emit)
        self.btn_eye.hold_ended.connect(self.eye_hold_ended.emit)
        self.btn_eye.toggle_clicked.connect(self.eye_toggle_clicked.emit)

        self.btn_shot = QPushButton("📷")
        self.btn_shot.setFixedSize(26, 22)
        self.btn_shot.setToolTip("Скопировать скриншот этой области с переводом в буфер обмена")
        self.btn_shot.clicked.connect(self.screenshot_clicked.emit)

        self.btn_now = QPushButton("↻")
        self.btn_now.setFixedSize(24, 22)
        self.btn_now.setToolTip("Обновить перевод сейчас")
        self.btn_now.clicked.connect(self.refresh_now.emit)

        self.btn_add = QPushButton("＋")
        self.btn_add.setFixedSize(24, 22)
        self.btn_add.setToolTip("Добавить ещё одну область перевода")
        self.btn_add.setStyleSheet(
            "QPushButton { background: #1E4D2B; color: #7EE787; border-radius: 4px; font-size: 13px; font-weight: bold; }"
            "QPushButton:hover { background: #238636; color: white; }"
        )
        self.btn_add.clicked.connect(self.add_region_clicked.emit)

        self.btn_close = QPushButton("✕")
        self.btn_close.setFixedSize(24, 22)
        self.btn_close.setToolTip("Закрыть эту область")
        self.btn_close.setStyleSheet(
            "QPushButton { background: #5A2424; color: #FFF; border-radius: 4px; font-size: 11px; }"
            "QPushButton:hover { background: #C42B1C; }"
        )
        self.btn_close.clicked.connect(self.close_clicked.emit)

        self.lbl_busy = QLabel("⏳ Распознавание...")
        self.lbl_busy.setStyleSheet("color: #38BDF8; font-size: 11px; padding: 0 4px;")
        self.lbl_busy.hide()

        for w in (
            self.grip, self.chk_auto, self.btn_minus, self.lbl_sec, self.btn_plus,
            self.btn_compact, self.btn_eye, self.btn_shot, self.btn_now,
            self.btn_add, self.btn_close, self.lbl_busy
        ):
            row.addWidget(w)

        self._interval = 3
        self._flash_timer = QTimer(self)
        self._flash_timer.setSingleShot(True)
        self._flash_timer.timeout.connect(self._reset_shot_btn)
        self.adjustSize()

    def _step(self, delta: int):
        new_val = max(1, min(60, self._interval + delta))
        if new_val != self._interval:
            self._interval = new_val
            self.lbl_sec.setText(f"{new_val}с")
            self.interval_changed.emit(new_val)

    def sync_state(self, auto_enabled: bool, interval: int, compact: bool, eye_hidden: bool):
        self.chk_auto.blockSignals(True)
        self.chk_auto.setChecked(auto_enabled)
        self.chk_auto.blockSignals(False)
        self._interval = interval
        self.lbl_sec.setText(f"{interval}с")
        self.btn_compact.blockSignals(True)
        self.btn_compact.setChecked(compact)
        self.btn_compact.blockSignals(False)
        self.btn_eye.set_toggled_state(eye_hidden)

    def set_loading(self, loading: bool):
        self.lbl_busy.setVisible(loading)
        self.adjustSize()

    def flash_screenshot_ok(self):
        self.btn_shot.setText("✓")
        self.btn_shot.setStyleSheet(
            "QPushButton { background: #16A34A; color: white; border-radius: 4px; font-weight: bold; }"
        )
        self._flash_timer.start(800)

    def _reset_shot_btn(self):
        self.btn_shot.setText("📷")
        self.btn_shot.setStyleSheet("")

    def place_for_region(self, region: QRect):
        self.adjustSize()
        vgeo = get_virtual_geometry()
        x = max(vgeo.left() + 4, min(region.left(), vgeo.right() - self.width() - 4))
        y = region.top() - self.height() - 10
        if y < vgeo.top() + 4:
            y = region.bottom() + 10
            if y + self.height() > vgeo.bottom() - 4:
                y = region.top() + 4
        self.move(x, y)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            child = self.childAt(event.pos())
            if child is None or child is self.grip or isinstance(child, QLabel) or isinstance(child, QFrame):
                self._dragging = True
                self._drag_start_global = event.globalPosition().toPoint()
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._dragging:
            delta = event.globalPosition().toPoint() - self._drag_start_global
            self._drag_start_global = event.globalPosition().toPoint()
            self.region_moving.emit(delta)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            self.region_moved.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)


# =============================================================================
# ЕДИНЫЙ ОВЕРЛЕЙ С ПЕРЕВОДОМ, КОМПАКТНЫМ РЕЖИМОМ И 3 РЕЖИМАМИ ВЫДЕЛЕНИЯ
# =============================================================================

class TranslationOverlay(QWidget):
    copied_done = pyqtSignal()

    def __init__(self, copy_bar: CopyPopupBar):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setMouseTracking(True)

        self.copy_bar = copy_bar
        self.copy_bar.copy_clicked.connect(self.copy_selected)
        self.copy_bar.clear_clicked.connect(self.clear_selection)

        self._virtual_geo = get_virtual_geometry()
        self.blocks_by_region: dict[int, list[TranslatedBlock]] = {}
        self.hidden_regions: set[int] = set()

        self.active_blocks: list[TranslatedBlock] = []
        self.word_items: list[WordItem] = []
        self.block_bg_rects: list[QRect] = []

        self.selection_order: list[int] = []
        self.hover_word_idx: Optional[int] = None

        self._cfg = dict(DEFAULT_CONFIG)
        self._click_through = True
        self._active_mode: Optional[str] = None   # "brush", "area", "line"
        self._context_menu_open = False

        # Состояние перетаскивания (Кисть / Прямоугольник / Лассо / Строки)
        self._dragging = False
        self._drag_moved = False
        self._drag_start = QPoint()
        self._drag_cur = QPoint()
        self._lasso_points: list[QPoint] = []
        self._drag_touched_set: set[int] = set()

    def apply_config(self, cfg: dict):
        self._cfg = dict(cfg)
        self._rebuild_all()

    def set_region_blocks(self, region_id: int, blocks: list[TranslatedBlock], cfg: dict):
        self._cfg = dict(cfg)
        self.blocks_by_region[region_id] = list(blocks)
        self.selection_order.clear()
        self.copy_bar.hide()
        self._rebuild_all()

    def set_region_compact(self, region_id: int, compact: bool):
        if region_id in self.blocks_by_region:
            for blk in self.blocks_by_region[region_id]:
                blk.compact = compact
            self._rebuild_all()

    def set_region_hidden(self, region_id: int, hidden: bool):
        if hidden:
            self.hidden_regions.add(region_id)
        else:
            self.hidden_regions.discard(region_id)
        self._rebuild_all()

    def remove_region(self, region_id: int):
        self.blocks_by_region.pop(region_id, None)
        self.hidden_regions.discard(region_id)
        self.selection_order.clear()
        self.copy_bar.hide()
        self._rebuild_all()

    def clear_all(self):
        self.blocks_by_region.clear()
        self.hidden_regions.clear()
        self.active_blocks.clear()
        self.word_items.clear()
        self.block_bg_rects.clear()
        self.selection_order.clear()
        self.copy_bar.hide()
        self.hide()

    def has_visible_blocks(self) -> bool:
        return len(self.active_blocks) > 0

    def _rebuild_all(self):
        self.active_blocks = []
        for rid, blks in self.blocks_by_region.items():
            if rid not in self.hidden_regions:
                self.active_blocks.extend(blks)

        if not self.active_blocks:
            self.word_items.clear()
            self.block_bg_rects.clear()
            self.copy_bar.hide()
            self.hide()
            return

        self._virtual_geo = get_virtual_geometry()
        self.setGeometry(self._virtual_geo)
        self._rebuild_layout()
        if not self.isVisible():
            self.show()
            self.raise_()
        self._reposition_copy_bar()
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        WinAPI.set_click_through(int(self.winId()), self._click_through)
        # По умолчанию НЕ скрываем от скриншотеров (PrintScreen / Win+Shift+S видят перевод!)
        WinAPI.set_exclude_from_capture(int(self.winId()), False)

    def hideEvent(self, event):
        super().hideEvent(event)
        self.copy_bar.hide()

    def set_interaction_mode(self, mode: Optional[str]):
        """mode: None (сквозные клики), 'brush', 'area', 'line'."""
        self._active_mode = mode
        interactive = (mode is not None) or self._context_menu_open
        want_ct = not interactive
        if want_ct != self._click_through:
            self._click_through = want_ct
            if self.isVisible():
                WinAPI.set_click_through(int(self.winId()), want_ct)
            if want_ct:
                self._dragging = False
                self._lasso_points.clear()
                self.hover_word_idx = None
                self.setCursor(Qt.CursorShape.ArrowCursor)
            self.update()
        elif not want_ct:
            if mode == "area":
                self.setCursor(Qt.CursorShape.CrossCursor)
            elif mode == "line":
                self.setCursor(Qt.CursorShape.IBeamCursor)

    def _fit_compact_font(self, text: str, target_w: int, target_h: int, base_size: int) -> int:
        min_sz = 7
        for sz in range(base_size, min_sz - 1, -1):
            fm = QFontMetrics(QFont("Segoe UI", sz))
            w = fm.horizontalAdvance(text)
            h = fm.height()
            if w <= max(target_w + 8, 48) and h <= max(target_h + 6, 18):
                return sz
        return min_sz

    def _rebuild_layout(self):
        self.word_items.clear()
        self.block_bg_rects.clear()
        origin = self._virtual_geo.topLeft()
        base_font_size = int(self._cfg["font_size"])
        pad_x, pad_y = 4, 2

        g_idx = 0
        for b_idx, blk in enumerate(self.active_blocks):
            local_orig = QRect(
                blk.global_rect.x() - origin.x(),
                blk.global_rect.y() - origin.y(),
                blk.global_rect.width(),
                blk.global_rect.height(),
            )
            words = re.findall(r"\S+", blk.translated_text)
            if not words:
                self.block_bg_rects.append(local_orig.adjusted(-2, -1, 2, 1))
                continue

            if blk.compact:
                f_size = self._fit_compact_font(
                    blk.translated_text, local_orig.width(), local_orig.height(), base_font_size
                )
            else:
                f_size = base_font_size

            fm = QFontMetrics(QFont("Segoe UI", f_size))
            space_w = fm.horizontalAdvance(" ")
            line_h = fm.height() + 1

            max_right = self._virtual_geo.width() - 8
            if blk.compact:
                max_line_w = max(local_orig.width() + 14, 60)
            else:
                max_line_w = max(local_orig.width() + 55, 150)
            if local_orig.left() + max_line_w > max_right:
                max_line_w = max(60, max_right - local_orig.left())

            # Сначала раскладываем слова по строкам
            lines: list[list[tuple[str, int]]] = [[]]
            cur_w = 0
            for w_text in words:
                ww = fm.horizontalAdvance(w_text)
                if lines[-1] and (cur_w + space_w + ww) > max_line_w:
                    lines.append([(w_text, ww)])
                    cur_w = ww
                else:
                    lines[-1].append((w_text, ww))
                    cur_w = ww if cur_w == 0 else cur_w + space_w + ww

            total_text_h = len(lines) * line_h
            # Вертикально центрируем относительно исходной строки/кнопки (устраняет проглядывание букв сверху)
            start_y = local_orig.center().y() - total_text_h // 2
            if start_y < 2:
                start_y = 2

            bg_union = local_orig.adjusted(-2, -1, 2, 1)
            cur_y = start_y
            for ln in lines:
                cur_x = local_orig.left() + pad_x
                for w_text, ww in ln:
                    w_rect = QRect(cur_x, cur_y, ww, line_h)
                    self.word_items.append(
                        WordItem(g_idx, b_idx, blk.region_id, w_text, w_rect, f_size)
                    )
                    bg_union = bg_union.united(w_rect.adjusted(-pad_x, -pad_y, pad_x, pad_y))
                    cur_x += ww + space_w
                    g_idx += 1
                cur_y += line_h

            self.block_bg_rects.append(bg_union)

    def _word_at(self, pos: QPoint) -> Optional[WordItem]:
        for item in self.word_items:
            if item.local_rect.adjusted(-3, -2, 3, 2).contains(pos):
                return item
        return None

    def _block_at(self, pos: QPoint) -> Optional[int]:
        for b_idx, r in enumerate(self.block_bg_rects):
            if r.contains(pos):
                return b_idx
        return None

    def _select_block(self, b_idx: int, toggle: bool = False):
        block_words = [w.global_idx for w in self.word_items if w.block_idx == b_idx]
        if not block_words:
            return
        if toggle and all(i in self.selection_order for i in block_words):
            for i in block_words:
                self.selection_order.remove(i)
        else:
            for i in block_words:
                if i not in self.selection_order:
                    self.selection_order.append(i)

    def _apply_area_selection(self):
        shape = self._cfg.get("area_select_shape", "rect")
        if shape == "lasso" and len(self._lasso_points) >= 3:
            poly = QPolygonF([QPointF(p) for p in self._lasso_points])
            path = QPainterPath()
            path.addPolygon(poly)
            path.closeSubpath()
            for item in self.word_items:
                if path.intersects(QRectF(item.local_rect)):
                    if item.global_idx not in self.selection_order:
                        self.selection_order.append(item.global_idx)
        else:
            sel_rect = QRect(self._drag_start, self._drag_cur).normalized()
            for item in self.word_items:
                if sel_rect.intersects(item.local_rect):
                    if item.global_idx not in self.selection_order:
                        self.selection_order.append(item.global_idx)

    def mousePressEvent(self, event):
        if self._click_through:
            return
        pos = event.pos()
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._drag_moved = False
            self._drag_start = pos
            self._drag_cur = pos
            self._lasso_points = [pos]
            self._drag_touched_set.clear()

            if self._active_mode == "brush":
                w = self._word_at(pos)
                if w:
                    self._drag_touched_set.add(w.global_idx)
            elif self._active_mode == "line":
                b_idx = self._block_at(pos)
                if b_idx is not None:
                    self._drag_touched_set.add(b_idx)
            self.update()

        elif event.button() == Qt.MouseButton.RightButton:
            w = self._word_at(pos)
            if w:
                if w.global_idx not in self.selection_order:
                    self.selection_order.append(w.global_idx)
                    self._reposition_copy_bar()
                    self.update()
                self._show_word_context_menu(event.globalPosition().toPoint(), w)

    def mouseMoveEvent(self, event):
        if self._click_through:
            return
        pos = event.pos()
        if self._dragging:
            if (pos - self._drag_start).manhattanLength() > 4:
                self._drag_moved = True
            self._drag_cur = pos

            if self._active_mode == "brush":
                if self._drag_moved:
                    # При начале протяжки кистью добавляем и стартовое слово
                    for idx in list(self._drag_touched_set):
                        if idx not in self.selection_order:
                            self.selection_order.append(idx)
                    w = self._word_at(pos)
                    if w and w.global_idx not in self.selection_order:
                        self.selection_order.append(w.global_idx)
                    self._reposition_copy_bar()
            elif self._active_mode == "line":
                if self._drag_moved:
                    for b_idx in list(self._drag_touched_set):
                        self._select_block(b_idx, toggle=False)
                    b_idx = self._block_at(pos)
                    if b_idx is not None:
                        self._select_block(b_idx, toggle=False)
                    self._reposition_copy_bar()
            elif self._active_mode == "area":
                self._lasso_points.append(pos)
            self.update()
            return

        # Просто наведение
        w = self._word_at(pos)
        new_idx = w.global_idx if w else None
        if new_idx != self.hover_word_idx:
            self.hover_word_idx = new_idx
            if self._active_mode == "area":
                self.setCursor(Qt.CursorShape.CrossCursor)
            elif self._active_mode == "line":
                self.setCursor(Qt.CursorShape.IBeamCursor if w else Qt.CursorShape.ArrowCursor)
            else:
                self.setCursor(Qt.CursorShape.PointingHandCursor if w else Qt.CursorShape.ArrowCursor)
            self.update()

    def mouseReleaseEvent(self, event):
        if self._click_through or event.button() != Qt.MouseButton.LeftButton or not self._dragging:
            return
        self._dragging = False
        pos = event.pos()

        if self._active_mode == "area":
            if self._drag_moved:
                self._apply_area_selection()
            else:
                w = self._word_at(pos)
                if w:
                    if w.global_idx in self.selection_order:
                        self.selection_order.remove(w.global_idx)
                    else:
                        self.selection_order.append(w.global_idx)
        elif self._active_mode == "line":
            if not self._drag_moved:
                b_idx = self._block_at(pos)
                if b_idx is not None:
                    self._select_block(b_idx, toggle=True)
        else:  # brush / single click
            if not self._drag_moved:
                w = self._word_at(pos)
                if w:
                    if w.global_idx in self.selection_order:
                        self.selection_order.remove(w.global_idx)
                    else:
                        self.selection_order.append(w.global_idx)

        self._lasso_points.clear()
        self._reposition_copy_bar()
        self.update()

    def _show_word_context_menu(self, global_pos: QPoint, w: WordItem):
        self._context_menu_open = True
        menu = QMenu(self)
        menu.setStyleSheet(
            "QMenu { background: #222630; color: #FFF; border: 1px solid #555; padding: 4px; }"
            "QMenu::item { padding: 5px 14px; border-radius: 4px; }"
            "QMenu::item:selected { background: #0078D7; }"
        )
        act_copy = QAction(f"Копировать выделенное ({len(self.selection_order)})", menu)
        act_copy.triggered.connect(self.copy_selected)

        act_block = QAction("Копировать всю строку / блок", menu)
        act_block.triggered.connect(lambda: self._copy_text_raw(self.active_blocks[w.block_idx].translated_text))

        act_orig = QAction("Копировать оригинал строки", menu)
        act_orig.triggered.connect(lambda: self._copy_text_raw(self.active_blocks[w.block_idx].original_text))

        act_clear = QAction("Снять выделение", menu)
        act_clear.triggered.connect(self.clear_selection)

        menu.addAction(act_copy)
        menu.addAction(act_block)
        menu.addAction(act_orig)
        menu.addSeparator()
        menu.addAction(act_clear)
        menu.exec(global_pos)
        self._context_menu_open = False

    def _reposition_copy_bar(self):
        if not self.selection_order:
            self.copy_bar.hide()
            return
        first_idx = self.selection_order[0]
        if first_idx >= len(self.word_items):
            self.copy_bar.hide()
            return
        first_word = self.word_items[first_idx]
        origin = self._virtual_geo.topLeft()
        self.copy_bar.update_count(len(self.selection_order))

        gx = origin.x() + first_word.local_rect.left()
        gy = origin.y() + first_word.local_rect.top() - self.copy_bar.height() - 6
        if gy < self._virtual_geo.top() + 4:
            gy = origin.y() + first_word.local_rect.bottom() + 6
        gx = max(self._virtual_geo.left() + 4, min(gx, self._virtual_geo.right() - self.copy_bar.width() - 4))

        self.copy_bar.move(gx, gy)
        if not self.copy_bar.isVisible():
            self.copy_bar.show()
        self.copy_bar.raise_()

    def _copy_text_raw(self, text: str):
        QApplication.clipboard().setText(text)
        if self.copy_bar.isVisible():
            self.copy_bar.flash_copied()
        self.copied_done.emit()

    def copy_selected(self):
        if not self.selection_order:
            return
        indices = sorted(set(self.selection_order))
        lines: dict[int, list[str]] = {}
        for idx in indices:
            if idx < len(self.word_items):
                item = self.word_items[idx]
                lines.setdefault(item.block_idx, []).append(item.text)
        result_text = "\n".join(" ".join(words) for _, words in sorted(lines.items()))
        self._copy_text_raw(result_text)

    def clear_selection(self):
        self.selection_order.clear()
        self.copy_bar.hide()
        self.update()

    def paintEvent(self, event):
        if not self.active_blocks:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        bg_col = QColor(self._cfg["bg_color"])
        bg_col.setAlpha(int(self._cfg["bg_opacity"] * 2.55))
        txt_col = QColor(self._cfg["text_color"])

        # 1. Подложки блоков
        for rect in self.block_bg_rects:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(bg_col))
            painter.drawRoundedRect(rect, 4, 4)

        # 2. Слова
        sel_set = set(self.selection_order)
        for item in self.word_items:
            painter.setFont(QFont("Segoe UI", item.font_size))
            if item.global_idx in sel_set:
                painter.setPen(QPen(QColor("#7DD3FC"), 1.2))
                painter.setBrush(QColor(0, 120, 215, 225))
                painter.drawRoundedRect(item.local_rect.adjusted(-2, -1, 2, 1), 3, 3)
            elif not self._click_through and item.global_idx == self.hover_word_idx:
                painter.setPen(QPen(QColor(255, 255, 255, 180), 1))
                painter.setBrush(QColor(255, 255, 255, 50))
                painter.drawRoundedRect(item.local_rect.adjusted(-2, -1, 2, 1), 3, 3)

            if self._cfg["bg_opacity"] < 40:
                painter.setPen(QColor(0, 0, 0, 220))
                painter.drawText(
                    item.local_rect.translated(1, 1),
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                    item.text,
                )

            painter.setPen(txt_col)
            painter.drawText(
                item.local_rect,
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                item.text,
            )

        # 3. Отрисовка Прямоугольника или Лассо при перетаскивании
        if self._dragging and self._active_mode == "area" and self._drag_moved:
            shape = self._cfg.get("area_select_shape", "rect")
            painter.setPen(QPen(QColor("#38BDF8"), 2, Qt.PenStyle.DashLine))
            painter.setBrush(QColor(56, 189, 248, 45))
            if shape == "lasso" and len(self._lasso_points) >= 2:
                poly = QPolygonF([QPointF(p) for p in self._lasso_points])
                painter.drawPolygon(poly)
            else:
                painter.drawRect(QRect(self._drag_start, self._drag_cur).normalized())


# =============================================================================
# СЕССИЯ МОНТАЖНОЙ ОБЛАСТИ (ПОДДЕРЖКА НЕСКОЛЬКИХ ОБЛАСТЕЙ ОДНОВРЕМЕННО)
# =============================================================================

class RegionSession:
    def __init__(self, region_id: int, rect: QRect, cfg: dict):
        self.region_id = region_id
        self.rect = QRect(rect)
        self.auto_refresh = bool(cfg["auto_refresh"])
        self.refresh_interval = max(1, int(cfg["refresh_interval"]))
        self.compact_mode = bool(cfg.get("compact_by_default", False))
        self.eye_hold_hidden = False
        self.eye_toggle_hidden = False
        self.is_busy = False
        self.elapsed_ms = 0
        self.loading_phase = 0.0
        self.last_captured_img: Optional[np.ndarray] = None
        self.worker: Optional[TranslateWorker] = None

        self.frame = RegionFrameOverlay()
        self.bar = RegionControlBar()

    @property
    def is_hidden(self) -> bool:
        return self.eye_hold_hidden or self.eye_toggle_hidden

    def sync_ui(self, cfg: dict):
        self.frame.configure(
            self.rect,
            cfg["border_color"],
            cfg["border_opacity"],
            cfg["show_progress_bar"] and self.auto_refresh,
        )
        self.bar.sync_state(
            self.auto_refresh, self.refresh_interval, self.compact_mode, self.eye_toggle_hidden
        )
        self.bar.place_for_region(self.rect)
        self.bar.set_loading(self.is_busy)
        self.frame.set_loading(self.is_busy, self.loading_phase)
        self.frame.show()
        if cfg["show_region_bar"] or self.is_busy:
            self.bar.show()
        else:
            self.bar.hide()

    def close(self):
        self.frame.hide()
        self.bar.hide()
        self.frame.deleteLater()
        self.bar.deleteLater()


# =============================================================================
# ОКНО НАСТРОЕК (ТЕМЫ ДЕНЬ/НОЧЬ, 3 ВКЛАДКИ, ПОМОЩЬ/ТЕСТ, КЭШ-СЛОВАРЬ)
# =============================================================================

DARK_QSS = """
QMainWindow, QWidget { background-color: #181C24; color: #E6EDF3; font-family: 'Segoe UI'; font-size: 13px; }
QTabWidget::pane { border: 1px solid #30363D; border-radius: 6px; padding: 6px; background: #1F242E; }
QTabBar::tab { background: #181C24; color: #9BA4B0; padding: 8px 14px; border: 1px solid #30363D;
               border-bottom: none; border-top-left-radius: 6px; border-top-right-radius: 6px; margin-right: 2px; }
QTabBar::tab:selected { background: #1F242E; color: #FFFFFF; font-weight: bold; }
QGroupBox { border: 1px solid #343B46; border-radius: 6px; margin-top: 10px; padding-top: 10px; font-weight: bold; color: #58A6FF; }
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 5px; }
QComboBox, QSpinBox, QLineEdit { background: #12161E; border: 1px solid #3A424E; border-radius: 5px; padding: 4px 8px; color: #FFF; }
QComboBox QAbstractItemView { background: #1F242E; color: #FFF; selection-background-color: #0078D7; }
QPushButton { background: #2D3542; color: #FFF; border: 1px solid #424D5E; border-radius: 5px; padding: 6px 10px; }
QPushButton:hover { background: #3A4556; }
QPushButton:checked { background: #0078D7; border-color: #58B8FF; color: #FFF; }
QProgressBar { border: 1px solid #3A424E; border-radius: 5px; text-align: center; background: #12161E; height: 18px; color: #FFF; }
QProgressBar::chunk { background: #238636; border-radius: 4px; }
QSlider::groove:horizontal { height: 6px; background: #12161E; border-radius: 3px; }
QSlider::handle:horizontal { background: #0098FF; width: 14px; margin: -4px 0; border-radius: 7px; }
QScrollArea { border: none; background: transparent; }
"""

LIGHT_QSS = """
QMainWindow, QWidget { background-color: #F3F5F8; color: #1F2328; font-family: 'Segoe UI'; font-size: 13px; }
QTabWidget::pane { border: 1px solid #D0D7DE; border-radius: 6px; padding: 6px; background: #FFFFFF; }
QTabBar::tab { background: #E7ECF2; color: #57606A; padding: 8px 14px; border: 1px solid #D0D7DE;
               border-bottom: none; border-top-left-radius: 6px; border-top-right-radius: 6px; margin-right: 2px; }
QTabBar::tab:selected { background: #FFFFFF; color: #0969DA; font-weight: bold; }
QGroupBox { border: 1px solid #D0D7DE; border-radius: 6px; margin-top: 10px; padding-top: 10px; font-weight: bold; color: #0969DA; }
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 5px; }
QComboBox, QSpinBox, QLineEdit { background: #FFFFFF; border: 1px solid #C2C9D2; border-radius: 5px; padding: 4px 8px; color: #1F2328; }
QComboBox QAbstractItemView { background: #FFFFFF; color: #1F2328; selection-background-color: #0969DA; selection-color: #FFF; }
QPushButton { background: #EAEEF2; color: #1F2328; border: 1px solid #C2C9D2; border-radius: 5px; padding: 6px 10px; }
QPushButton:hover { background: #DCE3EB; }
QPushButton:checked { background: #0969DA; border-color: #0550AE; color: #FFFFFF; }
QProgressBar { border: 1px solid #C2C9D2; border-radius: 5px; text-align: center; background: #EAEEF2; height: 18px; color: #1F2328; }
QProgressBar::chunk { background: #1A7F37; border-radius: 4px; }
QSlider::groove:horizontal { height: 6px; background: #D0D7DE; border-radius: 3px; }
QSlider::handle:horizontal { background: #0969DA; width: 14px; margin: -4px 0; border-radius: 7px; }
QScrollArea { border: none; background: transparent; }
"""


class SettingsWindow(QMainWindow):
    config_changed = pyqtSignal(dict)
    hotkeys_changed = pyqtSignal()
    request_region_translate = pyqtSignal()
    help_overlay_toggled = pyqtSignal(bool)
    pin_toggled = pyqtSignal(bool)
    clear_cache_clicked = pyqtSignal()
    request_quit = pyqtSignal()

    def __init__(self, cfg: dict, style_proxy: FluentIndicatorStyle, cache: DictionaryCache, engine: TranslationEngine):
        super().__init__()
        self.cfg = dict(cfg)
        self.style_proxy = style_proxy
        self.cache = cache
        self.engine = engine
        self._installer: Optional[OfflineInstallerWorker] = None

        self.setWindowTitle(APP_NAME)
        self.setMinimumSize(610, 620)
        self.resize(630, 660)

        self._build_ui()
        self._load_into_ui()
        self.apply_theme(self.cfg.get("theme", "dark"))

    def apply_theme(self, theme: str):
        is_dark = theme != "light"
        self.style_proxy.is_dark = is_dark
        self.setStyleSheet(DARK_QSS if is_dark else LIGHT_QSS)
        self.btn_day.blockSignals(True)
        self.btn_night.blockSignals(True)
        self.btn_day.setChecked(not is_dark)
        self.btn_night.setChecked(is_dark)
        self.btn_day.blockSignals(False)
        self.btn_night.blockSignals(False)
        self._refresh_color_buttons()

    def _on_theme_pick(self, theme: str):
        self.cfg["theme"] = theme
        self.apply_theme(theme)
        save_config(self.cfg)
        self.config_changed.emit(dict(self.cfg))

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(12, 10, 12, 10)
        main_layout.setSpacing(8)

        self.tabs = QTabWidget()

        # Переключатель День / Ночь прямо в строке вкладок!
        theme_bar = QWidget()
        tb_lay = QHBoxLayout(theme_bar)
        tb_lay.setContentsMargins(0, 2, 2, 2)
        tb_lay.setSpacing(4)
        self.btn_day = QPushButton("☀")
        self.btn_day.setCheckable(True)
        self.btn_day.setFixedSize(30, 26)
        self.btn_day.setToolTip("Дневная (светлая) тема")
        self.btn_day.clicked.connect(lambda: self._on_theme_pick("light"))

        self.btn_night = QPushButton("🌙")
        self.btn_night.setCheckable(True)
        self.btn_night.setFixedSize(30, 26)
        self.btn_night.setToolTip("Ночная (тёмная) тема")
        self.btn_night.clicked.connect(lambda: self._on_theme_pick("dark"))

        tb_lay.addWidget(self.btn_day)
        tb_lay.addWidget(self.btn_night)
        self.tabs.setCornerWidget(theme_bar, Qt.Corner.TopRightCorner)
        main_layout.addWidget(self.tabs)

        # ==================== ВКЛАДКА 1: Перевод и Офлайн ====================
        tab1 = QWidget()
        t1 = QVBoxLayout(tab1)

        grp_lang = QGroupBox("Языки и распознавание (OCR)")
        gl = QGridLayout(grp_lang)
        self.cmb_src = QComboBox()
        self.cmb_tgt = QComboBox()
        for code, title, _, _ in LANGUAGES:
            self.cmb_src.addItem(title, code)
            if code != "auto":
                self.cmb_tgt.addItem(title, code)
        self.btn_swap_lang = QPushButton("⇄")
        self.btn_swap_lang.setFixedWidth(38)
        self.btn_swap_lang.setToolTip("Поменять языки местами")
        self.btn_swap_lang.clicked.connect(self._swap_languages)

        row_lang = QHBoxLayout()
        row_lang.addWidget(QLabel("С:"))
        row_lang.addWidget(self.cmb_src, 1)
        row_lang.addWidget(self.btn_swap_lang)
        row_lang.addWidget(QLabel("На:"))
        row_lang.addWidget(self.cmb_tgt, 1)
        gl.addLayout(row_lang, 0, 0, 1, 2)

        self.chk_skip_target = QCheckBox("Пропускать слова на целевом языке (не рисовать плашку поверх русского)")
        gl.addWidget(self.chk_skip_target, 1, 0, 1, 2)

        gl.addWidget(QLabel("Движок OCR:"), 2, 0)
        self.cmb_ocr = QComboBox()
        self.cmb_ocr.addItem("Авто (Windows OCR для RU/EN/DE + RapidOCR для китайского)", "auto")
        self.cmb_ocr.addItem("Только Windows OCR (встроенный системный)", "winocr")
        self.cmb_ocr.addItem("Только RapidOCR (универсальный ONNX)", "rapidocr")
        gl.addWidget(self.cmb_ocr, 2, 1)

        self.lbl_ocr_info = QLabel(f"Активно: {self.engine.ocr_status_label()}")
        self.lbl_ocr_info.setStyleSheet("color: #8B949E; font-size: 11px;")
        gl.addWidget(self.lbl_ocr_info, 3, 0, 1, 2)
        t1.addWidget(grp_lang)

        grp_mode = QGroupBox("Режим движка перевода")
        gm = QVBoxLayout(grp_mode)
        self.rb_auto = QRadioButton("Автовыбор (сначала Онлайн, при сбое/отсутствии сети — Офлайн)")
        self.rb_online = QRadioButton("Только Онлайн (быстро, через Google, без скачивания моделей)")
        self.rb_offline = QRadioButton("Только Офлайн (локально без интернета, через Argos Translate)")
        self.mode_group = QButtonGroup(self)
        self.mode_group.addButton(self.rb_auto)
        self.mode_group.addButton(self.rb_online)
        self.mode_group.addButton(self.rb_offline)
        gm.addWidget(self.rb_auto)
        gm.addWidget(self.rb_online)
        gm.addWidget(self.rb_offline)
        t1.addWidget(grp_mode)

        grp_cache = QGroupBox("Постоянный словарь-кэш (мгновенный перевод частых слов)")
        gc = QHBoxLayout(grp_cache)
        self.lbl_cache_info = QLabel()
        self.btn_open_cache = QPushButton("📖 Открыть словарь")
        self.btn_open_cache.clicked.connect(self._open_cache_file)
        self.btn_clear_cache = QPushButton("🗑 Очистить")
        self.btn_clear_cache.clicked.connect(self._ask_clear_cache)
        gc.addWidget(self.lbl_cache_info, 1)
        gc.addWidget(self.btn_open_cache)
        gc.addWidget(self.btn_clear_cache)
        t1.addWidget(grp_cache)

        grp_off = QGroupBox("Офлайн-пакеты (установка в 1 клик)")
        go = QVBoxLayout(grp_off)
        grid_packs = QGridLayout()
        self.pack_checks: list[tuple[str, str, QCheckBox]] = []
        for idx, (sc, tc, label) in enumerate(OFFLINE_PACK_OPTIONS):
            cb = QCheckBox(label)
            if (sc, tc) in (("en", "ru"), ("zh", "ru")):
                cb.setChecked(True)
            grid_packs.addWidget(cb, idx // 2, idx % 2)
            self.pack_checks.append((sc, tc, cb))
        go.addLayout(grid_packs)

        self.btn_dl_offline = QPushButton("⬇ Скачать / Установить выбранные пакеты")
        self.btn_dl_offline.setStyleSheet(
            "QPushButton { background: #1F6FEB; color: white; border-color: #388BFD; font-weight: bold; }"
            "QPushButton:hover { background: #388BFD; }"
        )
        self.btn_dl_offline.clicked.connect(self._start_offline_download)
        go.addWidget(self.btn_dl_offline)

        self.prog_offline = QProgressBar()
        self.prog_offline.setValue(0)
        self.lbl_offline_status = QLabel("Статус: проверка пакетов...")
        self.lbl_offline_status.setStyleSheet("color: #8B949E; font-size: 11px;")
        go.addWidget(self.prog_offline)
        go.addWidget(self.lbl_offline_status)
        t1.addWidget(grp_off)
        t1.addStretch()

        self.tabs.addTab(tab1, "Перевод и Офлайн")

        # ==================== ВКЛАДКА 2: Вид и Автообновление ====================
        tab2 = QWidget()
        t2 = QVBoxLayout(tab2)

        row_prev = QHBoxLayout()
        self.btn_pin = QPushButton("📌 Закрепить перевод")
        self.btn_pin.setCheckable(True)
        self.btn_pin.toggled.connect(self.pin_toggled.emit)

        self.btn_help_test = QPushButton("❓ Помощь / Тест вида (вкл/выкл)")
        self.btn_help_test.setCheckable(True)
        self.btn_help_test.toggled.connect(self.help_overlay_toggled.emit)
        row_prev.addWidget(self.btn_pin, 1)
        row_prev.addWidget(self.btn_help_test, 1)
        t2.addLayout(row_prev)

        grp_style = QGroupBox("Внешний вид плашек (меняется в реальном времени)")
        gs = QGridLayout(grp_style)

        gs.addWidget(QLabel("Размер шрифта:"), 0, 0)
        self.sld_font = QSlider(Qt.Orientation.Horizontal)
        self.sld_font.setRange(8, 32)
        self.spn_font = QSpinBox()
        self.spn_font.setRange(8, 32)
        self.sld_font.valueChanged.connect(self.spn_font.setValue)
        self.spn_font.valueChanged.connect(self.sld_font.setValue)
        gs.addWidget(self.sld_font, 0, 1)
        gs.addWidget(self.spn_font, 0, 2)

        gs.addWidget(QLabel("Прозрачность фона (%):"), 1, 0)
        self.sld_bg_op = QSlider(Qt.Orientation.Horizontal)
        self.sld_bg_op.setRange(0, 100)
        self.spn_bg_op = QSpinBox()
        self.spn_bg_op.setRange(0, 100)
        self.sld_bg_op.valueChanged.connect(self.spn_bg_op.setValue)
        self.spn_bg_op.valueChanged.connect(self.sld_bg_op.setValue)
        gs.addWidget(self.sld_bg_op, 1, 1)
        gs.addWidget(self.spn_bg_op, 1, 2)

        self.btn_txt_color = QPushButton("Цвет текста")
        self.btn_txt_color.clicked.connect(lambda: self._pick_color("text_color", self.btn_txt_color))
        self.btn_bg_color = QPushButton("Цвет подложки")
        self.btn_bg_color.clicked.connect(lambda: self._pick_color("bg_color", self.btn_bg_color))
        gs.addWidget(self.btn_txt_color, 2, 0)
        gs.addWidget(self.btn_bg_color, 2, 1, 1, 2)

        self.chk_compact_default = QCheckBox("Компактный режим (Aa) по умолчанию для новых областей (удобно для 3ds Max)")
        gs.addWidget(self.chk_compact_default, 3, 0, 1, 3)
        t2.addWidget(grp_style)

        grp_auto = QGroupBox("Автообновление новых областей")
        ga = QGridLayout(grp_auto)

        self.chk_autorefresh = QCheckBox("Включать автообновление автоматически для каждой новой области")
        ga.addWidget(self.chk_autorefresh, 0, 0, 1, 4)

        ga.addWidget(QLabel("Интервал (сек):"), 1, 0)
        self.sld_interval = QSlider(Qt.Orientation.Horizontal)
        self.sld_interval.setRange(1, 60)
        self.btn_int_minus = QPushButton("−")
        self.btn_int_minus.setFixedSize(28, 26)
        self.spn_interval = QSpinBox()
        self.spn_interval.setRange(1, 60)
        self.spn_interval.setSuffix(" с")
        self.btn_int_plus = QPushButton("+")
        self.btn_int_plus.setFixedSize(28, 26)

        self.sld_interval.valueChanged.connect(self.spn_interval.setValue)
        self.spn_interval.valueChanged.connect(self.sld_interval.setValue)
        self.btn_int_minus.clicked.connect(lambda: self.spn_interval.setValue(max(1, self.spn_interval.value() - 1)))
        self.btn_int_plus.clicked.connect(lambda: self.spn_interval.setValue(min(60, self.spn_interval.value() + 1)))

        int_box = QHBoxLayout()
        int_box.addWidget(self.sld_interval, 1)
        int_box.addWidget(self.btn_int_minus)
        int_box.addWidget(self.spn_interval)
        int_box.addWidget(self.btn_int_plus)
        ga.addLayout(int_box, 1, 1, 1, 3)

        self.chk_show_bar = QCheckBox("Показывать мини-панель управления над выделенной областью")
        self.chk_show_prog = QCheckBox("Показывать полоску-таймер обратного отсчёта на рамке")
        ga.addWidget(self.chk_show_bar, 2, 0, 1, 4)
        ga.addWidget(self.chk_show_prog, 3, 0, 1, 4)

        ga.addWidget(QLabel("Прозрачность рамки (%):"), 4, 0)
        self.sld_brd_op = QSlider(Qt.Orientation.Horizontal)
        self.sld_brd_op.setRange(10, 100)
        self.spn_brd_op = QSpinBox()
        self.spn_brd_op.setRange(10, 100)
        self.sld_brd_op.valueChanged.connect(self.spn_brd_op.setValue)
        self.spn_brd_op.valueChanged.connect(self.sld_brd_op.setValue)
        self.btn_brd_color = QPushButton("Цвет рамки")
        self.btn_brd_color.clicked.connect(lambda: self._pick_color("border_color", self.btn_brd_color))

        ga.addWidget(self.sld_brd_op, 4, 1)
        ga.addWidget(self.spn_brd_op, 4, 2)
        ga.addWidget(self.btn_brd_color, 4, 3)
        t2.addWidget(grp_auto)
        t2.addStretch()

        self.tabs.addTab(tab2, "Вид и Автообновление")

        # ==================== ВКЛАДКА 3: Управление и Трей ====================
        tab3_scroll = QScrollArea()
        tab3_scroll.setWidgetResizable(True)
        tab3 = QWidget()
        t3 = QVBoxLayout(tab3)

        grp_sel = QGroupBox("Выделение слов, копирование и скрытие")
        gse = QGridLayout(grp_sel)

        self.cmb_mod_brush = QComboBox()
        self.cmb_mod_area = QComboBox()
        self.cmb_mod_line = QComboBox()
        for val, lbl in MODIFIER_OPTIONS:
            self.cmb_mod_brush.addItem(lbl, val)
            self.cmb_mod_area.addItem(lbl, val)
            self.cmb_mod_line.addItem(lbl, val)

        self.cmb_area_shape = QComboBox()
        self.cmb_area_shape.addItem("Прямоугольник (рамка)", "rect")
        self.cmb_area_shape.addItem("Лассо (свободный контур)", "lasso")

        gse.addWidget(QLabel("Пословный клик / Кисть (вести мышкой):"), 0, 0)
        gse.addWidget(self.cmb_mod_brush, 0, 1)
        gse.addWidget(QLabel("Выделение областью:"), 1, 0)
        area_row = QHBoxLayout()
        area_row.addWidget(self.cmb_mod_area, 1)
        area_row.addWidget(self.cmb_area_shape, 1)
        gse.addLayout(area_row, 1, 1)
        gse.addWidget(QLabel("Выделение целыми строками:"), 2, 0)
        gse.addWidget(self.cmb_mod_line, 2, 1)

        self.chk_close_copy = QCheckBox("Закрывать перевод сразу после копирования (Вариант 1)")
        self.chk_dismiss_click = QCheckBox("Скрывать перевод при клике мышкой мимо (иначе закрытие только по Esc / ✕)")
        gse.addWidget(self.chk_close_copy, 3, 0, 1, 2)
        gse.addWidget(self.chk_dismiss_click, 4, 0, 1, 2)
        t3.addWidget(grp_sel)

        grp_tray = QGroupBox("Значок в трее (возле часов)")
        gt = QGridLayout(grp_tray)
        gt.addWidget(QLabel("Действие по быстрому клику:"), 0, 0)
        self.cmb_tray_act = QComboBox()
        self.cmb_tray_act.addItem("Выделить область мышкой", "region")
        self.cmb_tray_act.addItem("Перевести весь экран", "fullscreen")
        self.cmb_tray_act.addItem("Повторить последнюю область", "last_region")
        gt.addWidget(self.cmb_tray_act, 0, 1)

        self.chk_swap_tray = QCheckBox("Поменять кнопки трея местами")
        self.lbl_tray_hint = QLabel("По умолчанию: ЛКМ — быстрый перевод, ПКМ — расширенное меню.")
        self.lbl_tray_hint.setWordWrap(True)
        self.lbl_tray_hint.setStyleSheet("color: #8B949E; font-size: 11px;")
        gt.addWidget(self.chk_swap_tray, 1, 0, 1, 2)
        gt.addWidget(self.lbl_tray_hint, 2, 0, 1, 2)
        t3.addWidget(grp_tray)

        grp_hk = QGroupBox("Горячие клавиши (работают в любой раскладке RU/EN/DE)")
        gh = QGridLayout(grp_hk)
        self.hk_region = HotkeyEdit()
        self.hk_screen = HotkeyEdit()
        self.hk_auto = HotkeyEdit()
        self.hk_hide = HotkeyEdit()
        self.hk_pin = HotkeyEdit()

        gh.addWidget(QLabel("Выделить новую область:"), 0, 0)
        gh.addWidget(self.hk_region, 0, 1)
        gh.addWidget(QLabel("Перевести экран / последнюю область:"), 1, 0)
        gh.addWidget(self.hk_screen, 1, 1)
        gh.addWidget(QLabel("Вкл / Выкл автообновление:"), 2, 0)
        gh.addWidget(self.hk_auto, 2, 1)
        gh.addWidget(QLabel("Скрыть / Показать перевод (До/После):"), 3, 0)
        gh.addWidget(self.hk_hide, 3, 1)
        gh.addWidget(QLabel("Закрепить / открепить предпросмотр:"), 4, 0)
        gh.addWidget(self.hk_pin, 4, 1)

        row_hk_btn = QHBoxLayout()
        self.btn_apply_hk = QPushButton("Применить клавиши")
        self.btn_apply_hk.clicked.connect(self._apply_hotkeys_from_ui)
        self.btn_reset_hk = QPushButton("Сбросить по умолчанию")
        self.btn_reset_hk.clicked.connect(self._reset_hotkeys)
        row_hk_btn.addWidget(self.btn_apply_hk)
        row_hk_btn.addWidget(self.btn_reset_hk)
        gh.addLayout(row_hk_btn, 5, 0, 1, 2)
        t3.addWidget(grp_hk)
        t3.addStretch()

        tab3_scroll.setWidget(tab3)
        self.tabs.addTab(tab3_scroll, "Управление и Трей")

        # ==================== НИЖНЯЯ ПАНЕЛЬ ====================
        status_row = QHBoxLayout()
        self.lbl_status = QLabel("Готов к работе")
        self.lbl_status.setStyleSheet("color: #2EA043; font-size: 12px; font-weight: bold;")
        self.lbl_version = QLabel(f"Версия {APP_VERSION}")
        self.lbl_version.setStyleSheet("color: #8B949E; font-size: 11px;")
        status_row.addWidget(self.lbl_status, 1)
        status_row.addWidget(self.lbl_version)
        main_layout.addLayout(status_row)

        bottom = QHBoxLayout()
        self.btn_go = QPushButton("🔍 Выделить область")
        self.btn_go.setStyleSheet(
            "QPushButton { background: #238636; color: white; border-color: #2EA043; font-weight: bold; }"
            "QPushButton:hover { background: #2EA043; }"
        )
        self.btn_go.clicked.connect(self.request_region_translate.emit)

        self.btn_hide = QPushButton("Свернуть в трей")
        self.btn_hide.clicked.connect(self.hide)

        self.btn_quit = QPushButton("Выход из программы")
        self.btn_quit.setStyleSheet(
            "QPushButton { background: #A4262C; color: white; border-color: #C42B1C; }"
            "QPushButton:hover { background: #D13438; }"
        )
        self.btn_quit.clicked.connect(self.request_quit.emit)

        bottom.addWidget(self.btn_go, 1)
        bottom.addWidget(self.btn_hide)
        bottom.addWidget(self.btn_quit)
        main_layout.addLayout(bottom)

        # Подключаем живое обновление настроек
        for sig in (
            self.cmb_src.currentIndexChanged, self.cmb_tgt.currentIndexChanged,
            self.chk_skip_target.toggled, self.cmb_ocr.currentIndexChanged,
            self.rb_auto.toggled, self.rb_online.toggled, self.rb_offline.toggled,
            self.spn_font.valueChanged, self.spn_bg_op.valueChanged,
            self.chk_compact_default.toggled, self.chk_autorefresh.toggled,
            self.spn_interval.valueChanged, self.chk_show_bar.toggled,
            self.chk_show_prog.toggled, self.spn_brd_op.valueChanged,
            self.cmb_mod_brush.currentIndexChanged, self.cmb_mod_area.currentIndexChanged,
            self.cmb_mod_line.currentIndexChanged, self.cmb_area_shape.currentIndexChanged,
            self.chk_close_copy.toggled, self.chk_dismiss_click.toggled,
            self.cmb_tray_act.currentIndexChanged, self.chk_swap_tray.toggled,
        ):
            sig.connect(self._emit_change)

        self.refresh_cache_count()
        QTimer.singleShot(300, self.refresh_installed_packs_status)

    def _set_btn_color_preview(self, btn: QPushButton, hex_color: str, title: str):
        c = QColor(hex_color)
        lum = 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()
        txt = "#000000" if lum > 140 else "#FFFFFF"
        btn.setText(f"{title}: {hex_color.upper()}")
        btn.setStyleSheet(
            f"QPushButton {{ background: {hex_color}; color: {txt}; border: 1px solid #666; "
            f"border-radius: 5px; padding: 6px 10px; font-weight: bold; }}"
        )

    def _refresh_color_buttons(self):
        self._set_btn_color_preview(self.btn_txt_color, self.cfg["text_color"], "Цвет текста")
        self._set_btn_color_preview(self.btn_bg_color, self.cfg["bg_color"], "Цвет подложки")
        self._set_btn_color_preview(self.btn_brd_color, self.cfg["border_color"], "Цвет рамки")

    def _pick_color(self, key: str, btn: QPushButton):
        col = QColorDialog.getColor(QColor(self.cfg[key]), self, "Выберите цвет")
        if col.isValid():
            self.cfg[key] = col.name()
            self._refresh_color_buttons()
            save_config(self.cfg)
            self.config_changed.emit(dict(self.cfg))

    def _swap_languages(self):
        src = self.cmb_src.currentData()
        tgt = self.cmb_tgt.currentData()
        if src == "auto":
            return
        idx_s = self.cmb_src.findData(tgt)
        idx_t = self.cmb_tgt.findData(src)
        if idx_s >= 0 and idx_t >= 0:
            self.cmb_src.setCurrentIndex(idx_s)
            self.cmb_tgt.setCurrentIndex(idx_t)

    def _open_cache_file(self):
        if not os.path.exists(DICT_CACHE_PATH):
            self.cache.clear()
        try:
            os.startfile(DICT_CACHE_PATH)
        except Exception as e:
            QMessageBox.information(self, APP_NAME, f"Файл словаря: {DICT_CACHE_PATH}\n({e})")

    def _ask_clear_cache(self):
        res = QMessageBox.question(
            self, APP_NAME,
            "Очистить накопленный словарь-кэш переводов?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if res == QMessageBox.StandardButton.Yes:
            self.clear_cache_clicked.emit()
            self.refresh_cache_count()

    def refresh_cache_count(self):
        self.lbl_cache_info.setText(f"Сохранено фраз в dictionary_cache.json: {self.cache.count()}")

    def _block_all(self, flag: bool):
        for w in (
            self.cmb_src, self.cmb_tgt, self.chk_skip_target, self.cmb_ocr,
            self.rb_auto, self.rb_online, self.rb_offline,
            self.spn_font, self.sld_font, self.spn_bg_op, self.sld_bg_op,
            self.chk_compact_default, self.chk_autorefresh, self.spn_interval, self.sld_interval,
            self.chk_show_bar, self.chk_show_prog, self.spn_brd_op, self.sld_brd_op,
            self.cmb_mod_brush, self.cmb_mod_area, self.cmb_mod_line, self.cmb_area_shape,
            self.chk_close_copy, self.chk_dismiss_click, self.cmb_tray_act, self.chk_swap_tray
        ):
            w.blockSignals(flag)

    def _set_combo(self, cmb: QComboBox, val):
        idx = cmb.findData(val)
        if idx >= 0:
            cmb.setCurrentIndex(idx)

    def _load_into_ui(self):
        self._block_all(True)
        self._set_combo(self.cmb_src, self.cfg["source_lang"])
        self._set_combo(self.cmb_tgt, self.cfg["target_lang"])
        self.chk_skip_target.setChecked(bool(self.cfg["skip_target_lang"]))
        self._set_combo(self.cmb_ocr, self.cfg["ocr_mode"])

        mode = self.cfg["engine_mode"]
        self.rb_auto.setChecked(mode == "auto")
        self.rb_online.setChecked(mode == "online")
        self.rb_offline.setChecked(mode == "offline")

        self.spn_font.setValue(int(self.cfg["font_size"]))
        self.sld_font.setValue(int(self.cfg["font_size"]))
        self.spn_bg_op.setValue(int(self.cfg["bg_opacity"]))
        self.sld_bg_op.setValue(int(self.cfg["bg_opacity"]))
        self.chk_compact_default.setChecked(bool(self.cfg["compact_by_default"]))

        self.chk_autorefresh.setChecked(bool(self.cfg["auto_refresh"]))
        self.spn_interval.setValue(int(self.cfg["refresh_interval"]))
        self.sld_interval.setValue(int(self.cfg["refresh_interval"]))
        self.chk_show_bar.setChecked(bool(self.cfg["show_region_bar"]))
        self.chk_show_prog.setChecked(bool(self.cfg["show_progress_bar"]))
        self.spn_brd_op.setValue(int(self.cfg["border_opacity"]))
        self.sld_brd_op.setValue(int(self.cfg["border_opacity"]))

        self._set_combo(self.cmb_mod_brush, self.cfg["mod_brush"])
        self._set_combo(self.cmb_mod_area, self.cfg["mod_area"])
        self._set_combo(self.cmb_mod_line, self.cfg["mod_line"])
        self._set_combo(self.cmb_area_shape, self.cfg["area_select_shape"])
        self.chk_close_copy.setChecked(bool(self.cfg["close_after_copy"]))
        self.chk_dismiss_click.setChecked(bool(self.cfg["dismiss_on_click"]))

        self._set_combo(self.cmb_tray_act, self.cfg["tray_action"])
        self.chk_swap_tray.setChecked(bool(self.cfg["swap_tray_buttons"]))
        self._update_tray_hint()

        self.hk_region.setText(self.cfg["hotkey_region"])
        self.hk_screen.setText(self.cfg["hotkey_screen"])
        self.hk_auto.setText(self.cfg["hotkey_autorefresh"])
        self.hk_hide.setText(self.cfg["hotkey_toggle_hide"])
        self.hk_pin.setText(self.cfg["hotkey_pin"])
        self._refresh_color_buttons()
        self._block_all(False)

    def _update_tray_hint(self):
        if self.chk_swap_tray.isChecked():
            self.lbl_tray_hint.setText("Инверсия включена: ПКМ — быстрый перевод, ЛКМ — расширенное меню.")
        else:
            self.lbl_tray_hint.setText("По умолчанию: ЛКМ — быстрый перевод, ПКМ — расширенное меню.")

    def sync_external_config(self, cfg: dict):
        self.cfg = dict(cfg)
        self._load_into_ui()

    def sync_pin_button(self, pinned: bool):
        self.btn_pin.blockSignals(True)
        self.btn_pin.setChecked(pinned)
        self.btn_pin.blockSignals(False)

    def sync_help_button(self, active: bool):
        self.btn_help_test.blockSignals(True)
        self.btn_help_test.setChecked(active)
        self.btn_help_test.blockSignals(False)

    def _emit_change(self, *_args):
        self.cfg["source_lang"] = self.cmb_src.currentData()
        self.cfg["target_lang"] = self.cmb_tgt.currentData()
        self.cfg["skip_target_lang"] = self.chk_skip_target.isChecked()
        self.cfg["ocr_mode"] = self.cmb_ocr.currentData()

        if self.rb_online.isChecked():
            self.cfg["engine_mode"] = "online"
        elif self.rb_offline.isChecked():
            self.cfg["engine_mode"] = "offline"
        else:
            self.cfg["engine_mode"] = "auto"

        self.cfg["font_size"] = self.spn_font.value()
        self.cfg["bg_opacity"] = self.spn_bg_op.value()
        self.cfg["compact_by_default"] = self.chk_compact_default.isChecked()
        self.cfg["auto_refresh"] = self.chk_autorefresh.isChecked()
        self.cfg["refresh_interval"] = self.spn_interval.value()
        self.cfg["show_region_bar"] = self.chk_show_bar.isChecked()
        self.cfg["show_progress_bar"] = self.chk_show_prog.isChecked()
        self.cfg["border_opacity"] = self.spn_brd_op.value()

        self.cfg["mod_brush"] = self.cmb_mod_brush.currentData()
        self.cfg["mod_area"] = self.cmb_mod_area.currentData()
        self.cfg["mod_line"] = self.cmb_mod_line.currentData()
        self.cfg["area_select_shape"] = self.cmb_area_shape.currentData()
        self.cfg["close_after_copy"] = self.chk_close_copy.isChecked()
        self.cfg["dismiss_on_click"] = self.chk_dismiss_click.isChecked()

        self.cfg["tray_action"] = self.cmb_tray_act.currentData()
        self.cfg["swap_tray_buttons"] = self.chk_swap_tray.isChecked()
        self._update_tray_hint()

        save_config(self.cfg)
        self.config_changed.emit(dict(self.cfg))

    def _apply_hotkeys_from_ui(self):
        for key, widget in (
            ("hotkey_region", self.hk_region),
            ("hotkey_screen", self.hk_screen),
            ("hotkey_autorefresh", self.hk_auto),
            ("hotkey_toggle_hide", self.hk_hide),
            ("hotkey_pin", self.hk_pin),
        ):
            seq = widget.text().strip()
            if seq:
                self.cfg[key] = seq
        save_config(self.cfg)
        self.hotkeys_changed.emit()
        self.set_status("Горячие клавиши применены")

    def _reset_hotkeys(self):
        for key in ("hotkey_region", "hotkey_screen", "hotkey_autorefresh", "hotkey_toggle_hide", "hotkey_pin"):
            self.cfg[key] = DEFAULT_CONFIG[key]
        self._load_into_ui()
        save_config(self.cfg)
        self.hotkeys_changed.emit()
        self.set_status("Горячие клавиши сброшены по умолчанию")

    def refresh_installed_packs_status(self):
        try:
            import argostranslate.package as ap
            pkgs = ap.get_installed_packages()
            if not pkgs:
                self.lbl_offline_status.setText("Офлайн-пакеты ещё не скачаны. Отметь нужные языки выше и нажми «Скачать».")
            else:
                names = ", ".join(f"{p.from_code.upper()}→{p.to_code.upper()}" for p in pkgs)
                self.lbl_offline_status.setText(f"Установлены офлайн-пакеты: {names}")
        except ImportError:
            self.lbl_offline_status.setText("Офлайн-движок ещё не установлен. При нажатии «Скачать» установится сам.")
        except Exception as e:
            self.lbl_offline_status.setText(f"Статус офлайн: {e}")

    def _start_offline_download(self):
        selected = [(sc, tc) for sc, tc, cb in self.pack_checks if cb.isChecked()]
        if not selected:
            QMessageBox.information(self, APP_NAME, "Отметь галочками хотя бы один языковой пакет.")
            return
        self.btn_dl_offline.setEnabled(False)
        self.prog_offline.setValue(0)
        self._installer = OfflineInstallerWorker(selected)
        self._installer.progress.connect(self._on_dl_progress)
        self._installer.finished_all.connect(self._on_dl_done)
        self._installer.start()

    def _on_dl_progress(self, pct: int, msg: str):
        self.prog_offline.setValue(pct)
        self.lbl_offline_status.setText(msg)

    def _on_dl_done(self, ok: bool, msg: str):
        self.btn_dl_offline.setEnabled(True)
        self.lbl_offline_status.setText(msg)
        self.refresh_installed_packs_status()
        if ok:
            QMessageBox.information(self, APP_NAME, msg)
        else:
            QMessageBox.warning(self, APP_NAME, msg)

    def set_status(self, text: str, is_error: bool = False):
        color = "#F85149" if is_error else "#2EA043"
        self.lbl_status.setStyleSheet(f"color: {color}; font-size: 12px; font-weight: bold;")
        self.lbl_status.setText(text)

    def closeEvent(self, event):
        event.ignore()
        self.hide()


# =============================================================================
# ГЛАВНЫЙ КОНТРОЛЛЕР ПРИЛОЖЕНИЯ
# =============================================================================

class ScreenTranslatorApp:
    HK_REGION = 101
    HK_SCREEN = 102
    HK_AUTO = 103
    HK_PIN = 104
    HK_HIDE = 105

    HELP_REGION_ID = -999
    FULLSCREEN_REGION_ID = -1

    def __init__(self, app: QApplication, style_proxy: FluentIndicatorStyle):
        self.app = app
        self.app.setQuitOnLastWindowClosed(False)
        self.cfg = load_config()
        self.cache = DictionaryCache(DICT_CACHE_PATH)
        self.engine = TranslationEngine(self.cache)

        self.sessions: dict[int, RegionSession] = {}
        self._next_region_id = 1
        self.last_region_rect: Optional[QRect] = None
        self._adding_extra_region = False
        self.is_pinned = False
        self.help_active = False
        self.global_hidden = False
        self._fs_worker: Optional[TranslateWorker] = None

        self.copy_bar = CopyPopupBar()
        self.overlay = TranslationOverlay(self.copy_bar)
        self.overlay.copied_done.connect(self._on_copied)

        self.selector = RegionSelector()
        self.selector.region_selected.connect(self._on_region_selected)
        self.selector.cancelled.connect(self._on_selector_cancelled)

        self.settings = SettingsWindow(self.cfg, style_proxy, self.cache, self.engine)
        self.settings.config_changed.connect(self._on_config_changed)
        self.settings.hotkeys_changed.connect(self._register_all_hotkeys)
        self.settings.request_region_translate.connect(lambda: self.start_region_selection(add_mode=False))
        self.settings.help_overlay_toggled.connect(self.toggle_help_overlay)
        self.settings.pin_toggled.connect(self._on_pin_toggled)
        self.settings.clear_cache_clicked.connect(self.cache.clear)
        self.settings.request_quit.connect(self.quit_app)

        # Трей (без setContextMenu, чтобы идеально работала инверсия ЛКМ / ПКМ)
        self.tray = QSystemTrayIcon(self._make_tray_icon(), self.app)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()
        self._update_tray_tooltip()

        # Глобальные горячие клавиши
        self._hk_filter = NativeHotkeyFilter(self._on_hotkey)
        self.app.installNativeEventFilter(self._hk_filter)
        self._register_all_hotkeys()

        # Таймер ввода (35 мс)
        self._prev_buttons: dict[int, bool] = {}
        self._prev_keys: dict[int, bool] = {}
        self._overlay_shown_at = 0.0
        self.input_timer = QTimer()
        self.input_timer.setInterval(35)
        self.input_timer.timeout.connect(self._poll_input)
        self.input_timer.start()

        # Таймер автообновления и анимации загрузки всех областей (40 мс)
        self.tick_timer = QTimer()
        self.tick_timer.setInterval(40)
        self.tick_timer.timeout.connect(self._on_tick)
        self.tick_timer.start()

        self.settings.show()

    def _make_tray_icon(self) -> QIcon:
        pm = QPixmap(64, 64)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(QColor("#0078D7"))
        p.setPen(QPen(QColor("#58C4FF"), 3))
        p.drawRoundedRect(4, 4, 56, 56, 14, 14)
        p.setPen(QColor("#FFFFFF"))
        p.setFont(QFont("Segoe UI", 26, QFont.Weight.Bold))
        p.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, "A文")
        p.end()
        return QIcon(pm)

    def _update_tray_tooltip(self):
        if self.cfg["swap_tray_buttons"]:
            self.tray.setToolTip(f"{APP_NAME}\nПКМ — перевод • ЛКМ — меню")
        else:
            self.tray.setToolTip(f"{APP_NAME}\nЛКМ — перевод • ПКМ — меню")

    def _register_all_hotkeys(self):
        for hid in (self.HK_REGION, self.HK_SCREEN, self.HK_AUTO, self.HK_PIN, self.HK_HIDE):
            WinAPI.unregister_hotkey(hid)
        WinAPI.register_hotkey(self.HK_REGION, self.cfg["hotkey_region"])
        WinAPI.register_hotkey(self.HK_SCREEN, self.cfg["hotkey_screen"])
        WinAPI.register_hotkey(self.HK_AUTO, self.cfg["hotkey_autorefresh"])
        WinAPI.register_hotkey(self.HK_PIN, self.cfg["hotkey_pin"])
        WinAPI.register_hotkey(self.HK_HIDE, self.cfg["hotkey_toggle_hide"])

    def _on_hotkey(self, hotkey_id: int):
        if hotkey_id == self.HK_REGION:
            self.start_region_selection(add_mode=False)
        elif hotkey_id == self.HK_SCREEN:
            self.translate_screen_or_last()
        elif hotkey_id == self.HK_AUTO:
            self.toggle_global_autorefresh()
        elif hotkey_id == self.HK_PIN:
            self.is_pinned = not self.is_pinned
            self.settings.sync_pin_button(self.is_pinned)
            self.settings.set_status(f"Закрепление перевода: {'ВКЛ' if self.is_pinned else 'ВЫКЛ'}")
        elif hotkey_id == self.HK_HIDE:
            self.toggle_hide_all_translations()

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason):
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self._open_settings()
            return
        swap = bool(self.cfg["swap_tray_buttons"])
        is_quick = (
            (reason == QSystemTrayIcon.ActivationReason.Trigger and not swap)
            or (reason == QSystemTrayIcon.ActivationReason.Context and swap)
        )
        is_menu = (
            (reason == QSystemTrayIcon.ActivationReason.Context and not swap)
            or (reason == QSystemTrayIcon.ActivationReason.Trigger and swap)
        )
        if is_quick:
            act = self.cfg["tray_action"]
            if act == "fullscreen":
                self.translate_fullscreen()
            elif act == "last_region" and self.last_region_rect is not None:
                self._create_or_replace_region(self.last_region_rect, add_mode=False)
            else:
                self.start_region_selection(add_mode=False)
        elif is_menu:
            self._show_tray_menu()

    def _show_tray_menu(self):
        menu = QMenu()
        is_dark = self.cfg.get("theme", "dark") != "light"
        if is_dark:
            menu.setStyleSheet(
                "QMenu { background: #1F242E; color: #E6EDF3; border: 1px solid #3A424E; padding: 4px; }"
                "QMenu::item { padding: 6px 18px; border-radius: 4px; }"
                "QMenu::item:selected { background: #0078D7; color: #FFF; }"
                "QMenu::separator { height: 1px; background: #343B46; margin: 4px 8px; }"
            )
        else:
            menu.setStyleSheet(
                "QMenu { background: #FFFFFF; color: #1F2328; border: 1px solid #D0D7DE; padding: 4px; }"
                "QMenu::item { padding: 6px 18px; border-radius: 4px; }"
                "QMenu::item:selected { background: #0969DA; color: #FFF; }"
                "QMenu::separator { height: 1px; background: #D0D7DE; margin: 4px 8px; }"
            )

        act_settings = QAction(f"⚙ Открыть настройки ({APP_VERSION})", menu)
        act_settings.triggered.connect(self._open_settings)
        menu.addAction(act_settings)
        menu.addSeparator()

        act_reg = QAction(f"✂ Выделить новую область ({self.cfg['hotkey_region']})", menu)
        act_reg.triggered.connect(lambda: self.start_region_selection(add_mode=False))
        menu.addAction(act_reg)

        act_add = QAction("＋ Добавить ещё одну область", menu)
        act_add.triggered.connect(lambda: self.start_region_selection(add_mode=True))
        menu.addAction(act_add)

        act_scr = QAction(f"🖥 Перевести весь экран ({self.cfg['hotkey_screen']})", menu)
        act_scr.triggered.connect(self.translate_fullscreen)
        menu.addAction(act_scr)

        act_last = QAction("🔄 Повторить последнюю область", menu)
        act_last.setEnabled(self.last_region_rect is not None)
        act_last.triggered.connect(
            lambda: self._create_or_replace_region(self.last_region_rect, add_mode=False)
            if self.last_region_rect else None
        )
        menu.addAction(act_last)
        menu.addSeparator()

        act_auto = QAction(f"⏱ Автообновление по умолчанию ({self.cfg['hotkey_autorefresh']})", menu)
        act_auto.setCheckable(True)
        act_auto.setChecked(bool(self.cfg["auto_refresh"]))
        act_auto.triggered.connect(self.toggle_global_autorefresh)
        menu.addAction(act_auto)

        act_hide = QAction(f"👁 Скрыть / Показать перевод ({self.cfg['hotkey_toggle_hide']})", menu)
        act_hide.triggered.connect(self.toggle_hide_all_translations)
        menu.addAction(act_hide)

        act_pin = QAction(f"📌 Закрепить предпросмотр ({self.cfg['hotkey_pin']})", menu)
        act_pin.setCheckable(True)
        act_pin.setChecked(self.is_pinned)
        act_pin.triggered.connect(lambda ch: self._set_pinned(ch))
        menu.addAction(act_pin)

        sub_mode = menu.addMenu("🌐 Режим перевода")
        for m_code, m_title in (
            ("auto", "Автовыбор (Онлайн → Офлайн)"),
            ("online", "Только Онлайн"),
            ("offline", "Только Офлайн"),
        ):
            am = QAction(m_title, sub_mode)
            am.setCheckable(True)
            am.setChecked(self.cfg["engine_mode"] == m_code)
            am.triggered.connect(lambda _ch, mc=m_code: self._set_engine_mode_from_tray(mc))
            sub_mode.addAction(am)

        menu.addSeparator()
        act_clear = QAction("✕ Закрыть все области (Esc)", menu)
        act_clear.triggered.connect(self.dismiss_all)
        menu.addAction(act_clear)

        act_quit = QAction("🚪 Выход из программы", menu)
        act_quit.triggered.connect(self.quit_app)
        menu.addAction(act_quit)

        menu.exec(QCursor.pos())

    def _open_settings(self):
        self.settings.showNormal()
        self.settings.raise_()
        self.settings.activateWindow()

    def _set_pinned(self, pinned: bool):
        self.is_pinned = pinned
        self.settings.sync_pin_button(pinned)

    def _set_engine_mode_from_tray(self, mode: str):
        self.cfg["engine_mode"] = mode
        save_config(self.cfg)
        self.settings.sync_external_config(self.cfg)
        self.settings.set_status(f"Режим перевода переключён: {mode}")

    def toggle_global_autorefresh(self):
        new_state = not bool(self.cfg["auto_refresh"])
        self.cfg["auto_refresh"] = new_state
        save_config(self.cfg)
        self.settings.sync_external_config(self.cfg)
        for sess in self.sessions.values():
            sess.auto_refresh = new_state
            sess.elapsed_ms = 0
            sess.sync_ui(self.cfg)
        self.settings.set_status(f"Автообновление: {'ВКЛ' if new_state else 'ВЫКЛ'}")

    def toggle_hide_all_translations(self):
        if not self.sessions and self.FULLSCREEN_REGION_ID not in self.overlay.blocks_by_region:
            return
        self.global_hidden = not self.global_hidden
        for rid, sess in self.sessions.items():
            sess.eye_toggle_hidden = self.global_hidden
            sess.sync_ui(self.cfg)
            self.overlay.set_region_hidden(rid, sess.is_hidden)
            if not sess.is_hidden:
                # Мгновенно вернули старый перевод и сразу обновляем в фоне!
                sess.last_captured_img = None
                self._translate_session(sess, check_diff=False)
        if self.FULLSCREEN_REGION_ID in self.overlay.blocks_by_region:
            self.overlay.set_region_hidden(self.FULLSCREEN_REGION_ID, self.global_hidden)
        self.settings.set_status(
            "Перевод скрыт (показан оригинал)" if self.global_hidden else "Перевод показан и обновляется..."
        )

    def _on_config_changed(self, new_cfg: dict):
        self.cfg = new_cfg
        self._update_tray_tooltip()
        self.overlay.apply_config(self.cfg)
        for sess in self.sessions.values():
            sess.sync_ui(self.cfg)
        if self.help_active:
            self._render_help_overlay()

    def _on_pin_toggled(self, pinned: bool):
        self.is_pinned = pinned

    def _on_copied(self):
        self.settings.set_status("Текст скопирован в буфер обмена")
        if self.cfg.get("close_after_copy", False):
            QTimer.singleShot(250, self.dismiss_all)

    # ---------------- Помощь / Тест вида (вкл/выкл) ----------------

    def toggle_help_overlay(self, active: bool):
        self.help_active = active
        if active:
            self._snapshot_input_state()
            self._render_help_overlay()
            self.settings.set_status("Показана шпаргалка — двигай ползунки и пробуй выделение!")
        else:
            self.overlay.remove_region(self.HELP_REGION_ID)
            self.settings.set_status("Шпаргалка скрыта")

    def _render_help_overlay(self):
        prim = QGuiApplication.primaryScreen().geometry()
        cx = prim.x() + 60
        cy = prim.y() + 80
        m_brush = self.cfg["mod_brush"].upper()
        m_area = self.cfg["mod_area"].upper()
        m_line = self.cfg["mod_line"].upper()
        shape_ru = "Лассо" if self.cfg["area_select_shape"] == "lasso" else "Прямоугольник"

        lines = [
            f"ScreenTranslator Pro {APP_VERSION} — Тест вида и шпаргалка по управлению",
            f"• {self.cfg['hotkey_region']} — выделить область   |   {self.cfg['hotkey_screen']} — весь экран / последняя область",
            f"• {self.cfg['hotkey_toggle_hide']} — скрыть/показать перевод   |   {self.cfg['hotkey_autorefresh']} — автообновление   |   Esc — закрыть всё",
            f"• {m_brush} + клик или протяжка мышкой — выделение слов кистью",
            f"• {m_area} + протяжка — выделение областью ({shape_ru})",
            f"• {m_line} + клик/протяжка — выделение целыми строками и предложениями",
            "• На мини-панели: ⠿ тащить область | Aa компактный шрифт | 👁 До/После | 📷 скриншот | ＋ новая область",
        ]
        demo_blocks = [
            TranslatedBlock(self.HELP_REGION_ID, QRect(cx, cy + i * 38, 620, 28), txt, txt, False)
            for i, txt in enumerate(lines)
        ]
        self.overlay.set_region_blocks(self.HELP_REGION_ID, demo_blocks, self.cfg)

    # ---------------- Захват экрана без мелькания и без блокировки PrintScreen ----------------

    def _set_all_exclude_capture(self, exclude: bool) -> bool:
        ok = True
        wins = [self.overlay, self.copy_bar]
        for s in self.sessions.values():
            wins.extend([s.frame, s.bar])
        for w in wins:
            if w.isVisible():
                if not WinAPI.set_exclude_from_capture(int(w.winId()), exclude):
                    ok = False
        return ok

    def _capture_clean(self, rect: QRect) -> tuple[np.ndarray, float]:
        """Временно (на ~15 мс) скрывает оверлей от нашего захвата, не мешая PrintScreen!"""
        exclude_ok = self._set_all_exclude_capture(True)
        temp_hidden = []
        if not exclude_ok:
            for w in [self.overlay, self.copy_bar] + [x for s in self.sessions.values() for x in (s.frame, s.bar)]:
                if w.isVisible():
                    w.hide()
                    temp_hidden.append(w)
            QApplication.processEvents()
            time.sleep(0.02)

        rgb, dpr = capture_virtual_rect(rect)

        if exclude_ok:
            self._set_all_exclude_capture(False)
        else:
            for w in temp_hidden:
                w.show()
        return rgb, dpr

    # ---------------- Управление областями ----------------

    def start_region_selection(self, add_mode: bool = False):
        self._adding_extra_region = add_mode
        if not add_mode:
            self._clear_all_sessions_only()
        self.selector.start()

    def _on_selector_cancelled(self):
        self._adding_extra_region = False

    def _on_region_selected(self, rect: QRect):
        self.last_region_rect = QRect(rect)
        self._create_or_replace_region(rect, add_mode=self._adding_extra_region)
        self._adding_extra_region = False

    def _clear_all_sessions_only(self):
        for rid in list(self.sessions.keys()):
            self.sessions[rid].close()
            self.overlay.remove_region(rid)
        self.sessions.clear()
        self.overlay.remove_region(self.FULLSCREEN_REGION_ID)

    def _create_or_replace_region(self, rect: QRect, add_mode: bool):
        if not add_mode:
            self._clear_all_sessions_only()

        rid = self._next_region_id
        self._next_region_id += 1
        sess = RegionSession(rid, rect, self.cfg)
        self.sessions[rid] = sess

        # Подключаем сигналы мини-панели и рамки
        sess.bar.auto_toggled.connect(lambda val, r=rid: self._on_session_auto_toggled(r, val))
        sess.bar.interval_changed.connect(lambda val, r=rid: self._on_session_interval_changed(r, val))
        sess.bar.compact_toggled.connect(lambda val, r=rid: self._on_session_compact_toggled(r, val))
        sess.bar.eye_hold_started.connect(lambda r=rid: self._on_session_eye_hold(r, True))
        sess.bar.eye_hold_ended.connect(lambda r=rid: self._on_session_eye_hold(r, False))
        sess.bar.eye_toggle_clicked.connect(lambda r=rid: self._on_session_eye_toggle(r))
        sess.bar.screenshot_clicked.connect(lambda r=rid: self._copy_region_screenshot(r))
        sess.bar.refresh_now.connect(lambda r=rid: self._force_refresh_session(r))
        sess.bar.add_region_clicked.connect(lambda: self.start_region_selection(add_mode=True))
        sess.bar.close_clicked.connect(lambda r=rid: self._close_session(r))
        sess.bar.region_moving.connect(lambda delta, r=rid: self._on_session_moving(r, delta))
        sess.bar.region_moved.connect(lambda r=rid: self._on_session_moved_or_resized(r))

        sess.frame.region_resizing.connect(lambda new_r, r=rid: self._on_session_resizing(r, new_r))
        sess.frame.region_resized.connect(lambda new_r, r=rid: self._on_session_resized(r, new_r))

        # Сразу показываем рамку и индикацию загрузки (чтобы было видно процесс даже при свёрнутых настройках!)
        sess.is_busy = True
        sess.sync_ui(self.cfg)
        self._translate_session(sess, check_diff=False, already_marked_busy=True)

    def _on_session_auto_toggled(self, rid: int, enabled: bool):
        sess = self.sessions.get(rid)
        if not sess:
            return
        sess.auto_refresh = enabled
        sess.elapsed_ms = 0
        sess.sync_ui(self.cfg)

    def _on_session_interval_changed(self, rid: int, interval: int):
        sess = self.sessions.get(rid)
        if not sess:
            return
        sess.refresh_interval = max(1, interval)
        sess.elapsed_ms = 0

    def _on_session_compact_toggled(self, rid: int, compact: bool):
        sess = self.sessions.get(rid)
        if not sess:
            return
        sess.compact_mode = compact
        self.overlay.set_region_compact(rid, compact)

    def _on_session_eye_hold(self, rid: int, holding: bool):
        sess = self.sessions.get(rid)
        if not sess:
            return
        sess.eye_hold_hidden = holding
        self.overlay.set_region_hidden(rid, sess.is_hidden)
        if not holding and not sess.is_hidden:
            sess.last_captured_img = None
            self._translate_session(sess, check_diff=False)

    def _on_session_eye_toggle(self, rid: int):
        sess = self.sessions.get(rid)
        if not sess:
            return
        sess.eye_toggle_hidden = not sess.eye_toggle_hidden
        sess.sync_ui(self.cfg)
        self.overlay.set_region_hidden(rid, sess.is_hidden)
        if not sess.is_hidden:
            sess.last_captured_img = None
            self._translate_session(sess, check_diff=False)

    def _copy_region_screenshot(self, rid: int):
        sess = self.sessions.get(rid)
        if not sess:
            return
        # Временно прячем саму мини-панель, чтобы на скрине был только экран + перевод!
        sess.bar.hide()
        sess.frame.hide()
        QApplication.processEvents()
        time.sleep(0.03)
        pm = capture_virtual_pixmap(sess.rect)
        QApplication.clipboard().setPixmap(pm)
        sess.sync_ui(self.cfg)
        sess.bar.flash_screenshot_ok()
        self.settings.set_status("Скриншот области с переводом скопирован в буфер обмена!")

    def _on_session_moving(self, rid: int, delta: QPoint):
        sess = self.sessions.get(rid)
        if not sess:
            return
        sess.rect.translate(delta)
        self.last_region_rect = QRect(sess.rect)
        sess.sync_ui(self.cfg)

    def _on_session_resizing(self, rid: int, new_rect: QRect):
        sess = self.sessions.get(rid)
        if not sess:
            return
        sess.rect = QRect(new_rect)
        self.last_region_rect = QRect(new_rect)
        sess.bar.place_for_region(sess.rect)

    def _on_session_resized(self, rid: int, new_rect: QRect):
        sess = self.sessions.get(rid)
        if not sess:
            return
        sess.rect = QRect(new_rect)
        self.last_region_rect = QRect(new_rect)
        self._on_session_moved_or_resized(rid)

    def _on_session_moved_or_resized(self, rid: int):
        sess = self.sessions.get(rid)
        if not sess:
            return
        sess.last_captured_img = None
        sess.elapsed_ms = 0
        self._translate_session(sess, check_diff=False)

    def _force_refresh_session(self, rid: int):
        sess = self.sessions.get(rid)
        if not sess:
            return
        sess.last_captured_img = None
        sess.elapsed_ms = 0
        self._translate_session(sess, check_diff=False)

    def _close_session(self, rid: int):
        sess = self.sessions.pop(rid, None)
        if sess:
            sess.close()
        self.overlay.remove_region(rid)

    def translate_screen_or_last(self):
        if self.last_region_rect is not None:
            self._create_or_replace_region(self.last_region_rect, add_mode=False)
        else:
            self.translate_fullscreen()

    def translate_fullscreen(self):
        self._clear_all_sessions_only()
        rect = QGuiApplication.primaryScreen().geometry()
        rgb, dpr = self._capture_clean(rect)
        self.settings.set_status("Распознавание и перевод всего экрана...")
        self._fs_worker = TranslateWorker(
            self.FULLSCREEN_REGION_ID, self.engine, rgb, rect.topLeft(), dpr,
            self.cfg, bool(self.cfg.get("compact_by_default", False))
        )
        self._fs_worker.finished_ok.connect(self._on_translate_ok)
        self._fs_worker.finished_err.connect(self._on_translate_err)
        self._fs_worker.finished.connect(self._fs_worker.deleteLater)
        self._fs_worker.start()

    def _translate_session(self, sess: RegionSession, check_diff: bool = False, already_marked_busy: bool = False):
        if sess.is_busy and not already_marked_busy:
            return
        rgb, dpr = self._capture_clean(sess.rect)
        if check_diff and not images_differ(sess.last_captured_img, rgb):
            if already_marked_busy:
                sess.is_busy = False
                sess.sync_ui(self.cfg)
            return

        sess.last_captured_img = rgb
        sess.is_busy = True
        sess.sync_ui(self.cfg)
        self.settings.set_status("Распознавание и перевод...")

        worker = TranslateWorker(
            sess.region_id, self.engine, rgb, sess.rect.topLeft(), dpr, self.cfg, sess.compact_mode
        )
        sess.worker = worker
        worker.finished_ok.connect(self._on_translate_ok)
        worker.finished_err.connect(self._on_translate_err)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _on_translate_ok(self, rid: int, blocks: list[TranslatedBlock], info: str):
        sess = self.sessions.get(rid)
        if sess:
            sess.is_busy = False
            sess.sync_ui(self.cfg)

        self.settings.refresh_cache_count()
        if not blocks:
            self.settings.set_status(f"Текст не найден ({info})", is_error=False)
            self.overlay.remove_region(rid)
            return

        self._snapshot_input_state()
        self.overlay.set_region_blocks(rid, blocks, self.cfg)
        if sess and sess.is_hidden:
            self.overlay.set_region_hidden(rid, True)
        self.settings.set_status(f"Блоков: {len(blocks)} • {info}")

    def _on_translate_err(self, rid: int, err: str):
        sess = self.sessions.get(rid)
        if sess:
            sess.is_busy = False
            sess.sync_ui(self.cfg)
        self.settings.set_status(f"Ошибка: {err}", is_error=True)

    # ---------------- Таймер автообновления и анимации ----------------

    def _on_tick(self):
        dt = self.tick_timer.interval()
        for sess in list(self.sessions.values()):
            if sess.is_busy:
                sess.loading_phase = (sess.loading_phase + 0.035) % 1.0
                sess.frame.set_loading(True, sess.loading_phase)
                continue

            if sess.auto_refresh and not sess.is_hidden:
                total_ms = max(1000, sess.refresh_interval * 1000)
                sess.elapsed_ms += dt
                sess.frame.set_progress(min(1.0, sess.elapsed_ms / total_ms))
                if sess.elapsed_ms >= total_ms:
                    sess.elapsed_ms = 0
                    self._translate_session(sess, check_diff=True)

    # ---------------- Опрос модификаторов, Ctrl+C, Esc и клика мимо ----------------

    def _snapshot_input_state(self):
        self._overlay_shown_at = time.monotonic()
        for vk in (WinAPI.VK_LBUTTON, WinAPI.VK_RBUTTON, WinAPI.VK_MBUTTON):
            self._prev_buttons[vk] = WinAPI.is_key_down(vk)
        self._prev_keys[WinAPI.VK_ESCAPE] = WinAPI.is_key_down(WinAPI.VK_ESCAPE)
        self._prev_keys[WinAPI.VK_C] = WinAPI.is_key_down(WinAPI.VK_C)

    def _detect_active_selection_mode(self) -> Optional[str]:
        """Сначала проверяет двухклавишные комбинации (Ctrl+Shift, Ctrl+Alt), затем одиночные."""
        pairs = [
            ("area", self.cfg["mod_area"]),
            ("line", self.cfg["mod_line"]),
            ("brush", self.cfg["mod_brush"]),
        ]
        pairs.sort(key=lambda x: len(x[1].split("+")), reverse=True)
        for mode_name, combo in pairs:
            if WinAPI.check_modifier_combo(combo):
                return mode_name
        return None

    def _cursor_over_own_ui(self) -> bool:
        pt = QCursor.pos()
        own = [self.settings, self.copy_bar]
        for s in self.sessions.values():
            own.extend([s.bar, s.frame])
        for w in own:
            if w.isVisible() and w.geometry().contains(pt):
                return True
        if self.overlay._context_menu_open:
            return True
        return False

    def _poll_input(self):
        has_any = self.overlay.isVisible() or bool(self.sessions)
        if not has_any:
            return

        # 1. Активный режим выделения слов (Кисть / Область / Строки)
        sel_mode = self._detect_active_selection_mode()
        if self.overlay.isVisible():
            self.overlay.set_interaction_mode(sel_mode)

        # 2. Ctrl+C копирует выделенные слова
        c_down = WinAPI.is_key_down(WinAPI.VK_C)
        c_prev = self._prev_keys.get(WinAPI.VK_C, False)
        self._prev_keys[WinAPI.VK_C] = c_down
        if c_down and not c_prev and WinAPI.is_key_down(WinAPI.VK_CONTROL):
            if self.overlay.isVisible() and self.overlay.selection_order:
                self.overlay.copy_selected()
                return

        # 3. Esc закрывает перевод и области (обычный набор текста на клавиатуре перевод НЕ закрывает!)
        esc_down = WinAPI.is_key_down(WinAPI.VK_ESCAPE)
        esc_prev = self._prev_keys.get(WinAPI.VK_ESCAPE, False)
        self._prev_keys[WinAPI.VK_ESCAPE] = esc_down
        if esc_down and not esc_prev and (time.monotonic() - self._overlay_shown_at) > 0.2:
            if not self.selector.isVisible():
                self.dismiss_all()
                return

        # 4. Опциональное скрытие при клике мышкой мимо (только если включена галочка в настройках!)
        can_dismiss = (
            self.cfg.get("dismiss_on_click", False)
            and self.overlay.isVisible()
            and not self.is_pinned
            and not self.help_active
            and sel_mode is None
            and (time.monotonic() - self._overlay_shown_at) > 0.25
        )
        for vk in (WinAPI.VK_LBUTTON, WinAPI.VK_RBUTTON, WinAPI.VK_MBUTTON):
            down = WinAPI.is_key_down(vk)
            prev = self._prev_buttons.get(vk, False)
            self._prev_buttons[vk] = down
            if can_dismiss and down and not prev:
                if not self._cursor_over_own_ui():
                    self._dismiss_non_auto_regions()
                    return

    def _dismiss_non_auto_regions(self):
        self.overlay.remove_region(self.FULLSCREEN_REGION_ID)
        for rid in list(self.sessions.keys()):
            if not self.sessions[rid].auto_refresh:
                self._close_session(rid)

    def dismiss_all(self):
        # Важно: главную галочку cfg["auto_refresh"] в настройках НЕ сбрасываем!
        self.global_hidden = False
        if self.help_active:
            self.help_active = False
            self.settings.sync_help_button(False)
        self._clear_all_sessions_only()
        self.overlay.clear_all()

    def quit_app(self):
        self.dismiss_all()
        self.input_timer.stop()
        self.tick_timer.stop()
        for hid in (self.HK_REGION, self.HK_SCREEN, self.HK_AUTO, self.HK_PIN, self.HK_HIDE):
            WinAPI.unregister_hotkey(hid)
        self.tray.hide()
        self.app.quit()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    style_proxy = FluentIndicatorStyle(app.style())
    app.setStyle(style_proxy)
    controller = ScreenTranslatorApp(app, style_proxy)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
