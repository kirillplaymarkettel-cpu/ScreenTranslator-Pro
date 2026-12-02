import re
from typing import Any, Callable, Optional

import numpy as np
from PyQt6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QRegion,
)
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from core_config import (
    DEFAULT_CONFIG,
    DEFAULT_TOOLBAR_LAYOUT,
    TOOLBAR_ROW_BREAK,
    clamp_interval,
    format_interval,
    step_interval,
)
from ocr_translator import (
    TranslatedBlock,
    TranslateWorker,
    WordItem,
    capture_virtual_pixmap,
    get_virtual_geometry,
    make_blurred_pixmap,
)
from ui_theme import MINI_BAR_QSS, draw_vector_glyph, get_menu_qss, make_vector_icon
from win_api import WinAPI


def _screen_rect_for_point(pt: QPoint) -> QRect:
    """Возвращает границы монитора, на котором находится точка (защита от обрезки на стыках экранов)."""
    scr = QGuiApplication.screenAt(pt) or QGuiApplication.primaryScreen()
    return scr.availableGeometry() if scr is not None else get_virtual_geometry()


# =============================================================================
# ВЫБОР ОБЛАСТИ С ОПЦИЕЙ «СТОП-КАДР»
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
        self._frozen_bg: Optional[QPixmap] = None
        self._freeze_mode = False

    def start(self, freeze_frame: bool = False) -> None:
        self._virtual_geo = get_virtual_geometry()
        self._freeze_mode = bool(freeze_frame)
        self._frozen_bg = (
            capture_virtual_pixmap(self._virtual_geo) if self._freeze_mode else None
        )
        self.setGeometry(self._virtual_geo)
        self._origin = None
        self._current = None
        self.show()
        self.raise_()
        self.activateWindow()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self._frozen_bg = None
            self.hide()
            self.cancelled.emit()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._origin = event.pos()
            self._current = event.pos()
            self.update()
        elif event.button() == Qt.MouseButton.RightButton:
            self._frozen_bg = None
            self.hide()
            self.cancelled.emit()

    def mouseMoveEvent(self, event) -> None:
        if self._origin is not None:
            self._current = event.pos()
            self.update()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._origin is not None:
            local_rect = QRect(self._origin, event.pos()).normalized()
            self._frozen_bg = None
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

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        if self._frozen_bg is not None:
            painter.drawPixmap(self.rect(), self._frozen_bg)

        painter.fillRect(self.rect(), QColor(0, 0, 0, 95))

        prim = QGuiApplication.primaryScreen().geometry()
        hint_w = 500 if self._freeze_mode else 440
        hint_x = prim.x() - self._virtual_geo.x() + prim.width() // 2 - hint_w // 2
        hint_y = prim.y() - self._virtual_geo.y() + 28
        hint_rect = QRect(hint_x, hint_y, hint_w, 34)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(QColor(20, 24, 32, 235))
        painter.setPen(QPen(QColor(0, 180, 255, 225), 1.5))
        painter.drawRoundedRect(hint_rect, 8, 8)
        painter.setPen(QColor(255, 255, 255))
        painter.setFont(QFont("Segoe UI", 10, QFont.Weight.DemiBold))
        hint_text = (
            "СТОП-КАДР: выделите область (меню зафиксировано)  •  Esc / ПКМ — отмена"
            if self._freeze_mode
            else "Выделите область для перевода  •  Esc / ПКМ — отмена"
        )
        painter.drawText(hint_rect, Qt.AlignmentFlag.AlignCenter, hint_text)

        if self._origin is not None and self._current is not None:
            sel = QRect(self._origin, self._current).normalized()
            if self._frozen_bg is not None:
                painter.drawPixmap(sel, self._frozen_bg, sel)
            else:
                painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
                painter.fillRect(sel, Qt.GlobalColor.transparent)
                painter.setCompositionMode(
                    QPainter.CompositionMode.CompositionMode_SourceOver
                )
            painter.setPen(QPen(QColor(0, 195, 255), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(sel)

            size_txt = f"{sel.width()} × {sel.height()}"
            lbl_rect = QRect(sel.left(), max(4, sel.top() - 24), 108, 20)
            painter.fillRect(lbl_rect, QColor(0, 130, 215, 230))
            painter.setPen(QColor(255, 255, 255))
            painter.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
            painter.drawText(lbl_rect, Qt.AlignmentFlag.AlignCenter, size_txt)


# =============================================================================
# КОНТРАСТНАЯ КНОПКА КОПИРОВАНИЯ ВЫДЕЛЕННЫХ СЛОВ
# =============================================================================

class CopyPopupBar(QWidget):
    """Контрастная кнопка Копировать (N) с привязкой к границам текущего монитора."""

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
        self.btn_copy.setFixedHeight(26)
        self.btn_copy.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_copy.clicked.connect(self.copy_clicked.emit)

        self.btn_clear = QPushButton()
        self.btn_clear.setFixedSize(26, 26)
        self.btn_clear.setIcon(make_vector_icon("close", "#111111", 13))
        self.btn_clear.setIconSize(QSize(13, 13))
        self.btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clear.setToolTip("Снять выделение")
        self.btn_clear.clicked.connect(self.clear_clicked.emit)

        layout.addWidget(self.btn_copy)
        layout.addWidget(self.btn_clear)
        self._last_count = 0
        self._apply_default_style()

        self._flash_timer = QTimer(self)
        self._flash_timer.setSingleShot(True)
        self._flash_timer.timeout.connect(self._restore_after_flash)

    def _apply_default_style(self) -> None:
        self.btn_copy.setStyleSheet(
            "QPushButton { background: #FFFFFF; color: #111111; border: 2px solid #0078D7; "
            "border-radius: 6px; padding: 2px 10px; font-weight: 800; font-size: 12px; }"
            "QPushButton:hover { background: #EBF5FF; border-color: #005A9E; }"
        )
        self.btn_clear.setStyleSheet(
            "QPushButton { background: #FFFFFF; color: #222222; border: 2px solid #444444; "
            "border-radius: 6px; padding: 0px; }"
            "QPushButton:hover { background: #D92D20; border-color: #D92D20; }"
        )
        self.btn_clear.setIcon(make_vector_icon("close", "#111111", 13))

    def _restore_after_flash(self) -> None:
        self._apply_default_style()
        if self._last_count > 0:
            self.btn_copy.setText(f"Копировать ({self._last_count})")
            self.adjustSize()

    def update_count(self, count: int) -> None:
        self._last_count = count
        if not self._flash_timer.isActive():
            self.btn_copy.setText(f"Копировать ({count})")
        self.adjustSize()

    def flash_copied(self) -> None:
        self.btn_copy.setText("✓ Скопировано!")
        self.btn_copy.setStyleSheet(
            "QPushButton { background: #16A34A; color: #FFFFFF; border: 2px solid #FFFFFF; "
            "border-radius: 6px; padding: 2px 10px; font-weight: 800; font-size: 12px; }"
        )
        self.adjustSize()
        self._flash_timer.start(950)


# =============================================================================
# СПЕЦИАЛИЗИРОВАННЫЕ КНОПКИ МИНИ-ПАНЕЛИ
# =============================================================================

class EyeToggleButton(QPushButton):
    hold_started = pyqtSignal()
    hold_ended = pyqtSignal()
    toggle_clicked = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setFixedSize(26, 22)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(
            "До / После:\n"
            "• Зажать ЛКМ — временно скрыть перевод (отпустить — вернуть)\n"
            "• Клик ПКМ — скрыть / показать с фиксацией"
        )
        self._holding = False
        self._toggled_off = False
        self._refresh_visual()

    def set_toggled_state(self, is_hidden: bool) -> None:
        self._toggled_off = bool(is_hidden)
        self._refresh_visual()

    def _refresh_visual(self) -> None:
        active_off = self._toggled_off or self._holding
        icon_name = "eye_off" if active_off else "eye"
        self.setIcon(make_vector_icon(icon_name, "#FFFFFF", 15))
        self.setIconSize(QSize(15, 15))
        if active_off:
            self.setStyleSheet(
                "QPushButton { background: #D97706; color: #FFFFFF; border: 1px solid #FBBF24; "
                "border-radius: 4px; padding: 0px; }"
            )
        else:
            self.setStyleSheet("")

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._holding = True
            self._refresh_visual()
            self.hold_started.emit()
            event.accept()
        elif event.button() == Qt.MouseButton.RightButton:
            self.toggle_clicked.emit()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._holding:
            self._holding = False
            self._refresh_visual()
            self.hold_ended.emit()
            event.accept()
        else:
            super().mouseReleaseEvent(event)


class FreezeToggleButton(QPushButton):
    right_clicked = pyqtSignal(QPoint)

    def __init__(self):
        super().__init__()
        self.setCheckable(True)
        self.setFixedSize(26, 22)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setIcon(make_vector_icon("freeze", "#FFFFFF", 15))
        self.setIconSize(QSize(15, 15))
        self.setToolTip(
            "Заморозка / Стикер-заметка:\n"
            "• ЛКМ — заморозить / разморозить область\n"
            "• ПКМ — быстрый выбор стиля фона (4 режима)"
        )

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.RightButton:
            self.right_clicked.emit(event.globalPosition().toPoint())
            event.accept()
            return
        super().mousePressEvent(event)


class AIStatusButton(QPushButton):
    def __init__(self):
        super().__init__()
        self.setCheckable(True)
        self.setFixedSize(30, 22)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._dot_state = "off"

    def set_ai_status(self, state: str, tooltip: str, checked: bool) -> None:
        self._dot_state = state
        self.setToolTip(tooltip)
        self.blockSignals(True)
        self.setChecked(checked)
        self.blockSignals(False)
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        draw_vector_glyph(painter, QRectF(2, 2, 20, 18), "ai", "#FFFFFF")

        dot_colors = {
            "green": QColor("#22C55E"),
            "yellow": QColor("#FACC15"),
            "red": QColor("#EF4444"),
            "off": QColor("#6E7681"),
        }
        col = dot_colors.get(self._dot_state, QColor("#6E7681"))
        painter.setPen(QPen(QColor("#11161F"), 1.0))
        painter.setBrush(col)
        painter.drawEllipse(QRectF(self.width() - 8.5, 2.5, 6.0, 6.0))


# =============================================================================
# ФОНОВАЯ ПОДЛОЖКА ЗАМОРОЖЕННОЙ ОБЛАСТИ (УПРАВЛЯЕМОЕ МАТОВОЕ СТЕКЛО PILLOW)
# =============================================================================

class FrozenBackdropOverlay(QWidget):
    """Фон стикера: прозрачный, однотонный, управляемое матовое стекло (Pillow Blur) или снимок."""

    backdrop_dragging = pyqtSignal(QPoint)
    backdrop_dragged = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)

        self._style = "acrylic"
        self._solid_color = QColor("#181C24")
        self._solid_opacity = 55
        self._blur_radius = 6
        self._click_through = False
        self._snapshot: Optional[QPixmap] = None
        self._snapshot_anchor = QPoint()
        self._blurred_under: Optional[QPixmap] = None
        self._region_rect = QRect()
        self._is_dragging = False
        self._is_fast_moving = False
        self._drag_last_global = QPoint()

    def configure(
        self,
        region_rect: QRect,
        style: str,
        solid_color: str,
        solid_opacity: int,
        blur_radius: int,
        click_through: bool,
        snapshot: Optional[QPixmap],
        snapshot_anchor: QPoint,
        blurred_under: Optional[QPixmap] = None,
        is_moving_fast: bool = False,
    ) -> None:
        self._region_rect = QRect(region_rect)
        self._style = style
        self._solid_color = QColor(solid_color)
        self._solid_opacity = max(0, min(100, int(solid_opacity)))
        self._blur_radius = max(0, min(25, int(blur_radius)))
        self._click_through = bool(click_through)
        self._snapshot = snapshot
        self._snapshot_anchor = QPoint(snapshot_anchor)
        self._blurred_under = blurred_under
        self._is_fast_moving = bool(is_moving_fast)

        if self._style == "transparent":
            self.hide()
            return

        self.setGeometry(self._region_rect)
        if not self.isVisible():
            self.show()

        hwnd = int(self.winId())
        WinAPI.set_click_through(hwnd, self._click_through)
        WinAPI.set_exclude_from_capture(hwnd, False)
        self.setCursor(
            Qt.CursorShape.ArrowCursor if self._click_through else Qt.CursorShape.SizeAllCursor
        )
        self.update()

    def mousePressEvent(self, event) -> None:
        if self._click_through:
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self._is_dragging = True
            self._drag_last_global = event.globalPosition().toPoint()
            self.update()
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._is_dragging:
            cur = event.globalPosition().toPoint()
            delta = cur - self._drag_last_global
            self._drag_last_global = cur
            self.backdrop_dragging.emit(delta)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._is_dragging:
            self._is_dragging = False
            self.backdrop_dragged.emit()
            event.accept()

    def paintEvent(self, _event) -> None:
        if self._style == "transparent":
            return
        painter = QPainter(self)
        if self._style == "snapshot" and self._snapshot is not None:
            offset_x = self._snapshot_anchor.x() - self._region_rect.x()
            offset_y = self._snapshot_anchor.y() - self._region_rect.y()
            painter.setClipRect(self.rect())
            painter.drawPixmap(offset_x, offset_y, self._snapshot)
        elif self._style == "acrylic":
            # Управляемое матовое стекло: при быстром перетаскивании — лёгкий тон; в покое — Pillow Blur + тон
            if not self._is_dragging and not self._is_fast_moving and self._blurred_under is not None:
                painter.drawPixmap(self.rect(), self._blurred_under)
                col = QColor(self._solid_color)
                col.setAlpha(int(self._solid_opacity * 2.55))
                painter.fillRect(self.rect(), col)
            else:
                col = QColor(self._solid_color)
                col.setAlpha(max(95, int(self._solid_opacity * 2.2)))
                painter.fillRect(self.rect(), col)
        elif self._style == "solid":
            col = QColor(self._solid_color)
            col.setAlpha(int(self._solid_opacity * 2.55))
            painter.fillRect(self.rect(), col)


# =============================================================================
# ПОЛАЯ РАМКА ОБЛАСТИ (РЕСАЙЗ, КАДРИРОВАНИЕ, 180 МС НАВЕДЕНИЕ НА ВЕРХНЮЮ ГРАНЬ)
# =============================================================================

class RegionFrameOverlay(QWidget):
    region_resizing = pyqtSignal(QRect)
    region_resized = pyqtSignal(QRect)
    top_edge_hovered = pyqtSignal(bool)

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
        self._show_countdown = False
        self._is_frozen = False
        self._is_pinned_win = False
        self._border_color = QColor("#00B4FF")
        self._border_opacity = 75

        self._drag_edges = ""
        self._drag_start_pos = QPoint()
        self._drag_start_region = QRect()

        self._hover_timer = QTimer(self)
        self._hover_timer.setSingleShot(True)
        self._hover_timer.setInterval(180)
        self._hover_timer.timeout.connect(self._on_top_hover_confirmed)
        self._top_hovered = False

    def configure(
        self,
        region: QRect,
        border_color: str,
        border_opacity: int,
        show_progress_global: bool,
        show_countdown: bool,
        is_frozen: bool = False,
        is_pinned_win: bool = False,
    ) -> None:
        self._region = QRect(region)
        self._border_color = QColor(border_color)
        self._border_opacity = max(10, min(100, int(border_opacity)))
        self._show_progress = bool(show_progress_global)
        self._show_countdown = bool(show_countdown) and self._show_progress
        self._is_frozen = bool(is_frozen)
        self._is_pinned_win = bool(is_pinned_win)

        outer = self._region.adjusted(
            -self.BORDER_PAD, -self.TOP_PAD, self.BORDER_PAD, self.BORDER_PAD
        )
        self.setGeometry(outer)

        full_reg = QRegion(self.rect())
        hole = QRegion(
            self.BORDER_PAD, self.TOP_PAD, self._region.width(), self._region.height()
        )
        self.setMask(full_reg.subtracted(hole))
        self.update()

    def set_progress(self, value: float) -> None:
        self._progress = max(0.0, min(1.0, value))
        if self._show_progress:
            self.update()

    def set_loading(self, loading: bool, phase: float = 0.0) -> None:
        self._is_loading = bool(loading)
        self._loading_phase = phase
        if self._show_progress:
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

    def _on_top_hover_confirmed(self) -> None:
        self._top_hovered = True
        self.top_edge_hovered.emit(True)

    def leaveEvent(self, event) -> None:
        self._hover_timer.stop()
        if self._top_hovered:
            self._top_hovered = False
            self.top_edge_hovered.emit(False)
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            edges = self._hit_edges(event.pos())
            if edges:
                self._hover_timer.stop()
                self._drag_edges = edges
                self._drag_start_pos = event.globalPosition().toPoint()
                self._drag_start_region = QRect(self._region)
                event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._drag_edges:
            delta = event.globalPosition().toPoint() - self._drag_start_pos
            r = QRect(self._drag_start_region)
            min_w, min_h = 60, 28
            if "L" in self._drag_edges:
                r.setLeft(min(r.right() - min_w, r.left() + delta.x()))
            if "R" in self._drag_edges:
                r.setRight(max(r.left() + min_w, r.right() + delta.x()))
            if "T" in self._drag_edges:
                r.setTop(min(r.bottom() - min_h, r.top() + delta.y()))
            if "B" in self._drag_edges:
                r.setBottom(max(r.top() + min_h, r.bottom() + delta.y()))
            self.configure(
                r,
                self._border_color.name(),
                self._border_opacity,
                self._show_progress,
                self._show_countdown,
                self._is_frozen,
                self._is_pinned_win,
            )
            self.region_resizing.emit(r)
            event.accept()
        else:
            pos = event.pos()
            edges = self._hit_edges(pos)
            self.setCursor(self._cursor_for_edges(edges))
            if pos.y() <= self.TOP_PAD + 3:
                if not self._top_hovered and not self._hover_timer.isActive():
                    self._hover_timer.start()
            else:
                self._hover_timer.stop()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._drag_edges:
            self._drag_edges = ""
            self.region_resized.emit(QRect(self._region))
            event.accept()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        alpha = int(self._border_opacity * 2.55)
        base_col = QColor("#7DD3FC") if self._is_frozen else QColor(self._border_color)
        col = QColor(base_col)
        col.setAlpha(alpha)

        pen_style = Qt.PenStyle.DashLine if self._is_frozen else Qt.PenStyle.SolidLine
        painter.setPen(QPen(col, 2, pen_style))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        frame_rect = QRect(
            self.BORDER_PAD - 2,
            self.TOP_PAD - 2,
            self._region.width() + 3,
            self._region.height() + 3,
        )
        painter.drawRect(frame_rect)

        corner_col = QColor("#22C55E") if self._is_pinned_win else QColor(base_col)
        corner_col.setAlpha(min(255, alpha + 55))
        painter.fillRect(QRect(frame_rect.left() - 2, frame_rect.top() - 2, 6, 6), corner_col)
        painter.fillRect(QRect(frame_rect.right() - 3, frame_rect.top() - 2, 6, 6), corner_col)
        painter.fillRect(QRect(frame_rect.left() - 2, frame_rect.bottom() - 3, 6, 6), corner_col)
        painter.fillRect(QRect(frame_rect.right() - 3, frame_rect.bottom() - 3, 6, 6), corner_col)

        if not self._show_progress:
            return

        bar_x = self.BORDER_PAD - 2
        bar_total_w = self._region.width() + 4
        if self._is_loading:
            painter.fillRect(QRect(bar_x, 1, bar_total_w, 5), QColor(20, 24, 32, 190))
            seg_w = max(28, int(bar_total_w * 0.30))
            pos = int((bar_total_w + seg_w) * (self._loading_phase % 1.0)) - seg_w
            draw_l = max(bar_x, bar_x + pos)
            draw_r = min(bar_x + bar_total_w, bar_x + pos + seg_w)
            if draw_r > draw_l:
                painter.fillRect(QRect(draw_l, 1, draw_r - draw_l, 5), QColor("#38BDF8"))
        elif self._show_countdown:
            bg_bar = QColor(20, 20, 25, int(alpha * 0.65))
            painter.fillRect(QRect(bar_x, 1, bar_total_w, 4), bg_bar)
            bar_w = max(0, int(bar_total_w * self._progress))
            if bar_w > 0:
                prog_col = QColor(base_col)
                prog_col.setAlpha(min(255, alpha + 45))
                painter.fillRect(QRect(bar_x, 1, bar_w, 4), prog_col)


# =============================================================================
# НАСТРАИВАЕМАЯ 1/2-РЯДНАЯ МИНИ-ПАНЕЛЬ v3.3 (С КНОПКАМИ ШРИФТА A− / A+)
# =============================================================================

class RegionControlBar(QWidget):
    auto_toggled = pyqtSignal(bool)
    interval_changed = pyqtSignal(float)
    compact_toggled = pyqtSignal(bool)
    font_step_requested = pyqtSignal(int)     # -1 или +1
    eye_hold_started = pyqtSignal()
    eye_hold_ended = pyqtSignal()
    eye_toggle_clicked = pyqtSignal()
    freeze_toggled = pyqtSignal(bool)
    freeze_style_selected = pyqtSignal(str)
    pin_win_toggled = pyqtSignal(bool)
    screenshot_clicked = pyqtSignal()
    copy_all_clicked = pyqtSignal()
    ai_toggled = pyqtSignal(bool)
    refresh_now = pyqtSignal()
    add_region_clicked = pyqtSignal()
    close_clicked = pyqtSignal()
    region_moving = pyqtSignal(QPoint)
    region_moved = pyqtSignal()
    context_menu_requested = pyqtSignal(QPoint)
    hover_state_changed = pyqtSignal(bool)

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
        self._interval = 3.0
        self._is_loading = False
        self._layout_sig: tuple[int, tuple[str, ...]] = (2, ())

        self.container = QFrame(self)
        self.container.setObjectName("barFrame")
        self.container.setStyleSheet(MINI_BAR_QSS)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.container)

        self._rows_layout = QVBoxLayout(self.container)
        self._rows_layout.setContentsMargins(5, 4, 5, 4)
        self._rows_layout.setSpacing(3)

        self._row1_widget = QWidget(self.container)
        self._row1_lay = QHBoxLayout(self._row1_widget)
        self._row1_lay.setContentsMargins(0, 0, 0, 0)
        self._row1_lay.setSpacing(3)

        self._row2_widget = QWidget(self.container)
        self._row2_lay = QHBoxLayout(self._row2_widget)
        self._row2_lay.setContentsMargins(0, 0, 0, 0)
        self._row2_lay.setSpacing(3)

        self._rows_layout.addWidget(self._row1_widget)
        self._rows_layout.addWidget(self._row2_widget)

        self._create_widgets()
        self._flash_shot_timer = QTimer(self)
        self._flash_shot_timer.setSingleShot(True)
        self._flash_shot_timer.timeout.connect(self._reset_shot_btn)

        self._flash_copy_timer = QTimer(self)
        self._flash_copy_timer.setSingleShot(True)
        self._flash_copy_timer.timeout.connect(self._reset_copy_btn)

        self.rebuild_layout(2, DEFAULT_TOOLBAR_LAYOUT)

    def _create_widgets(self) -> None:
        self.grip = QLabel()
        self.grip.setFixedSize(16, 22)
        self.grip.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.grip.setCursor(Qt.CursorShape.SizeAllCursor)
        self.grip.setToolTip("Перетащить область перевода (ПКМ — меню параметров)")
        self._set_grip_busy(False)

        # Группа «Авто + интервал»
        self.auto_group = QWidget(self.container)
        ag_lay = QHBoxLayout(self.auto_group)
        ag_lay.setContentsMargins(0, 0, 0, 0)
        ag_lay.setSpacing(2)

        self.chk_auto = QCheckBox("Авто")
        self.chk_auto.setFixedHeight(22)
        self.chk_auto.setProperty("forceDarkIndicator", True)
        self.chk_auto.setCursor(Qt.CursorShape.PointingHandCursor)
        self.chk_auto.toggled.connect(self.auto_toggled.emit)

        self.btn_minus = QPushButton()
        self.btn_minus.setFixedSize(20, 22)
        self.btn_minus.setIcon(make_vector_icon("minus", "#FFFFFF", 12))
        self.btn_minus.setIconSize(QSize(12, 12))
        self.btn_minus.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_minus.clicked.connect(lambda: self._step(-1))

        self.lbl_sec = QLabel("3с")
        self.lbl_sec.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_sec.setFixedSize(38, 22)

        self.btn_plus = QPushButton()
        self.btn_plus.setFixedSize(20, 22)
        self.btn_plus.setIcon(make_vector_icon("plus", "#FFFFFF", 12))
        self.btn_plus.setIconSize(QSize(12, 12))
        self.btn_plus.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_plus.clicked.connect(lambda: self._step(1))

        for w in (self.chk_auto, self.btn_minus, self.lbl_sec, self.btn_plus):
            ag_lay.addWidget(w)

        # Кнопка Aa
        self.btn_compact = QPushButton()
        self.btn_compact.setCheckable(True)
        self.btn_compact.setFixedSize(26, 22)
        self.btn_compact.setIcon(make_vector_icon("compact", "#FFFFFF", 15))
        self.btn_compact.setIconSize(QSize(15, 15))
        self.btn_compact.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_compact.setToolTip(
            "Компактный шрифт Aa (свой независимый размер + автоподгон не ниже минимума)"
        )
        self.btn_compact.toggled.connect(self.compact_toggled.emit)

        # Группа быстрого изменения шрифта A− / A+
        self.font_step_group = QWidget(self.container)
        fs_lay = QHBoxLayout(self.font_step_group)
        fs_lay.setContentsMargins(0, 0, 0, 0)
        fs_lay.setSpacing(2)

        self.btn_font_minus = QPushButton()
        self.btn_font_minus.setFixedSize(24, 22)
        self.btn_font_minus.setIcon(make_vector_icon("font_minus", "#FFFFFF", 15))
        self.btn_font_minus.setIconSize(QSize(15, 15))
        self.btn_font_minus.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_font_minus.setToolTip(
            "Уменьшить шрифт (крутит обычный шрифт или компактный Aa, если Aa включён)"
        )
        self.btn_font_minus.clicked.connect(lambda: self.font_step_requested.emit(-1))

        self.btn_font_plus = QPushButton()
        self.btn_font_plus.setFixedSize(24, 22)
        self.btn_font_plus.setIcon(make_vector_icon("font_plus", "#FFFFFF", 15))
        self.btn_font_plus.setIconSize(QSize(15, 15))
        self.btn_font_plus.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_font_plus.setToolTip(
            "Увеличить шрифт (крутит обычный шрифт или компактный Aa, если Aa включён)"
        )
        self.btn_font_plus.clicked.connect(lambda: self.font_step_requested.emit(1))

        fs_lay.addWidget(self.btn_font_minus)
        fs_lay.addWidget(self.btn_font_plus)

        # Кнопка Глаз
        self.btn_eye = EyeToggleButton()
        self.btn_eye.hold_started.connect(self.eye_hold_started.emit)
        self.btn_eye.hold_ended.connect(self.eye_hold_ended.emit)
        self.btn_eye.toggle_clicked.connect(self.eye_toggle_clicked.emit)

        # Кнопка Заморозка
        self.btn_freeze = FreezeToggleButton()
        self.btn_freeze.toggled.connect(self.freeze_toggled.emit)
        self.btn_freeze.right_clicked.connect(self._show_freeze_quick_menu)

        # Кнопка Привязка к окну
        self.btn_pin_win = QPushButton()
        self.btn_pin_win.setCheckable(True)
        self.btn_pin_win.setFixedSize(26, 22)
        self.btn_pin_win.setIcon(make_vector_icon("pin_win", "#FFFFFF", 15))
        self.btn_pin_win.setIconSize(QSize(15, 15))
        self.btn_pin_win.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_pin_win.setToolTip("Привязать / отвязать область к окну программы")
        self.btn_pin_win.toggled.connect(self.pin_win_toggled.emit)

        # Кнопка Скриншот
        self.btn_shot = QPushButton()
        self.btn_shot.setFixedSize(26, 22)
        self.btn_shot.setIcon(make_vector_icon("shot", "#FFFFFF", 16))
        self.btn_shot.setIconSize(QSize(16, 16))
        self.btn_shot.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_shot.setToolTip("Скриншот области с переводом")
        self.btn_shot.clicked.connect(self.screenshot_clicked.emit)

        # Кнопка Копировать весь текст
        self.btn_copy_all = QPushButton()
        self.btn_copy_all.setFixedSize(26, 22)
        self.btn_copy_all.setIcon(make_vector_icon("copy_all", "#FFFFFF", 16))
        self.btn_copy_all.setIconSize(QSize(16, 16))
        self.btn_copy_all.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_copy_all.setToolTip("Копировать весь текст области")
        self.btn_copy_all.clicked.connect(self.copy_all_clicked.emit)

        # Кнопка AI + статус-точка
        self.btn_ai = AIStatusButton()
        self.btn_ai.toggled.connect(self.ai_toggled.emit)

        # Кнопка Обновить сейчас
        self.btn_now = QPushButton()
        self.btn_now.setFixedSize(24, 22)
        self.btn_now.setIcon(make_vector_icon("refresh", "#FFFFFF", 15))
        self.btn_now.setIconSize(QSize(15, 15))
        self.btn_now.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_now.setToolTip("Обновить перевод сейчас")
        self.btn_now.clicked.connect(self.refresh_now.emit)

        # Кнопка Добавить область
        self.btn_add = QPushButton()
        self.btn_add.setFixedSize(24, 22)
        self.btn_add.setIcon(make_vector_icon("add", "#7EE787", 14))
        self.btn_add.setIconSize(QSize(14, 14))
        self.btn_add.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_add.setToolTip("Добавить ещё одну область перевода")
        self.btn_add.setStyleSheet(
            "QPushButton { background: #1E4D2B; border: 1px solid #2EA043; border-radius: 4px; }"
            "QPushButton:hover { background: #238636; }"
        )
        self.btn_add.clicked.connect(self.add_region_clicked.emit)

        # Кнопка Закрыть область
        self.btn_close = QPushButton()
        self.btn_close.setFixedSize(24, 22)
        self.btn_close.setIcon(make_vector_icon("close", "#FFFFFF", 13))
        self.btn_close.setIconSize(QSize(13, 13))
        self.btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_close.setToolTip("Закрыть эту область")
        self.btn_close.setStyleSheet(
            "QPushButton { background: #5A2424; border: 1px solid #8C3434; border-radius: 4px; }"
            "QPushButton:hover { background: #C42B1C; }"
        )
        self.btn_close.clicked.connect(self.close_clicked.emit)

        self._widget_map: dict[str, QWidget] = {
            "auto": self.auto_group,
            "compact": self.btn_compact,
            "font_step": self.font_step_group,
            "eye": self.btn_eye,
            "freeze": self.btn_freeze,
            "pin_win": self.btn_pin_win,
            "shot": self.btn_shot,
            "copy_all": self.btn_copy_all,
            "ai": self.btn_ai,
            "refresh": self.btn_now,
            "add": self.btn_add,
            "close": self.btn_close,
        }

    def rebuild_layout(self, rows: int, layout_order: list[str]) -> None:
        sig = (2 if rows == 2 else 1, tuple(layout_order))
        if sig == self._layout_sig:
            return
        self._layout_sig = sig

        for lay in (self._row1_lay, self._row2_lay):
            while lay.count():
                item = lay.takeAt(0)
                w = item.widget()
                if w is not None:
                    w.hide()

        self._row1_lay.addWidget(self.grip)
        self.grip.show()

        if rows == 2:
            if TOOLBAR_ROW_BREAK in layout_order:
                idx_br = layout_order.index(TOOLBAR_ROW_BREAK)
                r1_ids = [x for x in layout_order[:idx_br] if x in self._widget_map]
                r2_ids = [x for x in layout_order[idx_br + 1 :] if x in self._widget_map]
            else:
                clean = [x for x in layout_order if x in self._widget_map]
                mid = max(1, (len(clean) + 1) // 2)
                r1_ids = clean[:mid]
                r2_ids = clean[mid:]

            for bid in r1_ids:
                w = self._widget_map[bid]
                self._row1_lay.addWidget(w)
                w.show()
            self._row1_lay.addStretch(1)

            if r2_ids:
                for bid in r2_ids:
                    w = self._widget_map[bid]
                    self._row2_lay.addWidget(w)
                    w.show()
                self._row2_lay.addStretch(1)
                self._row2_widget.show()
            else:
                self._row2_widget.hide()
        else:
            for bid in layout_order:
                if bid in self._widget_map:
                    w = self._widget_map[bid]
                    self._row1_lay.addWidget(w)
                    w.show()
            self._row2_widget.hide()

        self.adjustSize()

    def _set_grip_busy(self, busy: bool) -> None:
        color = "#38BDF8" if busy else "#79C0FF"
        pm = make_vector_icon("grip", color, 16).pixmap(16, 16)
        self.grip.setPixmap(pm)

    def _show_freeze_quick_menu(self, global_pos: QPoint) -> None:
        menu = QMenu(self)
        menu.setStyleSheet(get_menu_qss(True))
        for code, title in (
            ("transparent", "1. Прозрачный фон (только плашки)"),
            ("solid", "2. Однотонный цвет"),
            ("acrylic", "3. Матовое стекло (настраиваемое размытие)"),
            ("snapshot", "4. Снимок с картинкой"),
        ):
            act = QAction(title, menu)
            act.triggered.connect(lambda _c, st=code: self.freeze_style_selected.emit(st))
            menu.addAction(act)
        menu.exec(global_pos)

    def _step(self, delta: int) -> None:
        new_val = step_interval(self._interval, delta)
        if new_val != self._interval:
            self._interval = new_val
            self.lbl_sec.setText(format_interval(new_val))
            self.interval_changed.emit(new_val)

    def sync_state(
        self,
        auto_enabled: bool,
        interval: float,
        compact: bool,
        eye_hidden: bool,
        is_frozen: bool,
        is_pinned_win: bool,
        ai_enabled: bool,
        ai_state: str,
        ai_tooltip: str,
        rows: int,
        layout_order: list[str],
    ) -> None:
        self.rebuild_layout(rows, layout_order)
        self.chk_auto.blockSignals(True)
        self.chk_auto.setChecked(auto_enabled)
        self.chk_auto.blockSignals(False)

        self._interval = clamp_interval(interval)
        self.lbl_sec.setText(format_interval(self._interval))

        self.btn_compact.blockSignals(True)
        self.btn_compact.setChecked(compact)
        self.btn_compact.blockSignals(False)

        self.btn_eye.set_toggled_state(eye_hidden)

        self.btn_freeze.blockSignals(True)
        self.btn_freeze.setChecked(is_frozen)
        self.btn_freeze.blockSignals(False)

        self.btn_pin_win.blockSignals(True)
        self.btn_pin_win.setChecked(is_pinned_win)
        self.btn_pin_win.blockSignals(False)

        self.btn_ai.set_ai_status(ai_state, ai_tooltip, ai_enabled)

    def set_loading(self, loading: bool) -> None:
        self._is_loading = bool(loading)
        self._set_grip_busy(self._is_loading)
        self.btn_now.setIcon(
            make_vector_icon("refresh", "#38BDF8" if self._is_loading else "#FFFFFF", 15)
        )

    def flash_screenshot_ok(self) -> None:
        self.btn_shot.setIcon(make_vector_icon("check", "#FFFFFF", 14))
        self.btn_shot.setStyleSheet(
            "QPushButton { background: #16A34A; border: 1px solid #4ADE80; border-radius: 4px; }"
        )
        self._flash_shot_timer.start(800)

    def _reset_shot_btn(self) -> None:
        self.btn_shot.setIcon(make_vector_icon("shot", "#FFFFFF", 16))
        self.btn_shot.setStyleSheet("")

    def flash_copy_all_ok(self) -> None:
        self.btn_copy_all.setIcon(make_vector_icon("check", "#FFFFFF", 14))
        self.btn_copy_all.setStyleSheet(
            "QPushButton { background: #16A34A; border: 1px solid #4ADE80; border-radius: 4px; }"
        )
        self._flash_copy_timer.start(800)

    def _reset_copy_btn(self) -> None:
        self.btn_copy_all.setIcon(make_vector_icon("copy_all", "#FFFFFF", 16))
        self.btn_copy_all.setStyleSheet("")

    def place_for_region(self, region: QRect) -> None:
        self.adjustSize()
        scr_geo = _screen_rect_for_point(region.center())
        x = max(scr_geo.left() + 4, min(region.left(), scr_geo.right() - self.width() - 4))
        y = region.top() - self.height() - 10
        if y < scr_geo.top() + 4:
            y = region.bottom() + 10
            if y + self.height() > scr_geo.bottom() - 4:
                y = region.top() + 4
        self.move(x, y)

    def enterEvent(self, event) -> None:
        self.hover_state_changed.emit(True)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.hover_state_changed.emit(False)
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.RightButton:
            child = self.childAt(event.pos())
            if child not in (self.btn_eye, self.btn_freeze):
                self.context_menu_requested.emit(event.globalPosition().toPoint())
                event.accept()
                return
        if event.button() == Qt.MouseButton.LeftButton:
            child = self.childAt(event.pos())
            if (
                child is None
                or child is self.grip
                or isinstance(child, (QLabel, QFrame))
                or child in (self._row1_widget, self._row2_widget, self.container)
            ):
                self._dragging = True
                self._drag_start_global = event.globalPosition().toPoint()
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._dragging:
            cur = event.globalPosition().toPoint()
            delta = cur - self._drag_start_global
            self._drag_start_global = cur
            self.region_moving.emit(delta)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            self.region_moved.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)


