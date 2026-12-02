import copy
import os
import time
import webbrowser
from typing import Any, Optional

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPen
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QScrollArea,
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
    AUTHOR_SUPPORT_DATA,
    DICT_CACHE_PATH,
    HOTKEY_FIELDS,
    MODIFIER_OPTIONS,
    DictionaryCache,
    ProfileManager,
    export_backup_json,
    import_backup_json,
    inspect_backup_json,
)
from ui_theme import DARK_QSS, LIGHT_QSS, draw_vector_glyph, make_vector_icon
from win_api import HotkeyEdit, WinAPI


# =============================================================================
# 1. ПОЛНОЭКРАННАЯ ИНТЕРАКТИВНАЯ «ПОМОЩЬ» (СХЕМА + РЕДАКТИРОВАНИЕ ХОТКЕЕВ)
# =============================================================================

class HelpDiagramWidget(QWidget):
    """Отрисованная векторная схема монтажной области и мини-панели со стрелками-выносками."""

    def __init__(self, is_dark: bool = True, parent=None):
        super().__init__(parent)
        self.is_dark = is_dark
        self.setMinimumHeight(330)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        w, h = self.width(), self.height()
        bg = QColor("#141820") if self.is_dark else QColor("#ECEFF4")
        card_bg = QColor("#1E2430") if self.is_dark else QColor("#FFFFFF")
        card_brd = QColor("#384354") if self.is_dark else QColor("#C6CFD9")
        reg_bg = QColor("#182230") if self.is_dark else QColor("#E3F0FC")
        txt_col = QColor("#E6EDF3") if self.is_dark else QColor("#1F2328")
        sub_col = QColor("#9BA4B0") if self.is_dark else QColor("#4A5568")
        accent = QColor("#38BDF8") if self.is_dark else QColor("#0969DA")

        p.fillRect(self.rect(), bg)

        # Координаты макетной мини-панели и области под ней
        bar_w = min(660, max(540, w - 48))
        bar_h = 34
        bar_x = (w - bar_w) / 2.0
        bar_y = 92.0
        bar_rect = QRectF(bar_x, bar_y, bar_w, bar_h)

        reg_w = min(760, max(520, w - 60))
        reg_x = (w - reg_w) / 2.0
        reg_rect = QRectF(reg_x, bar_y + bar_h + 18.0, reg_w, 82.0)

        # Макет кнопок мини-панели v3.3 слева направо
        icons_layout = [
            ("grip", "", 18),
            ("timer", "Авто − 3с +", 92),
            ("compact", "", 26),
            ("font_minus", "", 24),
            ("font_plus", "", 24),
            ("eye", "", 26),
            ("freeze", "", 26),
            ("pin_win", "", 26),
            ("shot", "", 26),
            ("copy_all", "", 26),
            ("ai", "", 30),
            ("refresh", "", 26),
            ("add", "", 26),
            ("close", "", 26),
        ]

        gap_btn = 4.0
        total_items_w = sum(it[2] for it in icons_layout) + gap_btn * (len(icons_layout) - 1)
        cx = bar_x + max(6.0, (bar_w - total_items_w) / 2.0)
        item_rects: list[tuple[QRectF, str, str]] = []
        for glyph, text_lbl, iw in icons_layout:
            r = QRectF(cx, bar_y + 5.0, float(iw), 24.0)
            item_rects.append((r, glyph, text_lbl))
            cx += iw + gap_btn

        # Карточки-выноски (5 сверху, 5 снизу)
        top_callouts = [
            (0, "Перетаскивание + ПКМ", "Тяни за ⠿ или пустое место.\nПКМ по панели — все опции"),
            (1, "Автообновление", "Вкл/выкл + шаг 0.15с..60с.\nАнтимигание для видео"),
            (3, "Шрифт Aa и A− / A+", "Независимый размер + минимум.\nРегулировка прямо на панели"),
            (7, "Привязка к окну", "Двигается вместе с окном\nи скрывается при сворачивании"),
            (10, "ИИ-каскад + статус", "Зел: основной ключ\nЖёлт: резерв • Красн: откат"),
        ]
        bot_callouts = [
            (5, "Глаз (До / После)", "Зажать ЛКМ — оригинал.\nКлик ПКМ — фиксация"),
            (6, "Заморозка (Стикер)", "ЛКМ — стикер + кадрирование.\nПКМ — 4 фона и размытие"),
            (8, "Скриншот области", "Копирует картинку и файл\n(Ctrl+V везде + проводник)"),
            (9, "Копировать текст", "Весь перевод / оригинал\nобласти в 1 клик"),
            (12, "＋ / ✕ Области", "Несколько областей сразу.\nРанние области имеют приоритет"),
        ]

        def compute_callout_rects(items: list[tuple[int, str, str]], y_card: float) -> list[tuple[QRectF, int, str, str]]:
            n = len(items)
            margin = 14.0
            gap = 10.0
            card_w = (w - 2.0 * margin - (n - 1) * gap) / n
            card_h = 58.0
            out: list[tuple[QRectF, int, str, str]] = []
            for idx, (btn_i, title, body) in enumerate(items):
                x_c = margin + idx * (card_w + gap)
                out.append((QRectF(x_c, y_card, card_w, card_h), btn_i, title, body))
            return out

        top_cards = compute_callout_rects(top_callouts, 12.0)
        bot_cards = compute_callout_rects(bot_callouts, reg_rect.bottom() + 18.0)

        # 1. Сначала рисуем пунктирные линии выносок (под макетной рамкой — не режут текст!)
        p.setPen(QPen(accent, 1.3, Qt.PenStyle.DashLine))
        for cr, btn_i, _, _ in top_cards:
            bx = item_rects[btn_i][0].center().x()
            p.drawLine(QPointF(cr.center().x(), cr.bottom()), QPointF(bx, bar_rect.top()))
        for cr, btn_i, _, _ in bot_cards:
            bx = item_rects[btn_i][0].center().x()
            p.drawLine(QPointF(cr.center().x(), cr.top()), QPointF(bx, bar_rect.bottom()))

        # 2. Рисуем мини-панель
        p.setBrush(QColor("#161A22"))
        p.setPen(QPen(QColor("#00B4FF"), 1.6))
        p.drawRoundedRect(bar_rect, 6, 6)

        for r, glyph, text_lbl in item_rects:
            if glyph == "grip":
                draw_vector_glyph(p, QRectF(r.x() + 1, r.y() + 4, 16, 16), "grip", "#79C0FF")
            elif text_lbl:
                p.setBrush(QColor("#232935"))
                p.setPen(QPen(QColor("#414C5E"), 1))
                p.drawRoundedRect(r, 4, 4)
                p.setPen(QColor("#FFFFFF"))
                p.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
                p.drawText(r, Qt.AlignmentFlag.AlignCenter, "☑ Авто  − 3с +")
            else:
                bg_btn = QColor("#1E4D2B") if glyph == "add" else (
                    QColor("#5A2424") if glyph == "close" else QColor("#2E3644")
                )
                p.setBrush(bg_btn)
                p.setPen(QPen(QColor("#475467"), 1))
                p.drawRoundedRect(r, 4, 4)
                draw_vector_glyph(
                    p,
                    QRectF(r.center().x() - 8, r.center().y() - 8, 16, 16),
                    glyph,
                    "#7EE787" if glyph == "add" else "#FFFFFF",
                )
                if glyph == "ai":
                    p.setBrush(QColor("#22C55E"))
                    p.setPen(Qt.PenStyle.NoPen)
                    p.drawEllipse(QRectF(r.right() - 7, r.top() + 2, 5, 5))

        # Точки привязки стрелок на границе мини-панели
        p.setBrush(accent)
        p.setPen(Qt.PenStyle.NoPen)
        for _, btn_i, _, _ in top_cards:
            p.drawEllipse(QPointF(item_rects[btn_i][0].center().x(), bar_rect.top()), 3.0, 3.0)
        for _, btn_i, _, _ in bot_cards:
            p.drawEllipse(QPointF(item_rects[btn_i][0].center().x(), bar_rect.bottom()), 3.0, 3.0)

        # 3. Непрозрачная макетная рамка области (перекрывает проходящие сзади линии выносок)
        p.setBrush(reg_bg)
        p.setPen(QPen(QColor("#00B4FF"), 2))
        p.drawRect(reg_rect)

        p.setBrush(QColor("#38BDF8"))
        p.setPen(Qt.PenStyle.NoPen)
        for ux, uy in (
            (reg_rect.left() - 3, reg_rect.top() - 3),
            (reg_rect.right() - 3, reg_rect.top() - 3),
            (reg_rect.left() - 3, reg_rect.bottom() - 3),
            (reg_rect.right() - 3, reg_rect.bottom() - 3),
        ):
            p.drawRect(QRectF(ux, uy, 6, 6))

        p.setPen(txt_col)
        p.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        p.drawText(
            reg_rect.adjusted(14, 8, -14, -46),
            Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
            "Полая рамка области: центр 100% сквозной для кликов в программу под ней",
        )
        p.setPen(sub_col)
        p.setFont(QFont("Segoe UI", 8))
        p.drawText(
            reg_rect.adjusted(14, 36, -14, -6),
            Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
            "Тяни грани и углы для ресайза (в заморозке — кадрирование без повторного OCR, "
            "матовое стекло переснимает фон после переноса)  •  ПКМ по слову с модификатором — правка в словаре",
        )

        # 4. Карточки-пояснения
        for cards in (top_cards, bot_cards):
            for cr, _btn_i, title, body in cards:
                p.setBrush(card_bg)
                p.setPen(QPen(card_brd, 1.2))
                p.drawRoundedRect(cr, 6, 6)

                p.setPen(accent)
                p.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
                p.drawText(
                    QRectF(cr.x() + 7, cr.y() + 4, cr.width() - 14, 18),
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                    title,
                )
                p.setPen(txt_col)
                p.setFont(QFont("Segoe UI", 8))
                p.drawText(
                    QRectF(cr.x() + 7, cr.y() + 22, cr.width() - 14, 34),
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
                    body,
                )


