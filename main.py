
import sys
import os
import re
import json
import time
import ctypes
import ctypes.wintypes as wintypes
import subprocess
from dataclasses import dataclass
from typing import Optional
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PyQt6.QtCore import (
    Qt, QRect, QPoint, QTimer, QThread, pyqtSignal,
    QAbstractNativeEventFilter
)
from PyQt6.QtGui import (
    QColor, QFont, QFontMetrics, QGuiApplication, QIcon,
    QImage, QPainter, QPen, QPixmap, QBrush, QCursor,
    QKeySequence, QAction
)
from PyQt6.QtWidgets import (
    QApplication, QWidget, QMainWindow, QVBoxLayout, QHBoxLayout,
    QGridLayout, QLabel, QPushButton, QCheckBox, QComboBox,
    QSlider, QSpinBox, QTabWidget, QGroupBox, QRadioButton,
    QButtonGroup, QProgressBar, QColorDialog, QSystemTrayIcon,
    QMenu, QMessageBox, QKeySequenceEdit, QFrame, QSizePolicy
)

# =============================================================================
# КОНСТАНТЫ И КОНФИГУРАЦИЯ
# =============================================================================

APP_NAME = "ScreenTranslator Pro"
BASE_DIR = (
    os.path.dirname(sys.executable)
    if getattr(sys, "frozen", False)
    else os.path.dirname(os.path.abspath(__file__))
)
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")

