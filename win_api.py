import ctypes
import ctypes.wintypes as wintypes
import os
from typing import Callable, Optional

from PyQt6.QtCore import (
    QAbstractNativeEventFilter,
    QMimeData,
    QPoint,
    QRect,
    Qt,
    QUrl,
    pyqtSignal,
)
from PyQt6.QtGui import QGuiApplication, QPixmap
from PyQt6.QtWidgets import QApplication, QLineEdit

from core_config import logger

# =============================================================================
# ТАБЛИЦЫ ФИЗИЧЕСКИХ VK-КОДОВ (РАБОТАЮТ В ЛЮБОЙ РАСКЛАДКЕ RU/EN/DE)
# =============================================================================

RU_TO_EN_KEY: dict[str, str] = {
    "Й": "Q", "Ц": "W", "У": "E", "К": "R", "Е": "T", "Н": "Y", "Г": "U",
    "Ш": "I", "Щ": "O", "З": "P", "Х": "[", "Ъ": "]", "Ф": "A", "Ы": "S",
    "В": "D", "А": "F", "П": "G", "Р": "H", "О": "J", "Л": "K", "Д": "L",
    "Ж": ";", "Э": "'", "Я": "Z", "Ч": "X", "С": "C", "М": "V", "И": "B",
    "Т": "N", "Ь": "M", "Б": ",", "Ю": ".", "Ё": "`",
}

VK_TO_NAME: dict[int, str] = {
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


# =============================================================================
# СТРУКТУРЫ WINAPI (ACRYLIC, MONITORINFOEXW, DWM)
# =============================================================================

class _ACCENT_POLICY(ctypes.Structure):
    _fields_ = [
        ("AccentState", ctypes.c_int),
        ("AccentFlags", ctypes.c_int),
        ("GradientColor", ctypes.c_uint32),
        ("AnimationId", ctypes.c_int),
    ]


class _WINDOWCOMPOSITIONATTRIBDATA(ctypes.Structure):
    _fields_ = [
        ("Attribute", ctypes.c_int),
        ("Data", ctypes.c_void_p),
        ("SizeOfData", ctypes.c_size_t),
    ]


class _MONITORINFOEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
        ("szDevice", wintypes.WCHAR * 32),
    ]


_WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


# =============================================================================
# ОБЁРТКА WINAPI (64-BIT SAFE)
# =============================================================================