class InteractiveHelpDialog(QDialog):
    """Полноэкранная интерактивная «Помощь» (~90% экрана) с живым редактированием клавиш."""

    hotkeys_and_mods_applied = pyqtSignal(dict)
    test_overlay_toggled = pyqtSignal(bool)

    def __init__(self, cfg: dict[str, Any], test_active: bool = False, parent=None):
        super().__init__(parent)
        self.cfg = copy.deepcopy(cfg)
        self.is_dark = self.cfg.get("theme", "dark") != "light"
        self.setWindowTitle(f"{APP_NAME} — Интерактивная Помощь и Горячие клавиши")
        # Поверх обычных и замороженных оверлеев, чтобы справку ничего не перекрывало
        self.setWindowFlags(
            self.windowFlags() | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setStyleSheet(DARK_QSS if self.is_dark else LIGHT_QSS)

        scr = QGuiApplication.primaryScreen().availableGeometry()
        self.resize(int(scr.width() * 0.88), int(scr.height() * 0.88))

        self._hk_edits: dict[str, HotkeyEdit] = {}
        self._build_ui(test_active)

    def _build_ui(self, test_active: bool) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(8)

        top_bar = QHBoxLayout()
        lbl_title = QLabel(f"Интерактивная схема управления {APP_NAME}")
        lbl_title.setStyleSheet("font-size: 15px; font-weight: bold;")

        self.btn_test_ov = QPushButton("Живой тест внешнего вида (оверлей)")
        self.btn_test_ov.setCheckable(True)
        self.btn_test_ov.setChecked(test_active)
        self.btn_test_ov.toggled.connect(self.test_overlay_toggled.emit)

        btn_close_top = QPushButton("Закрыть (Esc)")
        btn_close_top.clicked.connect(self.close)

        top_bar.addWidget(lbl_title, 1)
        top_bar.addWidget(self.btn_test_ov)
        top_bar.addWidget(btn_close_top)
        root.addLayout(top_bar)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        lay = QVBoxLayout(content)
        lay.setSpacing(10)

        self.diagram = HelpDiagramWidget(is_dark=self.is_dark)
        lay.addWidget(self.diagram)

        bottom_split = QHBoxLayout()

        grp_hk = QGroupBox("Все горячие клавиши (кликни и нажми комбинацию • Backspace — очистить)")
        gh = QGridLayout(grp_hk)
        half = (len(HOTKEY_FIELDS) + 1) // 2
        for idx, (key, title) in enumerate(HOTKEY_FIELDS):
            col_off = 0 if idx < half else 2
            row_i = idx if idx < half else idx - half
            ed = HotkeyEdit(str(self.cfg.get(key, "")))
            ed.setMinimumWidth(130)
            ed.setCursorPosition(0)
            ed.hotkey_changed.connect(lambda seq, k=key: self._on_hotkey_edited(k, seq))
            self._hk_edits[key] = ed
            gh.addWidget(QLabel(title + ":"), row_i, col_off)
            gh.addWidget(ed, row_i, col_off + 1)
        bottom_split.addWidget(grp_hk, 3)

        grp_mods = QGroupBox("Модификаторы выделения слов")
        gm = QVBoxLayout(grp_mods)
        self.cmb_brush = QComboBox()
        self.cmb_area = QComboBox()
        self.cmb_line = QComboBox()
        for val, lbl in MODIFIER_OPTIONS:
            self.cmb_brush.addItem(lbl, val)
            self.cmb_area.addItem(lbl, val)
            self.cmb_line.addItem(lbl, val)
        self.cmb_shape = QComboBox()
        self.cmb_shape.addItem("Прямоугольник (рамка)", "rect")
        self.cmb_shape.addItem("Лассо (свободный контур)", "lasso")

        self._sync_mod_combos()
        self._prev_mods = {
            "mod_brush": self.cfg["mod_brush"],
            "mod_area": self.cfg["mod_area"],
            "mod_line": self.cfg["mod_line"],
        }
        self.cmb_brush.currentIndexChanged.connect(lambda: self._on_mod_changed("mod_brush"))
        self.cmb_area.currentIndexChanged.connect(lambda: self._on_mod_changed("mod_area"))
        self.cmb_line.currentIndexChanged.connect(lambda: self._on_mod_changed("mod_line"))

        gm.addWidget(QLabel("Пословный клик / Кисть:"))
        gm.addWidget(self.cmb_brush)
        gm.addWidget(QLabel("Выделение областью:"))
        gm.addWidget(self.cmb_area)
        gm.addWidget(QLabel("Форма области выделения:"))
        gm.addWidget(self.cmb_shape)
        gm.addWidget(QLabel("Выделение целыми строками:"))
        gm.addWidget(self.cmb_line)
        gm.addStretch(1)

        btn_apply = QPushButton("Применить клавиши и модификаторы")
        btn_apply.setStyleSheet(
            "QPushButton { background: #1F6FEB; color: white; border-color: #388BFD; font-weight: bold; padding: 8px; }"
            "QPushButton:hover { background: #388BFD; }"
        )
        btn_apply.clicked.connect(self._apply_all)
        gm.addWidget(btn_apply)

        bottom_split.addWidget(grp_mods, 1)
        lay.addLayout(bottom_split)

        scroll.setWidget(content)
        root.addWidget(scroll, 1)

    def _sync_mod_combos(self) -> None:
        for cmb, key in (
            (self.cmb_brush, "mod_brush"),
            (self.cmb_area, "mod_area"),
            (self.cmb_line, "mod_line"),
            (self.cmb_shape, "area_select_shape"),
        ):
            cmb.blockSignals(True)
            idx = cmb.findData(self.cfg.get(key))
            if idx >= 0:
                cmb.setCurrentIndex(idx)
            cmb.blockSignals(False)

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

    def _on_mod_changed(self, changed_key: str) -> None:
        combo_map = {
            "mod_brush": self.cmb_brush,
            "mod_area": self.cmb_area,
            "mod_line": self.cmb_line,
        }
        new_val = str(combo_map[changed_key].currentData())
        old_val = self._prev_mods[changed_key]
        if new_val == old_val:
            return
        for k, cmb in combo_map.items():
            if k != changed_key and str(cmb.currentData()) == new_val:
                self.cfg[k] = old_val
                self._prev_mods[k] = old_val
                break
        self.cfg[changed_key] = new_val
        self._prev_mods[changed_key] = new_val
        self._sync_mod_combos()

    def _apply_all(self) -> None:
        for key, ed in self._hk_edits.items():
            self.cfg[key] = ed.text().strip()
        self.cfg["mod_brush"] = str(self.cmb_brush.currentData())
        self.cfg["mod_area"] = str(self.cmb_area.currentData())
        self.cfg["mod_line"] = str(self.cmb_line.currentData())
        self.cfg["area_select_shape"] = str(self.cmb_shape.currentData())
        self.hotkeys_and_mods_applied.emit(copy.deepcopy(self.cfg))
        QMessageBox.information(self, APP_NAME, "Горячие клавиши и модификаторы применены.")

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.close()
            return
        super().keyPressEvent(event)


# =============================================================================
# 2. ТАБЛИЦА-РЕДАКТОР ПОСТОЯННОГО СЛОВАРЯ-КЭША
# =============================================================================

class DictionaryEditorDialog(QDialog):
    """Редактор dictionary_cache.json с поиском, правкой терминов, откатом и удалением."""

    entry_updated = pyqtSignal(str, str, bool)

    def __init__(self, cache: DictionaryCache, is_dark: bool = True, parent=None):
        super().__init__(parent)
        self.cache = cache
        self.is_dark = is_dark
        self.setWindowTitle(f"{APP_NAME} — Редактор словаря-кэша")
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowStaysOnTopHint)
        self.setStyleSheet(DARK_QSS if is_dark else LIGHT_QSS)
        self.resize(900, 580)
        self._all_rows: list[dict[str, Any]] = []
        self._visible_rows: list[dict[str, Any]] = []

        self._build_ui()
        self.reload_table()

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setSpacing(8)

        top = QHBoxLayout()
        self.ed_search = QLineEdit()
        self.ed_search.setPlaceholderText("Поиск по оригиналу, машинному переводу или правке...")
        self.ed_search.textChanged.connect(self._apply_filter)

        self.chk_only_custom = QCheckBox("Только с моими правками")
        self.chk_only_custom.toggled.connect(self._apply_filter)

        self.lbl_count = QLabel("Записей: 0")
        top.addWidget(self.ed_search, 1)
        top.addWidget(self.chk_only_custom)
        top.addWidget(self.lbl_count)
        lay.addLayout(top)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ["Пара", "Оригинал", "Машинный перевод", "Пользовательская правка", "Статус"]
        )
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)

        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(0, 92)
        self.table.setColumnWidth(4, 112)

        self.table.cellDoubleClicked.connect(lambda _r, _c: self._edit_selected())
        lay.addWidget(self.table, 1)

        btns = QHBoxLayout()
        btn_edit = QPushButton("Исправить перевод")
        btn_edit.clicked.connect(self._edit_selected)

        btn_revert = QPushButton("Откатить к машинному")
        btn_revert.clicked.connect(self._revert_selected)

        btn_del = QPushButton("Удалить строку")
        btn_del.clicked.connect(self._delete_selected)

        btn_open_json = QPushButton("Открыть JSON-файл")
        btn_open_json.clicked.connect(self._open_json)

        btn_close = QPushButton("Закрыть")
        btn_close.clicked.connect(self.close)

        btns.addWidget(btn_edit)
        btns.addWidget(btn_revert)
        btns.addWidget(btn_del)
        btns.addStretch(1)
        btns.addWidget(btn_open_json)
        btns.addWidget(btn_close)
        lay.addLayout(btns)

    def reload_table(self) -> None:
        self._all_rows = self.cache.all_entries()
        self._apply_filter()

    def _apply_filter(self) -> None:
        query = self.ed_search.text().strip().lower()
        only_cust = self.chk_only_custom.isChecked()
        filtered: list[dict[str, Any]] = []
        for row in self._all_rows:
            if only_cust and not row["is_custom"]:
                continue
            if query:
                hay = f"{row['bucket']} {row['original']} {row['machine']} {row['custom']}".lower()
                if query not in hay:
                    continue
            filtered.append(row)

        self._visible_rows = filtered
        self.table.setRowCount(len(filtered))
        for r_i, row in enumerate(filtered):
            it_pair = QTableWidgetItem(row["bucket"])
            it_pair.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(r_i, 0, it_pair)
            self.table.setItem(r_i, 1, QTableWidgetItem(row["original"]))
            self.table.setItem(r_i, 2, QTableWidgetItem(row["machine"]))
            self.table.setItem(r_i, 3, QTableWidgetItem(row["custom"] if row["is_custom"] else "—"))
            st_item = QTableWidgetItem("Правка" if row["is_custom"] else "Машинный")
            st_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if row["is_custom"]:
                st_item.setForeground(QColor("#F59E0B"))
            self.table.setItem(r_i, 4, st_item)

        self.lbl_count.setText(
            f"Показано: {len(filtered)} из {len(self._all_rows)} (правок: {self.cache.custom_count()})"
        )

    def _current_row_data(self) -> Optional[dict[str, Any]]:
        r = self.table.currentRow()
        if 0 <= r < len(self._visible_rows):
            return self._visible_rows[r]
        return None

    def _edit_selected(self) -> None:
        row = self._current_row_data()
        if not row:
            return
        cur_val = row["custom"] if row["is_custom"] else row["machine"]
        new_text, ok = QInputDialog.getText(
            self,
            "Исправить перевод",
            f"Оригинал: {row['original']}\nМашинный: {row['machine']}\n\nТвой вариант перевода:",
            QLineEdit.EchoMode.Normal,
            cur_val,
        )
        if ok and new_text.strip():
            parts = row["bucket"].split("->")
            src = parts[0] if len(parts) == 2 else "auto"
            tgt = parts[1] if len(parts) == 2 else "ru"
            self.cache.set_custom(
                row["original"],
                new_text.strip(),
                src,
                tgt,
                machine_fallback=row["machine"],
                bucket_key=row["bucket"],
            )
            self.entry_updated.emit(row["original"], new_text.strip(), True)
            self.reload_table()

    def _revert_selected(self) -> None:
        row = self._current_row_data()
        if not row or not row["is_custom"]:
            return
        reverted = self.cache.revert_custom(row["bucket"], row["original"])
        if reverted is not None:
            self.entry_updated.emit(row["original"], reverted, False)
            self.reload_table()

    def _delete_selected(self) -> None:
        row = self._current_row_data()
        if not row:
            return
        self.cache.delete_entry(row["bucket"], row["original"])
        self.reload_table()

    def _open_json(self) -> None:
        if not os.path.exists(DICT_CACHE_PATH):
            self.cache.clear()
        try:
            os.startfile(DICT_CACHE_PATH)
        except Exception as exc:
            QMessageBox.information(self, APP_NAME, f"Файл словаря: {DICT_CACHE_PATH}\n({exc})")