# =============================================================================
# ЕДИНЫЙ ОВЕРЛЕЙ v3.3 (АНТИНАЛОЖЕНИЕ, МИН. ШРИФТ, ОБВОДКА, ХАМЕЛЕОН, ЗАМОРОЗКА)
# =============================================================================

class TranslationOverlay(QWidget):
    copied_done = pyqtSignal()
    edit_block_requested = pyqtSignal(int, int)
    revert_block_requested = pyqtSignal(int, int)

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
        self.region_order: list[int] = []
        self.region_rects: dict[int, QRect] = {}
        self.clipped_regions: dict[int, QRect] = {}
        self.frozen_region_styles: dict[int, str] = {}
        self.hidden_regions: set[int] = set()

        self.active_blocks: list[tuple[int, int, TranslatedBlock]] = []
        self.word_items: list[WordItem] = []
        self.block_bg_rects: list[QRect] = []

        self.selection_order: list[int] = []
        self.hover_word_idx: Optional[int] = None

        self._cfg: dict[str, Any] = dict(DEFAULT_CONFIG)
        self._click_through = True
        self._active_mode: Optional[str] = None
        self._context_menu_open = False

        self._anchor_provider: Optional[Callable[[int], tuple[Optional[QRect], Optional[QRect]]]] = None

        self._dragging = False
        self._drag_moved = False
        self._drag_start = QPoint()
        self._drag_cur = QPoint()
        self._lasso_points: list[QPoint] = []
        self._drag_touched_set: set[int] = set()

    def set_copy_bar_anchor_provider(
        self, provider: Callable[[int], tuple[Optional[QRect], Optional[QRect]]]
    ) -> None:
        self._anchor_provider = provider

    def apply_config(self, cfg: dict[str, Any]) -> None:
        self._cfg = dict(cfg)
        self._rebuild_all()

    def set_region_frozen_style(self, region_id: int, style: Optional[str]) -> None:
        if style:
            self.frozen_region_styles[region_id] = style
        else:
            self.frozen_region_styles.pop(region_id, None)
        self.update()

    def set_region_geometry(
        self, region_id: int, rect: QRect, is_clipped: bool = False
    ) -> None:
        self.region_rects[region_id] = QRect(rect)
        if region_id not in self.region_order:
            self.region_order.append(region_id)
        if is_clipped:
            self.clipped_regions[region_id] = QRect(rect)
        else:
            self.clipped_regions.pop(region_id, None)
        self._rebuild_all()

    def translate_region_blocks(self, region_id: int, delta: QPoint, new_rect: QRect) -> None:
        if region_id in self.blocks_by_region:
            for blk in self.blocks_by_region[region_id]:
                blk.global_rect.translate(delta)
        self.region_rects[region_id] = QRect(new_rect)
        if region_id in self.clipped_regions:
            self.clipped_regions[region_id] = QRect(new_rect)
        self._rebuild_all()

    def set_region_blocks(
        self,
        region_id: int,
        blocks: list[TranslatedBlock],
        cfg: dict[str, Any],
        region_rect: Optional[QRect] = None,
    ) -> None:
        self._cfg = dict(cfg)
        self.blocks_by_region[region_id] = list(blocks)
        if region_id not in self.region_order:
            self.region_order.append(region_id)
        if region_rect is not None:
            self.region_rects[region_id] = QRect(region_rect)
        self.selection_order.clear()
        self.copy_bar.hide()
        self._rebuild_all()

    def get_region_blocks(self, region_id: int) -> list[TranslatedBlock]:
        return list(self.blocks_by_region.get(region_id, []))

    def update_all_matching_original(
        self, original_text: str, new_text: str, is_custom: bool
    ) -> None:
        changed = False
        norm = original_text.strip()
        for blks in self.blocks_by_region.values():
            for blk in blks:
                if blk.original_text.strip() == norm:
                    blk.translated_text = new_text
                    blk.is_custom = is_custom
                    changed = True
        if changed:
            self._rebuild_all()

    def set_region_compact(self, region_id: int, compact: bool) -> None:
        if region_id in self.blocks_by_region:
            for blk in self.blocks_by_region[region_id]:
                blk.compact = compact
            self._rebuild_all()

    def set_region_hidden(self, region_id: int, hidden: bool) -> None:
        if hidden:
            self.hidden_regions.add(region_id)
        else:
            self.hidden_regions.discard(region_id)
        self._rebuild_all()

    def remove_region(self, region_id: int) -> None:
        self.blocks_by_region.pop(region_id, None)
        self.region_rects.pop(region_id, None)
        self.clipped_regions.pop(region_id, None)
        self.frozen_region_styles.pop(region_id, None)
        self.hidden_regions.discard(region_id)
        if region_id in self.region_order:
            self.region_order.remove(region_id)
        self.selection_order.clear()
        self.copy_bar.hide()
        self._rebuild_all()

    def clear_all(self) -> None:
        self.blocks_by_region.clear()
        self.region_order.clear()
        self.region_rects.clear()
        self.clipped_regions.clear()
        self.frozen_region_styles.clear()
        self.hidden_regions.clear()
        self.active_blocks.clear()
        self.word_items.clear()
        self.block_bg_rects.clear()
        self.selection_order.clear()
        self.copy_bar.hide()
        self.hide()

    def has_visible_blocks(self) -> bool:
        return len(self.active_blocks) > 0

    def _is_occluded_by_earlier_regions(
        self, blk_rect: QRect, earlier_rects: list[QRect]
    ) -> bool:
        if not earlier_rects:
            return False
        center = blk_rect.center()
        area = max(1, blk_rect.width() * blk_rect.height())
        for er in earlier_rects:
            if er.contains(center):
                return True
            inter = blk_rect.intersected(er)
            if not inter.isEmpty():
                if (inter.width() * inter.height()) / area >= 0.35:
                    return True
        return False

    def _rebuild_all(self) -> None:
        self.active_blocks = []
        earlier_rects: list[QRect] = []

        ordered_rids = [r for r in self.region_order if r in self.blocks_by_region]
        for r in self.blocks_by_region:
            if r not in ordered_rids:
                ordered_rids.append(r)

        for rid in ordered_rids:
            if rid in self.hidden_regions:
                continue
            blks = self.blocks_by_region.get(rid, [])
            clip_r = self.clipped_regions.get(rid)
            for local_bidx, blk in enumerate(blks):
                if rid > 0 and self._is_occluded_by_earlier_regions(blk.global_rect, earlier_rects):
                    continue
                if clip_r is not None and not clip_r.intersects(blk.global_rect):
                    continue
                self.active_blocks.append((rid, local_bidx, blk))

            if rid > 0 and rid in self.region_rects:
                earlier_rects.append(self.region_rects[rid])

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
        else:
            self.raise_()
        self._reposition_copy_bar()
        self.update()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        WinAPI.set_click_through(int(self.winId()), self._click_through)
        WinAPI.set_exclude_from_capture(int(self.winId()), False)

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self.copy_bar.hide()

    def set_interaction_mode(self, mode: Optional[str]) -> None:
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
                QToolTip.hideText()
                self.setCursor(Qt.CursorShape.ArrowCursor)
            self.update()
        elif not want_ct:
            if mode == "area":
                self.setCursor(Qt.CursorShape.CrossCursor)
            elif mode == "line":
                self.setCursor(Qt.CursorShape.IBeamCursor)

    @staticmethod
    def _fit_compact_font(
        text: str, target_w: int, target_h: int, start_size: int, min_size: int
    ) -> int:
        """Уменьшает шрифт в режиме Aa, строго соблюдая минимальный порог min_size."""
        lo = max(6, int(min_size))
        hi = max(lo, int(start_size))
        allowed_w = max(target_w + 26, 74)
        allowed_h = max(target_h + 6, 18)
        for sz in range(hi, lo - 1, -1):
            fm = QFontMetrics(QFont("Segoe UI", sz))
            if fm.horizontalAdvance(text) <= allowed_w and fm.height() <= allowed_h:
                return sz
        return lo

    def _rebuild_layout(self) -> None:
        """Раскладка с учётом двух независимых шрифтов, порога min_font_size и антиналожения."""
        self.word_items.clear()
        self.block_bg_rects.clear()
        origin = self._virtual_geo.topLeft()
        min_font_size = max(6, int(self._cfg.get("min_font_size", 8)))
        normal_font_size = max(min_font_size, int(self._cfg.get("font_size", 12)))
        compact_font_size = max(min_font_size, int(self._cfg.get("compact_font_size", 9)))
        pad_x, pad_y = 4, 2

        # Предварительно вычисляем локальные прямоугольники всех блоков для расчёта соседей
        local_rects: list[QRect] = []
        for _rid, _lbidx, blk in self.active_blocks:
            local_rects.append(
                QRect(
                    blk.global_rect.x() - origin.x(),
                    blk.global_rect.y() - origin.y(),
                    blk.global_rect.width(),
                    blk.global_rect.height(),
                )
            )

        g_idx = 0
        for b_idx, (rid, _local_bidx, blk) in enumerate(self.active_blocks):
            local_orig = local_rects[b_idx]
            words = re.findall(r"\S+", blk.translated_text)
            if not words:
                self.block_bg_rects.append(local_orig.adjusted(-2, -1, 2, 1))
                continue

            # Ищем ближайшего соседа снизу (чтобы не налезать на нижнюю строку меню!) и справа
            next_y_below: Optional[int] = None
            next_x_right: Optional[int] = None
            for o_idx, (o_rid, _, _) in enumerate(self.active_blocks):
                if o_idx == b_idx or o_rid != rid:
                    continue
                other = local_rects[o_idx]
                # Сосед снизу в том же столбце
                if (
                    other.top() > local_orig.center().y()
                    and other.left() < local_orig.right() + 24
                    and other.right() > local_orig.left() - 24
                ):
                    if next_y_below is None or other.top() < next_y_below:
                        next_y_below = other.top()
                # Сосед справа на той же строке (например, правая колонка кнопок 3ds Max)
                if (
                    other.left() > local_orig.right()
                    and other.top() < local_orig.bottom() + 4
                    and other.bottom() > local_orig.top() - 4
                ):
                    if next_x_right is None or other.left() < next_x_right:
                        next_x_right = other.left()

            # 1. Выбираем шрифт: обычный или компактный (с защитой нижнего порога min_font_size)
            if blk.compact:
                f_size = self._fit_compact_font(
                    blk.translated_text,
                    local_orig.width(),
                    local_orig.height(),
                    compact_font_size,
                    min_font_size,
                )
            else:
                f_size = normal_font_size

            fm = QFontMetrics(QFont("Segoe UI", f_size))
            line_h = fm.height() + 1

            # Проверяем, плотный ли это список/меню (снизу нет места для 2-й строки)
            tight_below = (
                next_y_below is not None
                and (next_y_below - local_orig.top()) < int(line_h * 1.85)
            )

            # Граница по правому краю текущего монитора
            scr_geo = _screen_rect_for_point(blk.global_rect.center())
            scr_right_local = scr_geo.right() - origin.x() - 6
            scr_left_local = scr_geo.left() - origin.x() + 6

            # 2. Вычисляем допустимую ширину строки
            text_full_w = fm.horizontalAdvance(blk.translated_text)
            if tight_below:
                # Плотный список (меню 3ds Max): стараемся удержать 1 строку без наезда на нижнюю!
                if next_x_right is not None:
                    avail_right_w = max(local_orig.width() + 8, next_x_right - local_orig.left() - 8)
                else:
                    # Справа свободно — разрешаем плашке аккуратно уходить вправо до края экрана
                    avail_right_w = max(local_orig.width() + 20, scr_right_local - local_orig.left() - 8)
                # Если всё же не влезает в avail_right_w — мягко сжимаем шрифт до min_font_size
                if text_full_w > avail_right_w and f_size > min_font_size:
                    f_size = self._fit_compact_font(
                        blk.translated_text, avail_right_w - 8, local_orig.height(), f_size, min_font_size
                    )
                    fm = QFontMetrics(QFont("Segoe UI", f_size))
                    line_h = fm.height() + 1
                    text_full_w = fm.horizontalAdvance(blk.translated_text)
                max_line_w = max(avail_right_w, min(text_full_w + 6, scr_right_local - local_orig.left() - 6))
            else:
                if blk.compact:
                    base_w = max(local_orig.width() + 26, 76)
                else:
                    base_w = max(local_orig.width() + 55, 150)
                if next_x_right is not None:
                    base_w = min(base_w, max(64, next_x_right - local_orig.left() - 6))
                max_line_w = min(base_w, max(64, scr_right_local - local_orig.left() - 6))

            space_w = fm.horizontalAdvance(" ")

            # 3. Раскладываем слова по строкам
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

            # Если одна строка шире экрана справа — аккуратно сдвигаем левый край чуть левее
            widest_line = max(
                (sum(w_w for _, w_w in ln) + space_w * max(0, len(ln) - 1) for ln in lines),
                default=local_orig.width(),
            )
            start_x = local_orig.left() + pad_x
            if start_x + widest_line + pad_x > scr_right_local:
                start_x = max(scr_left_local, scr_right_local - widest_line - pad_x)

            total_text_h = len(lines) * line_h
            start_y = local_orig.center().y() - total_text_h // 2
            if start_y < 2:
                start_y = 2

            bg_union = local_orig.adjusted(-2, -1, 2, 1)
            cur_y = start_y
            for ln in lines:
                cur_x = start_x
                for w_text, ww in ln:
                    w_rect = QRect(cur_x, cur_y, ww, line_h)
                    self.word_items.append(
                        WordItem(g_idx, b_idx, rid, w_text, w_rect, f_size)
                    )
                    bg_union = bg_union.united(w_rect.adjusted(-pad_x, -pad_y, pad_x, pad_y))
                    cur_x += ww + space_w
                    g_idx += 1
                cur_y += line_h

            self.block_bg_rects.append(bg_union)

    def _local_clip_for_region(self, region_id: int) -> Optional[QRect]:
        g_clip = self.clipped_regions.get(region_id)
        if g_clip is None:
            return None
        origin = self._virtual_geo.topLeft()
        return QRect(
            g_clip.x() - origin.x(),
            g_clip.y() - origin.y(),
            g_clip.width(),
            g_clip.height(),
        )

    def _word_at(self, pos: QPoint) -> Optional[WordItem]:
        for item in self.word_items:
            clip_r = self._local_clip_for_region(item.region_id)
            if clip_r is not None and not clip_r.contains(pos):
                continue
            if item.local_rect.adjusted(-3, -2, 3, 2).contains(pos):
                return item
        return None

    def _block_at(self, pos: QPoint) -> Optional[int]:
        for b_idx, r in enumerate(self.block_bg_rects):
            rid = self.active_blocks[b_idx][0]
            clip_r = self._local_clip_for_region(rid)
            if clip_r is not None and not clip_r.contains(pos):
                continue
            if r.contains(pos):
                return b_idx
        return None

    def _select_block(self, b_idx: int, toggle: bool = False) -> None:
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

    def _apply_area_selection(self) -> None:
        shape = self._cfg.get("area_select_shape", "rect")
        if shape == "lasso" and len(self._lasso_points) >= 3:
            poly = QPolygonF([QPointF(p) for p in self._lasso_points])
            path = QPainterPath()
            path.addPolygon(poly)
            path.closeSubpath()
            for item in self.word_items:
                clip_r = self._local_clip_for_region(item.region_id)
                if clip_r is not None and not clip_r.intersects(item.local_rect):
                    continue
                if path.intersects(QRectF(item.local_rect)):
                    if item.global_idx not in self.selection_order:
                        self.selection_order.append(item.global_idx)
        else:
            sel_rect = QRect(self._drag_start, self._drag_cur).normalized()
            for item in self.word_items:
                clip_r = self._local_clip_for_region(item.region_id)
                if clip_r is not None and not clip_r.intersects(item.local_rect):
                    continue
                if sel_rect.intersects(item.local_rect):
                    if item.global_idx not in self.selection_order:
                        self.selection_order.append(item.global_idx)

    def mousePressEvent(self, event) -> None:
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

    def mouseMoveEvent(self, event) -> None:
        if self._click_through:
            return
        pos = event.pos()
        if self._dragging:
            if (pos - self._drag_start).manhattanLength() > 4:
                self._drag_moved = True
            self._drag_cur = pos

            if self._active_mode == "brush":
                if self._drag_moved:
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

        w = self._word_at(pos)
        new_idx = w.global_idx if w else None
        if new_idx != self.hover_word_idx:
            self.hover_word_idx = new_idx
            if w is not None:
                _rid, _lbidx, blk = self.active_blocks[w.block_idx]
                tip_lines = [f"Оригинал: {blk.original_text}"]
                if blk.is_custom:
                    tip_lines.append(f"Машинный: {blk.machine_text}")
                    tip_lines.append(f"Правка: {blk.translated_text}")
                else:
                    tip_lines.append(f"Перевод: {blk.translated_text}")
                QToolTip.showText(event.globalPosition().toPoint(), "\n".join(tip_lines), self)
            else:
                QToolTip.hideText()

            if self._active_mode == "area":
                self.setCursor(Qt.CursorShape.CrossCursor)
            elif self._active_mode == "line":
                self.setCursor(Qt.CursorShape.IBeamCursor if w else Qt.CursorShape.ArrowCursor)
            else:
                self.setCursor(
                    Qt.CursorShape.PointingHandCursor if w else Qt.CursorShape.ArrowCursor
                )
            self.update()

    def mouseReleaseEvent(self, event) -> None:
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
        else:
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

    def _selected_originals_text(self) -> str:
        if not self.selection_order:
            return ""
        indices = sorted(set(self.selection_order))
        seen_blocks: list[int] = []
        for idx in indices:
            if idx < len(self.word_items):
                b_idx = self.word_items[idx].block_idx
                if b_idx not in seen_blocks:
                    seen_blocks.append(b_idx)
        return "\n".join(
            self.active_blocks[b][2].original_text
            for b in seen_blocks
            if 0 <= b < len(self.active_blocks)
        )

    def _show_word_context_menu(self, global_pos: QPoint, w: WordItem) -> None:
        self._context_menu_open = True
        rid, local_bidx, blk = self.active_blocks[w.block_idx]

        menu = QMenu(self)
        menu.setStyleSheet(get_menu_qss(True))

        act_info = QAction(f"Оригинал: {blk.original_text[:42]}", menu)
        act_info.setEnabled(False)
        menu.addAction(act_info)
        if blk.is_custom and blk.machine_text:
            act_mach = QAction(f"Машинный: {blk.machine_text[:42]}", menu)
            act_mach.setEnabled(False)
            menu.addAction(act_mach)
        menu.addSeparator()

        act_copy = QAction(f"Копировать перевод выделенного ({len(self.selection_order)})", menu)
        act_copy.triggered.connect(self.copy_selected)
        menu.addAction(act_copy)

        act_copy_orig_sel = QAction(
            f"Копировать оригинал всех выделенных слов ({len(self.selection_order)})", menu
        )
        act_copy_orig_sel.triggered.connect(
            lambda: self._copy_text_raw(self._selected_originals_text())
        )
        menu.addAction(act_copy_orig_sel)
        menu.addSeparator()

        act_block = QAction("Копировать перевод всей строки / блока", menu)
        act_block.triggered.connect(lambda: self._copy_text_raw(blk.translated_text))
        menu.addAction(act_block)

        act_orig = QAction("Копировать оригинал строки / блока", menu)
        act_orig.triggered.connect(lambda: self._copy_text_raw(blk.original_text))
        menu.addAction(act_orig)
        menu.addSeparator()

        act_edit = QAction("Исправить перевод в словаре...", menu)
        act_edit.triggered.connect(lambda: self.edit_block_requested.emit(rid, local_bidx))
        menu.addAction(act_edit)

        if blk.is_custom:
            act_rev = QAction("Откатить к машинному переводу", menu)
            act_rev.triggered.connect(lambda: self.revert_block_requested.emit(rid, local_bidx))
            menu.addAction(act_rev)

        menu.addSeparator()
        act_clear = QAction("Снять выделение", menu)
        act_clear.triggered.connect(self.clear_selection)
        menu.addAction(act_clear)

        menu.exec(global_pos)
        self._context_menu_open = False

    def _reposition_copy_bar(self) -> None:
        """Размещает кнопку Копировать строго в пределах текущего монитора (не обрезается у края)."""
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

        pos_mode = str(self._cfg.get("copy_button_pos", "bar_right"))
        bar_rect: Optional[QRect] = None
        frame_rect: Optional[QRect] = None
        if self._anchor_provider is not None:
            bar_rect, frame_rect = self._anchor_provider(first_word.region_id)

        ref_pt = (
            frame_rect.center()
            if frame_rect is not None
            else QPoint(origin.x() + first_word.local_rect.center().x(), origin.y() + first_word.local_rect.center().y())
        )
        scr_geo = _screen_rect_for_point(ref_pt)

        gx = origin.x() + first_word.local_rect.left()
        gy = origin.y() + first_word.local_rect.top() - self.copy_bar.height() - 6

        if pos_mode == "bar_right" and bar_rect is not None:
            gx = bar_rect.right() + 6
            gy = bar_rect.top() + max(0, (bar_rect.height() - self.copy_bar.height()) // 2)
            # Если справа от панели не влезает на текущем мониторе — ставим слева от панели!
            if gx + self.copy_bar.width() > scr_geo.right() - 4:
                left_try = bar_rect.left() - self.copy_bar.width() - 6
                if left_try >= scr_geo.left() + 4:
                    gx = left_try
                else:
                    # Иначе ставим полоской прямо над/под панелью
                    gx = bar_rect.left()
                    gy = (
                        bar_rect.top() - self.copy_bar.height() - 4
                        if bar_rect.top() - self.copy_bar.height() - 4 >= scr_geo.top() + 4
                        else bar_rect.bottom() + 4
                    )
        elif pos_mode == "above_frame" and frame_rect is not None:
            ref_top = (
                bar_rect.top()
                if (bar_rect is not None and bar_rect.top() < frame_rect.top())
                else frame_rect.top()
            )
            gx = frame_rect.left()
            gy = ref_top - self.copy_bar.height() - 6
            if gy < scr_geo.top() + 4:
                gy = frame_rect.bottom() + 8
        elif pos_mode == "below_frame" and frame_rect is not None:
            ref_bot = (
                bar_rect.bottom()
                if (bar_rect is not None and bar_rect.top() >= frame_rect.bottom())
                else frame_rect.bottom()
            )
            gx = frame_rect.left()
            gy = ref_bot + 8
            if gy + self.copy_bar.height() > scr_geo.bottom() - 4:
                gy = frame_rect.top() - self.copy_bar.height() - 8
        else:
            if gy < scr_geo.top() + 4:
                gy = origin.y() + first_word.local_rect.bottom() + 6

        gx = max(
            scr_geo.left() + 4,
            min(gx, scr_geo.right() - self.copy_bar.width() - 4),
        )
        gy = max(
            scr_geo.top() + 4,
            min(gy, scr_geo.bottom() - self.copy_bar.height() - 4),
        )

        self.copy_bar.move(gx, gy)
        if not self.copy_bar.isVisible():
            self.copy_bar.show()
        self.copy_bar.raise_()

    def _copy_text_raw(self, text: str) -> None:
        if not text:
            return
        QApplication.clipboard().setText(text)
        if self.copy_bar.isVisible():
            self.copy_bar.flash_copied()
        self.copied_done.emit()

    def copy_selected(self) -> None:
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

    def clear_selection(self) -> None:
        self.selection_order.clear()
        self.copy_bar.hide()
        self.update()

    def _should_hide_word_bg_for_region(self, rid: int) -> bool:
        if not self._cfg.get("freeze_hide_word_bg", True):
            return False
        st = self.frozen_region_styles.get(rid)
        return st in ("solid", "acrylic")

    def paintEvent(self, _event) -> None:
        if not self.active_blocks:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        default_bg = QColor(str(self._cfg.get("bg_color", "#000000")))
        bg_opacity = int(self._cfg.get("bg_opacity", 88))
        default_bg.setAlpha(int(bg_opacity * 2.55))
        default_txt = QColor(str(self._cfg.get("text_color", "#FFFFFF")))
        use_chameleon = bool(self._cfg.get("chameleon_bg", False))
        highlight_custom = bool(self._cfg.get("highlight_custom_dict", True))
        border_on = bool(self._cfg.get("block_border_enabled", False))
        border_auto = bool(self._cfg.get("block_border_auto", True))
        custom_border_col = QColor(str(self._cfg.get("block_border_color", "#7A869A")))

        # 1. Подложки и окантовка блоков
        for b_idx, rect in enumerate(self.block_bg_rects):
            rid, _lbidx, blk = self.active_blocks[b_idx]
            clip_r = self._local_clip_for_region(rid)
            hide_bg = self._should_hide_word_bg_for_region(rid)

            painter.save()
            if clip_r is not None:
                painter.setClipRect(clip_r)

            if not hide_bg:
                if use_chameleon and blk.chameleon_bg:
                    bg_col = QColor(blk.chameleon_bg)
                    bg_col.setAlpha(max(225, int(bg_opacity * 2.55)))
                else:
                    bg_col = default_bg

                if border_on:
                    if border_auto:
                        lum = 0.299 * bg_col.red() + 0.587 * bg_col.green() + 0.114 * bg_col.blue()
                        b_col = QColor(215, 224, 238, 135) if lum < 128.0 else QColor(42, 50, 62, 145)
                    else:
                        b_col = QColor(custom_border_col)
                        b_col.setAlpha(210)
                    painter.setPen(QPen(b_col, 1.0))
                else:
                    painter.setPen(Qt.PenStyle.NoPen)

                painter.setBrush(QBrush(bg_col))
                painter.drawRoundedRect(QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5), 4.0, 4.0)

            if highlight_custom and blk.is_custom:
                painter.setPen(QPen(QColor("#F59E0B"), 1.6))
                painter.drawLine(rect.left() + 3, rect.bottom(), rect.right() - 3, rect.bottom())
            painter.restore()

        # 2. Слова
        sel_set = set(self.selection_order)
        for item in self.word_items:
            rid, _lbidx, blk = self.active_blocks[item.block_idx]
            clip_r = self._local_clip_for_region(rid)
            hide_bg = self._should_hide_word_bg_for_region(rid)

            painter.save()
            if clip_r is not None:
                painter.setClipRect(clip_r)

            painter.setFont(QFont("Segoe UI", item.font_size))
            if item.global_idx in sel_set:
                painter.setPen(QPen(QColor("#7DD3FC"), 1.2))
                painter.setBrush(QColor(0, 120, 215, 225))
                painter.drawRoundedRect(item.local_rect.adjusted(-2, -1, 2, 1), 3, 3)
            elif not self._click_through and item.global_idx == self.hover_word_idx:
                painter.setPen(QPen(QColor(255, 255, 255, 180), 1))
                painter.setBrush(QColor(255, 255, 255, 50))
                painter.drawRoundedRect(item.local_rect.adjusted(-2, -1, 2, 1), 3, 3)

            if hide_bg:
                # Текст прямо на матовом/однотонном фоне стикера: контрастная тень для чёткости
                f_bg = QColor(str(self._cfg.get("freeze_solid_color", "#181C24")))
                f_lum = 0.299 * f_bg.red() + 0.587 * f_bg.green() + 0.114 * f_bg.blue()
                txt_col = QColor("#111418") if f_lum > 165.0 else default_txt
                if f_lum <= 165.0:
                    painter.setPen(QColor(0, 0, 0, 170))
                    painter.drawText(
                        item.local_rect.translated(1, 1),
                        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                        item.text,
                    )
            elif use_chameleon and blk.chameleon_fg:
                txt_col = QColor(blk.chameleon_fg)
            else:
                txt_col = default_txt
                if bg_opacity < 40:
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
            painter.restore()

        # 3. Прямоугольник или Лассо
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
# СЕССИЯ МОНТАЖНОЙ ОБЛАСТИ v3.3
# =============================================================================

