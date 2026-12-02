import copy
import datetime
import os
import sys
import time
import webbrowser
from typing import Any, Optional

import numpy as np
from PyQt6.QtCore import QPoint, QRect, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QAction,
    QColor,
    QCursor,
    QFont,
    QGuiApplication,
    QIcon,
    QImage,
    QPainter,
    QPen,
    QPixmap,
)
from PyQt6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSlider,
    QSystemTrayIcon,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core_config import (
    AI_PROVIDERS,
    AI_PROVIDERS_MAP,
    APP_NAME,
    APP_VERSION,
    DEFAULT_CONFIG,
    DEFAULT_TOOLBAR_LAYOUT,
    DICT_CACHE_PATH,
    HOTKEY_FIELDS,
    INTERVAL_STEPS,
    LANGUAGES,
    MODIFIER_OPTIONS,
    OFFLINE_PACK_OPTIONS,
    SCREENSHOTS_DIR,
    TOOLBAR_BUTTONS_META,
    TOOLBAR_ROW_BREAK,
    DictionaryCache,
    ProfileManager,
    clamp_interval,
    load_config,
    logger,
    save_config,
    setup_logging,
)
from dialogs_extra import (
    AIKeyEditDialog,
    BackupDialog,
    DictionaryEditorDialog,
    InteractiveHelpDialog,
    ProfileExeBindDialog,
    SupportAuthorDialog,
)
from ocr_translator import (
    AITestKeyWorker,
    OfflineInstallerWorker,
    TranslatedBlock,
    TranslateWorker,
    TranslationEngine,
    capture_virtual_pixmap,
    capture_virtual_rect,
    images_differ,
    recompute_blocks_chameleon,
)
from overlay_system import CopyPopupBar, RegionSelector, RegionSession, TranslationOverlay
from ui_theme import (
    DARK_QSS,
    LIGHT_QSS,
    FluentIndicatorStyle,
    IntCounter,
    IntervalCounter,
    LiveColorPickerDialog,
    get_menu_qss,
    make_vector_icon,
)
from win_api import HotkeyEdit, NativeHotkeyFilter, WinAPI, copy_pixmap_and_optional_file


# =============================================================================
# ВСПОМОГАТЕЛЬНАЯ ОБЁРТКА ПРОКРУТКИ ВКЛАДОК
# =============================================================================

def wrap_in_scroll(widget: QWidget) -> QScrollArea:
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setWidget(widget)
    return scroll


# =============================================================================
# ГЛАВНОЕ ОКНО НАСТРОЕК v3.3 (5 ПРОКРУЧИВАЕМЫХ ВКЛАДОК)
# =============================================================================