# =============================================================================
# 3. ОКНО «О ПРОГРАММЕ / ПОДДЕРЖАТЬ АВТОРА»
# =============================================================================

class SupportAuthorDialog(QDialog):
    def __init__(self, is_dark: bool = True, parent=None):
        super().__init__(parent)
        self.is_dark = is_dark
        self.setWindowTitle(f"О программе / Поддержать автора — {APP_NAME}")
        self.setStyleSheet(DARK_QSS if is_dark else LIGHT_QSS)
        self.resize(580, 540)
        self._value_edits: list[QLineEdit] = []
        self._copy_timers: dict[QPushButton, QTimer] = {}

        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        head = QLabel(
            f"<b>{APP_NAME}</b><br>"
            f"Автор: <b>{AUTHOR_SUPPORT_DATA['author']}</b><br>"
            "Программа полностью бесплатна. Если она экономит тебе время в работе "
            "или обучении, ты можешь поддержать развитие проекта:"
        )
        head.setWordWrap(True)
        lay.addWidget(head)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        in_lay = QVBoxLayout(inner)

        for title, section_key in (
            ("Контакты", "contacts"),
            ("Поддержка (Карта / СБП / ЮMoney / Boosty)", "fiat"),
            ("Криптовалюта", "crypto"),
        ):
            grp = QGroupBox(title)
            gl = QGridLayout(grp)
            for idx, (label, value) in enumerate(AUTHOR_SUPPORT_DATA[section_key]):
                gl.addWidget(QLabel(f"{label}:"), idx, 0)
                ed = QLineEdit(value)
                ed.setReadOnly(True)
                ed.setCursorPosition(0)
                self._value_edits.append(ed)

                btn_cp = QPushButton("Копировать")
                btn_cp.setFixedWidth(110)
                btn_cp.clicked.connect(
                    lambda _ch, v=value, b=btn_cp: self._copy_value(v, b)
                )
                gl.addWidget(ed, idx, 1)
                gl.addWidget(btn_cp, idx, 2)
            in_lay.addWidget(grp)

        in_lay.addStretch(1)
        scroll.setWidget(inner)
        lay.addWidget(scroll, 1)

        btn_close = QPushButton("Закрыть")
        btn_close.clicked.connect(self.close)
        lay.addWidget(btn_close, alignment=Qt.AlignmentFlag.AlignRight)

        # Гарантированный сброс горизонтальной прокрутки всех полей после показа (фикс TON/BTC)
        reset_timer = QTimer(self)
        reset_timer.setSingleShot(True)
        reset_timer.timeout.connect(self._reset_cursors_to_start)
        reset_timer.start(0)

    def _reset_cursors_to_start(self) -> None:
        for ed in self._value_edits:
            ed.home(False)
            ed.setCursorPosition(0)

    def _copy_value(self, value: str, btn: QPushButton) -> None:
        QApplication.clipboard().setText(value)
        btn.setText("✓ Скопировано")
        timer = self._copy_timers.get(btn)
        if timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(lambda b=btn: b.setText("Копировать"))
            self._copy_timers[btn] = timer
        timer.start(1100)