DEFAULT_CONFIG = {
    "source_lang": "auto",
    "target_lang": "ru",
    "engine_mode": "auto",          # "auto", "online", "offline"
    "font_size": 12,
    "text_color": "#FFFFFF",
    "bg_color": "#000000",
    "bg_opacity": 82,               # 0..100
    "auto_refresh": False,
    "refresh_interval": 3,          # 1..60 сек
    "show_region_bar": True,
    "show_progress_bar": True,
    "border_color": "#00B4FF",
    "border_opacity": 75,           # 10..100
    "selection_modifier": "ctrl",   # "ctrl" или "shift"
    "close_after_copy": False,      # False = Вариант 2 (остаётся на экране)
    "tray_action": "region",        # "region", "fullscreen", "last_region"
    "swap_tray_buttons": False,     # False: ПКМ=перевод, ЛКМ=настройки
    "hotkey_region": "Alt+Q",
    "hotkey_screen": "Alt+W",
    "hotkey_autorefresh": "Alt+A",
    "hotkey_pin": "Alt+P",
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
    return cfg


def save_config(cfg: dict) -> None:
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


# =============================================================================
# WINDOWS API (СКВОЗНЫЕ КЛИКИ, EXCLUDE FROM CAPTURE, ГЛОБАЛЬНЫЕ ХОТКЕИ)
# =============================================================================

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

    MODIFIER_VKS = {
        0x10, 0x11, 0x12, 0x14, 0x5B, 0x5C, 0x90, 0x91,
        0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5
    }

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
    def exclude_from_capture(cls, hwnd: int) -> bool:
        if not hwnd:
            return False
        try:
            res = cls._user32.SetWindowDisplayAffinity(
                hwnd, cls.WDA_EXCLUDEFROMCAPTURE
            )
            return bool(res)
        except Exception:
            return False

    @classmethod
    def is_key_down(cls, vk: int) -> bool:
        return bool(cls._user32.GetAsyncKeyState(vk) & 0x8000)

    @classmethod
    def parse_hotkey(cls, seq: str) -> Optional[tuple[int, int]]:
        if not seq:
            return None
        parts = [p.strip() for p in seq.split("+") if p.strip()]
        if not parts:
            return None
        mods = cls.MOD_NOREPEAT
        key_part = parts[-1].upper()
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

        vk_map = {
            "SPACE": 0x20, "TAB": 0x09, "RETURN": 0x0D, "ENTER": 0x0D,
            "ESC": 0x1B, "ESCAPE": 0x1B, "BACKSPACE": 0x08,
            "INSERT": 0x2D, "INS": 0x2D, "DELETE": 0x2E, "DEL": 0x2E,
            "HOME": 0x24, "END": 0x23, "PGUP": 0x21, "PGDOWN": 0x22,
            "UP": 0x26, "DOWN": 0x28, "LEFT": 0x25, "RIGHT": 0x27,
            "`": 0xC0, "~": 0xC0, "-": 0xBD, "=": 0xBB,
            "[": 0xDB, "]": 0xDD, ";": 0xBA, "'": 0xDE,
            ",": 0xBC, ".": 0xBE, "/": 0xBF, "\\": 0xDC,
        }
        for i in range(1, 13):
            vk_map[f"F{i}"] = 0x6F + i

        vk = None
        if len(key_part) == 1 and ("A" <= key_part <= "Z" or "0" <= key_part <= "9"):
            vk = ord(key_part)
        elif key_part in vk_map:
            vk = vk_map[key_part]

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


# =============================================================================
# ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ: ЗАХВАТ ЭКРАНА И ОПРЕДЕЛЕНИЕ ЯЗЫКА
# =============================================================================

def get_virtual_geometry() -> QRect:
    rect = QRect()
    for scr in QGuiApplication.screens():
        rect = rect.united(scr.geometry())
    return rect


def capture_virtual_rect(rect: QRect) -> tuple[np.ndarray, float]:
    """Захват области на одном или нескольких мониторах с учётом DPI."""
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


def images_differ(img1: Optional[np.ndarray], img2: np.ndarray, threshold: float = 1.3) -> bool:
    if img1 is None or img1.shape != img2.shape:
        return True
    step = 2 if img2.shape[0] > 300 and img2.shape[1] > 300 else 1
    diff = np.abs(
        img1[::step, ::step].astype(np.int16) - img2[::step, ::step].astype(np.int16)
    )
    return float(np.mean(diff)) >= threshold


def detect_script_lang(text: str) -> str:
    """Быстрое офлайн-определение языка по алфавиту для Argos Translate."""
    if not text:
        return "en"
    hiragana_katakana = len(re.findall(r"[\u3040-\u30ff]", text))
    if hiragana_katakana > 0:
        return "ja"
    hangul = len(re.findall(r"[\uac00-\ud7af]", text))
    if hangul > 0:
        return "ko"
    cjk = len(re.findall(r"[\u4e00-\u9fff]", text))
    if cjk > 0:
        return "zh"
    cyrillic = len(re.findall(r"[\u0400-\u04ff]", text))
    latin = len(re.findall(r"[A-Za-z]", text))
    if cyrillic > latin:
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
# ДВИЖОК OCR И ГИБРИДНОГО ПЕРЕВОДА
# =============================================================================

@dataclass
class TranslatedBlock:
    global_rect: QRect
    original_text: str
    translated_text: str


@dataclass
class WordItem:
    global_idx: int
    block_idx: int
    text: str
    local_rect: QRect


class TranslationEngine:
    def __init__(self):
        self._ocr = None
        self._argos_checked = False
        self._argos_available = False

    def ensure_ocr(self):
        if self._ocr is None:
            from rapidocr_onnxruntime import RapidOCR
            self._ocr = RapidOCR()
        return self._ocr

    def recognize(self, rgb_img: np.ndarray, origin: QPoint, dpr: float) -> list[tuple[QRect, str]]:
        ocr = self.ensure_ocr()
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
            if not text or score < 0.40:
                continue
            xs = [p[0] for p in box]
            ys = [p[1] for p in box]
            x = int(round(min(xs) / dpr)) + origin.x()
            y = int(round(min(ys) / dpr)) + origin.y()
            w = max(12, int(round((max(xs) - min(xs)) / dpr)))
            h = max(14, int(round((max(ys) - min(ys)) / dpr)))
            items.append((QRect(x, y, w, h), text))
        return items

    def _translate_online_batch(self, texts: list[str], src: str, tgt: str, timeout: float = 4.0) -> list[str]:
        from deep_translator import GoogleTranslator

        g_src = lang_code_for_google(src)
        g_tgt = lang_code_for_google(tgt)

        def do_single(t: str) -> str:
            if not t.strip():
                return t
            res = GoogleTranslator(source=g_src, target=g_tgt).translate(t)
            return res if res else t

        if len(texts) == 1:
            with ThreadPoolExecutor(max_workers=1) as ex:
                fut = ex.submit(do_single, texts[0])
                return [fut.result(timeout=timeout)]

        # Пакетный запрос (в 5-10 раз быстрее), при несовпадении строк — параллельный фоллбэк
        joined = "\n".join(t.replace("\n", " ") for t in texts)
        if len(joined) < 4200:
            def do_batch():
                res = GoogleTranslator(source=g_src, target=g_tgt).translate(joined)
                return res
            with ThreadPoolExecutor(max_workers=1) as ex:
                fut = ex.submit(do_batch)
                batch_res = fut.result(timeout=timeout)
            if batch_res:
                split_res = [line.strip() for line in batch_res.splitlines()]
                if len(split_res) == len(texts):
                    return split_res

        with ThreadPoolExecutor(max_workers=min(6, len(texts))) as ex:
            futs = [ex.submit(do_single, t) for t in texts]
            return [f.result(timeout=timeout) for f in futs]

    def _translate_offline_single(self, text: str, src: str, tgt: str) -> str:
        import argostranslate.translate as at

        a_tgt = lang_code_for_argos(tgt)
        a_src = detect_script_lang(text) if src == "auto" else lang_code_for_argos(src)
        if a_src == a_tgt:
            return text

        installed = at.get_installed_languages()
        lang_map = {lang.code: lang for lang in installed}
        if a_src not in lang_map or a_tgt not in lang_map:
            raise RuntimeError(f"Нет офлайн-пакета для {a_src} → {a_tgt}")

        direct = lang_map[a_src].get_translation(lang_map[a_tgt])
        if direct is not None:
            return direct.translate(text)

        # Цепочка через английский (например, zh -> en -> ru)
        if a_src != "en" and a_tgt != "en" and "en" in lang_map:
            t1 = lang_map[a_src].get_translation(lang_map["en"])
            t2 = lang_map["en"].get_translation(lang_map[a_tgt])
            if t1 is not None and t2 is not None:
                mid = t1.translate(text)
                return t2.translate(mid)

        raise RuntimeError(f"Не установлены пакеты для связки {a_src} → {a_tgt}")

    def _translate_offline_batch(self, texts: list[str], src: str, tgt: str) -> list[str]:
        return [self._translate_offline_single(t, src, tgt) for t in texts]

    def translate_texts(
        self, texts: list[str], src: str, tgt: str, mode: str
    ) -> tuple[list[str], str]:
        if not texts:
            return [], mode

        if mode == "online":
            return self._translate_online_batch(texts, src, tgt, timeout=5.0), "Онлайн"

        if mode == "offline":
            return self._translate_offline_batch(texts, src, tgt), "Офлайн"

        # Режим "auto": Онлайн -> при сбое/таймауте Офлайн
        try:
            return self._translate_online_batch(texts, src, tgt, timeout=3.5), "Онлайн (Авто)"
        except Exception as online_err:
            try:
                return self._translate_offline_batch(texts, src, tgt), "Офлайн (Авто-резерв)"
            except Exception as offline_err:
                raise RuntimeError(
                    f"Онлайн недоступен ({online_err}), а офлайн-пакеты не готовы ({offline_err})"
                )


class TranslateWorker(QThread):
    finished_ok = pyqtSignal(list, str)
    finished_err = pyqtSignal(str)

    def __init__(self, engine: TranslationEngine, rgb_img: np.ndarray, origin: QPoint, dpr: float, cfg: dict):
        super().__init__()
        self.engine = engine
        self.rgb_img = rgb_img
        self.origin = origin
        self.dpr = dpr
        self.cfg = dict(cfg)

    def run(self):
        try:
            ocr_items = self.engine.recognize(self.rgb_img, self.origin, self.dpr)
            if not ocr_items:
                self.finished_ok.emit([], "Текст не найден")
                return
            texts = [t for _, t in ocr_items]
            translated, used_mode = self.engine.translate_texts(
                texts,
                self.cfg["source_lang"],
                self.cfg["target_lang"],
                self.cfg["engine_mode"],
            )
            blocks = [
                TranslatedBlock(rect, orig, tr)
                for (rect, orig), tr in zip(ocr_items, translated)
            ]
            self.finished_ok.emit(blocks, used_mode)
        except Exception as e:
            self.finished_err.emit(str(e))


class OfflineInstallerWorker(QThread):
    progress = pyqtSignal(int, str)
    finished_all = pyqtSignal(bool, str)

    def __init__(self, pairs: list[tuple[str, str]]):
        super().__init__()
        self.pairs = pairs

    def run(self):
        try:
            # 1. Проверяем наличие argostranslate
            self.progress.emit(5, "Проверка офлайн-движка Argos Translate...")
            try:
                import argostranslate.package as ap
            except ImportError:
                if getattr(sys, "frozen", False):
                    self.finished_all.emit(
                        False,
                        "Офлайн-движок не включён в сборку. Установите argostranslate перед сборкой EXE."
                    )
                    return
                self.progress.emit(10, "Установка библиотеки argostranslate (может занять 1-2 минуты)...")
                proc = subprocess.run(
                    [sys.executable, "-m", "pip", "install", "argostranslate"],
                    capture_output=True,
                    text=True,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                if proc.returncode != 0:
                    self.finished_all.emit(
                        False, f"Ошибка установки argostranslate:\n{proc.stderr[-300:]}"
                    )
                    return
                import argostranslate.package as ap

            # 2. Обновляем индекс пакетов
            self.progress.emit(25, "Загрузка списка языковых пакетов...")
            ap.update_package_index()
            available = ap.get_available_packages()
            installed = {(p.from_code, p.to_code) for p in ap.get_installed_packages()}

            # 3. Определяем нужные пакеты (включая промежуточный английский для zh->ru и др.)
            to_install = []
            seen = set()

            def find_pkg(f_code, t_code):
                for p in available:
                    if p.from_code == f_code and p.to_code == t_code:
                        return p
                return None

            for src, tgt in self.pairs:
                direct = find_pkg(src, tgt)
                if direct is not None:
                    needed = [(src, tgt, direct)]
                else:
                    # Промежуточная связка через английский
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
                self.progress.emit(100, "Все выбранные языковые пакеты уже установлены!")
                self.finished_all.emit(True, "Выбранные офлайн-пакеты уже установлены и готовы к работе.")
                return

            total = len(to_install)
            for idx, pkg in enumerate(to_install, start=1):
                pct_base = 30 + int((idx - 1) / total * 65)
                self.progress.emit(
                    pct_base,
                    f"Скачивание пакета {pkg.from_code.upper()} → {pkg.to_code.upper()} ({idx}/{total})..."
                )
                path = pkg.download()
                self.progress.emit(
                    pct_base + int(30 / total),
                    f"Установка {pkg.from_code.upper()} → {pkg.to_code.upper()}..."
                )
                ap.install_from_path(path)

            self.progress.emit(100, "Готово! Офлайн-перевод активирован.")
            self.finished_all.emit(True, f"Успешно установлено пакетов: {total}. Офлайн-режим готов!")
        except Exception as e:
            self.finished_all.emit(False, f"Ошибка загрузки пакетов: {e}")


# =============================================================================
# ВСПОМОГАТЕЛЬНЫЕ ОКНА ОВЕРЛЕЯ: ВЫБОР ОБЛАСТИ, КОПИРОВАНИЕ, РАМКА АВТООБНОВЛЕНИЯ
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
        self.setGeometry(self._virtual_geo)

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
            if local_rect.width() >= 10 and local_rect.height() >= 10:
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

        # Подсказка на основном экране
        prim = QGuiApplication.primaryScreen().geometry()
        hint_x = prim.x() - self._virtual_geo.x() + prim.width() // 2 - 210
        hint_y = prim.y() - self._virtual_geo.y() + 28
        hint_rect = QRect(hint_x, hint_y, 420, 34)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(QColor(20, 24, 32, 225))
        painter.setPen(QPen(QColor(0, 180, 255, 200), 1))
        painter.drawRoundedRect(hint_rect, 8, 8)
        painter.setPen(QColor(255, 255, 255))
        painter.setFont(QFont("Segoe UI", 10, QFont.Weight.Medium))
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
            painter.setPen(QPen(QColor(0, 190, 255), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(sel)

            size_txt = f"{sel.width()} × {sel.height()}"
            lbl_rect = QRect(sel.left(), max(4, sel.top() - 24), 100, 20)
            painter.fillRect(lbl_rect, QColor(0, 140, 220, 210))
            painter.setPen(QColor(255, 255, 255))
            painter.setFont(QFont("Segoe UI", 9))
            painter.drawText(lbl_rect, Qt.AlignmentFlag.AlignCenter, size_txt)


class CopyPopupBar(QWidget):
    """Фиксированная кнопка Копировать возле первого выделенного слова."""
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
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        self.btn_copy = QPushButton("Копировать")
        self.btn_copy.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_copy.clicked.connect(self.copy_clicked.emit)

        self.btn_clear = QPushButton("✕")
        self.btn_clear.setFixedWidth(26)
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
            "QPushButton { background: #0078D7; color: white; border: 1px solid #3AA0FF; "
            "border-radius: 5px; padding: 4px 10px; font-weight: bold; font-size: 11px; }"
            "QPushButton:hover { background: #1A8CE8; }"
        )
        self.btn_clear.setStyleSheet(
            "QPushButton { background: #2D323E; color: #DDD; border: 1px solid #555; "
            "border-radius: 5px; padding: 4px; font-size: 11px; }"
            "QPushButton:hover { background: #C42B1C; color: white; }"
        )

    def update_count(self, count: int):
        self.btn_copy.setText(f"Копировать ({count})")
        self.adjustSize()

    def flash_copied(self):
        self.btn_copy.setText("✓ Скопировано!")
        self.btn_copy.setStyleSheet(
            "QPushButton { background: #107C10; color: white; border: 1px solid #3CCB3C; "
            "border-radius: 5px; padding: 4px 10px; font-weight: bold; font-size: 11px; }"
        )
        self.adjustSize()
        self._flash_timer.start(900)


class RegionFrameOverlay(QWidget):
    """Полупрозрачная рамка вокруг области + тонкая полоска-таймер сверху."""

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)

        self._region = QRect()
        self._progress = 0.0
        self._show_progress = True
        self._border_color = QColor("#00B4FF")
        self._border_opacity = 75
        self._exclude_ok = False

    def configure(self, region: QRect, border_color: str, border_opacity: int, show_progress: bool):
        self._region = region
        self._border_color = QColor(border_color)
        self._border_opacity = max(10, min(100, border_opacity))
        self._show_progress = show_progress
        # Рамка рисуется снаружи области, чтобы не перекрывать исходный текст
        outer = region.adjusted(-3, -6, 3, 3)
        self.setGeometry(outer)
        self.update()

    def set_progress(self, value: float):
        self._progress = max(0.0, min(1.0, value))
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        hwnd = int(self.winId())
        WinAPI.set_click_through(hwnd, True)
        self._exclude_ok = WinAPI.exclude_from_capture(hwnd)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        alpha = int(self._border_opacity * 2.55)
        col = QColor(self._border_color)
        col.setAlpha(alpha)

        pen = QPen(col, 2)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        frame_rect = QRect(1, 5, self.width() - 3, self.height() - 7)
        painter.drawRect(frame_rect)

        if self._show_progress:
            bar_w = max(0, int((self.width() - 2) * self._progress))
            bg_bar = QColor(20, 20, 25, int(alpha * 0.6))
            painter.fillRect(QRect(1, 0, self.width() - 2, 4), bg_bar)
            if bar_w > 0:
                prog_col = QColor(self._border_color)
                prog_col.setAlpha(min(255, alpha + 40))
                painter.fillRect(QRect(1, 0, bar_w, 4), prog_col)


class RegionControlBar(QWidget):
    """Компактная панель автообновления в левом верхнем углу выделенной области."""
    auto_toggled = pyqtSignal(bool)
    interval_changed = pyqtSignal(int)
    refresh_now = pyqtSignal()
    close_clicked = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        container = QFrame(self)
        container.setObjectName("barFrame")
        container.setStyleSheet(
            "#barFrame { background: rgba(24, 28, 36, 232); border: 1px solid #00B4FF; "
            "border-radius: 6px; }"
            "QCheckBox { color: #FFF; font-size: 11px; font-weight: bold; spacing: 4px; }"
            "QLabel { color: #DCE6F2; font-size: 11px; font-weight: bold; }"
            "QPushButton { background: #333A48; color: white; border: none; "
            "border-radius: 4px; padding: 2px 6px; font-size: 11px; font-weight: bold; }"
            "QPushButton:hover { background: #0078D7; }"
        )

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(container)

        row = QHBoxLayout(container)
        row.setContentsMargins(7, 4, 7, 4)
        row.setSpacing(5)

        self.chk_auto = QCheckBox("Авто")
        self.chk_auto.toggled.connect(self.auto_toggled.emit)

        self.btn_minus = QPushButton("−")
        self.btn_minus.setFixedSize(20, 20)
        self.btn_minus.clicked.connect(lambda: self._step(-1))

        self.lbl_sec = QLabel("3с")
        self.lbl_sec.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_sec.setMinimumWidth(26)

        self.btn_plus = QPushButton("+")
        self.btn_plus.setFixedSize(20, 20)
        self.btn_plus.clicked.connect(lambda: self._step(1))

        self.btn_now = QPushButton("↻")
        self.btn_now.setFixedSize(22, 20)
        self.btn_now.setToolTip("Обновить перевод сейчас")
        self.btn_now.clicked.connect(self.refresh_now.emit)

        self.btn_close = QPushButton("✕")
        self.btn_close.setFixedSize(22, 20)
        self.btn_close.setToolTip("Закрыть область и перевод")
        self.btn_close.setStyleSheet(
            "QPushButton { background: #4A2828; color: #FFF; border-radius: 4px; font-size: 11px; }"
            "QPushButton:hover { background: #C42B1C; }"
        )
        self.btn_close.clicked.connect(self.close_clicked.emit)

        row.addWidget(self.chk_auto)
        row.addWidget(self.btn_minus)
        row.addWidget(self.lbl_sec)
        row.addWidget(self.btn_plus)
        row.addWidget(self.btn_now)
        row.addWidget(self.btn_close)

        self._interval = 3
        self.adjustSize()

    def _step(self, delta: int):
        new_val = max(1, min(60, self._interval + delta))
        if new_val != self._interval:
            self._interval = new_val
            self.lbl_sec.setText(f"{new_val}с")
            self.interval_changed.emit(new_val)

    def sync_state(self, auto_enabled: bool, interval: int):
        self.chk_auto.blockSignals(True)
        self.chk_auto.setChecked(auto_enabled)
        self.chk_auto.blockSignals(False)
        self._interval = interval
        self.lbl_sec.setText(f"{interval}с")

    def place_for_region(self, region: QRect):
        self.adjustSize()
        vgeo = get_virtual_geometry()
        x = max(vgeo.left() + 4, min(region.left(), vgeo.right() - self.width() - 4))
        y = region.top() - self.height() - 8
        if y < vgeo.top() + 4:
            y = region.top() + 4
        self.move(x, y)

    def showEvent(self, event):
        super().showEvent(event)
        WinAPI.exclude_from_capture(int(self.winId()))


# =============================================================================
# ГЛАВНЫЙ ОВЕРЛЕЙ С ПЕРЕВОДОМ И ПОСЛОВНЫМ ВЫДЕЛЕНИЕМ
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
        self.blocks: list[TranslatedBlock] = []
        self.word_items: list[WordItem] = []
        self.block_bg_rects: list[QRect] = []

        self.selection_order: list[int] = []
        self.last_selected_idx: Optional[int] = None
        self.hover_word_idx: Optional[int] = None

        self._cfg = dict(DEFAULT_CONFIG)
        self._click_through = True
        self._exclude_ok = False
        self._context_menu_open = False

    def apply_config(self, cfg: dict):
        self._cfg = dict(cfg)
        if self.blocks:
            self._rebuild_layout()
            self._reposition_copy_bar()
            self.update()

    def set_blocks(self, blocks: list[TranslatedBlock], cfg: dict):
        self._cfg = dict(cfg)
        self._virtual_geo = get_virtual_geometry()
        self.setGeometry(self._virtual_geo)
        self.blocks = blocks
        self.selection_order.clear()
        self.last_selected_idx = None
        self.hover_word_idx = None
        self.copy_bar.hide()
        self._rebuild_layout()
        self.show()
        self.raise_()
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        hwnd = int(self.winId())
        WinAPI.set_click_through(hwnd, self._click_through)
        self._exclude_ok = WinAPI.exclude_from_capture(hwnd)

    def hideEvent(self, event):
        super().hideEvent(event)
        self.copy_bar.hide()

    def set_interactive(self, interactive: bool):
        want_ct = not interactive
        if want_ct != self._click_through:
            self._click_through = want_ct
            if self.isVisible():
                WinAPI.set_click_through(int(self.winId()), want_ct)
            if want_ct:
                self.hover_word_idx = None
                self.setCursor(Qt.CursorShape.ArrowCursor)
            self.update()

    def _rebuild_layout(self):
        self.word_items.clear()
        self.block_bg_rects.clear()
        origin = self._virtual_geo.topLeft()
        font = QFont("Segoe UI", int(self._cfg["font_size"]))
        fm = QFontMetrics(font)
        space_w = fm.horizontalAdvance(" ")
        line_h = fm.height() + 2
        pad_x, pad_y = 4, 2

        g_idx = 0
        for b_idx, blk in enumerate(self.blocks):
            local_orig = QRect(
                blk.global_rect.x() - origin.x(),
                blk.global_rect.y() - origin.y(),
                blk.global_rect.width(),
                blk.global_rect.height(),
            )
            words = re.findall(r"\S+", blk.translated_text)
            if not words:
                self.block_bg_rects.append(local_orig)
                continue

            max_right = self._virtual_geo.width() - 8
            max_line_w = max(local_orig.width() + 50, 140)
            if local_orig.left() + max_line_w > max_right:
                max_line_w = max(80, max_right - local_orig.left())

            cur_x = local_orig.left() + pad_x
            cur_y = local_orig.top() + pad_y
            bg_union = QRect(local_orig)

            for w_text in words:
                ww = fm.horizontalAdvance(w_text)
                if cur_x > local_orig.left() + pad_x and (cur_x + ww) > (local_orig.left() + max_line_w):
                    cur_x = local_orig.left() + pad_x
                    cur_y += line_h
                w_rect = QRect(cur_x, cur_y, ww, line_h)
                self.word_items.append(WordItem(g_idx, b_idx, w_text, w_rect))
                bg_union = bg_union.united(w_rect.adjusted(-pad_x, -pad_y, pad_x, pad_y))
                cur_x += ww + space_w
                g_idx += 1

            self.block_bg_rects.append(bg_union)

    def _word_at(self, pos: QPoint) -> Optional[WordItem]:
        for item in self.word_items:
            if item.local_rect.adjusted(-2, -1, 2, 1).contains(pos):
                return item
        return None

    def mouseMoveEvent(self, event):
        if self._click_through:
            return
        w = self._word_at(event.pos())
        new_idx = w.global_idx if w else None
        if new_idx != self.hover_word_idx:
            self.hover_word_idx = new_idx
            self.setCursor(
                Qt.CursorShape.PointingHandCursor if w else Qt.CursorShape.ArrowCursor
            )
            self.update()

    def mousePressEvent(self, event):
        if self._click_through:
            return
        w = self._word_at(event.pos())
        if not w:
            return

        if event.button() == Qt.MouseButton.LeftButton:
            shift_held = WinAPI.is_key_down(WinAPI.VK_SHIFT)
            mod_is_shift = self._cfg.get("selection_modifier") == "shift"

            # Если зажат Shift как модификатор диапазона (при основном модификаторе Ctrl)
            if shift_held and not mod_is_shift and self.last_selected_idx is not None:
                lo = min(self.last_selected_idx, w.global_idx)
                hi = max(self.last_selected_idx, w.global_idx)
                for i in range(lo, hi + 1):
                    if i not in self.selection_order:
                        self.selection_order.append(i)
            else:
                if w.global_idx in self.selection_order:
                    self.selection_order.remove(w.global_idx)
                else:
                    self.selection_order.append(w.global_idx)
            self.last_selected_idx = w.global_idx
            self._reposition_copy_bar()
            self.update()

        elif event.button() == Qt.MouseButton.RightButton:
            if w.global_idx not in self.selection_order:
                self.selection_order.append(w.global_idx)
                self.last_selected_idx = w.global_idx
                self._reposition_copy_bar()
                self.update()
            self._show_word_context_menu(event.globalPosition().toPoint(), w)

    def _show_word_context_menu(self, global_pos: QPoint, w: WordItem):
        self._context_menu_open = True
        menu = QMenu(self)
        menu.setStyleSheet(
            "QMenu { background: #222630; color: #FFF; border: 1px solid #444; padding: 4px; }"
            "QMenu::item:selected { background: #0078D7; }"
        )
        act_copy = QAction(f"Копировать выделенное ({len(self.selection_order)})", menu)
        act_copy.triggered.connect(self.copy_selected)

        act_block = QAction("Копировать весь блок", menu)
        act_block.triggered.connect(lambda: self._copy_text_raw(self.blocks[w.block_idx].translated_text))

        act_clear = QAction("Снять выделение", menu)
        act_clear.triggered.connect(self.clear_selection)

        menu.addAction(act_copy)
        menu.addAction(act_block)
        menu.addSeparator()
        menu.addAction(act_clear)
        menu.exec(global_pos)
        self._context_menu_open = False

    def _reposition_copy_bar(self):
        if not self.selection_order:
            self.copy_bar.hide()
            return
        # Привязываем к ПЕРВОМУ выделенному слову, чтобы кнопка не прыгала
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
        self.last_selected_idx = None
        self.copy_bar.hide()
        self.update()

    def paintEvent(self, event):
        if not self.blocks:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        bg_col = QColor(self._cfg["bg_color"])
        bg_col.setAlpha(int(self._cfg["bg_opacity"] * 2.55))
        txt_col = QColor(self._cfg["text_color"])
        font = QFont("Segoe UI", int(self._cfg["font_size"]))
        painter.setFont(font)

        # 1. Подложки блоков
        for rect in self.block_bg_rects:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(bg_col))
            painter.drawRoundedRect(rect, 4, 4)

        # 2. Слова + подсветка выделенных/наведённых
        sel_set = set(self.selection_order)
        for item in self.word_items:
            if item.global_idx in sel_set:
                painter.setPen(QPen(QColor("#5AC8FA"), 1))
                painter.setBrush(QColor(0, 120, 215, 210))
                painter.drawRoundedRect(item.local_rect.adjusted(-2, -1, 2, 1), 3, 3)
            elif not self._click_through and item.global_idx == self.hover_word_idx:
                painter.setPen(QPen(QColor(255, 255, 255, 160), 1))
                painter.setBrush(QColor(255, 255, 255, 45))
                painter.drawRoundedRect(item.local_rect.adjusted(-2, -1, 2, 1), 3, 3)

            # Лёгкая тень для читаемости при низкой прозрачности фона
            if self._cfg["bg_opacity"] < 40:
                painter.setPen(QColor(0, 0, 0, 210))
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


# =============================================================================
# ОКНО НАСТРОЕК (3 ВКЛАДКИ + ЖИВОЙ ПРЕДПРОСМОТР + ЗАГРУЗЧИК ОФЛАЙН-ПАКЕТОВ)
# =============================================================================

class SettingsWindow(QMainWindow):
    config_changed = pyqtSignal(dict)
    hotkeys_changed = pyqtSignal()
    request_region_translate = pyqtSignal()
    request_test_overlay = pyqtSignal()
    pin_toggled = pyqtSignal(bool)
    request_quit = pyqtSignal()

    def __init__(self, cfg: dict):
        super().__init__()
        self.cfg = dict(cfg)
        self._installer: Optional[OfflineInstallerWorker] = None
        self.setWindowTitle(APP_NAME)
        self.setMinimumSize(560, 560)
        self.resize(580, 600)
        self._build_ui()
        self._apply_dark_theme()
        self._load_into_ui()

    def _apply_dark_theme(self):
        self.setStyleSheet("""
            QMainWindow, QWidget { background-color: #1B1F27; color: #E6EDF3; font-family: 'Segoe UI'; font-size: 13px; }
            QTabWidget::pane { border: 1px solid #30363D; border-radius: 6px; padding: 6px; background: #21262F; }
            QTabBar::tab { background: #1B1F27; color: #9BA4B0; padding: 8px 14px; border: 1px solid #30363D;
                           border-bottom: none; border-top-left-radius: 6px; border-top-right-radius: 6px; margin-right: 2px; }
            QTabBar::tab:selected { background: #21262F; color: #FFFFFF; font-weight: bold; }
            QGroupBox { border: 1px solid #343B46; border-radius: 6px; margin-top: 10px; padding-top: 10px; font-weight: bold; color: #58A6FF; }
            QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 5px; }
            QComboBox, QSpinBox, QKeySequenceEdit { background: #14181F; border: 1px solid #3A424E; border-radius: 5px; padding: 4px 8px; color: #FFF; }
            QPushButton { background: #2D3542; color: #FFF; border: 1px solid #404A5A; border-radius: 5px; padding: 6px 12px; }
            QPushButton:hover { background: #3A4556; }
            QPushButton:checked { background: #0078D7; border-color: #3AA0FF; }
            QProgressBar { border: 1px solid #3A424E; border-radius: 5px; text-align: center; background: #14181F; height: 18px; }
            QProgressBar::chunk { background: #238636; border-radius: 4px; }
            QSlider::groove:horizontal { height: 6px; background: #14181F; border-radius: 3px; }
            QSlider::handle:horizontal { background: #0098FF; width: 14px; margin: -4px 0; border-radius: 7px; }
        """)

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(12, 10, 12, 10)
        main_layout.setSpacing(8)

        self.tabs = QTabWidget()
        main_layout.addWidget(self.tabs)

        # --- ВКЛАДКА 1: Перевод и Режимы ---
        tab1 = QWidget()
        t1 = QVBoxLayout(tab1)

        grp_lang = QGroupBox("Языки перевода")
        gl = QHBoxLayout(grp_lang)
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

        gl.addWidget(QLabel("С:"))
        gl.addWidget(self.cmb_src, 1)
        gl.addWidget(self.btn_swap_lang)
        gl.addWidget(QLabel("На:"))
        gl.addWidget(self.cmb_tgt, 1)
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

        row_dl = QHBoxLayout()
        self.btn_dl_offline = QPushButton("⬇ Скачать / Установить выбранные пакеты")
        self.btn_dl_offline.setStyleSheet(
            "QPushButton { background: #1F6FEB; border-color: #388BFD; font-weight: bold; }"
            "QPushButton:hover { background: #388BFD; }"
        )
        self.btn_dl_offline.clicked.connect(self._start_offline_download)
        row_dl.addWidget(self.btn_dl_offline)
        go.addLayout(row_dl)

        self.prog_offline = QProgressBar()
        self.prog_offline.setValue(0)
        self.lbl_offline_status = QLabel("Статус: проверка установленных пакетов...")
        self.lbl_offline_status.setStyleSheet("color: #9BA4B0; font-size: 12px;")
        go.addWidget(self.prog_offline)
        go.addWidget(self.lbl_offline_status)
        t1.addWidget(grp_off)
        t1.addStretch()

        self.tabs.addTab(tab1, "Перевод и Офлайн")

        # --- ВКЛАДКА 2: Внешний вид и Автообновление ---
        tab2 = QWidget()
        t2 = QVBoxLayout(tab2)

        row_prev = QHBoxLayout()
        self.btn_pin = QPushButton("📌 Закрепить перевод (Живой предпросмотр)")
        self.btn_pin.setCheckable(True)
        self.btn_pin.toggled.connect(self.pin_toggled.emit)
        self.btn_test = QPushButton("👁 Показать тестовый перевод")
        self.btn_test.clicked.connect(self.request_test_overlay.emit)
        row_prev.addWidget(self.btn_pin, 1)
        row_prev.addWidget(self.btn_test)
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
        gs.addWidget(self.btn_txt_color, 2, 0, 1, 1)
        gs.addWidget(self.btn_bg_color, 2, 1, 1, 2)
        t2.addWidget(grp_style)

        grp_auto = QGroupBox("Автообновление области")
        ga = QGridLayout(grp_auto)

        self.chk_autorefresh = QCheckBox("Включить автообновление выделенной области")
        ga.addWidget(self.chk_autorefresh, 0, 0, 1, 4)

        ga.addWidget(QLabel("Интервал (сек):"), 1, 0)
        self.sld_interval = QSlider(Qt.Orientation.Horizontal)
        self.sld_interval.setRange(1, 60)
        self.btn_int_minus = QPushButton("−")
        self.btn_int_minus.setFixedWidth(28)
        self.spn_interval = QSpinBox()
        self.spn_interval.setRange(1, 60)
        self.spn_interval.setSuffix(" с")
        self.btn_int_plus = QPushButton("+")
        self.btn_int_plus.setFixedWidth(28)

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

        # --- ВКЛАДКА 3: Управление, Клавиши и Трей ---
        tab3 = QWidget()
        t3 = QVBoxLayout(tab3)

        grp_sel = QGroupBox("Выделение слов и копирование")
        gse = QGridLayout(grp_sel)
        gse.addWidget(QLabel("Клавиша для выделения слов мышкой:"), 0, 0)
        self.cmb_mod = QComboBox()
        self.cmb_mod.addItem("Ctrl (рекомендуется)", "ctrl")
        self.cmb_mod.addItem("Shift", "shift")
        gse.addWidget(self.cmb_mod, 0, 1)

        self.chk_close_copy = QCheckBox("Закрывать перевод сразу после копирования (Вариант 1)")
        gse.addWidget(self.chk_close_copy, 1, 0, 1, 2)
        lbl_hint = QLabel(
            "Подсказка: без зажатой клавиши клики проходят сквозь перевод прямо по кнопкам под ним.\n"
            "С зажатой клавишей кликай по нужным словам (вразброс или подряд через Shift) и жми «Копировать» или Ctrl+C."
        )
        lbl_hint.setStyleSheet("color: #9BA4B0; font-size: 11px;")
        lbl_hint.setWordWrap(True)
        gse.addWidget(lbl_hint, 2, 0, 1, 2)
        t3.addWidget(grp_sel)

        grp_tray = QGroupBox("Значок в трее (возле часов)")
        gt = QGridLayout(grp_tray)
        gt.addWidget(QLabel("Что переводить по клику в трее:"), 0, 0)
        self.cmb_tray_act = QComboBox()
        self.cmb_tray_act.addItem("Выделить область мышкой", "region")
        self.cmb_tray_act.addItem("Перевести весь экран", "fullscreen")
        self.cmb_tray_act.addItem("Перевести последнюю область", "last_region")
        gt.addWidget(self.cmb_tray_act, 0, 1)

        self.chk_swap_tray = QCheckBox(
            "Поменять кнопки трея местами (вкл: ЛКМ = перевод, ПКМ = настройки; выкл: ПКМ = перевод, ЛКМ = настройки)"
        )
        gt.addWidget(self.chk_swap_tray, 1, 0, 1, 2)
        t3.addWidget(grp_tray)

        grp_hk = QGroupBox("Горячие клавиши (работают в любой раскладке)")
        gh = QGridLayout(grp_hk)
        self.hk_region = QKeySequenceEdit()
        self.hk_screen = QKeySequenceEdit()
        self.hk_auto = QKeySequenceEdit()
        self.hk_pin = QKeySequenceEdit()
        gh.addWidget(QLabel("Выделить область и перевести:"), 0, 0)
        gh.addWidget(self.hk_region, 0, 1)
        gh.addWidget(QLabel("Перевести экран / последнюю область:"), 1, 0)
        gh.addWidget(self.hk_screen, 1, 1)
        gh.addWidget(QLabel("Вкл / Выкл автообновление:"), 2, 0)
        gh.addWidget(self.hk_auto, 2, 1)
        gh.addWidget(QLabel("Закрепить / открепить перевод:"), 3, 0)
        gh.addWidget(self.hk_pin, 3, 1)

        row_hk_btn = QHBoxLayout()
        self.btn_apply_hk = QPushButton("Применить клавиши")
        self.btn_apply_hk.clicked.connect(self._apply_hotkeys_from_ui)
        self.btn_reset_hk = QPushButton("Сбросить по умолчанию")
        self.btn_reset_hk.clicked.connect(self._reset_hotkeys)
        row_hk_btn.addWidget(self.btn_apply_hk)
        row_hk_btn.addWidget(self.btn_reset_hk)
        gh.addLayout(row_hk_btn, 4, 0, 1, 2)
        t3.addWidget(grp_hk)
        t3.addStretch()

        self.tabs.addTab(tab3, "Управление и Трей")

        # --- НИЖНЯЯ ПАНЕЛЬ ---
        self.lbl_status = QLabel("Готов к работе")
        self.lbl_status.setStyleSheet("color: #7EE787; font-size: 12px; padding: 2px 4px;")
        main_layout.addWidget(self.lbl_status)

        bottom = QHBoxLayout()
        self.btn_go = QPushButton("🔍 Выделить область")
        self.btn_go.setStyleSheet(
            "QPushButton { background: #238636; border-color: #2EA043; font-weight: bold; }"
            "QPushButton:hover { background: #2EA043; }"
        )
        self.btn_go.clicked.connect(self.request_region_translate.emit)

        self.btn_hide = QPushButton("Свернуть в трей")
        self.btn_hide.clicked.connect(self.hide)

        self.btn_quit = QPushButton("Выход из программы")
        self.btn_quit.setStyleSheet(
            "QPushButton { background: #6E2424; border-color: #A03535; }"
            "QPushButton:hover { background: #B52B2B; }"
        )
        self.btn_quit.clicked.connect(self.request_quit.emit)

        bottom.addWidget(self.btn_go, 1)
        bottom.addWidget(self.btn_hide)
        bottom.addWidget(self.btn_quit)
        main_layout.addLayout(bottom)

        # Подключаем мгновенное сохранение и живой предпросмотр
        self.cmb_src.currentIndexChanged.connect(self._emit_change)
        self.cmb_tgt.currentIndexChanged.connect(self._emit_change)
        self.rb_auto.toggled.connect(self._emit_change)
        self.rb_online.toggled.connect(self._emit_change)
        self.rb_offline.toggled.connect(self._emit_change)
        self.spn_font.valueChanged.connect(self._emit_change)
        self.spn_bg_op.valueChanged.connect(self._emit_change)
        self.chk_autorefresh.toggled.connect(self._emit_change)
        self.spn_interval.valueChanged.connect(self._emit_change)
        self.chk_show_bar.toggled.connect(self._emit_change)
        self.chk_show_prog.toggled.connect(self._emit_change)
        self.spn_brd_op.valueChanged.connect(self._emit_change)
        self.cmb_mod.currentIndexChanged.connect(self._emit_change)
        self.chk_close_copy.toggled.connect(self._emit_change)
        self.cmb_tray_act.currentIndexChanged.connect(self._emit_change)
        self.chk_swap_tray.toggled.connect(self._emit_change)

        QTimer.singleShot(300, self.refresh_installed_packs_status)

    def _set_btn_color_preview(self, btn: QPushButton, hex_color: str, title: str):
        c = QColor(hex_color)
        luminance = 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()
        txt = "#000000" if luminance > 140 else "#FFFFFF"
        btn.setText(f"{title}: {hex_color.upper()}")
        btn.setStyleSheet(
            f"QPushButton {{ background: {hex_color}; color: {txt}; border: 1px solid #666; "
            f"border-radius: 5px; padding: 6px 10px; font-weight: bold; }}"
        )

    def _pick_color(self, key: str, btn: QPushButton):
        col = QColorDialog.getColor(QColor(self.cfg[key]), self, "Выберите цвет")
        if col.isValid():
            self.cfg[key] = col.name()
            titles = {
                "text_color": "Цвет текста",
                "bg_color": "Цвет подложки",
                "border_color": "Цвет рамки",
            }
            self._set_btn_color_preview(btn, self.cfg[key], titles[key])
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

    def _load_into_ui(self):
        self._block_all(True)
        idx_s = self.cmb_src.findData(self.cfg["source_lang"])
        if idx_s >= 0:
            self.cmb_src.setCurrentIndex(idx_s)
        idx_t = self.cmb_tgt.findData(self.cfg["target_lang"])
        if idx_t >= 0:
            self.cmb_tgt.setCurrentIndex(idx_t)

        mode = self.cfg["engine_mode"]
        self.rb_auto.setChecked(mode == "auto")
        self.rb_online.setChecked(mode == "online")
        self.rb_offline.setChecked(mode == "offline")

        self.spn_font.setValue(int(self.cfg["font_size"]))
        self.spn_bg_op.setValue(int(self.cfg["bg_opacity"]))
        self._set_btn_color_preview(self.btn_txt_color, self.cfg["text_color"], "Цвет текста")
        self._set_btn_color_preview(self.btn_bg_color, self.cfg["bg_color"], "Цвет подложки")

        self.chk_autorefresh.setChecked(bool(self.cfg["auto_refresh"]))
        self.spn_interval.setValue(int(self.cfg["refresh_interval"]))
        self.chk_show_bar.setChecked(bool(self.cfg["show_region_bar"]))
        self.chk_show_prog.setChecked(bool(self.cfg["show_progress_bar"]))
        self.spn_brd_op.setValue(int(self.cfg["border_opacity"]))
        self._set_btn_color_preview(self.btn_brd_color, self.cfg["border_color"], "Цвет рамки")

        idx_m = self.cmb_mod.findData(self.cfg["selection_modifier"])
        if idx_m >= 0:
            self.cmb_mod.setCurrentIndex(idx_m)
        self.chk_close_copy.setChecked(bool(self.cfg["close_after_copy"]))

        idx_ta = self.cmb_tray_act.findData(self.cfg["tray_action"])
        if idx_ta >= 0:
            self.cmb_tray_act.setCurrentIndex(idx_ta)
        self.chk_swap_tray.setChecked(bool(self.cfg["swap_tray_buttons"]))

        self.hk_region.setKeySequence(QKeySequence(self.cfg["hotkey_region"]))
        self.hk_screen.setKeySequence(QKeySequence(self.cfg["hotkey_screen"]))
        self.hk_auto.setKeySequence(QKeySequence(self.cfg["hotkey_autorefresh"]))
        self.hk_pin.setKeySequence(QKeySequence(self.cfg["hotkey_pin"]))
        self._block_all(False)

    def _block_all(self, flag: bool):
        for w in (
            self.cmb_src, self.cmb_tgt, self.rb_auto, self.rb_online, self.rb_offline,
            self.spn_font, self.sld_font, self.spn_bg_op, self.sld_bg_op,
            self.chk_autorefresh, self.spn_interval, self.sld_interval,
            self.chk_show_bar, self.chk_show_prog, self.spn_brd_op, self.sld_brd_op,
            self.cmb_mod, self.chk_close_copy, self.cmb_tray_act, self.chk_swap_tray
        ):
            w.blockSignals(flag)

    def sync_autorefresh_from_bar(self, enabled: bool, interval: int):
        self._block_all(True)
        self.chk_autorefresh.setChecked(enabled)
        self.spn_interval.setValue(interval)
        self.sld_interval.setValue(interval)
        self._block_all(False)
        self.cfg["auto_refresh"] = enabled
        self.cfg["refresh_interval"] = interval
        save_config(self.cfg)

    def sync_pin_button(self, pinned: bool):
        self.btn_pin.blockSignals(True)
        self.btn_pin.setChecked(pinned)
        self.btn_pin.blockSignals(False)

    def _emit_change(self, *_args):
        self.cfg["source_lang"] = self.cmb_src.currentData()
        self.cfg["target_lang"] = self.cmb_tgt.currentData()
        if self.rb_online.isChecked():
            self.cfg["engine_mode"] = "online"
        elif self.rb_offline.isChecked():
            self.cfg["engine_mode"] = "offline"
        else:
            self.cfg["engine_mode"] = "auto"

        self.cfg["font_size"] = self.spn_font.value()
        self.cfg["bg_opacity"] = self.spn_bg_op.value()
        self.cfg["auto_refresh"] = self.chk_autorefresh.isChecked()
        self.cfg["refresh_interval"] = self.spn_interval.value()
        self.cfg["show_region_bar"] = self.chk_show_bar.isChecked()
        self.cfg["show_progress_bar"] = self.chk_show_prog.isChecked()
        self.cfg["border_opacity"] = self.spn_brd_op.value()
        self.cfg["selection_modifier"] = self.cmb_mod.currentData()
        self.cfg["close_after_copy"] = self.chk_close_copy.isChecked()
        self.cfg["tray_action"] = self.cmb_tray_act.currentData()
        self.cfg["swap_tray_buttons"] = self.chk_swap_tray.isChecked()

        save_config(self.cfg)
        self.config_changed.emit(dict(self.cfg))

    def _apply_hotkeys_from_ui(self):
        for key, widget in (
            ("hotkey_region", self.hk_region),
            ("hotkey_screen", self.hk_screen),
            ("hotkey_autorefresh", self.hk_auto),
            ("hotkey_pin", self.hk_pin),
        ):
            seq = widget.keySequence().toString().split(",")[0].strip()
            if seq:
                self.cfg[key] = seq
        save_config(self.cfg)
        self.hotkeys_changed.emit()
        self.set_status("Горячие клавиши обновлены")

    def _reset_hotkeys(self):
        for key in ("hotkey_region", "hotkey_screen", "hotkey_autorefresh", "hotkey_pin"):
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
                self.lbl_offline_status.setText("Офлайн-пакеты ещё не скачаны. Выбери нужные языки выше и нажми «Скачать».")
            else:
                names = ", ".join(f"{p.from_code.upper()}→{p.to_code.upper()}" for p in pkgs)
                self.lbl_offline_status.setText(f"Установлены офлайн-пакеты: {names}")
        except ImportError:
            self.lbl_offline_status.setText("Офлайн-движок ещё не установлен. При нажатии «Скачать» он установится сам.")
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
        color = "#FF7B72" if is_error else "#7EE787"
        self.lbl_status.setStyleSheet(f"color: {color}; font-size: 12px; padding: 2px 4px;")
        self.lbl_status.setText(text)

    def closeEvent(self, event):
        # При нажатии на крестик — сворачиваем в трей (закрыть полностью можно кнопкой «Выход»)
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

    def __init__(self, app: QApplication):
        self.app = app
        self.app.setQuitOnLastWindowClosed(False)
        self.cfg = load_config()
        self.engine = TranslationEngine()

        self.last_region: Optional[QRect] = None
        self.last_captured_img: Optional[np.ndarray] = None
        self.is_pinned = False
        self.is_busy = False
        self._worker: Optional[TranslateWorker] = None

        self.copy_bar = CopyPopupBar()
        self.overlay = TranslationOverlay(self.copy_bar)
        self.overlay.copied_done.connect(self._on_copied)

        self.region_frame = RegionFrameOverlay()
        self.region_bar = RegionControlBar()
        self.region_bar.auto_toggled.connect(self._on_bar_auto_toggled)
        self.region_bar.interval_changed.connect(self._on_bar_interval_changed)
        self.region_bar.refresh_now.connect(self._trigger_region_rescan_forced)
        self.region_bar.close_clicked.connect(self.dismiss_all)

        self.selector = RegionSelector()
        self.selector.region_selected.connect(self._on_region_selected)

        self.settings = SettingsWindow(self.cfg)
        self.settings.config_changed.connect(self._on_config_changed)
        self.settings.hotkeys_changed.connect(self._register_all_hotkeys)
        self.settings.request_region_translate.connect(self.start_region_selection)
        self.settings.request_test_overlay.connect(self.show_test_overlay)
        self.settings.pin_toggled.connect(self._on_pin_toggled)
        self.settings.request_quit.connect(self.quit_app)

        # Иконка в трее (генерируется программно)
        self.tray = QSystemTrayIcon(self._make_tray_icon(), self.app)
        self.tray.setToolTip(f"{APP_NAME}\nПКМ — перевод • ЛКМ — настройки")
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

        # Глобальные горячие клавиши через WinAPI
        self._hk_filter = NativeHotkeyFilter(self._on_hotkey)
        self.app.installNativeEventFilter(self._hk_filter)
        self._register_all_hotkeys()

        # Таймер опроса ввода (Ctrl/Shift для выделения + автоскрытие при клике мимо)
        self._prev_buttons: dict[int, bool] = {}
        self._prev_keys: dict[int, bool] = {}
        self._overlay_shown_at = 0.0

        self.input_timer = QTimer()
        self.input_timer.setInterval(35)
        self.input_timer.timeout.connect(self._poll_input)
        self.input_timer.start()

        # Таймер автообновления области (плавная полоска-таймер 30 FPS)
        self._refresh_elapsed_ms = 0
        self.auto_timer = QTimer()
        self.auto_timer.setInterval(40)
        self.auto_timer.timeout.connect(self._on_auto_tick)

        self._update_tray_tooltip()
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
            self.tray.setToolTip(f"{APP_NAME}\nЛКМ — перевод • ПКМ — настройки")
        else:
            self.tray.setToolTip(f"{APP_NAME}\nПКМ — перевод • ЛКМ — настройки")

    def _register_all_hotkeys(self):
        for hid in (self.HK_REGION, self.HK_SCREEN, self.HK_AUTO, self.HK_PIN):
            WinAPI.unregister_hotkey(hid)
        WinAPI.register_hotkey(self.HK_REGION, self.cfg["hotkey_region"])
        WinAPI.register_hotkey(self.HK_SCREEN, self.cfg["hotkey_screen"])
        WinAPI.register_hotkey(self.HK_AUTO, self.cfg["hotkey_autorefresh"])
        WinAPI.register_hotkey(self.HK_PIN, self.cfg["hotkey_pin"])

    def _on_hotkey(self, hotkey_id: int):
        if hotkey_id == self.HK_REGION:
            self.start_region_selection()
        elif hotkey_id == self.HK_SCREEN:
            self.translate_screen_or_last()
        elif hotkey_id == self.HK_AUTO:
            new_state = not self.cfg["auto_refresh"]
            self.cfg["auto_refresh"] = new_state
            save_config(self.cfg)
            self.settings.sync_autorefresh_from_bar(new_state, self.cfg["refresh_interval"])
            self._sync_auto_refresh_ui()
            self.settings.set_status(
                f"Автообновление: {'ВКЛ' if new_state else 'ВЫКЛ'}"
            )
        elif hotkey_id == self.HK_PIN:
            self.is_pinned = not self.is_pinned
            self.settings.sync_pin_button(self.is_pinned)
            self.settings.set_status(
                f"Режим предпросмотра (закрепление): {'ВКЛ' if self.is_pinned else 'ВЫКЛ'}"
            )

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason):
        swap = bool(self.cfg["swap_tray_buttons"])
        is_translate_click = (
            (reason == QSystemTrayIcon.ActivationReason.Trigger and swap)
            or (reason == QSystemTrayIcon.ActivationReason.Context and not swap)
        )
        is_settings_click = (
            (reason == QSystemTrayIcon.ActivationReason.Context and swap)
            or (reason == QSystemTrayIcon.ActivationReason.Trigger and not swap)
            or (reason == QSystemTrayIcon.ActivationReason.MiddleClick)
        )

        if is_translate_click:
            act = self.cfg["tray_action"]
            if act == "fullscreen":
                self.translate_rect(QGuiApplication.primaryScreen().geometry(), is_region=False)
            elif act == "last_region" and self.last_region is not None:
                self.translate_rect(self.last_region, is_region=True)
            else:
                self.start_region_selection()
        elif is_settings_click:
            self.settings.showNormal()
            self.settings.raise_()
            self.settings.activateWindow()

    def _on_config_changed(self, new_cfg: dict):
        self.cfg = new_cfg
        self._update_tray_tooltip()
        self.overlay.apply_config(self.cfg)
        self._sync_auto_refresh_ui()

    def _on_pin_toggled(self, pinned: bool):
        self.is_pinned = pinned

    def _on_bar_auto_toggled(self, enabled: bool):
        self.cfg["auto_refresh"] = enabled
        self.settings.sync_autorefresh_from_bar(enabled, self.cfg["refresh_interval"])
        self._sync_auto_refresh_ui()

    def _on_bar_interval_changed(self, interval: int):
        self.cfg["refresh_interval"] = interval
        self.settings.sync_autorefresh_from_bar(self.cfg["auto_refresh"], interval)
        self._refresh_elapsed_ms = 0

    def _on_copied(self):
        self.settings.set_status("Текст скопирован в буфер обмена")
        if self.cfg.get("close_after_copy", False):
            QTimer.singleShot(250, self.dismiss_all)

    def start_region_selection(self):
        self.auto_timer.stop()
        self.region_frame.hide()
        self.region_bar.hide()
        self.overlay.hide()
        self.selector.start()

    def translate_screen_or_last(self):
        if self.last_region is not None:
            self.translate_rect(self.last_region, is_region=True)
        else:
            self.translate_rect(QGuiApplication.primaryScreen().geometry(), is_region=False)

    def _on_region_selected(self, rect: QRect):
        self.last_region = rect
        self.last_captured_img = None
        self.translate_rect(rect, is_region=True)

    def _trigger_region_rescan_forced(self):
        if self.last_region is not None:
            self.last_captured_img = None
            self._refresh_elapsed_ms = 0
            self.translate_rect(self.last_region, is_region=True)

    def show_test_overlay(self):
        prim = QGuiApplication.primaryScreen().geometry()
        cx = prim.x() + prim.width() // 2 - 220
        cy = prim.y() + 120
        demo_blocks = [
            TranslatedBlock(
                QRect(cx, cy, 420, 30),
                "Sample header text",
                "Пример заголовка для настройки шрифта и прозрачности",
            ),
            TranslatedBlock(
                QRect(cx, cy + 44, 380, 28),
                "Hold Ctrl and click words",
                "Зажми Ctrl и кликни по любым словам чтобы скопировать",
            ),
            TranslatedBlock(
                QRect(cx, cy + 88, 220, 28),
                "Download button",
                "Кнопка Скачать",
            ),
        ]
        self.is_pinned = True
        self.settings.sync_pin_button(True)
        self._snapshot_input_state()
        self.overlay.set_blocks(demo_blocks, self.cfg)
        self.settings.set_status("Показан тестовый перевод — двигай ползунки для настройки")

    def _sync_auto_refresh_ui(self):
        if self.last_region is not None and (self.overlay.isVisible() or self.cfg["auto_refresh"]):
            self.region_frame.configure(
                self.last_region,
                self.cfg["border_color"],
                self.cfg["border_opacity"],
                self.cfg["show_progress_bar"] and self.cfg["auto_refresh"],
            )
            self.region_bar.sync_state(self.cfg["auto_refresh"], self.cfg["refresh_interval"])
            self.region_bar.place_for_region(self.last_region)

            if self.cfg["auto_refresh"]:
                self.region_frame.show()
                if self.cfg["show_region_bar"]:
                    self.region_bar.show()
                else:
                    self.region_bar.hide()
                if not self.auto_timer.isActive():
                    self._refresh_elapsed_ms = 0
                    self.auto_timer.start()
            else:
                self.auto_timer.stop()
                self.region_frame.set_progress(0.0)
                if self.overlay.isVisible() and self.cfg["show_region_bar"]:
                    self.region_frame.show()
                    self.region_bar.show()
                else:
                    self.region_frame.hide()
                    self.region_bar.hide()
        else:
            self.auto_timer.stop()
            self.region_frame.hide()
            self.region_bar.hide()

    def _capture_clean(self, rect: QRect) -> tuple[np.ndarray, float]:
        """Снимает чистый скриншот без мигания (или с быстрым скрытием на старых сборках Windows)."""
        need_temp_hide = self.overlay.isVisible() and not self.overlay._exclude_ok
        if need_temp_hide:
            self.overlay.hide()
            self.region_frame.hide()
            QApplication.processEvents()
            time.sleep(0.02)

        rgb, dpr = capture_virtual_rect(rect)

        if need_temp_hide:
            self.overlay.show()
            if self.cfg["auto_refresh"]:
                self.region_frame.show()
        return rgb, dpr

    def translate_rect(self, rect: QRect, is_region: bool = True, check_diff: bool = False):
        if self.is_busy:
            return
        rgb, dpr = self._capture_clean(rect)
        if check_diff and not images_differ(self.last_captured_img, rgb):
            return
        self.last_captured_img = rgb
        self.is_busy = True
        self.settings.set_status("Распознавание и перевод...")

        self._worker = TranslateWorker(self.engine, rgb, rect.topLeft(), dpr, self.cfg)
        self._worker.finished_ok.connect(lambda blocks, info: self._on_translate_ok(blocks, info, is_region))
        self._worker.finished_err.connect(self._on_translate_err)
        self._worker.start()

    def _on_translate_ok(self, blocks: list[TranslatedBlock], info: str, is_region: bool):
        self.is_busy = False
        if not blocks:
            self.settings.set_status("Текст в выбранной области не найден", is_error=True)
            if is_region and self.cfg["auto_refresh"]:
                self.overlay.hide()
                self._sync_auto_refresh_ui()
            return

        self._snapshot_input_state()
        self.overlay.set_blocks(blocks, self.cfg)
        self.settings.set_status(f"Переведено блоков: {len(blocks)} • Режим: {info}")
        if is_region:
            self._sync_auto_refresh_ui()

    def _on_translate_err(self, err: str):
        self.is_busy = False
        self.settings.set_status(f"Ошибка: {err}", is_error=True)

    def _on_auto_tick(self):
        if not self.cfg["auto_refresh"] or self.last_region is None:
            self.auto_timer.stop()
            return
        total_ms = max(1000, int(self.cfg["refresh_interval"]) * 1000)
        self._refresh_elapsed_ms += self.auto_timer.interval()
        progress = min(1.0, self._refresh_elapsed_ms / total_ms)
        self.region_frame.set_progress(progress)
        if self._refresh_elapsed_ms >= total_ms:
            self._refresh_elapsed_ms = 0
            if not self.is_busy:
                self.translate_rect(self.last_region, is_region=True, check_diff=True)

    def _snapshot_input_state(self):
        self._overlay_shown_at = time.monotonic()
        for vk in (WinAPI.VK_LBUTTON, WinAPI.VK_RBUTTON, WinAPI.VK_MBUTTON):
            self._prev_buttons[vk] = WinAPI.is_key_down(vk)
        for vk in range(0x08, 0xDF):
            self._prev_keys[vk] = WinAPI.is_key_down(vk)

    def _cursor_over_own_ui(self) -> bool:
        pt = QCursor.pos()
        for w in (self.settings, self.copy_bar, self.region_bar):
            if w.isVisible() and w.geometry().contains(pt):
                return True
        if self.overlay._context_menu_open:
            return True
        return False

    def _poll_input(self):
        if not self.overlay.isVisible() and not self.region_frame.isVisible():
            return

        # 1. Определяем, зажата ли клавиша выделения (Ctrl или Shift)
        mod_vk = WinAPI.VK_SHIFT if self.cfg["selection_modifier"] == "shift" else WinAPI.VK_CONTROL
        mod_down = WinAPI.is_key_down(mod_vk)
        if self.overlay.isVisible():
            self.overlay.set_interactive(mod_down or self.overlay._context_menu_open)

        # 2. Обработка Ctrl+C для копирования выделенных слов
        c_down = WinAPI.is_key_down(WinAPI.VK_C)
        c_prev = self._prev_keys.get(WinAPI.VK_C, False)
        if c_down and not c_prev and WinAPI.is_key_down(WinAPI.VK_CONTROL):
            if self.overlay.isVisible() and self.overlay.selection_order:
                self.overlay.copy_selected()
                self._prev_keys[WinAPI.VK_C] = c_down
                return

        # 3. Esc всегда закрывает оверлей и останавливает автообновление
        esc_down = WinAPI.is_key_down(WinAPI.VK_ESCAPE)
        esc_prev = self._prev_keys.get(WinAPI.VK_ESCAPE, False)
        if esc_down and not esc_prev and (time.monotonic() - self._overlay_shown_at) > 0.2:
            self.dismiss_all()
            self._prev_keys[WinAPI.VK_ESCAPE] = esc_down
            return

        # 4. Автоскрытие перевода при клике мимо или нажатии любой клавиши (когда автообновление и предпросмотр выключены)
        can_dismiss = (
            self.overlay.isVisible()
            and not self.cfg["auto_refresh"]
            and not self.is_pinned
            and not mod_down
            and (time.monotonic() - self._overlay_shown_at) > 0.25
        )

        # Проверка кликов мыши
        for vk in (WinAPI.VK_LBUTTON, WinAPI.VK_RBUTTON, WinAPI.VK_MBUTTON):
            down = WinAPI.is_key_down(vk)
            prev = self._prev_buttons.get(vk, False)
            self._prev_buttons[vk] = down
            if can_dismiss and down and not prev:
                if not self._cursor_over_own_ui():
                    self.dismiss_overlay_only()
                    return

        # Проверка нажатия любых клавиш (кроме Ctrl / Shift / Alt / Win)
        settings_active = self.settings.isVisible() and self.settings.isActiveWindow()
        for vk in range(0x08, 0xDF):
            down = WinAPI.is_key_down(vk)
            prev = self._prev_keys.get(vk, False)
            self._prev_keys[vk] = down
            if can_dismiss and not settings_active and down and not prev:
                if vk not in WinAPI.MODIFIER_VKS:
                    self.dismiss_overlay_only()
                    return

    def dismiss_overlay_only(self):
        self.overlay.hide()
        self.copy_bar.hide()
        if not self.cfg["auto_refresh"]:
            self.region_frame.hide()
            self.region_bar.hide()

    def dismiss_all(self):
        self.auto_timer.stop()
        if self.cfg["auto_refresh"]:
            self.cfg["auto_refresh"] = False
            self.settings.sync_autorefresh_from_bar(False, self.cfg["refresh_interval"])
        self.overlay.hide()
        self.copy_bar.hide()
        self.region_frame.hide()
        self.region_bar.hide()

    def quit_app(self):
        self.dismiss_all()
        self.input_timer.stop()
        for hid in (self.HK_REGION, self.HK_SCREEN, self.HK_AUTO, self.HK_PIN):
            WinAPI.unregister_hotkey(hid)
        self.tray.hide()
        self.app.quit()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    controller = ScreenTranslatorApp(app)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