class WinAPI:
    GWL_EXSTYLE = -20
    WS_EX_TRANSPARENT = 0x00000020
    WS_EX_LAYERED = 0x00080000
    WS_EX_TOOLWINDOW = 0x00000080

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

    GA_ROOT = 2
    GW_OWNER = 4
    MONITOR_DEFAULTTONEAREST = 2
    DWMWA_EXTENDED_FRAME_BOUNDS = 9
    DWMWA_CLOAKED = 14
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

    WCA_ACCENT_POLICY = 19
    ACCENT_DISABLED = 0
    ACCENT_ENABLE_BLURBEHIND = 3
    ACCENT_ENABLE_ACRYLICBLURBEHIND = 4

    _user32 = ctypes.windll.user32
    _kernel32 = ctypes.windll.kernel32
    _dwmapi = ctypes.windll.dwmapi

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

    _user32.IsWindow.argtypes = [wintypes.HWND]
    _user32.IsWindow.restype = wintypes.BOOL
    _user32.IsWindowVisible.argtypes = [wintypes.HWND]
    _user32.IsWindowVisible.restype = wintypes.BOOL
    _user32.IsIconic.argtypes = [wintypes.HWND]
    _user32.IsIconic.restype = wintypes.BOOL
    _user32.GetForegroundWindow.argtypes = []
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    _user32.GetAncestor.restype = wintypes.HWND
    _user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    _user32.GetWindow.restype = wintypes.HWND
    _user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _user32.GetWindowRect.restype = wintypes.BOOL
    _user32.EnumWindows.argtypes = [_WNDENUMPROC, wintypes.LPARAM]
    _user32.EnumWindows.restype = wintypes.BOOL
    _user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetClassNameW.restype = ctypes.c_int
    _user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    _user32.GetWindowTextLengthW.restype = ctypes.c_int
    _user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetWindowTextW.restype = ctypes.c_int
    _user32.GetWindowThreadProcessId.argtypes = [
        wintypes.HWND, ctypes.POINTER(wintypes.DWORD)
    ]
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    _user32.MonitorFromWindow.restype = wintypes.HMONITOR
    _user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
    _user32.MonitorFromPoint.restype = wintypes.HMONITOR
    _user32.GetMonitorInfoW.argtypes = [
        wintypes.HMONITOR, ctypes.POINTER(_MONITORINFOEXW)
    ]
    _user32.GetMonitorInfoW.restype = wintypes.BOOL

    try:
        _set_wca = _user32.SetWindowCompositionAttribute
        _set_wca.argtypes = [
            wintypes.HWND, ctypes.POINTER(_WINDOWCOMPOSITIONATTRIBDATA)
        ]
        _set_wca.restype = wintypes.BOOL
    except AttributeError:
        _set_wca = None

    _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL
    _kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    _kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL

    _dwmapi.DwmGetWindowAttribute.argtypes = [
        wintypes.HWND,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    _dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long

    # --- Сквозные клики и исключение из захвата ---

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

    # --- Системный Acrylic (оставлен для совместимости) ---

    @classmethod
    def set_window_acrylic(
        cls,
        hwnd: int,
        enabled: bool,
        tint_hex: str = "#181C24",
        opacity: int = 185,
    ) -> bool:
        if not hwnd or cls._set_wca is None:
            return False
        try:
            policy = _ACCENT_POLICY()
            if enabled:
                clean = tint_hex.lstrip("#")
                if len(clean) != 6:
                    clean = "181C24"
                r = int(clean[0:2], 16)
                g = int(clean[2:4], 16)
                b = int(clean[4:6], 16)
                a = max(20, min(250, int(opacity)))
                policy.AccentState = cls.ACCENT_ENABLE_ACRYLICBLURBEHIND
                policy.AccentFlags = 2
                policy.GradientColor = (a << 24) | (b << 16) | (g << 8) | r
            else:
                policy.AccentState = cls.ACCENT_DISABLED
                policy.AccentFlags = 0
                policy.GradientColor = 0

            data = _WINDOWCOMPOSITIONATTRIBDATA()
            data.Attribute = cls.WCA_ACCENT_POLICY
            data.Data = ctypes.addressof(policy)
            data.SizeOfData = ctypes.sizeof(policy)
            return bool(cls._set_wca(hwnd, ctypes.byref(data)))
        except Exception as exc:
            logger.debug("Acrylic недоступен для HWND %s: %s", hwnd, exc)
            return False

    # --- Состояние клавиш и глобальные хоткеи ---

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
            if p == "shift" and not cls.is_key_down(cls.VK_SHIFT):
                return False
            if p == "alt" and not cls.is_key_down(cls.VK_MENU):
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

    # --- Информация об окнах, привязка (HWND), список .exe и Per-Monitor DPI ---

    @classmethod
    def is_window_valid(cls, hwnd: int) -> bool:
        if not hwnd:
            return False
        return bool(cls._user32.IsWindow(hwnd)) and bool(cls._user32.IsWindowVisible(hwnd))

    @classmethod
    def is_window_minimized(cls, hwnd: int) -> bool:
        if not hwnd:
            return True
        return bool(cls._user32.IsIconic(hwnd))

    @classmethod
    def is_window_cloaked(cls, hwnd: int) -> bool:
        cloaked = wintypes.DWORD(0)
        hr = cls._dwmapi.DwmGetWindowAttribute(
            hwnd, cls.DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked)
        )
        return hr == 0 and cloaked.value != 0

    @classmethod
    def get_root_window(cls, hwnd: int) -> int:
        if not hwnd:
            return 0
        return int(cls._user32.GetAncestor(hwnd, cls.GA_ROOT) or hwnd)

    @classmethod
    def get_foreground_window(cls) -> int:
        fg = int(cls._user32.GetForegroundWindow() or 0)
        return cls.get_root_window(fg) if fg else 0

    @classmethod
    def get_window_pid(cls, hwnd: int) -> int:
        if not hwnd:
            return 0
        pid = wintypes.DWORD(0)
        cls._user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return int(pid.value)

    @classmethod
    def get_window_title(cls, hwnd: int) -> str:
        if not hwnd:
            return ""
        length = cls._user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(length + 1)
        cls._user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value

    @classmethod
    def get_window_class(cls, hwnd: int) -> str:
        if not hwnd:
            return ""
        buf = ctypes.create_unicode_buffer(256)
        cls._user32.GetClassNameW(hwnd, buf, 256)
        return buf.value

    @classmethod
    def get_window_exe_name(cls, hwnd: int) -> str:
        pid = cls.get_window_pid(hwnd)
        if not pid:
            return ""
        h_proc = cls._kernel32.OpenProcess(cls.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not h_proc:
            return ""
        try:
            size = wintypes.DWORD(1024)
            buf = ctypes.create_unicode_buffer(size.value)
            ok = cls._kernel32.QueryFullProcessImageNameW(
                h_proc, 0, buf, ctypes.byref(size)
            )
            if ok and buf.value:
                return os.path.basename(buf.value)
            return ""
        finally:
            cls._kernel32.CloseHandle(h_proc)

    @classmethod
    def list_visible_app_exes(cls) -> list[tuple[str, str]]:
        """Возвращает список (exe_name, window_title) для всех видимых открытых программ."""
        own_pid = os.getpid()
        ignored_classes = {
            "Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
            "Windows.UI.Core.CoreWindow", "NotifyIconOverflowWindow",
        }
        ignored_exes = {"textinputhost.exe", "shellexperiencehost.exe", "searchhost.exe"}
        found: dict[str, tuple[str, str]] = {}

        def _enum_cb(hwnd: int, _lparam: int) -> bool:
            if not cls._user32.IsWindowVisible(hwnd):
                return True
            if cls.is_window_cloaked(hwnd):
                return True
            if cls.get_window_pid(hwnd) == own_pid:
                return True
            if cls.get_window_class(hwnd) in ignored_classes:
                return True
            title = cls.get_window_title(hwnd).strip()
            if not title:
                return True
            exe = cls.get_window_exe_name(hwnd).strip()
            if not exe or exe.lower() in ignored_exes:
                return True
            key = exe.lower()
            if key not in found:
                found[key] = (exe, title[:55])
            return True

        cb = _WNDENUMPROC(_enum_cb)
        cls._user32.EnumWindows(cb, 0)
        return sorted(found.values(), key=lambda x: x[0].lower())

    @classmethod
    def get_window_physical_rect(cls, hwnd: int) -> Optional[tuple[int, int, int, int]]:
        if not hwnd or not cls._user32.IsWindow(hwnd):
            return None
        rect = wintypes.RECT()
        hr = cls._dwmapi.DwmGetWindowAttribute(
            hwnd,
            cls.DWMWA_EXTENDED_FRAME_BOUNDS,
            ctypes.byref(rect),
            ctypes.sizeof(rect),
        )
        if hr != 0:
            if not cls._user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                return None
        w = rect.right - rect.left
        h = rect.bottom - rect.top
        if w <= 0 or h <= 0:
            return None
        return int(rect.left), int(rect.top), int(w), int(h)

    @classmethod
    def _monitor_screen_mapping(cls, hmon: int):
        mi = _MONITORINFOEXW()
        mi.cbSize = ctypes.sizeof(_MONITORINFOEXW)
        if not cls._user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            prim = QGuiApplication.primaryScreen()
            return None, prim
        dev_name = mi.szDevice
        matched_screen = None
        for scr in QGuiApplication.screens():
            if scr.name() == dev_name:
                matched_screen = scr
                break
        if matched_screen is None:
            matched_screen = QGuiApplication.primaryScreen()
        return mi.rcMonitor, matched_screen

    @classmethod
    def physical_point_to_qt(cls, px: int, py: int) -> QPoint:
        pt = wintypes.POINT(int(px), int(py))
        hmon = cls._user32.MonitorFromPoint(pt, cls.MONITOR_DEFAULTTONEAREST)
        rc_mon, scr = cls._monitor_screen_mapping(hmon)
        if scr is None:
            return QPoint(px, py)
        dpr = float(scr.devicePixelRatio()) or 1.0
        if rc_mon is not None:
            g = scr.geometry()
            lx = g.x() + int(round((px - rc_mon.left) / dpr))
            ly = g.y() + int(round((py - rc_mon.top) / dpr))
            return QPoint(lx, ly)
        return QPoint(int(round(px / dpr)), int(round(py / dpr)))

    @classmethod
    def qt_point_to_physical(cls, pt: QPoint) -> tuple[int, int]:
        scr = QGuiApplication.screenAt(pt) or QGuiApplication.primaryScreen()
        if scr is None:
            return pt.x(), pt.y()
        dpr = float(scr.devicePixelRatio()) or 1.0
        g = scr.geometry()
        approx = wintypes.POINT(int(round(pt.x() * dpr)), int(round(pt.y() * dpr)))
        hmon = cls._user32.MonitorFromPoint(approx, cls.MONITOR_DEFAULTTONEAREST)
        mi = _MONITORINFOEXW()
        mi.cbSize = ctypes.sizeof(_MONITORINFOEXW)
        if cls._user32.GetMonitorInfoW(hmon, ctypes.byref(mi)) and mi.szDevice == scr.name():
            px = mi.rcMonitor.left + int(round((pt.x() - g.x()) * dpr))
            py = mi.rcMonitor.top + int(round((pt.y() - g.y()) * dpr))
            return px, py
        return int(round(pt.x() * dpr)), int(round(pt.y() * dpr))

    @classmethod
    def get_window_qrect(cls, hwnd: int) -> Optional[QRect]:
        phys = cls.get_window_physical_rect(hwnd)
        if phys is None:
            return None
        px, py, pw, ph = phys
        hmon = cls._user32.MonitorFromWindow(hwnd, cls.MONITOR_DEFAULTTONEAREST)
        rc_mon, scr = cls._monitor_screen_mapping(hmon)
        if scr is None:
            return QRect(px, py, pw, ph)
        dpr = float(scr.devicePixelRatio()) or 1.0
        if rc_mon is not None:
            g = scr.geometry()
            lx = g.x() + int(round((px - rc_mon.left) / dpr))
            ly = g.y() + int(round((py - rc_mon.top) / dpr))
            lw = max(1, int(round(pw / dpr)))
            lh = max(1, int(round(ph / dpr)))
            return QRect(lx, ly, lw, lh)
        return QRect(
            int(round(px / dpr)),
            int(round(py / dpr)),
            max(1, int(round(pw / dpr))),
            max(1, int(round(ph / dpr))),
        )

    @classmethod
    def find_window_under_qpoint(
        cls, pt: QPoint, exclude_hwnds: Optional[set[int]] = None
    ) -> int:
        px, py = cls.qt_point_to_physical(pt)
        own_pid = os.getpid()
        excluded = exclude_hwnds or set()
        ignored_classes = {
            "Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
            "Windows.UI.Core.CoreWindow", "NotifyIconOverflowWindow",
        }
        found_hwnd = 0

        def _enum_cb(hwnd: int, _lparam: int) -> bool:
            nonlocal found_hwnd
            if hwnd in excluded:
                return True
            if not cls._user32.IsWindowVisible(hwnd) or cls._user32.IsIconic(hwnd):
                return True
            if cls.is_window_cloaked(hwnd):
                return True
            if cls.get_window_pid(hwnd) == own_pid:
                return True
            cls_name = cls.get_window_class(hwnd)
            if cls_name in ignored_classes:
                return True
            ex_style = cls._user32.GetWindowLongW(hwnd, cls.GWL_EXSTYLE)
            if (ex_style & cls.WS_EX_TRANSPARENT) and (ex_style & cls.WS_EX_LAYERED):
                return True
            phys = cls.get_window_physical_rect(hwnd)
            if phys is None:
                return True
            rx, ry, rw, rh = phys
            if rx <= px <= rx + rw and ry <= py <= ry + rh:
                found_hwnd = int(hwnd)
                return False
            return True

        cb = _WNDENUMPROC(_enum_cb)
        cls._user32.EnumWindows(cb, 0)
        return found_hwnd

    @classmethod
    def is_target_window_foreground_or_owned(cls, target_hwnd: int) -> bool:
        if not target_hwnd or not cls.is_window_valid(target_hwnd) or cls.is_window_minimized(target_hwnd):
            return False
        fg = cls.get_foreground_window()
        if not fg:
            return True
        if fg == target_hwnd:
            return True
        own_pid = os.getpid()
        fg_pid = cls.get_window_pid(fg)
        if fg_pid == own_pid:
            return True
        target_pid = cls.get_window_pid(target_hwnd)
        if target_pid and fg_pid == target_pid:
            return True
        owner = int(cls._user32.GetWindow(fg, cls.GW_OWNER) or 0)
        if owner == target_hwnd:
            return True
        return False


# =============================================================================
# ФИЛЬТР ГЛОБАЛЬНЫХ ХОТКЕЕВ, ВИДЖЕТ ВВОДА ХОТКЕЕВ И БУФЕР ОБМЕНА
# =============================================================================

class NativeHotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, callback: Callable[[int], None]):
        super().__init__()
        self._callback = callback

    def nativeEventFilter(self, eventType, message):
        try:
            if eventType in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == WinAPI.WM_HOTKEY:
                    self._callback(int(msg.wParam))
                    return True, 0
        except Exception as exc:
            logger.debug("Ошибка nativeEventFilter: %s", exc)
        return False, 0