# =============================================================================
# 4. ДИАЛОГ ВЫБОРОЧНОГО ЭКСПОРТА / ИМПОРТА БЭКАПА (.JSON)
# =============================================================================

class BackupDialog(QDialog):
    def __init__(
        self,
        cfg: dict[str, Any],
        cache: DictionaryCache,
        profiles: ProfileManager,
        is_dark: bool = True,
        parent=None,
    ):
        super().__init__(parent)
        self.cfg = copy.deepcopy(cfg)
        self.cache = cache
        self.profiles = profiles
        self.result_cfg: Optional[dict[str, Any]] = None
        self.imported_anything = False
        self._import_path: str = ""

        self.setWindowTitle(f"{APP_NAME} — Экспорт и Импорт резервной копии (.json)")
        self.setStyleSheet(DARK_QSS if is_dark else LIGHT_QSS)
        self.resize(540, 420)

        lay = QVBoxLayout(self)
        tabs = QTabWidget()

        # --- Вкладка Экспорт ---
        tab_exp = QWidget()
        te = QVBoxLayout(tab_exp)
        self.exp_cfg = QCheckBox("Настройки программы, хоткеи и конструктор мини-панели")
        self.exp_cfg.setChecked(True)
        self.exp_dict = QCheckBox(
            f"Постоянный словарь-кэш ({self.cache.count()} фраз, правок: {self.cache.custom_count()})"
        )
        self.exp_dict.setChecked(True)
        self.exp_prof = QCheckBox(
            f"Профили раскладок областей ({len(self.profiles.list_profiles())})"
        )
        self.exp_prof.setChecked(True)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)

        self.exp_api_keys = QCheckBox(
            "Включить API-ключи ИИ (только для переноса на свой второй ПК!)"
        )
        self.exp_api_keys.setChecked(False)
        lbl_sec = QLabel(
            "По умолчанию API-ключи исключаются из бэкапа ради безопасности."
        )
        lbl_sec.setStyleSheet("color: #8B949E; font-size: 11px;")

        btn_export = QPushButton("Сохранить резервную копию в .json...")
        btn_export.setStyleSheet(
            "QPushButton { background: #238636; color: white; border-color: #2EA043; font-weight: bold; padding: 8px; }"
            "QPushButton:hover { background: #2EA043; }"
        )
        btn_export.clicked.connect(self._do_export)

        for w in (self.exp_cfg, self.exp_dict, self.exp_prof, sep, self.exp_api_keys, lbl_sec):
            te.addWidget(w)
        te.addStretch(1)
        te.addWidget(btn_export)
        tabs.addTab(tab_exp, "Экспорт в .json")

        # --- Вкладка Импорт ---
        tab_imp = QWidget()
        ti = QVBoxLayout(tab_imp)

        row_file = QHBoxLayout()
        self.ed_imp_file = QLineEdit()
        self.ed_imp_file.setReadOnly(True)
        self.ed_imp_file.setPlaceholderText("Выбери файл резервной копии .json...")
        btn_browse = QPushButton("Выбрать файл...")
        btn_browse.clicked.connect(self._browse_import)
        row_file.addWidget(self.ed_imp_file, 1)
        row_file.addWidget(btn_browse)
        ti.addLayout(row_file)

        self.lbl_imp_info = QLabel("Файл не выбран.")
        self.lbl_imp_info.setStyleSheet("color: #8B949E; font-size: 11px;")
        ti.addWidget(self.lbl_imp_info)

        self.imp_cfg = QCheckBox("Импортировать настройки и конструктор панели")
        self.imp_cfg.setEnabled(False)
        self.imp_dict = QCheckBox("Импортировать словарь-кэш")
        self.imp_dict.setEnabled(False)

        row_dm = QHBoxLayout()
        row_dm.setContentsMargins(20, 0, 0, 0)
        self.rb_dict_merge = QRadioButton("Объединить (сохранить текущие правки)")
        self.rb_dict_replace = QRadioButton("Заменить полностью")
        self.rb_dict_merge.setChecked(True)
        row_dm.addWidget(self.rb_dict_merge)
        row_dm.addWidget(self.rb_dict_replace)

        self.imp_prof = QCheckBox("Импортировать профили раскладок (объединить)")
        self.imp_prof.setEnabled(False)

        self.btn_import = QPushButton("Выполнить импорт")
        self.btn_import.setEnabled(False)
        self.btn_import.setStyleSheet(
            "QPushButton { background: #1F6FEB; color: white; border-color: #388BFD; font-weight: bold; padding: 8px; }"
            "QPushButton:hover { background: #388BFD; }"
        )
        self.btn_import.clicked.connect(self._do_import)

        ti.addWidget(self.imp_cfg)
        ti.addWidget(self.imp_dict)
        ti.addLayout(row_dm)
        ti.addWidget(self.imp_prof)
        ti.addStretch(1)
        ti.addWidget(self.btn_import)
        tabs.addTab(tab_imp, "Импорт из .json")

        lay.addWidget(tabs, 1)

        btn_close = QPushButton("Закрыть")
        btn_close.clicked.connect(self.accept)
        lay.addWidget(btn_close, alignment=Qt.AlignmentFlag.AlignRight)

    def _do_export(self) -> None:
        if not (self.exp_cfg.isChecked() or self.exp_dict.isChecked() or self.exp_prof.isChecked()):
            QMessageBox.warning(self, APP_NAME, "Выбери хотя бы один раздел для экспорта.")
            return
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Сохранить резервную копию",
            "ScreenTranslator_backup.json",
            "JSON файлы (*.json)",
        )
        if not path:
            return
        try:
            stats = export_backup_json(
                path,
                self.cfg,
                self.cache,
                self.profiles,
                include_config=self.exp_cfg.isChecked(),
                include_dict=self.exp_dict.isChecked(),
                include_profiles=self.exp_prof.isChecked(),
                include_api_keys=self.exp_api_keys.isChecked(),
            )
            QMessageBox.information(
                self,
                APP_NAME,
                f"Бэкап сохранён:\n{path}\n\n"
                f"Настройки: {'да' if stats['config'] else 'нет'}\n"
                f"Словарь: {stats['dictionary']} записей\n"
                f"Профили: {stats['profiles']} шт.",
            )
        except Exception as exc:
            QMessageBox.critical(self, APP_NAME, f"Ошибка экспорта: {exc}")

    def _browse_import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Выбрать файл резервной копии", "", "JSON файлы (*.json)"
        )
        if not path:
            return
        try:
            info = inspect_backup_json(path)
            self._import_path = path
            self.ed_imp_file.setText(path)
            self.lbl_imp_info.setText(
                f"Версия бэкапа: {info['version']} • "
                f"Настройки: {'есть' if info['has_config'] else 'нет'} • "
                f"Словарь: {info['dict_count']} • Профили: {info['profiles_count']}"
            )
            self.imp_cfg.setEnabled(info["has_config"])
            self.imp_cfg.setChecked(info["has_config"])
            self.imp_dict.setEnabled(info["has_dictionary"])
            self.imp_dict.setChecked(info["has_dictionary"])
            self.imp_prof.setEnabled(info["has_profiles"])
            self.imp_prof.setChecked(info["has_profiles"])
            self.btn_import.setEnabled(
                info["has_config"] or info["has_dictionary"] or info["has_profiles"]
            )
        except Exception as exc:
            QMessageBox.warning(self, APP_NAME, f"Не удалось прочитать файл:\n{exc}")

    def _do_import(self) -> None:
        if not self._import_path:
            return
        try:
            new_cfg, stats = import_backup_json(
                self._import_path,
                self.cfg,
                self.cache,
                self.profiles,
                import_config=self.imp_cfg.isChecked(),
                import_dict=self.imp_dict.isChecked(),
                dict_merge=self.rb_dict_merge.isChecked(),
                import_profiles=self.imp_prof.isChecked(),
                profiles_merge=True,
                preserve_existing_api_keys=True,
            )
            self.result_cfg = new_cfg
            self.imported_anything = True
            QMessageBox.information(
                self,
                APP_NAME,
                f"Импорт выполнен успешно!\n\n"
                f"Настройки обновлены: {'да' if stats['config'] else 'нет'}\n"
                f"Записей словаря импортировано: {stats['dictionary']}\n"
                f"Профилей импортировано: {stats['profiles']}",
            )
            self.accept()
        except Exception as exc:
            QMessageBox.critical(self, APP_NAME, f"Ошибка импорта: {exc}")