class RegionSession:
    def __init__(self, region_id: int, rect: QRect, cfg: dict[str, Any]):
        self.region_id = region_id
        self.rect = QRect(rect)
        self.scan_version = 0
        self.last_ocr_signature = ""

        self.auto_refresh = bool(cfg.get("auto_refresh", False))
        self.refresh_interval = clamp_interval(cfg.get("refresh_interval", 3.0))
        self.compact_mode = bool(cfg.get("compact_by_default", False))

        self.eye_hold_hidden = False
        self.eye_toggle_hidden = False
        self.pinned_hidden = False

        # Заморозка / Стикер-заметка + управляемое матовое стекло
        self.is_frozen = False
        self.freeze_style = str(cfg.get("freeze_bg_style", "acrylic"))
        self.frozen_snapshot: Optional[QPixmap] = None
        self.frozen_anchor_pos = QPoint(rect.topLeft())
        self.frozen_bg_under: Optional[QPixmap] = None
        self.frozen_bg_blurred: Optional[QPixmap] = None
        self._blur_cache_radius: int = -1
        self.is_fast_moving = False

        # Привязка к окну (HWND)
        self.pinned_hwnd: int = 0
        self.pinned_offset = QPoint()
        self.pinned_exe: str = ""

        # Временный показ скрытой панели
        self.temp_bar_by_hover = False
        self.temp_bar_by_key = False
        self.bar_mouse_inside = False

        self.is_busy = False
        self.elapsed_ms = 0
        self.loading_phase = 0.0
        self.last_captured_img: Optional[np.ndarray] = None
        self.last_captured_dpr: float = 1.0
        self.worker: Optional[TranslateWorker] = None

        self.backdrop = FrozenBackdropOverlay()
        self.frame = RegionFrameOverlay()
        self.bar = RegionControlBar()

    @property
    def is_hidden(self) -> bool:
        return self.eye_hold_hidden or self.eye_toggle_hidden or self.pinned_hidden

    def next_scan_version(self) -> int:
        self.scan_version += 1
        return self.scan_version

    def set_frozen_bg_under(self, raw_pm: Optional[QPixmap], blur_radius: int) -> None:
        self.frozen_bg_under = raw_pm
        if raw_pm is not None:
            self._blur_cache_radius = int(blur_radius)
            self.frozen_bg_blurred = make_blurred_pixmap(raw_pm, self._blur_cache_radius)
        else:
            self.frozen_bg_blurred = None
            self._blur_cache_radius = -1

    def ensure_blurred_up_to_date(self, blur_radius: int) -> None:
        rad = int(blur_radius)
        if self.frozen_bg_under is not None and rad != self._blur_cache_radius:
            self._blur_cache_radius = rad
            self.frozen_bg_blurred = make_blurred_pixmap(self.frozen_bg_under, rad)

    def own_hwnds(self) -> set[int]:
        out: set[int] = set()
        for w in (self.backdrop, self.frame, self.bar):
            try:
                out.add(int(w.winId()))
            except Exception:
                pass
        return out

    def should_show_bar(self, cfg: dict[str, Any]) -> bool:
        if self.pinned_hidden:
            return False
        if cfg.get("show_region_bar", True):
            return True
        if self.temp_bar_by_key or self.temp_bar_by_hover or self.bar_mouse_inside:
            return True
        return False

    def sync_ui(
        self,
        cfg: dict[str, Any],
        ai_state: str = "off",
        ai_tooltip: str = "ИИ-перевод выключен",
    ) -> None:
        if self.pinned_hidden:
            self.backdrop.hide()
            self.frame.hide()
            self.bar.hide()
            return

        if self.is_frozen:
            blur_rad = int(cfg.get("freeze_blur_radius", 6))
            if self.freeze_style == "acrylic":
                self.ensure_blurred_up_to_date(blur_rad)
            self.backdrop.configure(
                self.rect,
                self.freeze_style,
                str(cfg.get("freeze_solid_color", "#181C24")),
                int(cfg.get("freeze_solid_opacity", 55)),
                blur_rad,
                bool(cfg.get("freeze_click_through", False)),
                self.frozen_snapshot,
                self.frozen_anchor_pos,
                blurred_under=self.frozen_bg_blurred,
                is_moving_fast=self.is_fast_moving,
            )
        else:
            self.backdrop.hide()

        show_prog = bool(cfg.get("show_progress_bar", True))
        self.frame.configure(
            self.rect,
            str(cfg.get("border_color", "#00B4FF")),
            int(cfg.get("border_opacity", 75)),
            show_progress_global=show_prog,
            show_countdown=show_prog and self.auto_refresh and not self.is_frozen,
            is_frozen=self.is_frozen,
            is_pinned_win=(self.pinned_hwnd != 0),
        )
        self.bar.sync_state(
            auto_enabled=self.auto_refresh,
            interval=self.refresh_interval,
            compact=self.compact_mode,
            eye_hidden=self.eye_toggle_hidden,
            is_frozen=self.is_frozen,
            is_pinned_win=(self.pinned_hwnd != 0),
            ai_enabled=bool(cfg.get("ai_enabled", False)),
            ai_state=ai_state,
            ai_tooltip=ai_tooltip,
            rows=int(cfg.get("toolbar_rows", 2)),
            layout_order=list(cfg.get("toolbar_layout", DEFAULT_TOOLBAR_LAYOUT)),
        )
        self.bar.place_for_region(self.rect)
        self.bar.set_loading(self.is_busy)
        self.frame.set_loading(self.is_busy and show_prog, self.loading_phase)
        self.frame.show()

        if self.should_show_bar(cfg):
            self.bar.show()
            self.bar.raise_()
        else:
            self.bar.hide()

    def close(self) -> None:
        self.scan_version += 1
        self.backdrop.hide()
        self.frame.hide()
        self.bar.hide()
        self.backdrop.deleteLater()
        self.frame.deleteLater()
        self.bar.deleteLater()