class SettingsWindow(QMainWindow):
    config_changed = pyqtSignal(dict)
    hotkeys_changed = pyqtSignal()
    request_region_translate = pyqtSignal()
    help_dialog_requested = pyqtSignal()
    test_overlay_toggled = pyqtSignal(bool)
    pin_toggled = pyqtSignal(bool)
    clear_cache_clicked = pyqtSignal()
    open_dict_editor_requested = pyqtSignal()
    open_backup_requested = pyqtSignal()
    open_support_requested = pyqtSignal()
    profile_apply_requested = pyqtSignal(str)
    profile_save_current_requested = pyqtSignal()
    profile_update_coords_requested = pyqtSignal(str)
    request_quit = pyqtSignal()

    def __init__(
        self,
        cfg: dict[str, Any],
        style_proxy: FluentIndicatorStyle,
        cache: DictionaryCache,
        profiles: ProfileManager,
        engine: TranslationEngine,
    ):
        super().__init__()
        self.cfg = copy.deepcopy(cfg)
        self.style_proxy = style_proxy
        self.cache = cache
        self.profiles = profiles
        self.engine = engine

        self._installer: Optional[OfflineInstallerWorker] = None
        self._ai_tester: Optional[AITestKeyWorker] = None
        self._hk_edits: dict[str, HotkeyEdit] = {}
        self._prev_mods: dict[str, str] = {}

        self.setWindowTitle(APP_NAME)
        self.setMinimumSize(700, 640)
        self.resize(770, 720)

        self._build_ui()
        self._load_into_ui()
        self.apply_theme(str(self.cfg.get("theme", "dark")))

    def apply_theme(self, theme: str) -> None:
        is_dark = theme != "light"
        self.style_proxy.is_dark = is_dark
        self.setStyleSheet(DARK_QSS if is_dark else LIGHT_QSS)
        icon_col = "#FFFFFF" if is_dark else "#1F2328"

        self.btn_day.blockSignals(True)
        self.btn_night.blockSignals(True)
        self.btn_day.setChecked(not is_dark)
        self.btn_night.setChecked(is_dark)
        self.btn_day.blockSignals(False)
        self.btn_night.blockSignals(False)

        self.btn_day.setIcon(make_vector_icon("sun", "#FFFFFF" if not is_dark else icon_col, 15))
        self.btn_night.setIcon(make_vector_icon("moon", "#FFFFFF" if is_dark else icon_col, 15))
        self.btn_swap_lang.setIcon(make_vector_icon("swap", icon_col, 15))
        self.btn_help_dlg.setIcon(make_vector_icon("help", icon_col, 15))
        self.btn_support.setIcon(make_vector_icon("heart", "#F43F5E", 15))
        self.btn_pin.setIcon(make_vector_icon("pin", icon_col, 15))
        self.btn_edit_dict.setIcon(make_vector_icon("dict", icon_col, 15))
        self.btn_clear_cache.setIcon(make_vector_icon("trash", icon_col, 15))
        self.btn_go.setIcon(make_vector_icon("region", "#FFFFFF", 15))
        self.btn_quit.setIcon(make_vector_icon("quit", "#FFFFFF", 15))

        for cnt in (
            self.cnt_font,
            self.cnt_compact_font,
            self.cnt_min_font,
            self.cnt_bg_op,
            self.cnt_brd_op,
            self.cnt_freeze_blur,
            self.cnt_freeze_op,
        ):
            cnt.update_icon_theme(is_dark)
        self.cnt_interval.update_icon_theme(is_dark)
        self._refresh_color_buttons()

    def _on_theme_pick(self, theme: str) -> None:
        self.cfg["theme"] = theme
        self.apply_theme(theme)
        save_config(self.cfg)
        self.config_changed.emit(copy.deepcopy(self.cfg))

    # =========================================================================
    # ПОСТРОЕНИЕ 5 ПРОКРУЧИВАЕМЫХ ВКЛАДОК
    # =========================================================================

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(12, 10, 12, 10)
        main_layout.setSpacing(8)

        self.tabs = QTabWidget()

        theme_bar = QWidget()
        tb_lay = QHBoxLayout(theme_bar)
        tb_lay.setContentsMargins(0, 2, 2, 2)
        tb_lay.setSpacing(4)
        self.btn_day = QPushButton()
        self.btn_day.setCheckable(True)
        self.btn_day.setFixedSize(30, 26)
        self.btn_day.setToolTip("Дневная (светлая) тема")
        self.btn_day.clicked.connect(lambda: self._on_theme_pick("light"))

        self.btn_night = QPushButton()
        self.btn_night.setCheckable(True)
        self.btn_night.setFixedSize(30, 26)
        self.btn_night.setToolTip("Ночная (тёмная) тема")
        self.btn_night.clicked.connect(lambda: self._on_theme_pick("dark"))

        tb_lay.addWidget(self.btn_day)
        tb_lay.addWidget(self.btn_night)
        self.tabs.setCornerWidget(theme_bar, Qt.Corner.TopRightCorner)
        main_layout.addWidget(self.tabs, 1)

        self.tabs.addTab(wrap_in_scroll(self._build_tab_translate()), "Перевод и Офлайн")
        self.tabs.addTab(wrap_in_scroll(self._build_tab_view()), "Вид и Панель")
        self.tabs.addTab(wrap_in_scroll(self._build_tab_ai()), "ИИ-перевод")
        self.tabs.addTab(wrap_in_scroll(self._build_tab_profiles()), "Профили")
        self.tabs.addTab(wrap_in_scroll(self._build_tab_controls()), "Управление и Трей")

        status_row = QHBoxLayout()
        self.lbl_status = QLabel("Готов к работе")
        self.lbl_status.setStyleSheet("color: #2EA043; font-size: 12px; font-weight: bold;")
        self.lbl_version = QLabel(f"Версия {APP_VERSION}")
        self.lbl_version.setStyleSheet("color: #8B949E; font-size: 11px;")
        status_row.addWidget(self.lbl_status, 1)
        status_row.addWidget(self.lbl_version)
        main_layout.addLayout(status_row)

        bottom = QHBoxLayout()
        self.btn_go = QPushButton(" Выделить область")
        self.btn_go.setStyleSheet(
            "QPushButton { background: #238636; color: white; border-color: #2EA043; font-weight: bold; }"
            "QPushButton:hover { background: #2EA043; }"
        )
        self.btn_go.clicked.connect(self.request_region_translate.emit)

        self.btn_help_dlg = QPushButton(" Помощь")
        self.btn_help_dlg.clicked.connect(self.help_dialog_requested.emit)

        self.btn_support = QPushButton(" Поддержать")
        self.btn_support.clicked.connect(self.open_support_requested.emit)

        self.btn_hide = QPushButton("В трей")
        self.btn_hide.clicked.connect(self.hide)

        self.btn_quit = QPushButton(" Выход")
        self.btn_quit.setStyleSheet(
            "QPushButton { background: #A4262C; color: white; border-color: #C42B1C; }"
            "QPushButton:hover { background: #D13438; }"
        )
        self.btn_quit.clicked.connect(self.request_quit.emit)

        bottom.addWidget(self.btn_go, 1)
        bottom.addWidget(self.btn_help_dlg)
        bottom.addWidget(self.btn_support)
        bottom.addWidget(self.btn_hide)
        bottom.addWidget(self.btn_quit)
        main_layout.addLayout(bottom)

        self._connect_live_signals()
        self.refresh_cache_count()
        self.refresh_profiles_list()
        self.refresh_ai_table()
        QTimer.singleShot(300, self.refresh_installed_packs_status)

    # --- Вкладка 1: Перевод и Офлайн ---
    def _build_tab_translate(self) -> QWidget:
        tab = QWidget()
        t1 = QVBoxLayout(tab)
        t1.setSpacing(10)

        grp_lang = QGroupBox("Языки и распознавание (OCR)")
        gl = QGridLayout(grp_lang)
        self.cmb_src = QComboBox()
        self.cmb_tgt = QComboBox()
        for code, title, _, _ in LANGUAGES:
            self.cmb_src.addItem(title, code)
            if code != "auto":
                self.cmb_tgt.addItem(title, code)

        self.btn_swap_lang = QPushButton()
        self.btn_swap_lang.setFixedSize(34, 28)
        self.btn_swap_lang.setToolTip("Поменять языки местами")
        self.btn_swap_lang.clicked.connect(self._swap_languages)

        row_lang = QHBoxLayout()
        row_lang.addWidget(QLabel("С:"))
        row_lang.addWidget(self.cmb_src, 1)
        row_lang.addWidget(self.btn_swap_lang)
        row_lang.addWidget(QLabel("На:"))
        row_lang.addWidget(self.cmb_tgt, 1)
        gl.addLayout(row_lang, 0, 0, 1, 2)

        self.chk_skip_target = QCheckBox(
            "Пропускать слова на целевом языке (оставлять русский текст без плашек)"
        )
        self.chk_camel = QCheckBox(
            "Разделять слитные термины CamelCase (AutoGrid → Auto Grid, ключ в кэше исходный)"
        )
        self.chk_winocr_enhance = QCheckBox(
            "Усиленный Windows OCR для мелких тёмных шрифтов (апскейл 2x + автоконтраст, 3ds Max)"
        )
        gl.addWidget(self.chk_skip_target, 1, 0, 1, 2)
        gl.addWidget(self.chk_camel, 2, 0, 1, 2)
        gl.addWidget(self.chk_winocr_enhance, 3, 0, 1, 2)

        gl.addWidget(QLabel("Движок OCR:"), 4, 0)
        self.cmb_ocr = QComboBox()
        self.cmb_ocr.addItem("Авто (Windows OCR для RU/EN/DE + RapidOCR для CJK)", "auto")
        self.cmb_ocr.addItem("Только Windows OCR (встроенный системный)", "winocr")
        self.cmb_ocr.addItem("Только RapidOCR (универсальный ONNX)", "rapidocr")
        gl.addWidget(self.cmb_ocr, 4, 1)

        self.lbl_ocr_info = QLabel(f"Статус OCR: {self.engine.ocr_status_label()}")
        self.lbl_ocr_info.setWordWrap(True)
        self.lbl_ocr_info.setStyleSheet(
            "color: #2EA043; font-size: 11px; font-weight: bold;"
            if self.engine.winocr_available()
            else "color: #F59E0B; font-size: 11px; font-weight: bold;"
        )
        gl.addWidget(self.lbl_ocr_info, 5, 0, 1, 2)
        t1.addWidget(grp_lang)

        grp_mode = QGroupBox("Режим базового движка перевода")
        gm = QVBoxLayout(grp_mode)
        self.rb_auto = QRadioButton(
            "Автовыбор (Онлайн Google → резерв MyMemory → при отсутствии сети Офлайн Argos)"
        )
        self.rb_online = QRadioButton("Только Онлайн (Google + резерв MyMemory, без офлайн-моделей)")
        self.rb_offline = QRadioButton("Только Офлайн (локально без интернета через Argos Translate)")
        self.mode_group = QButtonGroup(self)
        for rb in (self.rb_auto, self.rb_online, self.rb_offline):
            self.mode_group.addButton(rb)
            gm.addWidget(rb)
        t1.addWidget(grp_mode)

        grp_cache = QGroupBox("Постоянный словарь-кэш и пользовательские правки")
        gc = QVBoxLayout(grp_cache)
        row_c = QHBoxLayout()
        self.lbl_cache_info = QLabel()
        self.btn_edit_dict = QPushButton(" Редактор словаря")
        self.btn_edit_dict.clicked.connect(self.open_dict_editor_requested.emit)
        self.btn_clear_cache = QPushButton(" Очистить")
        self.btn_clear_cache.clicked.connect(self._ask_clear_cache)
        row_c.addWidget(self.lbl_cache_info, 1)
        row_c.addWidget(self.btn_edit_dict)
        row_c.addWidget(self.btn_clear_cache)
        gc.addLayout(row_c)

        self.chk_hl_custom = QCheckBox(
            "Подсвечивать исправленные вручную слова тонкой оранжевой линией в оверлее"
        )
        gc.addWidget(self.chk_hl_custom)
        t1.addWidget(grp_cache)

        grp_off = QGroupBox("Офлайн-пакеты Argos Translate (установка в 1 клик)")
        go = QVBoxLayout(grp_off)
        grid_packs = QGridLayout()
        grid_packs.setVerticalSpacing(8)
        self.pack_checks: list[tuple[str, str, QCheckBox]] = []
        for idx, (sc, tc, label) in enumerate(OFFLINE_PACK_OPTIONS):
            cb = QCheckBox(label)
            cb.setMinimumHeight(24)
            if (sc, tc) in (("en", "ru"), ("zh", "ru")):
                cb.setChecked(True)
            grid_packs.addWidget(cb, idx // 2, idx % 2)
            self.pack_checks.append((sc, tc, cb))
        go.addLayout(grid_packs)

        self.btn_dl_offline = QPushButton("Скачать / Установить выбранные пакеты")
        self.btn_dl_offline.setStyleSheet(
            "QPushButton { background: #1F6FEB; color: white; border-color: #388BFD; font-weight: bold; }"
            "QPushButton:hover { background: #388BFD; }"
        )
        self.btn_dl_offline.clicked.connect(self._start_offline_download)
        go.addWidget(self.btn_dl_offline)

        self.prog_offline = QProgressBar()
        self.prog_offline.setValue(0)
        self.lbl_offline_status = QLabel("Статус: проверка пакетов...")
        self.lbl_offline_status.setWordWrap(True)
        self.lbl_offline_status.setStyleSheet("color: #8B949E; font-size: 11px;")
        go.addWidget(self.prog_offline)
        go.addWidget(self.lbl_offline_status)
        t1.addWidget(grp_off)
        t1.addStretch(1)
        return tab

    # --- Вкладка 2: Вид, Шрифты, Хамелеон, Обводка, Матовое стекло и Конструктор ---
    def _build_tab_view(self) -> QWidget:
        tab = QWidget()
        t2 = QVBoxLayout(tab)
        t2.setSpacing(10)

        row_prev = QHBoxLayout()
        self.btn_pin = QPushButton(" Закрепить предпросмотр")
        self.btn_pin.setCheckable(True)
        self.btn_pin.toggled.connect(self.pin_toggled.emit)

        self.btn_test_overlay = QPushButton("Живой тест плашек на экране (вкл/выкл)")
        self.btn_test_overlay.setCheckable(True)
        self.btn_test_overlay.toggled.connect(self.test_overlay_toggled.emit)
        row_prev.addWidget(self.btn_pin, 1)
        row_prev.addWidget(self.btn_test_overlay, 1)
        t2.addLayout(row_prev)

        grp_style = QGroupBox("Шрифты, внешний вид плашек, «Хамелеон» и обводка")
        gs = QGridLayout(grp_style)

        gs.addWidget(QLabel("Обычный шрифт (когда Aa выключен):"), 0, 0)
        self.sld_font = QSlider(Qt.Orientation.Horizontal)
        self.sld_font.setRange(6, 36)
        self.cnt_font = IntCounter(6, 36, 12, " pt")
        self.sld_font.valueChanged.connect(self.cnt_font.setValue)
        self.cnt_font.valueChanged.connect(self.sld_font.setValue)
        gs.addWidget(self.sld_font, 0, 1)
        gs.addWidget(self.cnt_font, 0, 2)

        gs.addWidget(QLabel("Компактный шрифт (когда Aa включён):"), 1, 0)
        self.sld_compact_font = QSlider(Qt.Orientation.Horizontal)
        self.sld_compact_font.setRange(6, 32)
        self.cnt_compact_font = IntCounter(6, 32, 9, " pt")
        self.sld_compact_font.valueChanged.connect(self.cnt_compact_font.setValue)
        self.cnt_compact_font.valueChanged.connect(self.sld_compact_font.setValue)
        gs.addWidget(self.sld_compact_font, 1, 1)
        gs.addWidget(self.cnt_compact_font, 1, 2)

        gs.addWidget(QLabel("Минимальный порог шрифта (не ниже):"), 2, 0)
        self.sld_min_font = QSlider(Qt.Orientation.Horizontal)
        self.sld_min_font.setRange(6, 24)
        self.cnt_min_font = IntCounter(6, 24, 8, " pt")
        self.sld_min_font.valueChanged.connect(self.cnt_min_font.setValue)
        self.cnt_min_font.valueChanged.connect(self.sld_min_font.setValue)
        gs.addWidget(self.sld_min_font, 2, 1)
        gs.addWidget(self.cnt_min_font, 2, 2)

        gs.addWidget(QLabel("Прозрачность фона плашек (%):"), 3, 0)
        self.sld_bg_op = QSlider(Qt.Orientation.Horizontal)
        self.sld_bg_op.setRange(0, 100)
        self.cnt_bg_op = IntCounter(0, 100, 88, "%")
        self.sld_bg_op.valueChanged.connect(self.cnt_bg_op.setValue)
        self.cnt_bg_op.valueChanged.connect(self.sld_bg_op.setValue)
        gs.addWidget(self.sld_bg_op, 3, 1)
        gs.addWidget(self.cnt_bg_op, 3, 2)

        self.btn_txt_color = QPushButton("Цвет текста")
        self.btn_txt_color.clicked.connect(lambda: self._pick_color_live("text_color"))
        self.btn_bg_color = QPushButton("Цвет подложки")
        self.btn_bg_color.clicked.connect(lambda: self._pick_color_live("bg_color"))
        gs.addWidget(self.btn_txt_color, 4, 0)
        gs.addWidget(self.btn_bg_color, 4, 1, 1, 2)

        self.chk_chameleon = QCheckBox(
            "Адаптивный фон «Хамелеон» (мгновенно подстраивает фон плашки под кнопку)"
        )
        gs.addWidget(self.chk_chameleon, 5, 0, 1, 3)

        self.chk_block_border = QCheckBox(
            "Окантовка (обводка) плашек — визуально разделяет соседние кнопки"
        )
        gs.addWidget(self.chk_block_border, 6, 0, 1, 3)

        row_brd = QHBoxLayout()
        self.chk_block_border_auto = QCheckBox("Авто-контраст цвета обводки")
        self.btn_block_border_color = QPushButton("Цвет обводки")
        self.btn_block_border_color.clicked.connect(
            lambda: self._pick_color_live("block_border_color")
        )
        row_brd.addWidget(self.chk_block_border_auto)
        row_brd.addWidget(self.btn_block_border_color, 1)
        gs.addLayout(row_brd, 7, 0, 1, 3)

        self.chk_compact_default = QCheckBox(
            "Компактный режим (Aa) по умолчанию для новых областей (удобно для 3ds Max)"
        )
        gs.addWidget(self.chk_compact_default, 8, 0, 1, 3)

        gs.addWidget(QLabel("Позиция кнопки «Копировать (N)»:"), 9, 0)
        self.cmb_copy_pos = QComboBox()
        self.cmb_copy_pos.addItem("Справа на мини-панели (вне текста)", "bar_right")
        self.cmb_copy_pos.addItem("Отдельной полоской над рамкой", "above_frame")
        self.cmb_copy_pos.addItem("Отдельной полоской под рамкой", "below_frame")
        self.cmb_copy_pos.addItem("Возле первого выделенного слова", "near_word")
        gs.addWidget(self.cmb_copy_pos, 9, 1, 1, 2)
        t2.addWidget(grp_style)

        grp_auto = QGroupBox("Автообновление (видео / субтитры от 0.15с) и скрытая мини-панель")
        ga = QGridLayout(grp_auto)

        self.chk_autorefresh = QCheckBox("Включать автообновление для каждой новой области")
        ga.addWidget(self.chk_autorefresh, 0, 0, 1, 3)

        ga.addWidget(QLabel("Интервал обновления:"), 1, 0)
        self.sld_interval = QSlider(Qt.Orientation.Horizontal)
        self.sld_interval.setRange(0, len(INTERVAL_STEPS) - 1)
        self.cnt_interval = IntervalCounter(3.0)
        self.sld_interval.valueChanged.connect(
            lambda idx: self.cnt_interval.setValue(INTERVAL_STEPS[idx])
        )
        self.cnt_interval.valueChanged.connect(self._sync_interval_slider_from_counter)
        ga.addWidget(self.sld_interval, 1, 1)
        ga.addWidget(self.cnt_interval, 1, 2)

        self.chk_show_bar = QCheckBox("Показывать мини-панель управления над выделенной областью")
        self.chk_show_prog = QCheckBox("Показывать полоску-таймер и анимацию загрузки на рамке")
        ga.addWidget(self.chk_show_bar, 2, 0, 1, 3)
        ga.addWidget(self.chk_show_prog, 3, 0, 1, 3)

        self.chk_hidden_key = QCheckBox("Если панель скрыта: показывать при удержании клавиши:")
        self.cmb_hidden_key = QComboBox()
        self.cmb_hidden_key.addItem("Alt", "alt")
        self.cmb_hidden_key.addItem("Ctrl", "ctrl")
        self.cmb_hidden_key.addItem("Shift", "shift")
        self.chk_hidden_hover = QCheckBox(
            "Если панель скрыта: показывать при наведении на верхнюю грань рамки (~180 мс)"
        )
        ga.addWidget(self.chk_hidden_key, 4, 0, 1, 2)
        ga.addWidget(self.cmb_hidden_key, 4, 2)
        ga.addWidget(self.chk_hidden_hover, 5, 0, 1, 3)

        ga.addWidget(QLabel("Прозрачность рамки (%):"), 6, 0)
        self.sld_brd_op = QSlider(Qt.Orientation.Horizontal)
        self.sld_brd_op.setRange(10, 100)
        self.cnt_brd_op = IntCounter(10, 100, 75, "%")
        self.sld_brd_op.valueChanged.connect(self.cnt_brd_op.setValue)
        self.cnt_brd_op.valueChanged.connect(self.sld_brd_op.setValue)
        self.btn_brd_color = QPushButton("Цвет рамки")
        self.btn_brd_color.clicked.connect(lambda: self._pick_color_live("border_color"))
        ga.addWidget(self.sld_brd_op, 6, 1)
        ga.addWidget(self.cnt_brd_op, 6, 2)
        ga.addWidget(self.btn_brd_color, 7, 0, 1, 3)
        t2.addWidget(grp_auto)

        # Заморозка, Управляемое матовое стекло, Стоп-кадр, Скриншоты и Копирование (без эмодзи!)
        grp_frz = QGroupBox("Заморозка (стикер), Матовое стекло, Стоп-кадр, Скриншоты и Копирование")
        gf = QGridLayout(grp_frz)

        self.chk_stop_frame = QCheckBox(
            "Режим «Стоп-кадр» при выделении области (фиксирует выпадающие меню и подсказки)"
        )
        gf.addWidget(self.chk_stop_frame, 0, 0, 1, 3)

        gf.addWidget(QLabel("Стиль фона заморозки:"), 1, 0)
        self.cmb_freeze_style = QComboBox()
        self.cmb_freeze_style.addItem("1. Прозрачный (только плашки)", "transparent")
        self.cmb_freeze_style.addItem("2. Однотонный цвет", "solid")
        self.cmb_freeze_style.addItem("3. Матовое стекло (настраиваемое размытие)", "acrylic")
        self.cmb_freeze_style.addItem("4. Снимок с картинкой", "snapshot")
        gf.addWidget(self.cmb_freeze_style, 1, 1, 1, 2)

        gf.addWidget(QLabel("Сила размытия стекла (px):"), 2, 0)
        self.sld_freeze_blur = QSlider(Qt.Orientation.Horizontal)
        self.sld_freeze_blur.setRange(0, 25)
        self.cnt_freeze_blur = IntCounter(0, 25, 6, " px")
        self.sld_freeze_blur.valueChanged.connect(self.cnt_freeze_blur.setValue)
        self.cnt_freeze_blur.valueChanged.connect(self.sld_freeze_blur.setValue)
        gf.addWidget(self.sld_freeze_blur, 2, 1)
        gf.addWidget(self.cnt_freeze_blur, 2, 2)

        gf.addWidget(QLabel("Прозрачность тона заморозки (%):"), 3, 0)
        self.sld_freeze_op = QSlider(Qt.Orientation.Horizontal)
        self.sld_freeze_op.setRange(0, 100)
        self.cnt_freeze_op = IntCounter(0, 100, 55, "%")
        self.sld_freeze_op.valueChanged.connect(self.cnt_freeze_op.setValue)
        self.cnt_freeze_op.valueChanged.connect(self.sld_freeze_op.setValue)
        gf.addWidget(self.sld_freeze_op, 3, 1)
        gf.addWidget(self.cnt_freeze_op, 3, 2)

        self.btn_freeze_color = QPushButton("Цвет тона заморозки")
        self.btn_freeze_color.clicked.connect(lambda: self._pick_color_live("freeze_solid_color"))
        gf.addWidget(self.btn_freeze_color, 4, 0, 1, 3)

        self.chk_freeze_hide_bg = QCheckBox(
            "Скрывать отдельные плашки под словами на однотонном / матовом фоне стикера"
        )
        self.chk_freeze_ct = QCheckBox(
            "Замороженная заметка пропускает клики насквозь (если выкл — тащится за любую точку)"
        )
        gf.addWidget(self.chk_freeze_hide_bg, 5, 0, 1, 3)
        gf.addWidget(self.chk_freeze_ct, 6, 0, 1, 3)

        gf.addWidget(QLabel("Режим скриншота области:"), 7, 0)
        self.cmb_shot_mode = QComboBox()
        self.cmb_shot_mode.addItem("В буфер обмена + сохранить PNG в Screenshots", "both")
        self.cmb_shot_mode.addItem("Только в буфер обмена", "clipboard")
        self.cmb_shot_mode.addItem("Только сохранить PNG в папку Screenshots", "file")
        gf.addWidget(self.cmb_shot_mode, 7, 1, 1, 2)

        gf.addWidget(QLabel("Кнопка «Копировать всё»:"), 8, 0)
        self.cmb_copy_all_mode = QComboBox()
        self.cmb_copy_all_mode.addItem("Только перевод (по умолчанию)", "translated")
        self.cmb_copy_all_mode.addItem("Только оригинал", "original")
        self.cmb_copy_all_mode.addItem("Оригинал + перевод", "both")
        gf.addWidget(self.cmb_copy_all_mode, 8, 1, 1, 2)
        t2.addWidget(grp_frz)

        # Конструктор мини-панели (увеличенная высота списков)
        grp_bar = QGroupBox("Конструктор мини-панели (1 / 2 ряда и порядок кнопок)")
        gb = QVBoxLayout(grp_bar)

        row_rows = QHBoxLayout()
        row_rows.addWidget(QLabel("Компоновка панели:"))
        self.rb_1row = QRadioButton("1 ряд")
        self.rb_2row = QRadioButton("2 ряда (удобно для узких панелей вроде 3ds Max)")
        self.rows_group = QButtonGroup(self)
        self.rows_group.addButton(self.rb_1row)
        self.rows_group.addButton(self.rb_2row)
        row_rows.addWidget(self.rb_1row)
        row_rows.addWidget(self.rb_2row)
        row_rows.addStretch(1)
        gb.addLayout(row_rows)

        lists_row = QHBoxLayout()
        col_hid = QVBoxLayout()
        col_hid.addWidget(QLabel("Скрытые кнопки:"))
        self.lst_bar_hidden = QListWidget()
        self.lst_bar_hidden.setMinimumHeight(210)
        col_hid.addWidget(self.lst_bar_hidden)

        col_mid = QVBoxLayout()
        col_mid.addStretch(1)
        self.btn_bar_add = QPushButton("→")
        self.btn_bar_add.setFixedWidth(38)
        self.btn_bar_add.setToolTip("Добавить на мини-панель")
        self.btn_bar_add.clicked.connect(self._bar_move_to_active)

        self.btn_bar_rem = QPushButton("←")
        self.btn_bar_rem.setFixedWidth(38)
        self.btn_bar_rem.setToolTip("Скрыть с мини-панели")
        self.btn_bar_rem.clicked.connect(self._bar_move_to_hidden)

        self.btn_bar_up = QPushButton("↑")
        self.btn_bar_up.setFixedWidth(38)
        self.btn_bar_up.clicked.connect(lambda: self._bar_shift_active(-1))

        self.btn_bar_dn = QPushButton("↓")
        self.btn_bar_dn.setFixedWidth(38)
        self.btn_bar_dn.clicked.connect(lambda: self._bar_shift_active(1))

        for b in (self.btn_bar_add, self.btn_bar_rem, self.btn_bar_up, self.btn_bar_dn):
            col_mid.addWidget(b)
        col_mid.addStretch(1)

        col_act = QVBoxLayout()
        col_act.addWidget(QLabel("Активные кнопки (слева направо):"))
        self.lst_bar_active = QListWidget()
        self.lst_bar_active.setMinimumHeight(210)
        col_act.addWidget(self.lst_bar_active)

        lists_row.addLayout(col_hid, 1)
        lists_row.addLayout(col_mid)
        lists_row.addLayout(col_act, 1)
        gb.addLayout(lists_row)

        row_bar_tools = QHBoxLayout()
        btn_toggle_break = QPushButton("[ ↵ Перенос на 2-й ряд ] (вкл/выкл маркер)")
        btn_toggle_break.clicked.connect(self._bar_toggle_row_break)
        btn_bar_reset = QPushButton("Сбросить кнопки по умолчанию")
        btn_bar_reset.clicked.connect(self._bar_reset_default)
        row_bar_tools.addWidget(btn_toggle_break)
        row_bar_tools.addWidget(btn_bar_reset)
        gb.addLayout(row_bar_tools)
        t2.addWidget(grp_bar)

        t2.addStretch(1)
        return tab

    # --- Вкладка 3: ИИ-перевод (Каскад из нескольких ключей) ---
    def _build_tab_ai(self) -> QWidget:
        tab = QWidget()
        t3 = QVBoxLayout(tab)
        t3.setSpacing(10)

        banner = QLabel(
            "<b>Информация для новичков:</b> программа <b>полностью бесплатна</b>, "
            "использовать ИИ-перевод не обязательно — классический Онлайн (Google / MyMemory) "
            "и Офлайн (Argos) работают сразу. Если нужен максимально точный контекстный перевод, "
            "можно добавить бесплатные ключи <b>Google Gemini</b>, <b>Groq</b> (без карты), "
            "<b>OpenRouter (:free)</b> или локальную <b>Ollama / LM Studio</b>."
        )
        banner.setWordWrap(True)
        banner.setStyleSheet(
            "background: rgba(31, 111, 235, 0.14); border: 1px solid #388BFD; "
            "border-radius: 6px; padding: 8px;"
        )
        t3.addWidget(banner)

        grp_main = QGroupBox("Общие параметры ИИ-каскада")
        gm = QGridLayout(grp_main)
        self.chk_ai_enabled = QCheckBox(
            "Включить ИИ-перевод (при лимитах/сбое всех ключей — автооткат на Онлайн/Офлайн)"
        )
        gm.addWidget(self.chk_ai_enabled, 0, 0, 1, 2)

        gm.addWidget(QLabel("Контекст перевода:"), 1, 0)
        self.ed_ai_context = QLineEdit()
        self.ed_ai_context.setPlaceholderText(
            "Например: Интерфейс 3D-графики (3ds Max), Субтитры фильма"
        )
        gm.addWidget(self.ed_ai_context, 1, 1)
        t3.addWidget(grp_main)

        grp_keys = QGroupBox("Каскадный список ключей (приоритет сверху вниз 1..N)")
        gk = QVBoxLayout(grp_keys)

        self.tbl_ai = QTableWidget(0, 5)
        self.tbl_ai.setHorizontalHeaderLabels(["Вкл", "Сервис", "Модель", "Тариф", "Статус"])
        self.tbl_ai.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tbl_ai.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.tbl_ai.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl_ai.setMinimumHeight(190)
        self.tbl_ai.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_ai.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tbl_ai.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.tbl_ai.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_ai.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.tbl_ai.cellDoubleClicked.connect(lambda _r, _c: self._ai_edit_key())
        gk.addWidget(self.tbl_ai)

        row_btn1 = QHBoxLayout()
        btn_add = QPushButton("+ Добавить ключ")
        btn_add.setStyleSheet(
            "QPushButton { background: #238636; color: white; border-color: #2EA043; font-weight: bold; }"
        )
        btn_add.clicked.connect(self._ai_add_key)

        btn_edit = QPushButton("Изменить")
        btn_edit.clicked.connect(self._ai_edit_key)

        btn_toggle = QPushButton("Вкл / Выкл")
        btn_toggle.clicked.connect(self._ai_toggle_key)

        btn_up = QPushButton("↑ Выше")
        btn_up.clicked.connect(lambda: self._ai_move_key(-1))

        btn_dn = QPushButton("↓ Ниже")
        btn_dn.clicked.connect(lambda: self._ai_move_key(1))

        btn_del = QPushButton("Удалить")
        btn_del.clicked.connect(self._ai_delete_key)

        for b in (btn_add, btn_edit, btn_toggle, btn_up, btn_dn, btn_del):
            row_btn1.addWidget(b)
        gk.addLayout(row_btn1)

        row_btn2 = QHBoxLayout()
        self.btn_ai_test = QPushButton("Проверить выбранный ключ")
        self.btn_ai_test.clicked.connect(self._ai_test_key)

        btn_reset_cd = QPushButton("Сбросить паузы (cooldown)")
        btn_reset_cd.clicked.connect(self._ai_reset_cooldowns)

        btn_where = QPushButton("Где взять бесплатный ключ?")
        btn_where.clicked.connect(self._ai_show_free_guide)

        row_btn2.addWidget(self.btn_ai_test)
        row_btn2.addWidget(btn_reset_cd)
        row_btn2.addStretch(1)
        row_btn2.addWidget(btn_where)
        gk.addLayout(row_btn2)

        self.lbl_ai_test_res = QLabel("Готов к проверке ключей.")
        self.lbl_ai_test_res.setStyleSheet("color: #8B949E; font-size: 11px;")
        gk.addWidget(self.lbl_ai_test_res)
        t3.addWidget(grp_keys)
        t3.addStretch(1)
        return tab

    # --- Вкладка 4: Профили раскладок ---
    def _build_tab_profiles(self) -> QWidget:
        tab = QWidget()
        tp = QVBoxLayout(tab)
        tp.setSpacing(10)

        self.chk_auto_profile = QCheckBox(
            "Автоматически открывать привязанный профиль при активации окна программы (.exe)"
        )
        tp.addWidget(self.chk_auto_profile)

        grp = QGroupBox("Сохранённые раскладки областей (profiles.json)")
        gl = QVBoxLayout(grp)

        self.tbl_profiles = QTableWidget(0, 3)
        self.tbl_profiles.setHorizontalHeaderLabels(["Название профиля", "Областей", "Привязка к .exe"])
        self.tbl_profiles.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tbl_profiles.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.tbl_profiles.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl_profiles.setMinimumHeight(210)
        self.tbl_profiles.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tbl_profiles.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_profiles.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.tbl_profiles.cellDoubleClicked.connect(lambda _r, _c: self._profile_apply_selected())
        gl.addWidget(self.tbl_profiles)

        row1 = QHBoxLayout()
        btn_apply = QPushButton("Применить раскладку")
        btn_apply.setStyleSheet(
            "QPushButton { background: #1F6FEB; color: white; border-color: #388BFD; font-weight: bold; }"
        )
        btn_apply.clicked.connect(self._profile_apply_selected)

        btn_save_cur = QPushButton("Сохранить текущие области как профиль...")
        btn_save_cur.clicked.connect(self.profile_save_current_requested.emit)

        btn_upd = QPushButton("Пересохранить текущее расположение")
        btn_upd.clicked.connect(self._profile_update_selected)

        row1.addWidget(btn_apply)
        row1.addWidget(btn_save_cur)
        row1.addWidget(btn_upd)
        gl.addLayout(row1)

        row2 = QHBoxLayout()
        btn_ren = QPushButton("Переименовать")
        btn_ren.clicked.connect(self._profile_rename_selected)

        btn_exe = QPushButton("Привязать / сменить .exe...")
        btn_exe.clicked.connect(self._profile_bind_exe_selected)

        btn_del = QPushButton("Удалить профиль")
        btn_del.clicked.connect(self._profile_delete_selected)

        row2.addWidget(btn_ren)
        row2.addWidget(btn_exe)
        row2.addStretch(1)
        row2.addWidget(btn_del)
        gl.addLayout(row2)
        tp.addWidget(grp)
        tp.addStretch(1)
        return tab

    # --- Вкладка 5: Управление, 14 горячих клавиш, Трей и Бэкап ---
    def _build_tab_controls(self) -> QWidget:
        tab = QWidget()
        t5 = QVBoxLayout(tab)
        t5.setSpacing(10)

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

        gse.addWidget(QLabel("Пословный клик / Кисть:"), 0, 0)
        gse.addWidget(self.cmb_mod_brush, 0, 1)
        gse.addWidget(QLabel("Выделение областью:"), 1, 0)
        area_row = QHBoxLayout()
        area_row.addWidget(self.cmb_mod_area, 1)
        area_row.addWidget(self.cmb_area_shape, 1)
        gse.addLayout(area_row, 1, 1)
        gse.addWidget(QLabel("Выделение целыми строками:"), 2, 0)
        gse.addWidget(self.cmb_mod_line, 2, 1)

        self.chk_close_copy = QCheckBox("Закрывать перевод сразу после копирования (Вариант 1)")
        self.chk_dismiss_click = QCheckBox(
            "Скрывать перевод при клике мышкой мимо (иначе закрытие только по Esc / ✕)"
        )
        gse.addWidget(self.chk_close_copy, 3, 0, 1, 2)
        gse.addWidget(self.chk_dismiss_click, 4, 0, 1, 2)
        t5.addWidget(grp_sel)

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
        t5.addWidget(grp_tray)

        grp_hk = QGroupBox("Горячие клавиши (все 14 настраиваются, работают в любой раскладке RU/EN/DE)")
        gh = QGridLayout(grp_hk)
        gh.setColumnStretch(0, 2)
        gh.setColumnStretch(1, 1)
        gh.setColumnStretch(2, 2)
        gh.setColumnStretch(3, 1)
        half = (len(HOTKEY_FIELDS) + 1) // 2
        for idx, (key, title) in enumerate(HOTKEY_FIELDS):
            col_off = 0 if idx < half else 2
            row_i = idx if idx < half else idx - half
            ed = HotkeyEdit()
            ed.setMinimumWidth(132)
            ed.hotkey_changed.connect(lambda seq, k=key: self._on_hotkey_edited(k, seq))
            self._hk_edits[key] = ed
            gh.addWidget(QLabel(title + ":"), row_i, col_off)
            gh.addWidget(ed, row_i, col_off + 1)

        row_hk_btn = QHBoxLayout()
        btn_apply_hk = QPushButton("Применить клавиши")
        btn_apply_hk.clicked.connect(self._apply_hotkeys_from_ui)
        btn_reset_hk = QPushButton("Сбросить по умолчанию")
        btn_reset_hk.clicked.connect(self._reset_hotkeys)
        row_hk_btn.addWidget(btn_apply_hk)
        row_hk_btn.addWidget(btn_reset_hk)
        gh.addLayout(row_hk_btn, half, 0, 1, 4)
        t5.addWidget(grp_hk)

        grp_bak = QGroupBox("Резервное копирование и перенос настроек")
        gbk = QHBoxLayout(grp_bak)
        lbl_bak = QLabel("Экспорт и импорт настроек, словаря-кэша и профилей в один файл .json:")
        btn_bak = QPushButton("Экспорт / Импорт (.json)...")
        btn_bak.clicked.connect(self.open_backup_requested.emit)
        gbk.addWidget(lbl_bak, 1)
        gbk.addWidget(btn_bak)
        t5.addWidget(grp_bak)
        t5.addStretch(1)
        return tab

    # =========================================================================
    # СВЯЗЫВАНИЕ СИГНАЛОВ И СИНХРОНИЗАЦИЯ КОНФИГУРАЦИИ
    # =========================================================================

    def _connect_live_signals(self) -> None:
        self.cmb_mod_brush.currentIndexChanged.connect(lambda: self._on_mod_changed("mod_brush"))
        self.cmb_mod_area.currentIndexChanged.connect(lambda: self._on_mod_changed("mod_area"))
        self.cmb_mod_line.currentIndexChanged.connect(lambda: self._on_mod_changed("mod_line"))

        for sig in (
            self.cmb_src.currentIndexChanged,
            self.cmb_tgt.currentIndexChanged,
            self.chk_skip_target.toggled,
            self.chk_camel.toggled,
            self.chk_winocr_enhance.toggled,
            self.cmb_ocr.currentIndexChanged,
            self.rb_auto.toggled,
            self.rb_online.toggled,
            self.rb_offline.toggled,
            self.chk_hl_custom.toggled,
            self.cnt_font.valueChanged,
            self.cnt_compact_font.valueChanged,
            self.cnt_min_font.valueChanged,
            self.cnt_bg_op.valueChanged,
            self.chk_chameleon.toggled,
            self.chk_block_border.toggled,
            self.chk_block_border_auto.toggled,
            self.chk_compact_default.toggled,
            self.cmb_copy_pos.currentIndexChanged,
            self.chk_autorefresh.toggled,
            self.cnt_interval.valueChanged,
            self.chk_show_bar.toggled,
            self.chk_show_prog.toggled,
            self.chk_hidden_key.toggled,
            self.cmb_hidden_key.currentIndexChanged,
            self.chk_hidden_hover.toggled,
            self.cnt_brd_op.valueChanged,
            self.chk_stop_frame.toggled,
            self.cmb_freeze_style.currentIndexChanged,
            self.cnt_freeze_blur.valueChanged,
            self.cnt_freeze_op.valueChanged,
            self.chk_freeze_hide_bg.toggled,
            self.chk_freeze_ct.toggled,
            self.cmb_shot_mode.currentIndexChanged,
            self.cmb_copy_all_mode.currentIndexChanged,
            self.rb_1row.toggled,
            self.rb_2row.toggled,
            self.chk_ai_enabled.toggled,
            self.ed_ai_context.editingFinished,
            self.chk_auto_profile.toggled,
            self.cmb_area_shape.currentIndexChanged,
            self.chk_close_copy.toggled,
            self.chk_dismiss_click.toggled,
            self.cmb_tray_act.currentIndexChanged,
            self.chk_swap_tray.toggled,
        ):
            sig.connect(self._emit_change)

    def _block_all(self, flag: bool) -> None:
        widgets = (
            self.cmb_src, self.cmb_tgt, self.chk_skip_target, self.chk_camel,
            self.chk_winocr_enhance, self.cmb_ocr,
            self.rb_auto, self.rb_online, self.rb_offline, self.chk_hl_custom,
            self.cnt_font, self.sld_font, self.cnt_compact_font, self.sld_compact_font,
            self.cnt_min_font, self.sld_min_font, self.cnt_bg_op, self.sld_bg_op,
            self.chk_chameleon, self.chk_block_border, self.chk_block_border_auto,
            self.chk_compact_default, self.cmb_copy_pos,
            self.chk_autorefresh, self.cnt_interval, self.sld_interval,
            self.chk_show_bar, self.chk_show_prog, self.chk_hidden_key,
            self.cmb_hidden_key, self.chk_hidden_hover, self.cnt_brd_op, self.sld_brd_op,
            self.chk_stop_frame, self.cmb_freeze_style,
            self.cnt_freeze_blur, self.sld_freeze_blur,
            self.cnt_freeze_op, self.sld_freeze_op,
            self.chk_freeze_hide_bg, self.chk_freeze_ct,
            self.cmb_shot_mode, self.cmb_copy_all_mode, self.rb_1row, self.rb_2row,
            self.chk_ai_enabled, self.ed_ai_context, self.chk_auto_profile,
            self.cmb_mod_brush, self.cmb_mod_area, self.cmb_mod_line, self.cmb_area_shape,
            self.chk_close_copy, self.chk_dismiss_click, self.cmb_tray_act, self.chk_swap_tray,
        )
        for w in widgets:
            w.blockSignals(flag)

    @staticmethod
    def _set_combo(cmb: QComboBox, val: Any) -> None:
        idx = cmb.findData(val)
        if idx >= 0:
            cmb.setCurrentIndex(idx)

    def _sync_interval_slider_from_counter(self, val: float) -> None:
        c = clamp_interval(val)
        if c in INTERVAL_STEPS:
            self.sld_interval.blockSignals(True)
            self.sld_interval.setValue(INTERVAL_STEPS.index(c))
            self.sld_interval.blockSignals(False)

    def _load_into_ui(self) -> None:
        self._block_all(True)
        self._set_combo(self.cmb_src, self.cfg["source_lang"])
        self._set_combo(self.cmb_tgt, self.cfg["target_lang"])
        self.chk_skip_target.setChecked(bool(self.cfg["skip_target_lang"]))
        self.chk_camel.setChecked(bool(self.cfg["split_camel_case"]))
        self.chk_winocr_enhance.setChecked(bool(self.cfg.get("winocr_enhance", True)))
        self._set_combo(self.cmb_ocr, self.cfg["ocr_mode"])

        mode = self.cfg["engine_mode"]
        self.rb_auto.setChecked(mode == "auto")
        self.rb_online.setChecked(mode == "online")
        self.rb_offline.setChecked(mode == "offline")
        self.chk_hl_custom.setChecked(bool(self.cfg["highlight_custom_dict"]))

        self.cnt_font.setValue(int(self.cfg["font_size"]))
        self.sld_font.setValue(int(self.cfg["font_size"]))
        self.cnt_compact_font.setValue(int(self.cfg.get("compact_font_size", 9)))
        self.sld_compact_font.setValue(int(self.cfg.get("compact_font_size", 9)))
        self.cnt_min_font.setValue(int(self.cfg.get("min_font_size", 8)))
        self.sld_min_font.setValue(int(self.cfg.get("min_font_size", 8)))
        self.cnt_bg_op.setValue(int(self.cfg["bg_opacity"]))
        self.sld_bg_op.setValue(int(self.cfg["bg_opacity"]))

        self.chk_chameleon.setChecked(bool(self.cfg["chameleon_bg"]))
        self.chk_block_border.setChecked(bool(self.cfg.get("block_border_enabled", False)))
        self.chk_block_border_auto.setChecked(bool(self.cfg.get("block_border_auto", True)))
        self.chk_compact_default.setChecked(bool(self.cfg["compact_by_default"]))
        self._set_combo(self.cmb_copy_pos, self.cfg["copy_button_pos"])

        self.chk_autorefresh.setChecked(bool(self.cfg["auto_refresh"]))
        iv = clamp_interval(self.cfg["refresh_interval"])
        self.cnt_interval.setValue(iv)
        self._sync_interval_slider_from_counter(iv)
        self.chk_show_bar.setChecked(bool(self.cfg["show_region_bar"]))
        self.chk_show_prog.setChecked(bool(self.cfg["show_progress_bar"]))
        self.chk_hidden_key.setChecked(bool(self.cfg["hidden_bar_on_key"]))
        self._set_combo(self.cmb_hidden_key, self.cfg["hidden_bar_trigger_key"])
        self.chk_hidden_hover.setChecked(bool(self.cfg["hidden_bar_on_hover"]))
        self.cnt_brd_op.setValue(int(self.cfg["border_opacity"]))
        self.sld_brd_op.setValue(int(self.cfg["border_opacity"]))

        self.chk_stop_frame.setChecked(bool(self.cfg["freeze_frame_select"]))
        self._set_combo(self.cmb_freeze_style, self.cfg["freeze_bg_style"])
        blur_r = int(self.cfg.get("freeze_blur_radius", 6))
        self.cnt_freeze_blur.setValue(blur_r)
        self.sld_freeze_blur.setValue(blur_r)
        frz_op = int(self.cfg.get("freeze_solid_opacity", 55))
        self.cnt_freeze_op.setValue(frz_op)
        self.sld_freeze_op.setValue(frz_op)
        self.chk_freeze_hide_bg.setChecked(bool(self.cfg.get("freeze_hide_word_bg", True)))
        self.chk_freeze_ct.setChecked(bool(self.cfg["freeze_click_through"]))
        self._set_combo(self.cmb_shot_mode, self.cfg["screenshot_mode"])
        self._set_combo(self.cmb_copy_all_mode, self.cfg["copy_all_mode"])

        self.rb_1row.setChecked(int(self.cfg["toolbar_rows"]) != 2)
        self.rb_2row.setChecked(int(self.cfg["toolbar_rows"]) == 2)
        self._load_toolbar_constructor()

        self.chk_ai_enabled.setChecked(bool(self.cfg["ai_enabled"]))
        self.ed_ai_context.setText(str(self.cfg.get("ai_context", "")))
        self.chk_auto_profile.setChecked(bool(self.cfg.get("auto_profile_by_exe", True)))

        self._set_combo(self.cmb_mod_brush, self.cfg["mod_brush"])
        self._set_combo(self.cmb_mod_area, self.cfg["mod_area"])
        self._set_combo(self.cmb_mod_line, self.cfg["mod_line"])
        self._prev_mods = {
            "mod_brush": self.cfg["mod_brush"],
            "mod_area": self.cfg["mod_area"],
            "mod_line": self.cfg["mod_line"],
        }
        self._set_combo(self.cmb_area_shape, self.cfg["area_select_shape"])
        self.chk_close_copy.setChecked(bool(self.cfg["close_after_copy"]))
        self.chk_dismiss_click.setChecked(bool(self.cfg["dismiss_on_click"]))
        self._set_combo(self.cmb_tray_act, self.cfg["tray_action"])
        self.chk_swap_tray.setChecked(bool(self.cfg["swap_tray_buttons"]))
        self._update_tray_hint()

        for key, ed in self._hk_edits.items():
            ed.setText(str(self.cfg.get(key, "")))
            ed.setCursorPosition(0)

        self._refresh_color_buttons()
        self._block_all(False)

    def sync_external_config(self, cfg: dict[str, Any]) -> None:
        self.cfg = copy.deepcopy(cfg)
        self._load_into_ui()
        self.refresh_ai_table()

    def sync_pin_button(self, pinned: bool) -> None:
        self.btn_pin.blockSignals(True)
        self.btn_pin.setChecked(pinned)
        self.btn_pin.blockSignals(False)

    def sync_test_button(self, active: bool) -> None:
        self.btn_test_overlay.blockSignals(True)
        self.btn_test_overlay.setChecked(active)
        self.btn_test_overlay.blockSignals(False)

    def _emit_change(self, *_args) -> None:
        self.cfg["source_lang"] = self.cmb_src.currentData()
        self.cfg["target_lang"] = self.cmb_tgt.currentData()
        self.cfg["skip_target_lang"] = self.chk_skip_target.isChecked()
        self.cfg["split_camel_case"] = self.chk_camel.isChecked()
        self.cfg["winocr_enhance"] = self.chk_winocr_enhance.isChecked()
        self.cfg["ocr_mode"] = self.cmb_ocr.currentData()

        if self.rb_online.isChecked():
            self.cfg["engine_mode"] = "online"
        elif self.rb_offline.isChecked():
            self.cfg["engine_mode"] = "offline"
        else:
            self.cfg["engine_mode"] = "auto"

        self.cfg["highlight_custom_dict"] = self.chk_hl_custom.isChecked()

        min_f = self.cnt_min_font.value()
        norm_f = max(min_f, self.cnt_font.value())
        comp_f = max(min_f, self.cnt_compact_font.value())
        if norm_f != self.cnt_font.value():
            self.cnt_font.blockSignals(True)
            self.sld_font.blockSignals(True)
            self.cnt_font.setValue(norm_f)
            self.sld_font.setValue(norm_f)
            self.cnt_font.blockSignals(False)
            self.sld_font.blockSignals(False)
        if comp_f != self.cnt_compact_font.value():
            self.cnt_compact_font.blockSignals(True)
            self.sld_compact_font.blockSignals(True)
            self.cnt_compact_font.setValue(comp_f)
            self.sld_compact_font.setValue(comp_f)
            self.cnt_compact_font.blockSignals(False)
            self.sld_compact_font.blockSignals(False)

        self.cfg["min_font_size"] = min_f
        self.cfg["font_size"] = norm_f
        self.cfg["compact_font_size"] = comp_f
        self.cfg["bg_opacity"] = self.cnt_bg_op.value()
        self.cfg["chameleon_bg"] = self.chk_chameleon.isChecked()
        self.cfg["block_border_enabled"] = self.chk_block_border.isChecked()
        self.cfg["block_border_auto"] = self.chk_block_border_auto.isChecked()
        self.cfg["compact_by_default"] = self.chk_compact_default.isChecked()
        self.cfg["copy_button_pos"] = self.cmb_copy_pos.currentData()

        self.cfg["auto_refresh"] = self.chk_autorefresh.isChecked()
        self.cfg["refresh_interval"] = self.cnt_interval.value()
        self.cfg["show_region_bar"] = self.chk_show_bar.isChecked()
        self.cfg["show_progress_bar"] = self.chk_show_prog.isChecked()
        self.cfg["hidden_bar_on_key"] = self.chk_hidden_key.isChecked()
        self.cfg["hidden_bar_trigger_key"] = self.cmb_hidden_key.currentData()
        self.cfg["hidden_bar_on_hover"] = self.chk_hidden_hover.isChecked()
        self.cfg["border_opacity"] = self.cnt_brd_op.value()

        self.cfg["freeze_frame_select"] = self.chk_stop_frame.isChecked()
        self.cfg["freeze_bg_style"] = self.cmb_freeze_style.currentData()
        self.cfg["freeze_blur_radius"] = self.cnt_freeze_blur.value()
        self.cfg["freeze_solid_opacity"] = self.cnt_freeze_op.value()
        self.cfg["freeze_hide_word_bg"] = self.chk_freeze_hide_bg.isChecked()
        self.cfg["freeze_click_through"] = self.chk_freeze_ct.isChecked()
        self.cfg["screenshot_mode"] = self.cmb_shot_mode.currentData()
        self.cfg["copy_all_mode"] = self.cmb_copy_all_mode.currentData()
        self.cfg["toolbar_rows"] = 2 if self.rb_2row.isChecked() else 1

        self.cfg["ai_enabled"] = self.chk_ai_enabled.isChecked()
        self.cfg["ai_context"] = self.ed_ai_context.text().strip()
        self.cfg["auto_profile_by_exe"] = self.chk_auto_profile.isChecked()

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
        self.config_changed.emit(copy.deepcopy(self.cfg))

    def _update_tray_hint(self) -> None:
        if self.chk_swap_tray.isChecked():
            self.lbl_tray_hint.setText("Инверсия включена: ПКМ — быстрый перевод, ЛКМ — меню.")
        else:
            self.lbl_tray_hint.setText("По умолчанию: ЛКМ — быстрый перевод, ПКМ — расширенное меню.")

    # --- Конфликты модификаторов и хоткеев (автообмен) ---

    def _on_mod_changed(self, changed_key: str) -> None:
        combo_map = {
            "mod_brush": self.cmb_mod_brush,
            "mod_area": self.cmb_mod_area,
            "mod_line": self.cmb_mod_line,
        }
        new_val = str(combo_map[changed_key].currentData())
        old_val = self._prev_mods.get(changed_key, new_val)
        if new_val == old_val:
            return
        for k, cmb in combo_map.items():
            if k != changed_key and str(cmb.currentData()) == new_val:
                cmb.blockSignals(True)
                self._set_combo(cmb, old_val)
                cmb.blockSignals(False)
                self._prev_mods[k] = old_val
                break
        self._prev_mods[changed_key] = new_val
        self._emit_change()

    def _on_hotkey_edited(self, changed_key: str, new_seq: str) -> None:
        old_val = str(self.cfg.get(changed_key, ""))
        if new_seq:
            for other_key, ed in self._hk_edits.items():
                if other_key != changed_key and ed.text().strip().upper() == new_seq.upper():
                    ed.setText(old_val)
                    ed.setCursorPosition(0)
                    self.cfg[other_key] = old_val
                    break
        self.cfg[changed_key] = new_seq

    def _apply_hotkeys_from_ui(self) -> None:
        for key, ed in self._hk_edits.items():
            self.cfg[key] = ed.text().strip()
        save_config(self.cfg)
        self.hotkeys_changed.emit()
        self.set_status("Горячие клавиши применены")

    def _reset_hotkeys(self) -> None:
        for key, _ in HOTKEY_FIELDS:
            self.cfg[key] = DEFAULT_CONFIG[key]
        self._load_into_ui()
        save_config(self.cfg)
        self.hotkeys_changed.emit()
        self.set_status("Горячие клавиши сброшены по умолчанию")

    # --- Палитра с пипеткой и живым предпросмотром ---

    def _set_btn_color_preview(self, btn: QPushButton, hex_color: str, title: str) -> None:
        c = QColor(hex_color)
        lum = 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()
        txt = "#000000" if lum > 140 else "#FFFFFF"
        btn.setText(f"{title}: {hex_color.upper()}")
        btn.setStyleSheet(
            f"QPushButton {{ background: {hex_color}; color: {txt}; border: 1px solid #666; "
            f"border-radius: 5px; padding: 5px 10px; font-weight: bold; }}"
        )

    def _refresh_color_buttons(self) -> None:
        self._set_btn_color_preview(self.btn_txt_color, self.cfg["text_color"], "Цвет текста")
        self._set_btn_color_preview(self.btn_bg_color, self.cfg["bg_color"], "Цвет подложки")
        self._set_btn_color_preview(
            self.btn_block_border_color,
            self.cfg.get("block_border_color", "#7A869A"),
            "Цвет обводки",
        )
        self._set_btn_color_preview(self.btn_brd_color, self.cfg["border_color"], "Цвет рамки")
        self._set_btn_color_preview(
            self.btn_freeze_color, self.cfg["freeze_solid_color"], "Цвет тона заморозки"
        )

    def _pick_color_live(self, key: str) -> None:
        orig_hex = str(self.cfg[key])
        is_dark = self.cfg.get("theme", "dark") != "light"
        dlg = LiveColorPickerDialog(
            orig_hex, "Выбор цвета (с пипеткой)", is_dark=is_dark, parent=self
        )

        def _on_live(new_hex: str) -> None:
            self.cfg[key] = new_hex
            if key == "block_border_color" and self.chk_block_border_auto.isChecked():
                self.chk_block_border_auto.setChecked(False)
                self.cfg["block_border_auto"] = False
            self._refresh_color_buttons()
            self.config_changed.emit(copy.deepcopy(self.cfg))

        dlg.color_preview.connect(_on_live)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.cfg[key] = dlg.selected_hex()
            save_config(self.cfg)
        else:
            self.cfg[key] = orig_hex
        self._refresh_color_buttons()
        self.config_changed.emit(copy.deepcopy(self.cfg))

    # --- Конструктор мини-панели ---

    @staticmethod
    def _toolbar_item_title(bid: str) -> str:
        if bid == TOOLBAR_ROW_BREAK:
            return "[ ↵ Перенос на 2-й ряд ]"
        meta = TOOLBAR_BUTTONS_META.get(bid)
        return meta["title"] if meta else bid

    def _load_toolbar_constructor(self) -> None:
        self.lst_bar_active.clear()
        self.lst_bar_hidden.clear()
        active_ids = list(self.cfg.get("toolbar_layout", DEFAULT_TOOLBAR_LAYOUT))
        for bid in active_ids:
            it = QListWidgetItem(self._toolbar_item_title(bid))
            it.setData(Qt.ItemDataRole.UserRole, bid)
            if bid == TOOLBAR_ROW_BREAK:
                it.setForeground(QColor("#38BDF8"))
            self.lst_bar_active.addItem(it)

        for bid in TOOLBAR_BUTTONS_META.keys():
            if bid not in active_ids:
                it = QListWidgetItem(self._toolbar_item_title(bid))
                it.setData(Qt.ItemDataRole.UserRole, bid)
                self.lst_bar_hidden.addItem(it)

    def _save_toolbar_constructor(self) -> None:
        order: list[str] = []
        for i in range(self.lst_bar_active.count()):
            order.append(str(self.lst_bar_active.item(i).data(Qt.ItemDataRole.UserRole)))
        self.cfg["toolbar_layout"] = order if order else list(DEFAULT_TOOLBAR_LAYOUT)
        save_config(self.cfg)
        self.config_changed.emit(copy.deepcopy(self.cfg))

    def _bar_move_to_active(self) -> None:
        row = self.lst_bar_hidden.currentRow()
        if row < 0:
            return
        it = self.lst_bar_hidden.takeItem(row)
        self.lst_bar_active.addItem(it)
        self._save_toolbar_constructor()

    def _bar_move_to_hidden(self) -> None:
        row = self.lst_bar_active.currentRow()
        if row < 0:
            return
        bid = str(self.lst_bar_active.item(row).data(Qt.ItemDataRole.UserRole))
        it = self.lst_bar_active.takeItem(row)
        if bid != TOOLBAR_ROW_BREAK:
            self.lst_bar_hidden.addItem(it)
        self._save_toolbar_constructor()

    def _bar_shift_active(self, delta: int) -> None:
        row = self.lst_bar_active.currentRow()
        target = row + delta
        if row < 0 or not (0 <= target < self.lst_bar_active.count()):
            return
        it = self.lst_bar_active.takeItem(row)
        self.lst_bar_active.insertItem(target, it)
        self.lst_bar_active.setCurrentRow(target)
        self._save_toolbar_constructor()

    def _bar_toggle_row_break(self) -> None:
        for i in range(self.lst_bar_active.count()):
            if self.lst_bar_active.item(i).data(Qt.ItemDataRole.UserRole) == TOOLBAR_ROW_BREAK:
                self.lst_bar_active.takeItem(i)
                self._save_toolbar_constructor()
                return
        it = QListWidgetItem(self._toolbar_item_title(TOOLBAR_ROW_BREAK))
        it.setData(Qt.ItemDataRole.UserRole, TOOLBAR_ROW_BREAK)
        it.setForeground(QColor("#38BDF8"))
        mid = max(1, self.lst_bar_active.count() // 2)
        self.lst_bar_active.insertItem(mid, it)
        self.lst_bar_active.setCurrentRow(mid)
        if not self.rb_2row.isChecked():
            self.rb_2row.setChecked(True)
        self._save_toolbar_constructor()

    def _bar_reset_default(self) -> None:
        self.cfg["toolbar_layout"] = list(DEFAULT_TOOLBAR_LAYOUT)
        self.cfg["toolbar_rows"] = 2
        self.rb_2row.setChecked(True)
        self._load_toolbar_constructor()
        self._save_toolbar_constructor()

    # --- ИИ-каскад ---

    def refresh_ai_table(self) -> None:
        keys = self.cfg.get("ai_keys", [])
        self.tbl_ai.setRowCount(len(keys))
        for r_i, item in enumerate(keys):
            pid = str(item.get("provider", "custom"))
            preset = AI_PROVIDERS_MAP.get(pid, AI_PROVIDERS_MAP["custom"])
            status_txt = self.engine.ai_cascade.get_key_status(item)
            self.tbl_ai.setItem(r_i, 0, QTableWidgetItem("Да" if item.get("enabled", True) else "Нет"))
            self.tbl_ai.setItem(r_i, 1, QTableWidgetItem(str(item.get("name", preset["name"]))))
            self.tbl_ai.setItem(r_i, 2, QTableWidgetItem(str(item.get("model", ""))))
            self.tbl_ai.setItem(r_i, 3, QTableWidgetItem(str(preset["tier"])))
            st_it = QTableWidgetItem(status_txt)
            if "Пауза" in status_txt:
                st_it.setForeground(QColor("#FACC15"))
            elif "Ошибка" in status_txt:
                st_it.setForeground(QColor("#EF4444"))
            elif status_txt == "Активен":
                st_it.setForeground(QColor("#22C55E"))
            self.tbl_ai.setItem(r_i, 4, st_it)

    def _ai_add_key(self) -> None:
        dlg = AIKeyEditDialog(
            None, is_dark=(self.cfg.get("theme", "dark") != "light"), parent=self
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.cfg.setdefault("ai_keys", []).append(dlg.get_key_data())
            save_config(self.cfg)
            self.refresh_ai_table()
            self.config_changed.emit(copy.deepcopy(self.cfg))
            self.set_status("ИИ-ключ добавлен в каскад")

    def _ai_edit_key(self) -> None:
        row = self.tbl_ai.currentRow()
        keys = self.cfg.get("ai_keys", [])
        if not (0 <= row < len(keys)):
            return
        dlg = AIKeyEditDialog(
            keys[row], is_dark=(self.cfg.get("theme", "dark") != "light"), parent=self
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            keys[row] = dlg.get_key_data()
            save_config(self.cfg)
            self.refresh_ai_table()
            self.config_changed.emit(copy.deepcopy(self.cfg))

    def _ai_toggle_key(self) -> None:
        row = self.tbl_ai.currentRow()
        keys = self.cfg.get("ai_keys", [])
        if not (0 <= row < len(keys)):
            return
        keys[row]["enabled"] = not bool(keys[row].get("enabled", True))
        save_config(self.cfg)
        self.refresh_ai_table()
        self.config_changed.emit(copy.deepcopy(self.cfg))

    def _ai_move_key(self, delta: int) -> None:
        row = self.tbl_ai.currentRow()
        keys = self.cfg.get("ai_keys", [])
        target = row + delta
        if not (0 <= row < len(keys) and 0 <= target < len(keys)):
            return
        keys[row], keys[target] = keys[target], keys[row]
        save_config(self.cfg)
        self.refresh_ai_table()
        self.tbl_ai.selectRow(target)
        self.config_changed.emit(copy.deepcopy(self.cfg))

    def _ai_delete_key(self) -> None:
        row = self.tbl_ai.currentRow()
        keys = self.cfg.get("ai_keys", [])
        if not (0 <= row < len(keys)):
            return
        keys.pop(row)
        save_config(self.cfg)
        self.refresh_ai_table()
        self.config_changed.emit(copy.deepcopy(self.cfg))

    def _ai_test_key(self) -> None:
        row = self.tbl_ai.currentRow()
        keys = self.cfg.get("ai_keys", [])
        if not (0 <= row < len(keys)):
            QMessageBox.information(self, APP_NAME, "Выбери ключ в таблице для проверки.")
            return
        self.btn_ai_test.setEnabled(False)
        self.lbl_ai_test_res.setText("Отправка тестового запроса...")
        self._ai_tester = AITestKeyWorker(keys[row], str(self.cfg.get("target_lang", "ru")))
        self._ai_tester.test_done.connect(self._on_ai_test_done)
        self._ai_tester.finished.connect(self._ai_tester.deleteLater)
        self._ai_tester.start()

    def _on_ai_test_done(self, _kid: str, ok: bool, msg: str) -> None:
        self.btn_ai_test.setEnabled(True)
        color = "#22C55E" if ok else "#EF4444"
        self.lbl_ai_test_res.setStyleSheet(f"color: {color}; font-size: 11px; font-weight: bold;")
        self.lbl_ai_test_res.setText(msg)
        self.refresh_ai_table()

    def _ai_reset_cooldowns(self) -> None:
        self.engine.ai_cascade.reset_cooldowns()
        self.refresh_ai_table()
        self.config_changed.emit(copy.deepcopy(self.cfg))
        self.lbl_ai_test_res.setText("Все временные паузы ИИ-ключей сброшены.")

    def _ai_show_free_guide(self) -> None:
        p_free = [p for p in AI_PROVIDERS if p["is_free"] and p.get("key_url")]
        items = [f"{p['name']} ({p['tier']})" for p in p_free]
        choice, ok = QInputDialog.getItem(
            self, "Где взять бесплатный ключ?", "Выбери сервис:", items, 0, False
        )
        if not ok:
            return
        idx = items.index(choice)
        preset = p_free[idx]
        webbrowser.open(preset["key_url"])
        QMessageBox.information(self, f"{preset['name']} — Инструкция", preset["guide"])

    # --- Профили (с выбором .exe из выпадающего списка открытых окон) ---

    def refresh_profiles_list(self) -> None:
        profs = self.profiles.list_profiles()
        self.tbl_profiles.setRowCount(len(profs))
        for r_i, p in enumerate(profs):
            self.tbl_profiles.setItem(r_i, 0, QTableWidgetItem(p["name"]))
            self.tbl_profiles.setItem(r_i, 1, QTableWidgetItem(str(len(p.get("regions", [])))))
            self.tbl_profiles.setItem(r_i, 2, QTableWidgetItem(p.get("exe_name") or "—"))

    def _selected_profile_name(self) -> Optional[str]:
        r = self.tbl_profiles.currentRow()
        if r >= 0 and self.tbl_profiles.item(r, 0):
            return self.tbl_profiles.item(r, 0).text()
        return None

    def _profile_apply_selected(self) -> None:
        name = self._selected_profile_name()
        if name:
            self.profile_apply_requested.emit(name)

    def _profile_update_selected(self) -> None:
        name = self._selected_profile_name()
        if name:
            self.profile_update_coords_requested.emit(name)

    def _profile_rename_selected(self) -> None:
        name = self._selected_profile_name()
        if not name:
            return
        new_name, ok = QInputDialog.getText(self, "Переименовать профиль", "Новое имя:", text=name)
        if ok and new_name.strip():
            if self.profiles.rename_profile(name, new_name.strip()):
                self.refresh_profiles_list()

    def _profile_bind_exe_selected(self) -> None:
        name = self._selected_profile_name()
        if not name:
            return
        p = self.profiles.get_profile(name)
        cur = p.get("exe_name", "") if p else ""
        dlg = ProfileExeBindDialog(
            name,
            current_exe=cur,
            is_dark=(self.cfg.get("theme", "dark") != "light"),
            parent=self,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.profiles.set_profile_exe(name, dlg.selected_exe())
            self.refresh_profiles_list()

    def _profile_delete_selected(self) -> None:
        name = self._selected_profile_name()
        if not name:
            return
        res = QMessageBox.question(
            self,
            APP_NAME,
            f"Удалить профиль «{name}»?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if res == QMessageBox.StandardButton.Yes:
            self.profiles.delete_profile(name)
            self.refresh_profiles_list()

    # --- Языки, Словарь, Офлайн-установщик ---

    def _swap_languages(self) -> None:
        src = self.cmb_src.currentData()
        tgt = self.cmb_tgt.currentData()
        if src == "auto":
            return
        idx_s = self.cmb_src.findData(tgt)
        idx_t = self.cmb_tgt.findData(src)
        if idx_s >= 0 and idx_t >= 0:
            self.cmb_src.setCurrentIndex(idx_s)
            self.cmb_tgt.setCurrentIndex(idx_t)

    def _ask_clear_cache(self) -> None:
        res = QMessageBox.question(
            self,
            APP_NAME,
            "Очистить весь словарь-кэш переводов (включая ручные правки)?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if res == QMessageBox.StandardButton.Yes:
            self.clear_cache_clicked.emit()
            self.refresh_cache_count()

    def refresh_cache_count(self) -> None:
        self.lbl_cache_info.setText(
            f"Фраз в словаре: {self.cache.count()} (ручных правок: {self.cache.custom_count()})"
        )

    def refresh_installed_packs_status(self) -> None:
        try:
            import argostranslate.package as ap

            pkgs = ap.get_installed_packages()
            if not pkgs:
                self.lbl_offline_status.setText(
                    "Офлайн-пакеты ещё не скачаны. Отметь нужные языки выше и нажми «Скачать»."
                )
            else:
                names = ", ".join(f"{p.from_code.upper()}→{p.to_code.upper()}" for p in pkgs)
                self.lbl_offline_status.setText(f"Установлены офлайн-пакеты: {names}")
        except ImportError:
            self.lbl_offline_status.setText(
                "Офлайн-движок ещё не установлен. При нажатии «Скачать» установится сам."
            )
        except Exception as exc:
            self.lbl_offline_status.setText(f"Статус офлайн: {exc}")

    def _start_offline_download(self) -> None:
        selected = [(sc, tc) for sc, tc, cb in self.pack_checks if cb.isChecked()]
        if not selected:
            QMessageBox.information(self, APP_NAME, "Отметь галочками хотя бы один языковой пакет.")
            return
        self.btn_dl_offline.setEnabled(False)
        self.prog_offline.setValue(0)
        self._installer = OfflineInstallerWorker(selected)
        self._installer.progress.connect(self._on_dl_progress)
        self._installer.finished_all.connect(self._on_dl_done)
        self._installer.finished.connect(self._installer.deleteLater)
        self._installer.start()

    def _on_dl_progress(self, pct: int, msg: str) -> None:
        self.prog_offline.setValue(pct)
        self.lbl_offline_status.setText(msg)

    def _on_dl_done(self, ok: bool, msg: str) -> None:
        self.btn_dl_offline.setEnabled(True)
        self.lbl_offline_status.setText(msg)
        self.refresh_installed_packs_status()
        if ok:
            QMessageBox.information(self, APP_NAME, msg)
        else:
            QMessageBox.warning(self, APP_NAME, msg)

    def set_status(self, text: str, is_error: bool = False) -> None:
        color = "#F85149" if is_error else "#2EA043"
        self.lbl_status.setStyleSheet(f"color: {color}; font-size: 12px; font-weight: bold;")
        self.lbl_status.setText(text)

    def closeEvent(self, event) -> None:
        event.ignore()
        self.hide()


# =============================================================================
# ГЛАВНЫЙ КОНТРОЛЛЕР ПРИЛОЖЕНИЯ v3.3
# =============================================================================

class ScreenTranslatorApp:
    HK_MAP: list[tuple[int, str]] = [
        (101, "hotkey_region"),
        (102, "hotkey_add_region"),
        (103, "hotkey_screen"),
        (104, "hotkey_refresh"),
        (105, "hotkey_autorefresh"),
        (106, "hotkey_toggle_hide"),
        (107, "hotkey_freeze"),
        (108, "hotkey_pin_window"),
        (109, "hotkey_compact"),
        (110, "hotkey_screenshot"),
        (111, "hotkey_copy_all"),
        (112, "hotkey_ai_toggle"),
        (113, "hotkey_pin"),
        (114, "hotkey_help"),
    ]

    TEST_REGION_ID = -999
    FULLSCREEN_REGION_ID = -1

    def __init__(self, app: QApplication, style_proxy: FluentIndicatorStyle):
        self.app = app
        self.app.setQuitOnLastWindowClosed(False)
        self.cfg = load_config()
        self.cache = DictionaryCache(DICT_CACHE_PATH)
        self.profiles = ProfileManager()
        self.engine = TranslationEngine(self.cache)

        self.sessions: dict[int, RegionSession] = {}
        self._next_region_id = 1
        self.last_region_rect: Optional[QRect] = None
        self._adding_extra_region = False
        self.is_pinned = False
        self.test_overlay_active = False
        self.global_hidden = False
        self._fs_worker: Optional[TranslateWorker] = None
        self._fs_scan_ver = 0
        self._help_dlg: Optional[InteractiveHelpDialog] = None
        self._dict_dlg: Optional[DictionaryEditorDialog] = None
        self._last_auto_profile_exe = ""
        self._last_window_track_ts = 0.0
        self._last_exe_check_ts = 0.0

        self.copy_bar = CopyPopupBar()
        self.overlay = TranslationOverlay(self.copy_bar)
        self.overlay.set_copy_bar_anchor_provider(self._get_copy_bar_anchors)
        self.overlay.copied_done.connect(self._on_copied)
        self.overlay.edit_block_requested.connect(self._on_edit_block_requested)
        self.overlay.revert_block_requested.connect(self._on_revert_block_requested)

        self.selector = RegionSelector()
        self.selector.region_selected.connect(self._on_region_selected)
        self.selector.cancelled.connect(self._on_selector_cancelled)

        self.settings = SettingsWindow(
            self.cfg, style_proxy, self.cache, self.profiles, self.engine
        )
        self.settings.config_changed.connect(self._on_config_changed)
        self.settings.hotkeys_changed.connect(self._register_all_hotkeys)
        self.settings.request_region_translate.connect(
            lambda: self.start_region_selection(add_mode=False)
        )
        self.settings.help_dialog_requested.connect(self.open_interactive_help)
        self.settings.test_overlay_toggled.connect(self.toggle_test_overlay)
        self.settings.pin_toggled.connect(self._on_pin_toggled)
        self.settings.clear_cache_clicked.connect(self.cache.clear)
        self.settings.open_dict_editor_requested.connect(self.open_dictionary_editor)
        self.settings.open_backup_requested.connect(self.open_backup_dialog)
        self.settings.open_support_requested.connect(self.open_support_dialog)
        self.settings.profile_apply_requested.connect(self.apply_profile_by_name)
        self.settings.profile_save_current_requested.connect(self.save_current_as_profile)
        self.settings.profile_update_coords_requested.connect(self.update_profile_coords)
        self.settings.request_quit.connect(self.quit_app)

        self.tray = QSystemTrayIcon(self._make_tray_icon(), self.app)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()
        self._update_tray_tooltip()

        self._hk_filter = NativeHotkeyFilter(self._on_hotkey)
        self.app.installNativeEventFilter(self._hk_filter)
        self._register_all_hotkeys()

        self._prev_buttons: dict[int, bool] = {}
        self._prev_keys: dict[int, bool] = {}
        self._overlay_shown_at = 0.0
        self.input_timer = QTimer()
        self.input_timer.setInterval(35)
        self.input_timer.timeout.connect(self._poll_input)
        self.input_timer.start()

        self.tick_timer = QTimer()
        self.tick_timer.setInterval(40)
        self.tick_timer.timeout.connect(self._on_tick)
        self.tick_timer.start()

        self.settings.show()
        logger.info("%s запущен. OCR: %s", APP_NAME, self.engine.ocr_status_label())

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

    def _update_tray_tooltip(self) -> None:
        if self.cfg["swap_tray_buttons"]:
            self.tray.setToolTip(f"{APP_NAME}\nПКМ — перевод • ЛКМ — меню")
        else:
            self.tray.setToolTip(f"{APP_NAME}\nЛКМ — перевод • ПКМ — меню")

    def _ai_status_pair(self) -> tuple[str, str]:
        return self.engine.ai_cascade.get_indicator_status(self.cfg)

    def _get_copy_bar_anchors(self, region_id: int) -> tuple[Optional[QRect], Optional[QRect]]:
        sess = self.sessions.get(region_id)
        if not sess:
            return None, None
        bar_rect = sess.bar.geometry() if sess.bar.isVisible() else None
        return bar_rect, QRect(sess.rect)

    def _active_target_session(self) -> Optional[RegionSession]:
        if not self.sessions:
            return None
        pt = QCursor.pos()
        for sess in reversed(list(self.sessions.values())):
            if sess.rect.adjusted(-10, -56, 10, 10).contains(pt):
                return sess
        return list(self.sessions.values())[-1]

    # ---------------- Глобальные горячие клавиши (все 14) ----------------

    def _register_all_hotkeys(self) -> None:
        for hid, _ in self.HK_MAP:
            WinAPI.unregister_hotkey(hid)
        for hid, key in self.HK_MAP:
            seq = str(self.cfg.get(key, "")).strip()
            if seq:
                WinAPI.register_hotkey(hid, seq)

    def _on_hotkey(self, hotkey_id: int) -> None:
        if hotkey_id == 101:
            self.start_region_selection(add_mode=False)
        elif hotkey_id == 102:
            self.start_region_selection(add_mode=True)
        elif hotkey_id == 103:
            self.translate_screen_or_last()
        elif hotkey_id == 104:
            for rid in list(self.sessions.keys()):
                self._force_refresh_session(rid)
        elif hotkey_id == 105:
            self.toggle_global_autorefresh()
        elif hotkey_id == 106:
            self.toggle_hide_all_translations()
        elif hotkey_id == 107:
            sess = self._active_target_session()
            if sess:
                self._on_session_freeze_toggled(sess.region_id, not sess.is_frozen)
        elif hotkey_id == 108:
            sess = self._active_target_session()
            if sess:
                self._on_session_pin_win_toggled(sess.region_id, sess.pinned_hwnd == 0)
        elif hotkey_id == 109:
            sess = self._active_target_session()
            if sess:
                self._on_session_compact_toggled(sess.region_id, not sess.compact_mode)
        elif hotkey_id == 110:
            sess = self._active_target_session()
            if sess:
                self._copy_region_screenshot(sess.region_id)
        elif hotkey_id == 111:
            sess = self._active_target_session()
            if sess:
                self._copy_region_all_text(sess.region_id)
        elif hotkey_id == 112:
            self._toggle_ai_global(not bool(self.cfg.get("ai_enabled", False)))
        elif hotkey_id == 113:
            self._set_pinned(not self.is_pinned)
            self.settings.set_status(f"Закрепление перевода: {'ВКЛ' if self.is_pinned else 'ВЫКЛ'}")
        elif hotkey_id == 114:
            self.open_interactive_help()

    # ---------------- Трей и расширенное меню (единые иконки у всех пунктов) ----------------

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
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

    def _show_tray_menu(self) -> None:
        is_dark = self.cfg.get("theme", "dark") != "light"
        ic_col = "#E6EDF3" if is_dark else "#1F2328"
        menu = QMenu()
        menu.setStyleSheet(get_menu_qss(is_dark))

        act_set = QAction(
            make_vector_icon("settings", ic_col, 15), f"Открыть настройки ({APP_VERSION})", menu
        )
        act_set.triggered.connect(self._open_settings)
        menu.addAction(act_set)

        act_help = QAction(
            make_vector_icon("help", ic_col, 15),
            f"Полноэкранная Помощь ({self.cfg['hotkey_help']})",
            menu,
        )
        act_help.triggered.connect(self.open_interactive_help)
        menu.addAction(act_help)
        menu.addSeparator()

        act_reg = QAction(
            make_vector_icon("region", ic_col, 15),
            f"Выделить новую область ({self.cfg['hotkey_region']})",
            menu,
        )
        act_reg.triggered.connect(lambda: self.start_region_selection(add_mode=False))
        menu.addAction(act_reg)

        act_add = QAction(
            make_vector_icon("add", ic_col, 15),
            f"Добавить ещё одну область ({self.cfg['hotkey_add_region']})",
            menu,
        )
        act_add.triggered.connect(lambda: self.start_region_selection(add_mode=True))
        menu.addAction(act_add)

        act_scr = QAction(
            make_vector_icon("fullscreen", ic_col, 15),
            f"Перевести весь экран ({self.cfg['hotkey_screen']})",
            menu,
        )
        act_scr.triggered.connect(self.translate_fullscreen)
        menu.addAction(act_scr)

        act_last = QAction(
            make_vector_icon("refresh", ic_col, 15), "Повторить последнюю область", menu
        )
        act_last.setEnabled(self.last_region_rect is not None)
        act_last.triggered.connect(
            lambda: self._create_or_replace_region(self.last_region_rect, add_mode=False)
            if self.last_region_rect
            else None
        )
        menu.addAction(act_last)
        menu.addSeparator()

        sub_prof = menu.addMenu(make_vector_icon("profile", ic_col, 15), "Профили раскладок")
        act_save_p = QAction("Сохранить текущие области...", sub_prof)
        act_save_p.setEnabled(bool(self.sessions))
        act_save_p.triggered.connect(self.save_current_as_profile)
        sub_prof.addAction(act_save_p)

        act_mgr_p = QAction("Управление профилями...", sub_prof)
        act_mgr_p.triggered.connect(self._open_profiles_tab)
        sub_prof.addAction(act_mgr_p)
        sub_prof.addSeparator()

        profs = self.profiles.list_profiles()
        if profs:
            for p in profs:
                ap = QAction(f"{p['name']} ({len(p['regions'])} обл.)", sub_prof)
                ap.triggered.connect(lambda _c, pn=p["name"]: self.apply_profile_by_name(pn))
                sub_prof.addAction(ap)
        else:
            empty_p = QAction("(нет сохранённых профилей)", sub_prof)
            empty_p.setEnabled(False)
            sub_prof.addAction(empty_p)

        sub_mode = menu.addMenu(make_vector_icon("globe", ic_col, 15), "Режим перевода и ИИ")
        act_ai = QAction(f"ИИ-перевод ({self.cfg['hotkey_ai_toggle']})", sub_mode)
        act_ai.setCheckable(True)
        act_ai.setChecked(bool(self.cfg["ai_enabled"]))
        act_ai.triggered.connect(self._toggle_ai_global)
        sub_mode.addAction(act_ai)

        act_stop = QAction("Стоп-кадр при выделении области", sub_mode)
        act_stop.setCheckable(True)
        act_stop.setChecked(bool(self.cfg["freeze_frame_select"]))
        act_stop.triggered.connect(lambda ch: self._quick_set_cfg("freeze_frame_select", ch))
        sub_mode.addAction(act_stop)
        sub_mode.addSeparator()

        for m_code, m_title in (
            ("auto", "Автовыбор (Онлайн → Офлайн)"),
            ("online", "Только Онлайн"),
            ("offline", "Только Офлайн"),
        ):
            am = QAction(m_title, sub_mode)
            am.setCheckable(True)
            am.setChecked(self.cfg["engine_mode"] == m_code)
            am.triggered.connect(lambda _c, mc=m_code: self._quick_set_cfg("engine_mode", mc))
            sub_mode.addAction(am)

        act_auto = QAction(
            make_vector_icon("timer", ic_col, 15),
            f"Автообновление ({self.cfg['hotkey_autorefresh']})",
            menu,
        )
        act_auto.setCheckable(True)
        act_auto.setChecked(bool(self.cfg["auto_refresh"]))
        act_auto.triggered.connect(self.toggle_global_autorefresh)
        menu.addAction(act_auto)

        act_hide = QAction(
            make_vector_icon("eye", ic_col, 15),
            f"Скрыть / Показать перевод ({self.cfg['hotkey_toggle_hide']})",
            menu,
        )
        act_hide.triggered.connect(self.toggle_hide_all_translations)
        menu.addAction(act_hide)

        act_dict = QAction(make_vector_icon("dict", ic_col, 15), "Редактор словаря-кэша", menu)
        act_dict.triggered.connect(self.open_dictionary_editor)
        menu.addAction(act_dict)

        menu.addSeparator()
        act_clear = QAction(
            make_vector_icon("close", ic_col, 15), "Закрыть все области (Esc)", menu
        )
        act_clear.triggered.connect(self.dismiss_all)
        menu.addAction(act_clear)

        act_quit = QAction(make_vector_icon("quit", ic_col, 15), "Выход из программы", menu)
        act_quit.triggered.connect(self.quit_app)
        menu.addAction(act_quit)

        menu.exec(QCursor.pos())

    # ---------------- Контекстное ПКМ-меню мини-панели ----------------

    def _show_region_bar_context_menu(self, rid: int, global_pos: QPoint) -> None:
        sess = self.sessions.get(rid)
        if not sess:
            return
        menu = QMenu()
        menu.setStyleSheet(get_menu_qss(True))

        # 1. Заморозка + 4 фона + скрытие плашек + сквозные клики
        m_frz = menu.addMenu(make_vector_icon("freeze", "#FFFFFF", 14), "Заморозка / Стикер")
        a_frz = QAction("Заморозить / Разморозить эту область", m_frz)
        a_frz.setCheckable(True)
        a_frz.setChecked(sess.is_frozen)
        a_frz.triggered.connect(lambda ch: self._on_session_freeze_toggled(rid, ch))
        m_frz.addAction(a_frz)
        m_frz.addSeparator()
        for code, title in (
            ("transparent", "Фон 1: Прозрачный"),
            ("solid", "Фон 2: Однотонный цвет"),
            ("acrylic", "Фон 3: Матовое стекло (настраиваемое размытие)"),
            ("snapshot", "Фон 4: Снимок с картинкой"),
        ):
            af = QAction(title, m_frz)
            af.setCheckable(True)
            af.setChecked(sess.freeze_style == code)
            af.triggered.connect(lambda _c, st=code: self._on_session_freeze_style(rid, st))
            m_frz.addAction(af)
        m_frz.addSeparator()
        a_fhide = QAction("Скрывать плашки под словами на однотонном / матовом фоне", m_frz)
        a_fhide.setCheckable(True)
        a_fhide.setChecked(bool(self.cfg.get("freeze_hide_word_bg", True)))
        a_fhide.triggered.connect(lambda ch: self._quick_set_cfg("freeze_hide_word_bg", ch))
        m_frz.addAction(a_fhide)

        a_fct = QAction("Пропускать клики насквозь в заморозке", m_frz)
        a_fct.setCheckable(True)
        a_fct.setChecked(bool(self.cfg["freeze_click_through"]))
        a_fct.triggered.connect(lambda ch: self._quick_set_cfg("freeze_click_through", ch))
        m_frz.addAction(a_fct)

        # 2. Скриншот + режимы
        m_shot = menu.addMenu(make_vector_icon("shot", "#FFFFFF", 14), "Скриншот области")
        a_sh_now = QAction("Сделать скриншот сейчас", m_shot)
        a_sh_now.triggered.connect(lambda: self._copy_region_screenshot(rid))
        m_shot.addAction(a_sh_now)
        m_shot.addSeparator()
        for code, title in (
            ("both", "Режим: Буфер + файл PNG"),
            ("clipboard", "Режим: Только буфер обмена"),
            ("file", "Режим: Только сохранить PNG"),
        ):
            ash = QAction(title, m_shot)
            ash.setCheckable(True)
            ash.setChecked(self.cfg["screenshot_mode"] == code)
            ash.triggered.connect(lambda _c, sc=code: self._quick_set_cfg("screenshot_mode", sc))
            m_shot.addAction(ash)

        # 3. Копирование текста + режимы
        m_cp = menu.addMenu(make_vector_icon("copy_all", "#FFFFFF", 14), "Копирование текста")
        a_cp_now = QAction("Копировать весь текст области сейчас", m_cp)
        a_cp_now.triggered.connect(lambda: self._copy_region_all_text(rid))
        m_cp.addAction(a_cp_now)
        m_cp.addSeparator()
        for code, title in (
            ("translated", "Копировать: Только перевод"),
            ("original", "Копировать: Только оригинал"),
            ("both", "Копировать: Оригинал + перевод"),
        ):
            acp = QAction(title, m_cp)
            acp.setCheckable(True)
            acp.setChecked(self.cfg["copy_all_mode"] == code)
            acp.triggered.connect(lambda _c, cc=code: self._quick_set_cfg("copy_all_mode", cc))
            m_cp.addAction(acp)

        # 4. Внешний вид + Aa + Хамелеон + Обводка + 1/2 ряда + позиция кнопки копирования
        m_view = menu.addMenu(make_vector_icon("compact", "#FFFFFF", 14), "Внешний вид и панель")
        a_aa = QAction("Компактный шрифт (Aa) для этой области", m_view)
        a_aa.setCheckable(True)
        a_aa.setChecked(sess.compact_mode)
        a_aa.triggered.connect(lambda ch: self._on_session_compact_toggled(rid, ch))
        m_view.addAction(a_aa)

        a_cham = QAction("Адаптивный фон «Хамелеон» (мгновенно)", m_view)
        a_cham.setCheckable(True)
        a_cham.setChecked(bool(self.cfg["chameleon_bg"]))
        a_cham.triggered.connect(lambda ch: self._quick_set_cfg("chameleon_bg", ch))
        m_view.addAction(a_cham)

        a_bbrd = QAction("Окантовка (обводка) плашек", m_view)
        a_bbrd.setCheckable(True)
        a_bbrd.setChecked(bool(self.cfg.get("block_border_enabled", False)))
        a_bbrd.triggered.connect(lambda ch: self._quick_set_cfg("block_border_enabled", ch))
        m_view.addAction(a_bbrd)

        m_view.addSeparator()
        a_r1 = QAction("Панель в 1 ряд", m_view)
        a_r1.setCheckable(True)
        a_r1.setChecked(int(self.cfg["toolbar_rows"]) == 1)
        a_r1.triggered.connect(lambda: self._quick_set_cfg("toolbar_rows", 1))
        m_view.addAction(a_r1)

        a_r2 = QAction("Панель в 2 ряда", m_view)
        a_r2.setCheckable(True)
        a_r2.setChecked(int(self.cfg["toolbar_rows"]) == 2)
        a_r2.triggered.connect(lambda: self._quick_set_cfg("toolbar_rows", 2))
        m_view.addAction(a_r2)

        m_cpos = m_view.addMenu("Позиция кнопки «Копировать»")
        for code, title in (
            ("bar_right", "Справа на мини-панели"),
            ("above_frame", "Над рамкой"),
            ("below_frame", "Под рамкой"),
            ("near_word", "Возле первого слова"),
        ):
            ap = QAction(title, m_cpos)
            ap.setCheckable(True)
            ap.setChecked(self.cfg["copy_button_pos"] == code)
            ap.triggered.connect(lambda _c, pc=code: self._quick_set_cfg("copy_button_pos", pc))
            m_cpos.addAction(ap)

        # 5. Режим перевода + ИИ + Стоп-кадр
        m_eng = menu.addMenu(make_vector_icon("ai", "#FFFFFF", 14), "Режим перевода и ИИ")
        a_ai = QAction("ИИ-перевод (каскад ключей)", m_eng)
        a_ai.setCheckable(True)
        a_ai.setChecked(bool(self.cfg["ai_enabled"]))
        a_ai.triggered.connect(self._toggle_ai_global)
        m_eng.addAction(a_ai)

        a_sf = QAction("Стоп-кадр при выделении области", m_eng)
        a_sf.setCheckable(True)
        a_sf.setChecked(bool(self.cfg["freeze_frame_select"]))
        a_sf.triggered.connect(lambda ch: self._quick_set_cfg("freeze_frame_select", ch))
        m_eng.addAction(a_sf)
        m_eng.addSeparator()
        for mc, mt in (
            ("auto", "Авто (Онлайн→Офлайн)"),
            ("online", "Только Онлайн"),
            ("offline", "Только Офлайн"),
        ):
            am = QAction(mt, m_eng)
            am.setCheckable(True)
            am.setChecked(self.cfg["engine_mode"] == mc)
            am.triggered.connect(lambda _c, c=mc: self._quick_set_cfg("engine_mode", c))
            m_eng.addAction(am)

        # 6. Скрытая панель, Привязка, Профиль, Помощь, Настройки
        menu.addSeparator()
        a_hbar = QAction("Скрыть мини-панель (показ по наведению / клавише)", menu)
        a_hbar.setCheckable(True)
        a_hbar.setChecked(not bool(self.cfg["show_region_bar"]))
        a_hbar.triggered.connect(lambda ch: self._quick_set_cfg("show_region_bar", not ch))
        menu.addAction(a_hbar)

        a_pinw = QAction(
            make_vector_icon("pin_win", "#FFFFFF", 14),
            "Привязать / отвязать область к окну",
            menu,
        )
        a_pinw.setCheckable(True)
        a_pinw.setChecked(sess.pinned_hwnd != 0)
        a_pinw.triggered.connect(lambda ch: self._on_session_pin_win_toggled(rid, ch))
        menu.addAction(a_pinw)

        a_savep = QAction(
            make_vector_icon("profile", "#FFFFFF", 14), "Сохранить текущие области в профиль...", menu
        )
        a_savep.triggered.connect(self.save_current_as_profile)
        menu.addAction(a_savep)

        menu.addSeparator()
        a_help = QAction(make_vector_icon("help", "#FFFFFF", 14), "Открыть Помощь", menu)
        a_help.triggered.connect(self.open_interactive_help)
        menu.addAction(a_help)

        a_set = QAction(make_vector_icon("settings", "#FFFFFF", 14), "Открыть Настройки", menu)
        a_set.triggered.connect(self._open_settings)
        menu.addAction(a_set)

        menu.exec(global_pos)

    # ---------------- Быстрые переключатели и диалоги ----------------

    def _quick_set_cfg(self, key: str, value: Any) -> None:
        self.cfg[key] = value
        save_config(self.cfg)
        self.settings.sync_external_config(self.cfg)
        self._on_config_changed(copy.deepcopy(self.cfg))

    def _toggle_ai_global(self, enabled: bool) -> None:
        self._quick_set_cfg("ai_enabled", bool(enabled))
        self.settings.set_status(f"ИИ-перевод: {'ВКЛ' if enabled else 'ВЫКЛ'}")

    def _open_settings(self) -> None:
        self.settings.showNormal()
        self.settings.raise_()
        self.settings.activateWindow()

    def _open_profiles_tab(self) -> None:
        self._open_settings()
        self.settings.tabs.setCurrentIndex(3)

    def _set_pinned(self, pinned: bool) -> None:
        self.is_pinned = pinned
        self.settings.sync_pin_button(pinned)

    def open_interactive_help(self) -> None:
        if self._help_dlg is not None and self._help_dlg.isVisible():
            self._help_dlg.raise_()
            self._help_dlg.activateWindow()
            return
        self._help_dlg = InteractiveHelpDialog(
            self.cfg, test_active=self.test_overlay_active, parent=None
        )
        self._help_dlg.hotkeys_and_mods_applied.connect(self._on_help_applied)
        self._help_dlg.test_overlay_toggled.connect(self.toggle_test_overlay)
        self._help_dlg.show()
        self._help_dlg.raise_()
        self._help_dlg.activateWindow()

    def _on_help_applied(self, new_cfg: dict[str, Any]) -> None:
        self.cfg = copy.deepcopy(new_cfg)
        save_config(self.cfg)
        self.settings.sync_external_config(self.cfg)
        self._register_all_hotkeys()
        self._on_config_changed(copy.deepcopy(self.cfg))

    def open_dictionary_editor(self) -> None:
        if self._dict_dlg is not None and self._dict_dlg.isVisible():
            self._dict_dlg.reload_table()
            self._dict_dlg.raise_()
            self._dict_dlg.activateWindow()
            return
        self._dict_dlg = DictionaryEditorDialog(
            self.cache, is_dark=(self.cfg.get("theme", "dark") != "light"), parent=None
        )
        self._dict_dlg.entry_updated.connect(self._on_dict_entry_updated)
        self._dict_dlg.show()
        self._dict_dlg.raise_()
        self._dict_dlg.activateWindow()

    def _on_dict_entry_updated(self, orig: str, new_tr: str, is_custom: bool) -> None:
        self.overlay.update_all_matching_original(orig, new_tr, is_custom)
        self.settings.refresh_cache_count()

    def open_backup_dialog(self) -> None:
        dlg = BackupDialog(
            self.cfg,
            self.cache,
            self.profiles,
            is_dark=(self.cfg.get("theme", "dark") != "light"),
            parent=self.settings,
        )
        dlg.exec()
        if dlg.imported_anything:
            if dlg.result_cfg is not None:
                self.cfg = copy.deepcopy(dlg.result_cfg)
                self.settings.sync_external_config(self.cfg)
                self.settings.apply_theme(str(self.cfg.get("theme", "dark")))
                self._register_all_hotkeys()
                self._on_config_changed(copy.deepcopy(self.cfg))
            self.settings.refresh_cache_count()
            self.settings.refresh_profiles_list()

    def open_support_dialog(self) -> None:
        dlg = SupportAuthorDialog(
            is_dark=(self.cfg.get("theme", "dark") != "light"), parent=self.settings
        )
        dlg.exec()

    # ---------------- Правка и откат словаря прямо из оверлея ----------------

    def _on_edit_block_requested(self, rid: int, local_bidx: int) -> None:
        blks = self.overlay.get_region_blocks(rid)
        if not (0 <= local_bidx < len(blks)):
            return
        blk = blks[local_bidx]
        new_text, ok = QInputDialog.getText(
            None,
            "Исправить перевод в словаре",
            f"Оригинал: {blk.original_text}\nМашинный: {blk.machine_text}\n\nТвой вариант перевода:",
            QLineEdit.EchoMode.Normal,
            blk.translated_text,
        )
        if ok and new_text.strip():
            clean = new_text.strip()
            self.cache.set_custom(
                blk.original_text,
                clean,
                str(self.cfg["source_lang"]),
                str(self.cfg["target_lang"]),
                machine_fallback=blk.machine_text,
            )
            self.overlay.update_all_matching_original(blk.original_text, clean, True)
            self.settings.refresh_cache_count()
            self.settings.set_status(f"Сохранена правка: {blk.original_text} → {clean}")

    def _on_revert_block_requested(self, rid: int, local_bidx: int) -> None:
        blks = self.overlay.get_region_blocks(rid)
        if not (0 <= local_bidx < len(blks)):
            return
        blk = blks[local_bidx]
        reverted = self.cache.revert_custom_by_text(
            blk.original_text, str(self.cfg["source_lang"]), str(self.cfg["target_lang"])
        )
        fallback = reverted if reverted else blk.machine_text
        self.overlay.update_all_matching_original(blk.original_text, fallback, False)
        self.settings.refresh_cache_count()
        self.settings.set_status(f"Откат к машинному: {blk.original_text} → {fallback}")

    # ---------------- Живой тестовый оверлей ----------------

    def toggle_test_overlay(self, active: bool) -> None:
        self.test_overlay_active = bool(active)
        self.settings.sync_test_button(self.test_overlay_active)
        if self._help_dlg is not None and self._help_dlg.isVisible():
            self._help_dlg.btn_test_ov.blockSignals(True)
            self._help_dlg.btn_test_ov.setChecked(self.test_overlay_active)
            self._help_dlg.btn_test_ov.blockSignals(False)

        if self.test_overlay_active:
            self._snapshot_input_state()
            self._render_test_overlay()
            self.settings.set_status("Показан тестовый оверлей — настрой шрифты, обводку и цвета!")
        else:
            self.overlay.remove_region(self.TEST_REGION_ID)
            self.settings.set_status("Тестовый оверлей скрыт")

    def _render_test_overlay(self) -> None:
        prim = QGuiApplication.primaryScreen().geometry()
        cx = prim.x() + 50
        cy = prim.y() + 65
        lines = [
            (f"{APP_NAME} — Тест внешнего вида плашек", False, "#2B313C", "#FFFFFF"),
            ("Пример обычного перевода строки интерфейса", False, "#3A414D", "#FFFFFF"),
            ("Плоскость (пример ручной правки словаря)", True, "#4A5260", "#FFFFFF"),
            (
                f"Кисть: {self.cfg['mod_brush'].upper()}  |  Область: {self.cfg['mod_area'].upper()}  |  Строки: {self.cfg['mod_line'].upper()}",
                False,
                "#232832",
                "#FFFFFF",
            ),
        ]
        demo_blocks = [
            TranslatedBlock(
                region_id=self.TEST_REGION_ID,
                global_rect=QRect(cx, cy + i * 38, 480, 28),
                original_text=f"Sample line {i + 1}",
                translated_text=txt,
                machine_text=txt,
                is_custom=is_cust,
                compact=False,
                chameleon_bg=cbg,
                chameleon_fg=cfg_c,
            )
            for i, (txt, is_cust, cbg, cfg_c) in enumerate(lines)
        ]
        self.overlay.set_region_blocks(self.TEST_REGION_ID, demo_blocks, self.cfg)

    # ---------------- Профили раскладок ----------------

    def _serialize_current_regions(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for sess in self.sessions.values():
            out.append(
                {
                    "x": sess.rect.x(),
                    "y": sess.rect.y(),
                    "w": sess.rect.width(),
                    "h": sess.rect.height(),
                    "auto_refresh": sess.auto_refresh,
                    "refresh_interval": sess.refresh_interval,
                    "compact": sess.compact_mode,
                }
            )
        return out

    def save_current_as_profile(self) -> None:
        if not self.sessions:
            QMessageBox.information(
                self.settings, APP_NAME, "Сначала выдели хотя бы одну область на экране."
            )
            return
        name, ok = QInputDialog.getText(
            self.settings, "Сохранить профиль", "Название раскладки областей:"
        )
        if not ok or not name.strip():
            return
        exe_hint = ""
        for sess in self.sessions.values():
            if sess.pinned_exe:
                exe_hint = sess.pinned_exe
                break
        self.profiles.save_profile(name.strip(), self._serialize_current_regions(), exe_name=exe_hint)
        self.settings.refresh_profiles_list()
        self.settings.set_status(f"Профиль «{name.strip()}» сохранён")

    def update_profile_coords(self, name: str) -> None:
        if not self.sessions:
            QMessageBox.information(
                self.settings, APP_NAME, "Нет активных областей для пересохранения."
            )
            return
        self.profiles.save_profile(name, self._serialize_current_regions(), exe_name=None)
        self.settings.refresh_profiles_list()
        self.settings.set_status(f"Координаты профиля «{name}» обновлены")

    def apply_profile_by_name(self, name: str) -> None:
        prof = self.profiles.get_profile(name)
        if not prof or not prof.get("regions"):
            return
        self._clear_all_sessions_only()
        for r_info in prof["regions"]:
            rect = QRect(
                int(r_info["x"]), int(r_info["y"]), int(r_info["w"]), int(r_info["h"])
            )
            sess = self._create_or_replace_region(rect, add_mode=True)
            sess.auto_refresh = bool(r_info.get("auto_refresh", sess.auto_refresh))
            sess.refresh_interval = clamp_interval(
                r_info.get("refresh_interval", sess.refresh_interval)
            )
            sess.compact_mode = bool(r_info.get("compact", sess.compact_mode))
            ai_st, ai_tip = self._ai_status_pair()
            sess.sync_ui(self.cfg, ai_st, ai_tip)
        self.settings.set_status(f"Применён профиль «{name}»")

    # ---------------- Изменение конфигурации (мгновенный «Хамелеон» и размытие) ----------------

    def _on_config_changed(self, new_cfg: dict[str, Any]) -> None:
        self.cfg = copy.deepcopy(new_cfg)
        self._update_tray_tooltip()

        # Мгновенный пересчёт «Хамелеона» из последнего кадра (< 1 мс, без повторного OCR!)
        if self.cfg.get("chameleon_bg", False):
            for rid, sess in self.sessions.items():
                blks = self.overlay.blocks_by_region.get(rid)
                if blks and any(b.chameleon_bg is None for b in blks):
                    recompute_blocks_chameleon(
                        blks, sess.last_captured_img, sess.rect.topLeft(), sess.last_captured_dpr
                    )

        ai_st, ai_tip = self._ai_status_pair()
        for rid, sess in self.sessions.items():
            if sess.is_frozen:
                sess.freeze_style = str(self.cfg.get("freeze_bg_style", sess.freeze_style))
                self.overlay.set_region_frozen_style(rid, sess.freeze_style)
                if sess.freeze_style == "acrylic" and sess.frozen_bg_under is None:
                    raw_pm = self._capture_snapshot_pixmap_clean(sess.rect)
                    sess.set_frozen_bg_under(raw_pm, int(self.cfg.get("freeze_blur_radius", 6)))
            sess.sync_ui(self.cfg, ai_st, ai_tip)

        self.overlay.apply_config(self.cfg)
        if self.test_overlay_active:
            self._render_test_overlay()

    def _on_pin_toggled(self, pinned: bool) -> None:
        self.is_pinned = pinned

    def _on_copied(self) -> None:
        self.settings.set_status("Текст скопирован в буфер обмена")
        if self.cfg.get("close_after_copy", False):
            QTimer.singleShot(250, self.dismiss_all)

    def toggle_global_autorefresh(self) -> None:
        new_state = not bool(self.cfg["auto_refresh"])
        self.cfg["auto_refresh"] = new_state
        save_config(self.cfg)
        self.settings.sync_external_config(self.cfg)
        ai_st, ai_tip = self._ai_status_pair()
        for sess in self.sessions.values():
            sess.auto_refresh = new_state
            sess.elapsed_ms = 0
            sess.sync_ui(self.cfg, ai_st, ai_tip)
        self.settings.set_status(f"Автообновление: {'ВКЛ' if new_state else 'ВЫКЛ'}")

    def toggle_hide_all_translations(self) -> None:
        if not self.sessions and self.FULLSCREEN_REGION_ID not in self.overlay.blocks_by_region:
            return
        self.global_hidden = not self.global_hidden
        ai_st, ai_tip = self._ai_status_pair()
        for rid, sess in self.sessions.items():
            sess.eye_toggle_hidden = self.global_hidden
            sess.sync_ui(self.cfg, ai_st, ai_tip)
            self.overlay.set_region_hidden(rid, sess.is_hidden)
            if not sess.is_hidden and not sess.is_frozen:
                sess.last_captured_img = None
                sess.last_ocr_signature = ""
                self._translate_session(sess, check_diff=False)
        if self.FULLSCREEN_REGION_ID in self.overlay.blocks_by_region:
            self.overlay.set_region_hidden(self.FULLSCREEN_REGION_ID, self.global_hidden)
        self.settings.set_status(
            "Перевод скрыт (оригинал)" if self.global_hidden else "Перевод показан"
        )

    # ---------------- Захват экрана без блокировки PrintScreen ----------------

    def _all_overlay_widgets(self) -> list[QWidget]:
        wins: list[QWidget] = [self.overlay, self.copy_bar]
        for s in self.sessions.values():
            wins.extend([s.backdrop, s.frame, s.bar])
        return wins

    def _set_all_exclude_capture(self, exclude: bool) -> bool:
        ok = True
        for w in self._all_overlay_widgets():
            if w.isVisible():
                if not WinAPI.set_exclude_from_capture(int(w.winId()), exclude):
                    ok = False
        return ok

    def _capture_clean(self, rect: QRect) -> tuple[np.ndarray, float]:
        exclude_ok = self._set_all_exclude_capture(True)
        temp_hidden: list[QWidget] = []
        if not exclude_ok:
            for w in self._all_overlay_widgets():
                if w.isVisible():
                    w.hide()
                    temp_hidden.append(w)
            QApplication.processEvents()
            time.sleep(0.015)

        rgb, dpr = capture_virtual_rect(rect)

        if exclude_ok:
            self._set_all_exclude_capture(False)
        else:
            for w in temp_hidden:
                w.show()
        return rgb, dpr

    def _capture_snapshot_pixmap_clean(self, rect: QRect) -> QPixmap:
        rgb, dpr = self._capture_clean(rect)
        h, w, _ = rgb.shape
        img = QImage(rgb.data, w, h, w * 3, QImage.Format.Format_RGB888).copy()
        img.setDevicePixelRatio(dpr)
        return QPixmap.fromImage(img)

    # ---------------- Управление монтажными областями ----------------

    def start_region_selection(self, add_mode: bool = False) -> None:
        self._adding_extra_region = add_mode
        if not add_mode:
            self._clear_all_sessions_only()
        self.selector.start(freeze_frame=bool(self.cfg.get("freeze_frame_select", False)))

    def _on_selector_cancelled(self) -> None:
        self._adding_extra_region = False

    def _on_region_selected(self, rect: QRect) -> None:
        self.last_region_rect = QRect(rect)
        self._create_or_replace_region(rect, add_mode=self._adding_extra_region)
        self._adding_extra_region = False

    def _clear_all_sessions_only(self) -> None:
        for rid in list(self.sessions.keys()):
            self.sessions[rid].close()
            self.overlay.remove_region(rid)
        self.sessions.clear()
        self.overlay.remove_region(self.FULLSCREEN_REGION_ID)

    def _create_or_replace_region(self, rect: QRect, add_mode: bool) -> RegionSession:
        if not add_mode:
            self._clear_all_sessions_only()

        rid = self._next_region_id
        self._next_region_id += 1
        sess = RegionSession(rid, rect, self.cfg)
        self.sessions[rid] = sess
        self.overlay.set_region_geometry(rid, rect, is_clipped=False)

        sess.bar.auto_toggled.connect(lambda val, r=rid: self._on_session_auto_toggled(r, val))
        sess.bar.interval_changed.connect(
            lambda val, r=rid: self._on_session_interval_changed(r, val)
        )
        sess.bar.compact_toggled.connect(
            lambda val, r=rid: self._on_session_compact_toggled(r, val)
        )
        sess.bar.font_step_requested.connect(
            lambda delta, r=rid: self._on_session_font_step(r, delta)
        )
        sess.bar.eye_hold_started.connect(lambda r=rid: self._on_session_eye_hold(r, True))
        sess.bar.eye_hold_ended.connect(lambda r=rid: self._on_session_eye_hold(r, False))
        sess.bar.eye_toggle_clicked.connect(lambda r=rid: self._on_session_eye_toggle(r))
        sess.bar.freeze_toggled.connect(lambda val, r=rid: self._on_session_freeze_toggled(r, val))
        sess.bar.freeze_style_selected.connect(
            lambda st, r=rid: self._on_session_freeze_style(r, st)
        )
        sess.bar.pin_win_toggled.connect(
            lambda val, r=rid: self._on_session_pin_win_toggled(r, val)
        )
        sess.bar.screenshot_clicked.connect(lambda r=rid: self._copy_region_screenshot(r))
        sess.bar.copy_all_clicked.connect(lambda r=rid: self._copy_region_all_text(r))
        sess.bar.ai_toggled.connect(self._toggle_ai_global)
        sess.bar.refresh_now.connect(lambda r=rid: self._force_refresh_session(r))
        sess.bar.add_region_clicked.connect(lambda: self.start_region_selection(add_mode=True))
        sess.bar.close_clicked.connect(lambda r=rid: self._close_session(r))
        sess.bar.region_moving.connect(lambda delta, r=rid: self._on_session_moving(r, delta))
        sess.bar.region_moved.connect(lambda r=rid: self._on_session_moved_done(r))
        sess.bar.context_menu_requested.connect(
            lambda pos, r=rid: self._show_region_bar_context_menu(r, pos)
        )
        sess.bar.hover_state_changed.connect(lambda inside, r=rid: self._on_bar_hover(r, inside))

        sess.frame.region_resizing.connect(lambda new_r, r=rid: self._on_session_resizing(r, new_r))
        sess.frame.region_resized.connect(lambda new_r, r=rid: self._on_session_resized(r, new_r))
        sess.frame.top_edge_hovered.connect(lambda hov, r=rid: self._on_frame_top_hover(r, hov))

        sess.backdrop.backdrop_dragging.connect(
            lambda delta, r=rid: self._on_session_moving(r, delta)
        )
        sess.backdrop.backdrop_dragged.connect(lambda r=rid: self._on_session_moved_done(r))

        sess.is_busy = True
        ai_st, ai_tip = self._ai_status_pair()
        sess.sync_ui(self.cfg, ai_st, ai_tip)
        self._translate_session(sess, check_diff=False, already_marked_busy=True)
        return sess

    def _on_session_font_step(self, rid: int, delta: int) -> None:
        """Кнопки A− / A+ на мини-панели: независимо регулируют обычный или компактный (Aa) шрифт."""
        sess = self.sessions.get(rid)
        if not sess:
            return
        min_f = max(6, int(self.cfg.get("min_font_size", 8)))
        if sess.compact_mode:
            cur = int(self.cfg.get("compact_font_size", 9))
            new_val = max(min_f, min(32, cur + delta))
            self.cfg["compact_font_size"] = new_val
            label = f"Компактный шрифт Aa: {new_val} pt (минимум: {min_f} pt)"
        else:
            cur = int(self.cfg.get("font_size", 12))
            new_val = max(min_f, min(36, cur + delta))
            self.cfg["font_size"] = new_val
            label = f"Обычный шрифт: {new_val} pt"

        save_config(self.cfg)
        self.settings.sync_external_config(self.cfg)
        self.overlay.apply_config(self.cfg)
        self.settings.set_status(label)

    def _on_frame_top_hover(self, rid: int, hovered: bool) -> None:
        sess = self.sessions.get(rid)
        if not sess or self.cfg.get("show_region_bar", True):
            return
        if not self.cfg.get("hidden_bar_on_hover", True):
            return
        sess.temp_bar_by_hover = hovered
        ai_st, ai_tip = self._ai_status_pair()
        sess.sync_ui(self.cfg, ai_st, ai_tip)

    def _on_bar_hover(self, rid: int, inside: bool) -> None:
        sess = self.sessions.get(rid)
        if not sess or self.cfg.get("show_region_bar", True):
            return
        sess.bar_mouse_inside = inside
        if not inside:
            sess.temp_bar_by_hover = False
        ai_st, ai_tip = self._ai_status_pair()
        sess.sync_ui(self.cfg, ai_st, ai_tip)

    def _on_session_auto_toggled(self, rid: int, enabled: bool) -> None:
        sess = self.sessions.get(rid)
        if not sess:
            return
        sess.auto_refresh = enabled
        sess.elapsed_ms = 0
        ai_st, ai_tip = self._ai_status_pair()
        sess.sync_ui(self.cfg, ai_st, ai_tip)

    def _on_session_interval_changed(self, rid: int, interval: float) -> None:
        sess = self.sessions.get(rid)
        if not sess:
            return
        sess.refresh_interval = clamp_interval(interval)
        sess.elapsed_ms = 0

    def _on_session_compact_toggled(self, rid: int, compact: bool) -> None:
        sess = self.sessions.get(rid)
        if not sess:
            return
        sess.compact_mode = compact
        self.overlay.set_region_compact(rid, compact)
        ai_st, ai_tip = self._ai_status_pair()
        sess.sync_ui(self.cfg, ai_st, ai_tip)

    def _on_session_eye_hold(self, rid: int, holding: bool) -> None:
        sess = self.sessions.get(rid)
        if not sess:
            return
        sess.eye_hold_hidden = holding
        self.overlay.set_region_hidden(rid, sess.is_hidden)
        if not holding and not sess.is_hidden and not sess.is_frozen:
            sess.last_captured_img = None
            sess.last_ocr_signature = ""
            self._translate_session(sess, check_diff=False)

    def _on_session_eye_toggle(self, rid: int) -> None:
        sess = self.sessions.get(rid)
        if not sess:
            return
        sess.eye_toggle_hidden = not sess.eye_toggle_hidden
        ai_st, ai_tip = self._ai_status_pair()
        sess.sync_ui(self.cfg, ai_st, ai_tip)
        self.overlay.set_region_hidden(rid, sess.is_hidden)
        if not sess.is_hidden and not sess.is_frozen:
            sess.last_captured_img = None
            sess.last_ocr_signature = ""
            self._translate_session(sess, check_diff=False)

    def _refresh_frozen_glass_underneath(self, sess: RegionSession) -> None:
        """Переснимает свежий фон под замороженным стикером и размывает его через Pillow."""
        if not sess.is_frozen or sess.freeze_style != "acrylic":
            return
        raw_pm = self._capture_snapshot_pixmap_clean(sess.rect)
        sess.set_frozen_bg_under(raw_pm, int(self.cfg.get("freeze_blur_radius", 6)))

    def _on_session_freeze_toggled(self, rid: int, frozen: bool) -> None:
        sess = self.sessions.get(rid)
        if not sess:
            return
        sess.is_frozen = bool(frozen)
        if sess.is_frozen:
            sess.next_scan_version()
            sess.is_busy = False
            sess.freeze_style = str(self.cfg.get("freeze_bg_style", "acrylic"))
            sess.frozen_anchor_pos = QPoint(sess.rect.topLeft())
            clean_pm = self._capture_snapshot_pixmap_clean(sess.rect)
            sess.frozen_snapshot = clean_pm
            if sess.freeze_style == "acrylic":
                sess.set_frozen_bg_under(clean_pm, int(self.cfg.get("freeze_blur_radius", 6)))
            else:
                sess.set_frozen_bg_under(None, 0)
            self.overlay.set_region_frozen_style(rid, sess.freeze_style)
            self.overlay.set_region_geometry(rid, sess.rect, is_clipped=True)
            self.settings.set_status("Область заморожена (стикер-заметка)")
        else:
            sess.frozen_snapshot = None
            sess.set_frozen_bg_under(None, 0)
            self.overlay.set_region_frozen_style(rid, None)
            self.overlay.set_region_geometry(rid, sess.rect, is_clipped=False)
            sess.last_captured_img = None
            sess.last_ocr_signature = ""
            self._translate_session(sess, check_diff=False)
            self.settings.set_status("Область разморожена")
        ai_st, ai_tip = self._ai_status_pair()
        sess.sync_ui(self.cfg, ai_st, ai_tip)
        if sess.is_frozen:
            self.overlay.raise_()

    def _on_session_freeze_style(self, rid: int, style: str) -> None:
        sess = self.sessions.get(rid)
        if not sess:
            return
        self.cfg["freeze_bg_style"] = style
        save_config(self.cfg)
        self.settings.sync_external_config(self.cfg)
        sess.freeze_style = style
        if not sess.is_frozen:
            self._on_session_freeze_toggled(rid, True)
            return
        if style == "snapshot" and sess.frozen_snapshot is None:
            sess.frozen_anchor_pos = QPoint(sess.rect.topLeft())
            sess.frozen_snapshot = self._capture_snapshot_pixmap_clean(sess.rect)
        elif style == "acrylic":
            self._refresh_frozen_glass_underneath(sess)
        self.overlay.set_region_frozen_style(rid, style)
        ai_st, ai_tip = self._ai_status_pair()
        sess.sync_ui(self.cfg, ai_st, ai_tip)
        self.overlay.raise_()

    def _on_session_pin_win_toggled(self, rid: int, pin: bool) -> None:
        sess = self.sessions.get(rid)
        if not sess:
            return
        if pin:
            own_hwnds = {int(self.overlay.winId()), int(self.copy_bar.winId())}
            for s in self.sessions.values():
                own_hwnds |= s.own_hwnds()
            hwnd = WinAPI.find_window_under_qpoint(sess.rect.center(), exclude_hwnds=own_hwnds)
            win_rect = WinAPI.get_window_qrect(hwnd) if hwnd else None
            if hwnd and win_rect is not None:
                sess.pinned_hwnd = hwnd
                sess.pinned_offset = sess.rect.topLeft() - win_rect.topLeft()
                sess.pinned_exe = WinAPI.get_window_exe_name(hwnd)
                title = WinAPI.get_window_title(hwnd) or sess.pinned_exe or str(hwnd)
                self.settings.set_status(f"Область привязана к окну: {title[:42]}")
            else:
                sess.pinned_hwnd = 0
                self.settings.set_status("Не удалось найти окно под областью", is_error=True)
        else:
            sess.pinned_hwnd = 0
            sess.pinned_exe = ""
            sess.pinned_hidden = False
            self.overlay.set_region_hidden(rid, sess.is_hidden)
            self.settings.set_status("Привязка к окну отключена")
        ai_st, ai_tip = self._ai_status_pair()
        sess.sync_ui(self.cfg, ai_st, ai_tip)

    def _copy_region_screenshot(self, rid: int) -> None:
        sess = self.sessions.get(rid)
        if not sess:
            return
        sess.bar.hide()
        sess.frame.hide()
        QApplication.processEvents()
        time.sleep(0.025)

        pm = capture_virtual_pixmap(sess.rect)
        mode = str(self.cfg.get("screenshot_mode", "both"))
        saved_path: Optional[str] = None

        if mode in ("file", "both"):
            os.makedirs(SCREENSHOTS_DIR, exist_ok=True)
            ts = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            saved_path = os.path.join(SCREENSHOTS_DIR, f"ScreenTranslator_{ts}.png")
            pm.save(saved_path, "PNG")

        if mode in ("clipboard", "both"):
            copy_pixmap_and_optional_file(pm, saved_path)

        ai_st, ai_tip = self._ai_status_pair()
        sess.sync_ui(self.cfg, ai_st, ai_tip)
        sess.bar.flash_screenshot_ok()
        if saved_path and mode == "file":
            self.settings.set_status(f"Скриншот сохранён: {os.path.basename(saved_path)}")
        elif saved_path:
            self.settings.set_status("Скриншот скопирован (картинка + файл) и сохранён в Screenshots")
        else:
            self.settings.set_status("Скриншот области скопирован в буфер обмена")

    def _copy_region_all_text(self, rid: int) -> None:
        sess = self.sessions.get(rid)
        if not sess:
            return
        blks = self.overlay.get_region_blocks(rid)
        if not blks:
            self.settings.set_status("В этой области нет распознанного текста", is_error=True)
            return
        mode = str(self.cfg.get("copy_all_mode", "translated"))
        if mode == "original":
            text = "\n".join(b.original_text for b in blks)
        elif mode == "both":
            text = "\n".join(f"{b.original_text} — {b.translated_text}" for b in blks)
        else:
            text = "\n".join(b.translated_text for b in blks)
        QApplication.clipboard().setText(text)
        sess.bar.flash_copy_all_ok()
        self.settings.set_status(f"Скопирован весь текст области ({len(blks)} строк)")

    def _on_session_moving(self, rid: int, delta: QPoint) -> None:
        sess = self.sessions.get(rid)
        if not sess:
            return
        sess.is_fast_moving = True
        sess.rect.translate(delta)
        self.last_region_rect = QRect(sess.rect)
        if sess.pinned_hwnd:
            wrect = WinAPI.get_window_qrect(sess.pinned_hwnd)
            if wrect is not None:
                sess.pinned_offset = sess.rect.topLeft() - wrect.topLeft()

        if sess.is_frozen:
            sess.frozen_anchor_pos += delta
            self.overlay.translate_region_blocks(rid, delta, sess.rect)
        else:
            sess.next_scan_version()
            self.overlay.set_region_geometry(rid, sess.rect, is_clipped=False)

        ai_st, ai_tip = self._ai_status_pair()
        sess.sync_ui(self.cfg, ai_st, ai_tip)

    def _on_session_moved_done(self, rid: int) -> None:
        sess = self.sessions.get(rid)
        if not sess:
            return
        sess.is_fast_moving = False
        if sess.is_frozen:
            # Переснимаем и заново размываем новый фон под перенесённым матовым стеклом!
            if sess.freeze_style == "acrylic":
                self._refresh_frozen_glass_underneath(sess)
            ai_st, ai_tip = self._ai_status_pair()
            sess.sync_ui(self.cfg, ai_st, ai_tip)
            self.overlay.raise_()
            return

        ai_st, ai_tip = self._ai_status_pair()
        sess.sync_ui(self.cfg, ai_st, ai_tip)
        sess.last_captured_img = None
        sess.last_ocr_signature = ""
        sess.elapsed_ms = 0
        self._translate_session(sess, check_diff=False)

    def _on_session_resizing(self, rid: int, new_rect: QRect) -> None:
        sess = self.sessions.get(rid)
        if not sess:
            return
        sess.is_fast_moving = True
        sess.rect = QRect(new_rect)
        self.last_region_rect = QRect(new_rect)
        sess.bar.place_for_region(sess.rect)
        if sess.is_frozen:
            self.overlay.set_region_geometry(rid, sess.rect, is_clipped=True)
            ai_st, ai_tip = self._ai_status_pair()
            sess.sync_ui(self.cfg, ai_st, ai_tip)
        else:
            sess.next_scan_version()

    def _on_session_resized(self, rid: int, new_rect: QRect) -> None:
        sess = self.sessions.get(rid)
        if not sess:
            return
        sess.is_fast_moving = False
        sess.rect = QRect(new_rect)
        self.last_region_rect = QRect(new_rect)
        if sess.pinned_hwnd:
            wrect = WinAPI.get_window_qrect(sess.pinned_hwnd)
            if wrect is not None:
                sess.pinned_offset = sess.rect.topLeft() - wrect.topLeft()

        if sess.is_frozen:
            if sess.freeze_style == "acrylic":
                self._refresh_frozen_glass_underneath(sess)
            self.overlay.set_region_geometry(rid, sess.rect, is_clipped=True)
            ai_st, ai_tip = self._ai_status_pair()
            sess.sync_ui(self.cfg, ai_st, ai_tip)
            self.overlay.raise_()
            return

        self.overlay.set_region_geometry(rid, sess.rect, is_clipped=False)
        sess.last_captured_img = None
        sess.last_ocr_signature = ""
        sess.elapsed_ms = 0
        self._translate_session(sess, check_diff=False)

    def _force_refresh_session(self, rid: int) -> None:
        sess = self.sessions.get(rid)
        if not sess or sess.is_frozen:
            return
        sess.last_captured_img = None
        sess.last_ocr_signature = ""
        sess.elapsed_ms = 0
        self._translate_session(sess, check_diff=False)

    def _close_session(self, rid: int) -> None:
        sess = self.sessions.pop(rid, None)
        if sess:
            sess.close()
        self.overlay.remove_region(rid)

    def translate_screen_or_last(self) -> None:
        if self.last_region_rect is not None:
            self._create_or_replace_region(self.last_region_rect, add_mode=False)
        else:
            self.translate_fullscreen()

    def translate_fullscreen(self) -> None:
        self._clear_all_sessions_only()
        rect = QGuiApplication.primaryScreen().geometry()
        rgb, dpr = self._capture_clean(rect)
        self._fs_scan_ver += 1
        self.settings.set_status("Распознавание и перевод всего экрана...")
        self._fs_worker = TranslateWorker(
            self.FULLSCREEN_REGION_ID,
            self._fs_scan_ver,
            self.engine,
            rgb,
            rect.topLeft(),
            dpr,
            self.cfg,
            bool(self.cfg.get("compact_by_default", False)),
            prev_ocr_signature="",
        )
        self._fs_worker.finished_ok.connect(self._on_translate_ok)
        self._fs_worker.finished_err.connect(self._on_translate_err)
        self._fs_worker.finished.connect(self._fs_worker.deleteLater)
        self._fs_worker.start()

    def _translate_session(
        self, sess: RegionSession, check_diff: bool = False, already_marked_busy: bool = False
    ) -> None:
        if sess.is_frozen:
            return
        if sess.is_busy and not already_marked_busy:
            return

        rgb, dpr = self._capture_clean(sess.rect)
        if check_diff and not images_differ(sess.last_captured_img, rgb):
            if already_marked_busy:
                sess.is_busy = False
                ai_st, ai_tip = self._ai_status_pair()
                sess.sync_ui(self.cfg, ai_st, ai_tip)
            return

        scan_ver = sess.next_scan_version()
        sess.last_captured_img = rgb
        sess.last_captured_dpr = dpr
        sess.is_busy = True
        ai_st, ai_tip = self._ai_status_pair()
        sess.sync_ui(self.cfg, ai_st, ai_tip)
        self.settings.set_status("Распознавание и перевод...")

        prev_sig = sess.last_ocr_signature if check_diff else ""
        worker = TranslateWorker(
            sess.region_id,
            scan_ver,
            self.engine,
            rgb,
            sess.rect.topLeft(),
            dpr,
            self.cfg,
            sess.compact_mode,
            prev_ocr_signature=prev_sig,
        )
        sess.worker = worker
        worker.finished_ok.connect(self._on_translate_ok)
        worker.finished_err.connect(self._on_translate_err)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _on_translate_ok(
        self,
        rid: int,
        scan_ver: int,
        blocks: list[TranslatedBlock],
        info: str,
        cur_sig: str,
        unchanged_anti_flicker: bool,
    ) -> None:
        if rid == self.FULLSCREEN_REGION_ID:
            if scan_ver != self._fs_scan_ver:
                return
            sess = None
        else:
            sess = self.sessions.get(rid)
            if sess is None or sess.is_frozen or scan_ver != sess.scan_version:
                return
            sess.is_busy = False
            sess.last_ocr_signature = cur_sig
            ai_st, ai_tip = self._ai_status_pair()
            sess.sync_ui(self.cfg, ai_st, ai_tip)

        self.settings.refresh_cache_count()
        self.settings.refresh_ai_table()

        if unchanged_anti_flicker:
            return

        if not blocks:
            self.settings.set_status(f"Текст не найден ({info})", is_error=False)
            self.overlay.remove_region(rid)
            return

        self._snapshot_input_state()
        self.overlay.set_region_blocks(
            rid, blocks, self.cfg, region_rect=(sess.rect if sess else None)
        )
        if sess and sess.is_hidden:
            self.overlay.set_region_hidden(rid, True)
        self.settings.set_status(f"Блоков: {len(blocks)} • {info}")

    def _on_translate_err(self, rid: int, scan_ver: int, err: str) -> None:
        if rid != self.FULLSCREEN_REGION_ID:
            sess = self.sessions.get(rid)
            if sess is None or scan_ver != sess.scan_version:
                return
            sess.is_busy = False
            ai_st, ai_tip = self._ai_status_pair()
            sess.sync_ui(self.cfg, ai_st, ai_tip)
        self.settings.refresh_ai_table()
        self.settings.set_status(f"Ошибка: {err}", is_error=True)

    # ---------------- Таймер автообновления, привязки к окнам и авто-профилей ----------------

    def _on_tick(self) -> None:
        dt = self.tick_timer.interval()
        now = time.monotonic()

        if now - self._last_window_track_ts >= 0.10:
            self._last_window_track_ts = now
            self._track_pinned_windows()

        if self.cfg.get("auto_profile_by_exe", True) and (now - self._last_exe_check_ts >= 0.50):
            self._last_exe_check_ts = now
            self._check_auto_profile_by_exe()

        show_prog = bool(self.cfg.get("show_progress_bar", True))
        for sess in list(self.sessions.values()):
            if sess.is_busy:
                if show_prog and not sess.pinned_hidden:
                    sess.loading_phase = (sess.loading_phase + 0.035) % 1.0
                    sess.frame.set_loading(True, sess.loading_phase)
                continue

            if sess.auto_refresh and not sess.is_hidden and not sess.is_frozen:
                total_ms = max(150, int(round(sess.refresh_interval * 1000)))
                sess.elapsed_ms += dt
                if show_prog:
                    sess.frame.set_progress(min(1.0, sess.elapsed_ms / total_ms))
                if sess.elapsed_ms >= total_ms:
                    sess.elapsed_ms = 0
                    self._translate_session(sess, check_diff=True)

    def _track_pinned_windows(self) -> None:
        ai_st, ai_tip = self._ai_status_pair()
        for rid, sess in list(self.sessions.items()):
            if not sess.pinned_hwnd:
                continue
            if not WinAPI.is_window_valid(sess.pinned_hwnd):
                sess.pinned_hwnd = 0
                sess.pinned_hidden = False
                self.overlay.set_region_hidden(rid, sess.is_hidden)
                sess.sync_ui(self.cfg, ai_st, ai_tip)
                continue

            should_show = WinAPI.is_target_window_foreground_or_owned(sess.pinned_hwnd)
            new_hidden = not should_show
            if new_hidden != sess.pinned_hidden:
                sess.pinned_hidden = new_hidden
                self.overlay.set_region_hidden(rid, sess.is_hidden)
                sess.sync_ui(self.cfg, ai_st, ai_tip)

            if not sess.pinned_hidden:
                wrect = WinAPI.get_window_qrect(sess.pinned_hwnd)
                if wrect is not None:
                    desired_tl = wrect.topLeft() + sess.pinned_offset
                    delta = desired_tl - sess.rect.topLeft()
                    if delta.x() != 0 or delta.y() != 0:
                        sess.rect.translate(delta)
                        if sess.is_frozen:
                            sess.frozen_anchor_pos += delta
                            if sess.freeze_style == "acrylic":
                                self._refresh_frozen_glass_underneath(sess)
                        self.overlay.translate_region_blocks(rid, delta, sess.rect)
                        sess.sync_ui(self.cfg, ai_st, ai_tip)

    def _check_auto_profile_by_exe(self) -> None:
        fg = WinAPI.get_foreground_window()
        if not fg or WinAPI.get_window_pid(fg) == os.getpid():
            return
        exe = WinAPI.get_window_exe_name(fg).lower()
        if not exe or exe == self._last_auto_profile_exe:
            return
        self._last_auto_profile_exe = exe
        prof = self.profiles.find_by_exe(exe)
        if prof is not None:
            self.apply_profile_by_name(prof["name"])

    # ---------------- Опрос модификаторов, скрытой панели, Ctrl+C и Esc ----------------

    def _snapshot_input_state(self) -> None:
        self._overlay_shown_at = time.monotonic()
        for vk in (WinAPI.VK_LBUTTON, WinAPI.VK_RBUTTON, WinAPI.VK_MBUTTON):
            self._prev_buttons[vk] = WinAPI.is_key_down(vk)
        self._prev_keys[WinAPI.VK_ESCAPE] = WinAPI.is_key_down(WinAPI.VK_ESCAPE)
        self._prev_keys[WinAPI.VK_C] = WinAPI.is_key_down(WinAPI.VK_C)

    def _detect_active_selection_mode(self) -> Optional[str]:
        pairs = [
            ("area", str(self.cfg["mod_area"])),
            ("line", str(self.cfg["mod_line"])),
            ("brush", str(self.cfg["mod_brush"])),
        ]
        pairs.sort(key=lambda x: len(x[1].split("+")), reverse=True)
        for mode_name, combo in pairs:
            if WinAPI.check_modifier_combo(combo):
                return mode_name
        return None

    def _cursor_over_own_ui(self) -> bool:
        pt = QCursor.pos()
        own: list[QWidget] = [self.settings, self.copy_bar]
        for s in self.sessions.values():
            own.extend([s.bar, s.frame, s.backdrop])
        for w in own:
            if w.isVisible() and w.geometry().contains(pt):
                return True
        return self.overlay._context_menu_open

    def _poll_input(self) -> None:
        has_any = self.overlay.isVisible() or bool(self.sessions)
        if not has_any:
            return

        # 0. Временный показ скрытой мини-панели по клавише-триггеру
        if not self.cfg.get("show_region_bar", True) and self.sessions:
            want_by_key = False
            if self.cfg.get("hidden_bar_on_key", False):
                tkey = str(self.cfg.get("hidden_bar_trigger_key", "alt"))
                want_by_key = WinAPI.check_modifier_combo(tkey)
            ai_st, ai_tip = self._ai_status_pair()
            for sess in self.sessions.values():
                if sess.temp_bar_by_key != want_by_key:
                    sess.temp_bar_by_key = want_by_key
                    sess.sync_ui(self.cfg, ai_st, ai_tip)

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

        # 3. Esc закрывает перевод и области
        esc_down = WinAPI.is_key_down(WinAPI.VK_ESCAPE)
        esc_prev = self._prev_keys.get(WinAPI.VK_ESCAPE, False)
        self._prev_keys[WinAPI.VK_ESCAPE] = esc_down
        if esc_down and not esc_prev and (time.monotonic() - self._overlay_shown_at) > 0.2:
            if not self.selector.isVisible() and (
                self._help_dlg is None or not self._help_dlg.isVisible()
            ):
                self.dismiss_all()
                return

        # 4. Опциональное скрытие при клике мышкой мимо
        can_dismiss = (
            self.cfg.get("dismiss_on_click", False)
            and self.overlay.isVisible()
            and not self.is_pinned
            and not self.test_overlay_active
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

    def _dismiss_non_auto_regions(self) -> None:
        self.overlay.remove_region(self.FULLSCREEN_REGION_ID)
        for rid in list(self.sessions.keys()):
            sess = self.sessions[rid]
            if not sess.auto_refresh and not sess.is_frozen:
                self._close_session(rid)

    def dismiss_all(self) -> None:
        self.global_hidden = False
        self._fs_scan_ver += 1
        if self.test_overlay_active:
            self.test_overlay_active = False
            self.settings.sync_test_button(False)
        self._clear_all_sessions_only()
        self.overlay.clear_all()

    def quit_app(self) -> None:
        logger.info("Завершение работы %s...", APP_NAME)
        self.input_timer.stop()
        self.tick_timer.stop()
        workers: list[Any] = [s.worker for s in self.sessions.values() if s.worker is not None]
        if self._fs_worker is not None:
            workers.append(self._fs_worker)
        self.dismiss_all()
        for w in workers:
            try:
                if w.isRunning():
                    w.wait(800)
            except RuntimeError:
                pass
        for hid, _ in self.HK_MAP:
            WinAPI.unregister_hotkey(hid)
        self.tray.hide()
        self.app.quit()


def main() -> None:
    setup_logging()
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    style_proxy = FluentIndicatorStyle(app.style())
    app.setStyle(style_proxy)
    _controller = ScreenTranslatorApp(app, style_proxy)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()