# =============================================================================
# 5. ДИАЛОГ ДОБАВЛЕНИЯ / РЕДАКТИРОВАНИЯ ИИ-КЛЮЧА
# =============================================================================

class AIKeyEditDialog(QDialog):
    def __init__(
        self,
        existing: Optional[dict[str, Any]] = None,
        is_dark: bool = True,
        parent=None,
    ):
        super().__init__(parent)
        self.is_dark = is_dark
        self.setWindowTitle("Редактировать ИИ-ключ" if existing else "Добавить ИИ-ключ в каскад")
        self.setStyleSheet(DARK_QSS if is_dark else LIGHT_QSS)
        self.resize(540, 390)
        self._existing = copy.deepcopy(existing) if existing else None

        lay = QVBoxLayout(self)
        form = QGridLayout()

        self.cmb_provider = QComboBox()
        for p in AI_PROVIDERS:
            badge = f"[{p['tier']}]"
            self.cmb_provider.addItem(f"{p['name']} — {badge}", p["id"])
        self.cmb_provider.currentIndexChanged.connect(self._on_provider_changed)

        self.ed_name = QLineEdit()
        self.ed_key = QLineEdit()
        self.ed_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_key.setPlaceholderText("Вставь API-ключ (для Ollama можно оставить пустым)")
        self.btn_show_key = QPushButton("Показать")
        self.btn_show_key.setCheckable(True)
        self.btn_show_key.toggled.connect(
            lambda ch: self.ed_key.setEchoMode(
                QLineEdit.EchoMode.Normal if ch else QLineEdit.EchoMode.Password
            )
        )

        self.ed_model = QLineEdit()
        self.ed_url = QLineEdit()
        self.chk_enabled = QCheckBox("Ключ активен в каскаде")
        self.chk_enabled.setChecked(True)

        form.addWidget(QLabel("Сервис (пресет):"), 0, 0)
        form.addWidget(self.cmb_provider, 0, 1, 1, 2)
        form.addWidget(QLabel("Название в списке:"), 1, 0)
        form.addWidget(self.ed_name, 1, 1, 1, 2)
        form.addWidget(QLabel("API-ключ:"), 2, 0)
        form.addWidget(self.ed_key, 2, 1)
        form.addWidget(self.btn_show_key, 2, 2)
        form.addWidget(QLabel("Модель:"), 3, 0)
        form.addWidget(self.ed_model, 3, 1, 1, 2)
        form.addWidget(QLabel("URL эндпоинта:"), 4, 0)
        form.addWidget(self.ed_url, 4, 1, 1, 2)
        form.addWidget(self.chk_enabled, 5, 1, 1, 2)
        lay.addLayout(form)

        grp_guide = QGroupBox("Инструкция в 3 шага")
        gg = QVBoxLayout(grp_guide)
        self.lbl_guide = QLabel()
        self.lbl_guide.setWordWrap(True)
        self.btn_open_site = QPushButton("Где взять бесплатный ключ? (открыть сайт)")
        self.btn_open_site.clicked.connect(self._open_provider_site)
        gg.addWidget(self.lbl_guide)
        gg.addWidget(self.btn_open_site)
        lay.addWidget(grp_guide)

        btns = QHBoxLayout()
        btns.addStretch(1)
        btn_ok = QPushButton("Сохранить")
        btn_ok.setStyleSheet(
            "QPushButton { background: #1F6FEB; color: white; border-color: #388BFD; font-weight: bold; }"
        )
        btn_ok.clicked.connect(self.accept)
        btn_cancel = QPushButton("Отмена")
        btn_cancel.clicked.connect(self.reject)
        btns.addWidget(btn_ok)
        btns.addWidget(btn_cancel)
        lay.addLayout(btns)

        if self._existing:
            idx = self.cmb_provider.findData(self._existing.get("provider", "gemini"))
            if idx >= 0:
                self.cmb_provider.setCurrentIndex(idx)
            self._update_guide_only()
            self.ed_name.setText(str(self._existing.get("name", "")))
            self.ed_key.setText(str(self._existing.get("api_key", "")))
            self.ed_model.setText(str(self._existing.get("model", "")))
            self.ed_url.setText(str(self._existing.get("base_url", "")))
            self.chk_enabled.setChecked(bool(self._existing.get("enabled", True)))
        else:
            self._on_provider_changed()

        self.ed_key.setCursorPosition(0)
        self.ed_url.setCursorPosition(0)

    def _current_preset(self) -> dict[str, Any]:
        pid = str(self.cmb_provider.currentData())
        return AI_PROVIDERS_MAP.get(pid, AI_PROVIDERS_MAP["custom"])

    def _update_guide_only(self) -> None:
        p = self._current_preset()
        self.lbl_guide.setText(p["guide"])
        self.btn_open_site.setVisible(bool(p.get("key_url")))

    def _on_provider_changed(self) -> None:
        p = self._current_preset()
        self.ed_name.setText(p["name"])
        self.ed_model.setText(p["default_model"])
        self.ed_url.setText(p["base_url"])
        self.ed_url.setCursorPosition(0)
        self._update_guide_only()

    def _open_provider_site(self) -> None:
        url = self._current_preset().get("key_url", "")
        if url:
            webbrowser.open(url)

    def get_key_data(self) -> dict[str, Any]:
        p = self._current_preset()
        kid = (
            str(self._existing["id"])
            if self._existing and self._existing.get("id")
            else f"ai_{int(time.time() * 1000)}"
        )
        return {
            "id": kid,
            "provider": p["id"],
            "name": self.ed_name.text().strip() or p["name"],
            "api_key": self.ed_key.text().strip(),
            "model": self.ed_model.text().strip() or p["default_model"],
            "base_url": self.ed_url.text().strip() or p["base_url"],
            "api_type": p["api_type"],
            "enabled": self.chk_enabled.isChecked(),
        }