class HotkeyEdit(QLineEdit):
    """Поле ввода хоткеев по физическим VK-кодам (любая раскладка RU/EN/DE)."""

    hotkey_changed = pyqtSignal(str)

    def __init__(self, initial: str = "", parent=None):
        super().__init__(initial, parent)
        self.setReadOnly(True)
        self.setMinimumWidth(118)
        self.setPlaceholderText("Нажми клавиши...")
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete):
            if self.text():
                self.setText("")
                self.hotkey_changed.emit("")
            return
        vk = int(event.nativeVirtualKey())
        if vk in (0x10, 0x11, 0x12, 0x5B, 0x5C, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0):
            return
        key_name = VK_TO_NAME.get(vk)
        if not key_name:
            return
        mods = event.modifiers()
        parts: list[str] = []
        if mods & Qt.KeyboardModifier.ControlModifier:
            parts.append("Ctrl")
        if mods & Qt.KeyboardModifier.AltModifier:
            parts.append("Alt")
        if mods & Qt.KeyboardModifier.ShiftModifier:
            parts.append("Shift")
        if not parts and not key_name.startswith("F"):
            return
        parts.append(key_name)
        seq = "+".join(parts)
        self.setText(seq)
        self.setCursorPosition(0)
        self.hotkey_changed.emit(seq)


def copy_pixmap_and_optional_file(pixmap: QPixmap, filepath: Optional[str] = None) -> None:
    """Кладёт в буфер обмена изображение и (если указан) путь к файлу (QUrl/CF_HDROP)."""
    mime = QMimeData()
    mime.setImageData(pixmap.toImage())
    if filepath and os.path.exists(filepath):
        mime.setUrls([QUrl.fromLocalFile(os.path.abspath(filepath))])
    QApplication.clipboard().setMimeData(mime)