# =============================================================================
# 6. ДИАЛОГ ПРИВЯЗКИ ПРОФИЛЯ К .EXE (ВЫБОР ИЗ АКТИВНЫХ ОКОН В 1 КЛИК)
# =============================================================================

class ProfileExeBindDialog(QDialog):
    """Выбор процесса программы из выпадающего списка открытых окон или ручной ввод."""

    def __init__(
        self,
        profile_name: str,
        current_exe: str = "",
        is_dark: bool = True,
        parent=None,
    ):
        super().__init__(parent)
        self.is_dark = is_dark
        self.setWindowTitle(f"Привязка профиля «{profile_name}» к программе (.exe)")
        self.setStyleSheet(DARK_QSS if is_dark else LIGHT_QSS)
        self.resize(480, 200)

        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        lbl = QLabel(
            "Выбери открытую программу из списка или введи имя процесса вручную "
            "(например, <b>3dsmax.exe</b>):"
        )
        lbl.setWordWrap(True)
        lay.addWidget(lbl)

        row_cmb = QHBoxLayout()
        self.cmb_apps = QComboBox()
        self.cmb_apps.currentIndexChanged.connect(self._on_app_picked)

        icon_col = "#FFFFFF" if is_dark else "#1F2328"
        self.btn_refresh = QPushButton()
        self.btn_refresh.setFixedSize(30, 28)
        self.btn_refresh.setIcon(make_vector_icon("refresh", icon_col, 15))
        self.btn_refresh.setIconSize(QSize(15, 15))
        self.btn_refresh.setToolTip("Обновить список открытых программ")
        self.btn_refresh.clicked.connect(self._reload_apps)

        row_cmb.addWidget(self.cmb_apps, 1)
        row_cmb.addWidget(self.btn_refresh)
        lay.addLayout(row_cmb)

        row_ed = QHBoxLayout()
        row_ed.addWidget(QLabel("Имя .exe:"))
        self.ed_exe = QLineEdit(current_exe.strip())
        self.ed_exe.setPlaceholderText("Пусто — отвязать профиль от программы")
        row_ed.addWidget(self.ed_exe, 1)

        btn_clear = QPushButton("Отвязать")
        btn_clear.clicked.connect(lambda: self.ed_exe.setText(""))
        row_ed.addWidget(btn_clear)
        lay.addLayout(row_ed)

        btns = QHBoxLayout()
        btns.addStretch(1)
        btn_ok = QPushButton("Сохранить")
        btn_ok.setStyleSheet(
            "QPushButton { background: #1F6FEB; color: white; border-color: #388BFD; font-weight: bold; }"
        )
        btn_ok.clicked.connect(self.accept)
        btn_cancel = QPushButton("Отмена")
        btn_cancel.clicked.connect(self.reject)
        btns.addWidget(btn_ok)
        btns.addWidget(btn_cancel)
        lay.addLayout(btns)

        self._reload_apps()

    def _reload_apps(self) -> None:
        self.cmb_apps.blockSignals(True)
        self.cmb_apps.clear()
        self.cmb_apps.addItem("— Выбрать из открытых окон —", "")
        apps = WinAPI.list_visible_app_exes()
        cur_low = self.ed_exe.text().strip().lower()
        select_idx = 0
        for idx, (exe, title) in enumerate(apps, start=1):
            self.cmb_apps.addItem(f"{exe}  —  {title}", exe)
            if cur_low and exe.lower() == cur_low:
                select_idx = idx
        self.cmb_apps.setCurrentIndex(select_idx)
        self.cmb_apps.blockSignals(False)

    def _on_app_picked(self, idx: int) -> None:
        exe = str(self.cmb_apps.itemData(idx) or "").strip()
        if exe:
            self.ed_exe.setText(exe)

    def selected_exe(self) -> str:
        return self.ed_exe.text().strip()