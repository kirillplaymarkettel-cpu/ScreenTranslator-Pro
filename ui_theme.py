import math
from typing import Optional

from PyQt6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QIcon,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
)
from PyQt6.QtWidgets import (
    QColorDialog,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProxyStyle,
    QPushButton,
    QSpinBox,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from core_config import clamp_interval, format_interval, step_interval

# =============================================================================
# ТАБЛИЦЫ СТИЛЕЙ: ДЕНЬ / НОЧЬ И ИЗОЛИРОВАННЫЙ СТИЛЬ МИНИ-ПАНЕЛИ
# =============================================================================

DARK_QSS = """
QMainWindow, QDialog, QWidget {
    background-color: #181C24;
    color: #E6EDF3;
    font-family: 'Segoe UI';
    font-size: 13px;
}
QTabWidget::pane {
    border: 1px solid #30363D;
    border-radius: 6px;
    padding: 6px;
    background: #1F242E;
}
QTabBar::tab {
    background: #181C24;
    color: #9BA4B0;
    padding: 8px 13px;
    border: 1px solid #30363D;
    border-bottom: none;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    margin-right: 2px;
}
QTabBar::tab:selected {
    background: #1F242E;
    color: #FFFFFF;
    font-weight: bold;
}
QGroupBox {
    border: 1px solid #343B46;
    border-radius: 6px;
    margin-top: 10px;
    padding-top: 10px;
    font-weight: bold;
    color: #58A6FF;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 5px;
}
QComboBox, QSpinBox, QLineEdit, QListWidget, QTableWidget, QTextEdit {
    background: #12161E;
    border: 1px solid #3A424E;
    border-radius: 5px;
    padding: 4px 8px;
    color: #FFFFFF;
}
QComboBox QAbstractItemView {
    background: #1F242E;
    color: #FFFFFF;
    selection-background-color: #0078D7;
}
QHeaderView::section {
    background: #252B37;
    color: #E6EDF3;
    border: 1px solid #343B46;
    padding: 5px;
    font-weight: bold;
}
QPushButton {
    background: #2D3542;
    color: #FFFFFF;
    border: 1px solid #424D5E;
    border-radius: 5px;
    padding: 5px 10px;
}
QPushButton:hover { background: #3A4556; }
QPushButton:checked { background: #0078D7; border-color: #58B8FF; color: #FFFFFF; }
QPushButton:disabled { background: #212630; color: #6E7681; border-color: #2E343F; }
QProgressBar {
    border: 1px solid #3A424E;
    border-radius: 5px;
    text-align: center;
    background: #12161E;
    height: 18px;
    color: #FFFFFF;
}
QProgressBar::chunk { background: #238636; border-radius: 4px; }
QSlider::groove:horizontal { height: 6px; background: #12161E; border-radius: 3px; }
QSlider::handle:horizontal { background: #0098FF; width: 14px; margin: -4px 0; border-radius: 7px; }
QScrollArea { border: none; background: transparent; }
QScrollBar:vertical {
    background: #161A22; width: 10px; border-radius: 5px; margin: 0px;
}
QScrollBar::handle:vertical {
    background: #3A424E; min-height: 24px; border-radius: 5px;
}
QScrollBar::handle:vertical:hover { background: #526075; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
"""

LIGHT_QSS = """
QMainWindow, QDialog, QWidget {
    background-color: #F3F5F8;
    color: #1F2328;
    font-family: 'Segoe UI';
    font-size: 13px;
}
QTabWidget::pane {
    border: 1px solid #D0D7DE;
    border-radius: 6px;
    padding: 6px;
    background: #FFFFFF;
}
QTabBar::tab {
    background: #E7ECF2;
    color: #57606A;
    padding: 8px 13px;
    border: 1px solid #D0D7DE;
    border-bottom: none;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    margin-right: 2px;
}
QTabBar::tab:selected {
    background: #FFFFFF;
    color: #0969DA;
    font-weight: bold;
}
QGroupBox {
    border: 1px solid #D0D7DE;
    border-radius: 6px;
    margin-top: 10px;
    padding-top: 10px;
    font-weight: bold;
    color: #0969DA;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 5px;
}
QComboBox, QSpinBox, QLineEdit, QListWidget, QTableWidget, QTextEdit {
    background: #FFFFFF;
    border: 1px solid #C2C9D2;
    border-radius: 5px;
    padding: 4px 8px;
    color: #1F2328;
}
QComboBox QAbstractItemView {
    background: #FFFFFF;
    color: #1F2328;
    selection-background-color: #0969DA;
    selection-color: #FFFFFF;
}
QHeaderView::section {
    background: #EAEEF2;
    color: #1F2328;
    border: 1px solid #D0D7DE;
    padding: 5px;
    font-weight: bold;
}
QPushButton {
    background: #EAEEF2;
    color: #1F2328;
    border: 1px solid #C2C9D2;
    border-radius: 5px;
    padding: 5px 10px;
}
QPushButton:hover { background: #DCE3EB; }
QPushButton:checked { background: #0969DA; border-color: #0550AE; color: #FFFFFF; }
QPushButton:disabled { background: #F0F3F6; color: #8C959F; border-color: #D8DEE4; }
QProgressBar {
    border: 1px solid #C2C9D2;
    border-radius: 5px;
    text-align: center;
    background: #EAEEF2;
    height: 18px;
    color: #1F2328;
}
QProgressBar::chunk { background: #1A7F37; border-radius: 4px; }
QSlider::groove:horizontal { height: 6px; background: #D0D7DE; border-radius: 3px; }
QSlider::handle:horizontal { background: #0969DA; width: 14px; margin: -4px 0; border-radius: 7px; }
QScrollArea { border: none; background: transparent; }
QScrollBar:vertical {
    background: #E7ECF2; width: 10px; border-radius: 5px; margin: 0px;
}
QScrollBar::handle:vertical {
    background: #B6C0CC; min-height: 24px; border-radius: 5px;
}
QScrollBar::handle:vertical:hover { background: #8C959F; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
"""

MINI_BAR_QSS = """
#barFrame {
    background-color: rgba(22, 26, 34, 242);
    border: 1.5px solid #00B4FF;
    border-radius: 6px;
}
#barFrame QWidget {
    background: transparent;
    color: #E6EDF3;
    font-family: 'Segoe UI';
    font-size: 11px;
}
#barFrame QCheckBox {
    color: #FFFFFF;
    font-size: 11px;
    font-weight: bold;
    spacing: 4px;
    background: transparent;
}
#barFrame QLabel {
    color: #DCE6F2;
    font-size: 11px;
    font-weight: bold;
    background: transparent;
}
#barFrame QPushButton {
    background-color: #2E3644;
    color: #FFFFFF;
    border: 1px solid #414C5E;
    border-radius: 4px;
    padding: 0px;
    font-size: 11px;
    font-weight: bold;
}
#barFrame QPushButton:hover {
    background-color: #0078D7;
    border-color: #58B8FF;
}
#barFrame QPushButton:checked {
    background-color: #0078D7;
    border: 1px solid #66CCFF;
    color: #FFFFFF;
}
"""


def get_menu_qss(is_dark: bool) -> str:
    if is_dark:
        return (
            "QMenu { background: #1F242E; color: #E6EDF3; border: 1px solid #3A424E; padding: 4px; font-size: 12px; }"
            "QMenu::item { padding: 6px 20px 6px 10px; border-radius: 4px; }"
            "QMenu::item:selected { background: #0078D7; color: #FFFFFF; }"
            "QMenu::item:disabled { color: #6E7681; }"
            "QMenu::separator { height: 1px; background: #343B46; margin: 4px 8px; }"
        )
    return (
        "QMenu { background: #FFFFFF; color: #1F2328; border: 1px solid #D0D7DE; padding: 4px; font-size: 12px; }"
        "QMenu::item { padding: 6px 20px 6px 10px; border-radius: 4px; }"
        "QMenu::item:selected { background: #0969DA; color: #FFFFFF; }"
        "QMenu::item:disabled { color: #8C959F; }"
        "QMenu::separator { height: 1px; background: #D0D7DE; margin: 4px 8px; }"
    )


# =============================================================================
# КАСТОМНЫЙ QProxyStyle (КОНТРАСТНЫЕ ГАЛОЧКИ И РАДИОКНОПКИ)
# =============================================================================

class FluentIndicatorStyle(QProxyStyle):
    def __init__(self, base_style=None):
        super().__init__(base_style)
        self.is_dark = True

    def drawPrimitive(self, element, option, painter, widget=None):
        force_dark = bool(widget.property("forceDarkIndicator")) if widget is not None else False
        use_dark = True if force_dark else self.is_dark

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
                border = QColor("#66C2FF")
            else:
                bg = QColor("#12161E") if use_dark else QColor("#FFFFFF")
                border = QColor("#58A6FF") if hover else (
                    QColor("#8B949E") if use_dark else QColor("#6E7781")
                )
            painter.setBrush(bg)
            painter.setPen(QPen(border, 1.8))
            painter.drawRoundedRect(QRectF(box), 3.5, 3.5)

            if checked:
                pen = QPen(
                    QColor("#FFFFFF"),
                    2.1,
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap,
                    Qt.PenJoinStyle.RoundJoin,
                )
                painter.setPen(pen)
                x, y, w, h = box.x(), box.y(), box.width(), box.height()
                painter.drawLine(
                    QPointF(x + w * 0.22, y + h * 0.52),
                    QPointF(x + w * 0.44, y + h * 0.74),
                )
                painter.drawLine(
                    QPointF(x + w * 0.44, y + h * 0.74),
                    QPointF(x + w * 0.78, y + h * 0.28),
                )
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
            bg = QColor("#12161E") if use_dark else QColor("#FFFFFF")
            if checked:
                border = QColor("#3AA0FF") if use_dark else QColor("#0969DA")
            else:
                border = QColor("#58A6FF") if hover else (
                    QColor("#8B949E") if use_dark else QColor("#6E7781")
                )
            painter.setBrush(bg)
            painter.setPen(QPen(border, 2.0))
            painter.drawEllipse(circle)

            if checked:
                dot = circle.adjusted(4.0, 4.0, -4.0, -4.0)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor("#3AA0FF") if use_dark else QColor("#0969DA"))
                painter.drawEllipse(dot)
            painter.restore()
            return

        super().drawPrimitive(element, option, painter, widget)


# =============================================================================
# МОНОХРОМНЫЕ ВЕКТОРНЫЕ ИКОНКИ v3.3 (ЧЁТКИЕ СИЛУЭТЫ ЧЕРЕЗ QPainter)
# =============================================================================

_ICON_CACHE: dict[tuple[str, str, int], QIcon] = {}


def draw_vector_glyph(painter: QPainter, rect: QRectF, name: str, color: str = "#FFFFFF") -> None:
    """Рисует чёткую монохромную векторную иконку-силуэт внутри rect."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    col = QColor(color)
    w, h = rect.width(), rect.height()
    x, y = rect.x(), rect.y()
    cx, cy = rect.center().x(), rect.center().y()
    stroke = max(1.4, min(w, h) * 0.11)
    pen = QPen(col, stroke, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    if name == "grip":
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(col)
        r = max(1.2, min(w, h) * 0.085)
        for gx in (0.34, 0.66):
            for gy in (0.24, 0.50, 0.76):
                painter.drawEllipse(QPointF(x + w * gx, y + h * gy), r, r)

    elif name == "minus":
        painter.drawLine(QPointF(x + w * 0.22, cy), QPointF(x + w * 0.78, cy))

    elif name in ("plus", "add"):
        painter.drawLine(QPointF(x + w * 0.22, cy), QPointF(x + w * 0.78, cy))
        painter.drawLine(QPointF(cx, y + h * 0.22), QPointF(cx, y + h * 0.78))

    elif name == "close":
        painter.drawLine(QPointF(x + w * 0.26, y + h * 0.26), QPointF(x + w * 0.74, y + h * 0.74))
        painter.drawLine(QPointF(x + w * 0.74, y + h * 0.26), QPointF(x + w * 0.26, y + h * 0.74))

    elif name == "check":
        painter.drawLine(QPointF(x + w * 0.20, y + h * 0.52), QPointF(x + w * 0.42, y + h * 0.74))
        painter.drawLine(QPointF(x + w * 0.42, y + h * 0.74), QPointF(x + w * 0.80, y + h * 0.28))

    elif name == "compact":
        font = QFont("Segoe UI", max(7, int(min(w, h) * 0.56)), QFont.Weight.Bold)
        painter.setFont(font)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "Aa")

    elif name == "font_minus":
        font = QFont("Segoe UI", max(7, int(min(w, h) * 0.55)), QFont.Weight.Bold)
        painter.setFont(font)
        painter.drawText(QRectF(x, y + h * 0.08, w * 0.66, h * 0.88), Qt.AlignmentFlag.AlignCenter, "A")
        painter.setPen(QPen(col, max(1.5, stroke * 1.05), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(QPointF(x + w * 0.62, y + h * 0.34), QPointF(x + w * 0.92, y + h * 0.34))

    elif name == "font_plus":
        font = QFont("Segoe UI", max(7, int(min(w, h) * 0.55)), QFont.Weight.Bold)
        painter.setFont(font)
        painter.drawText(QRectF(x, y + h * 0.08, w * 0.66, h * 0.88), Qt.AlignmentFlag.AlignCenter, "A")
        painter.setPen(QPen(col, max(1.5, stroke * 1.05), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(QPointF(x + w * 0.62, y + h * 0.34), QPointF(x + w * 0.92, y + h * 0.34))
        painter.drawLine(QPointF(x + w * 0.77, y + h * 0.19), QPointF(x + w * 0.77, y + h * 0.49))

    elif name == "ai":
        font = QFont("Segoe UI", max(7, int(min(w, h) * 0.52)), QFont.Weight.ExtraBold)
        painter.setFont(font)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "AI")

    elif name in ("eye", "eye_off"):
        path = QPainterPath()
        path.moveTo(x + w * 0.14, cy)
        path.quadTo(cx, y + h * 0.18, x + w * 0.86, cy)
        path.quadTo(cx, y + h * 0.82, x + w * 0.14, cy)
        painter.drawPath(path)
        painter.setBrush(col)
        painter.drawEllipse(QPointF(cx, cy), w * 0.12, h * 0.12)
        if name == "eye_off":
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawLine(QPointF(x + w * 0.20, y + h * 0.80), QPointF(x + w * 0.80, y + h * 0.20))

    elif name == "freeze":
        r = min(w, h) * 0.36
        for deg in (0, 60, 120):
            rad = math.radians(deg)
            dx, dy = math.cos(rad) * r, math.sin(rad) * r
            painter.drawLine(QPointF(cx - dx, cy - dy), QPointF(cx + dx, cy + dy))
            for sign in (-1, 1):
                bx, by = cx + sign * dx * 0.68, cy + sign * dy * 0.68
                for branch_deg in (deg + 42, deg - 42):
                    brad = math.radians(branch_deg)
                    bl = r * 0.28
                    painter.drawLine(
                        QPointF(bx, by),
                        QPointF(bx + sign * math.cos(brad) * bl, by + sign * math.sin(brad) * bl),
                    )

    elif name == "pin_win":
        path = QPainterPath()
        path.moveTo(x + w * 0.64, y + h * 0.30)
        path.lineTo(x + w * 0.35, y + h * 0.59)
        path.arcTo(QRectF(x + w * 0.26, y + h * 0.50, w * 0.24, h * 0.24), 135, 180)
        path.lineTo(x + w * 0.74, y + h * 0.38)
        path.arcTo(QRectF(x + w * 0.48, y + h * 0.16, w * 0.32, h * 0.32), -45, 180)
        path.lineTo(x + w * 0.28, y + h * 0.56)
        painter.drawPath(path)

    elif name == "shot":
        # Чёткий силуэт фотоаппарата: широкий корпус, выступ видоискателя, крупный объектив и точка вспышки
        body = QRectF(x + w * 0.10, y + h * 0.30, w * 0.80, h * 0.54)
        painter.setPen(QPen(col, max(1.5, stroke), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.drawRoundedRect(body, 2.2, 2.2)
        bump = QPolygonF([
            QPointF(x + w * 0.30, y + h * 0.30),
            QPointF(x + w * 0.38, y + h * 0.17),
            QPointF(x + w * 0.62, y + h * 0.17),
            QPointF(x + w * 0.70, y + h * 0.30),
        ])
        painter.setBrush(col)
        painter.drawPolygon(bump)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QPointF(cx, y + h * 0.57), w * 0.18, h * 0.18)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(col)
        painter.drawEllipse(QPointF(x + w * 0.77, y + h * 0.41), w * 0.055, h * 0.055)

    elif name == "copy_all":
        # Два контрастных листа документа с видимыми строками текста
        back = QPainterPath()
        back.moveTo(x + w * 0.34, y + h * 0.24)
        back.lineTo(x + w * 0.34, y + h * 0.12)
        back.lineTo(x + w * 0.84, y + h * 0.12)
        back.lineTo(x + w * 0.84, y + h * 0.68)
        back.lineTo(x + w * 0.70, y + h * 0.68)
        painter.drawPath(back)

        front = QRectF(x + w * 0.16, y + h * 0.28, w * 0.52, h * 0.60)
        painter.drawRoundedRect(front, 1.8, 1.8)
        line_pen = QPen(col, max(1.2, stroke * 0.85), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        painter.setPen(line_pen)
        painter.drawLine(QPointF(x + w * 0.26, y + h * 0.46), QPointF(x + w * 0.58, y + h * 0.46))
        painter.drawLine(QPointF(x + w * 0.26, y + h * 0.62), QPointF(x + w * 0.58, y + h * 0.62))
        painter.drawLine(QPointF(x + w * 0.26, y + h * 0.76), QPointF(x + w * 0.48, y + h * 0.76))

    elif name == "refresh":
        # Круговая стрелка с крупным заполненным треугольным наконечником (чётко отличается от буквы C)
        arc_rect = QRectF(x + w * 0.17, y + h * 0.17, w * 0.66, h * 0.66)
        painter.setPen(QPen(col, max(1.6, stroke * 1.15), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawArc(arc_rect, 48 * 16, 285 * 16)
        arrow = QPolygonF([
            QPointF(x + w * 0.86, y + h * 0.14),
            QPointF(x + w * 0.86, y + h * 0.44),
            QPointF(x + w * 0.56, y + h * 0.39),
        ])
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(col)
        painter.drawPolygon(arrow)

    elif name == "timer":
        # Часы / таймер автообновления
        painter.drawEllipse(QRectF(x + w * 0.16, y + h * 0.18, w * 0.68, h * 0.68))
        painter.drawLine(QPointF(cx, y + h * 0.52), QPointF(cx, y + h * 0.30))
        painter.drawLine(QPointF(cx, y + h * 0.52), QPointF(x + w * 0.66, y + h * 0.58))
        painter.drawLine(QPointF(x + w * 0.38, y + h * 0.10), QPointF(x + w * 0.62, y + h * 0.10))

    elif name == "globe":
        # Глобус для «Режим перевода и ИИ»
        r = QRectF(x + w * 0.15, y + h * 0.15, w * 0.70, h * 0.70)
        painter.drawEllipse(r)
        painter.drawEllipse(QRectF(x + w * 0.33, y + h * 0.15, w * 0.34, h * 0.70))
        painter.drawLine(QPointF(x + w * 0.16, cy), QPointF(x + w * 0.84, cy))

    elif name == "settings":
        r_in = min(w, h) * 0.15
        r_out = min(w, h) * 0.34
        painter.drawEllipse(QPointF(cx, cy), r_in, r_in)
        painter.drawEllipse(QPointF(cx, cy), r_out * 0.78, r_out * 0.78)
        for deg in range(0, 360, 45):
            rad = math.radians(deg)
            painter.drawLine(
                QPointF(cx + math.cos(rad) * r_out * 0.78, cy + math.sin(rad) * r_out * 0.78),
                QPointF(cx + math.cos(rad) * r_out * 1.08, cy + math.sin(rad) * r_out * 1.08),
            )

    elif name == "help":
        painter.drawEllipse(QRectF(x + w * 0.14, y + h * 0.14, w * 0.72, h * 0.72))
        font = QFont("Segoe UI", max(7, int(min(w, h) * 0.52)), QFont.Weight.Bold)
        painter.setFont(font)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "?")

    elif name == "sun":
        r = min(w, h) * 0.20
        painter.drawEllipse(QPointF(cx, cy), r, r)
        for deg in range(0, 360, 45):
            rad = math.radians(deg)
            painter.drawLine(
                QPointF(cx + math.cos(rad) * r * 1.5, cy + math.sin(rad) * r * 1.5),
                QPointF(cx + math.cos(rad) * r * 2.1, cy + math.sin(rad) * r * 2.1),
            )

    elif name == "moon":
        outer = QPainterPath()
        outer.addEllipse(QPointF(cx, cy), min(w, h) * 0.34, min(w, h) * 0.34)
        inner = QPainterPath()
        inner.addEllipse(QPointF(cx + w * 0.14, cy - h * 0.10), min(w, h) * 0.28, min(w, h) * 0.28)
        path = outer.subtracted(inner)
        painter.setBrush(col)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawPath(path)

    elif name == "pin":
        painter.drawLine(QPointF(x + w * 0.34, y + h * 0.22), QPointF(x + w * 0.66, y + h * 0.22))
        painter.drawLine(QPointF(x + w * 0.39, y + h * 0.22), QPointF(x + w * 0.34, y + h * 0.54))
        painter.drawLine(QPointF(x + w * 0.61, y + h * 0.22), QPointF(x + w * 0.66, y + h * 0.54))
        painter.drawLine(QPointF(x + w * 0.24, y + h * 0.54), QPointF(x + w * 0.76, y + h * 0.54))
        painter.drawLine(QPointF(cx, y + h * 0.54), QPointF(cx, y + h * 0.84))

    elif name == "eyedropper":
        painter.drawLine(QPointF(x + w * 0.22, y + h * 0.78), QPointF(x + w * 0.64, y + h * 0.36))
        painter.drawLine(QPointF(x + w * 0.52, y + h * 0.24), QPointF(x + w * 0.76, y + h * 0.48))
        painter.drawEllipse(QPointF(x + w * 0.72, y + h * 0.28), w * 0.13, h * 0.13)

    elif name == "heart":
        path = QPainterPath()
        path.moveTo(cx, y + h * 0.78)
        path.cubicTo(x + w * 0.08, y + h * 0.52, x + w * 0.14, y + h * 0.18, cx, y + h * 0.34)
        path.cubicTo(x + w * 0.86, y + h * 0.18, x + w * 0.92, y + h * 0.52, cx, y + h * 0.78)
        painter.drawPath(path)

    elif name == "region":
        r = QRectF(x + w * 0.18, y + h * 0.22, w * 0.64, h * 0.56)
        painter.setPen(QPen(col, stroke, Qt.PenStyle.DashLine))
        painter.drawRect(r)

    elif name == "fullscreen":
        for sx, sy, dx, dy in (
            (0.18, 0.18, 0.22, 0.22),
            (0.82, 0.18, -0.22, 0.22),
            (0.18, 0.82, 0.22, -0.22),
            (0.82, 0.82, -0.22, -0.22),
        ):
            painter.drawLine(QPointF(x + w * sx, y + h * sy), QPointF(x + w * (sx + dx), y + h * sy))
            painter.drawLine(QPointF(x + w * sx, y + h * sy), QPointF(x + w * sx, y + h * (sy + dy)))

    elif name == "dict":
        painter.drawRoundedRect(QRectF(x + w * 0.20, y + h * 0.16, w * 0.60, h * 0.68), 2.0, 2.0)
        painter.drawLine(QPointF(x + w * 0.34, y + h * 0.16), QPointF(x + w * 0.34, y + h * 0.84))
        painter.drawLine(QPointF(x + w * 0.44, y + h * 0.38), QPointF(x + w * 0.70, y + h * 0.38))
        painter.drawLine(QPointF(x + w * 0.44, y + h * 0.54), QPointF(x + w * 0.66, y + h * 0.54))

    elif name == "profile":
        painter.drawRoundedRect(QRectF(x + w * 0.16, y + h * 0.20, w * 0.68, h * 0.60), 2.0, 2.0)
        painter.drawLine(QPointF(x + w * 0.46, y + h * 0.20), QPointF(x + w * 0.46, y + h * 0.80))
        painter.drawLine(QPointF(x + w * 0.46, y + h * 0.50), QPointF(x + w * 0.84, y + h * 0.50))

    elif name == "swap":
        painter.drawLine(QPointF(x + w * 0.20, y + h * 0.38), QPointF(x + w * 0.80, y + h * 0.38))
        painter.drawLine(QPointF(x + w * 0.65, y + h * 0.24), QPointF(x + w * 0.80, y + h * 0.38))
        painter.drawLine(QPointF(x + w * 0.80, y + h * 0.64), QPointF(x + w * 0.20, y + h * 0.64))
        painter.drawLine(QPointF(x + w * 0.35, y + h * 0.78), QPointF(x + w * 0.20, y + h * 0.64))

    elif name == "trash":
        painter.drawLine(QPointF(x + w * 0.22, y + h * 0.28), QPointF(x + w * 0.78, y + h * 0.28))
        painter.drawLine(QPointF(x + w * 0.40, y + h * 0.18), QPointF(x + w * 0.60, y + h * 0.18))
        painter.drawRect(QRectF(x + w * 0.28, y + h * 0.28, w * 0.44, h * 0.54))
        painter.drawLine(QPointF(x + w * 0.43, y + h * 0.40), QPointF(x + w * 0.43, y + h * 0.70))
        painter.drawLine(QPointF(x + w * 0.57, y + h * 0.40), QPointF(x + w * 0.57, y + h * 0.70))

    elif name == "quit":
        painter.drawArc(QRectF(x + w * 0.20, y + h * 0.24, w * 0.60, h * 0.60), 125 * 16, 290 * 16)
        painter.drawLine(QPointF(cx, y + h * 0.14), QPointF(cx, y + h * 0.48))

    else:
        painter.drawEllipse(QPointF(cx, cy), min(w, h) * 0.25, min(w, h) * 0.25)

    painter.restore()


def make_vector_icon(name: str, color: str = "#FFFFFF", size: int = 18) -> QIcon:
    key = (name, color.lower(), size)
    cached = _ICON_CACHE.get(key)
    if cached is not None:
        return cached
    scale = 2
    pm = QPixmap(size * scale, size * scale)
    pm.fill(Qt.GlobalColor.transparent)
    pm.setDevicePixelRatio(scale)
    painter = QPainter(pm)
    draw_vector_glyph(painter, QRectF(0, 0, size, size), name, color)
    painter.end()
    icon = QIcon(pm)
    _ICON_CACHE[key] = icon
    return icon


# =============================================================================
# КАСТОМНЫЕ СЧЁТЧИКИ (− / + ВМЕСТО СЛОМАННЫХ СТРЕЛОК QSpinBox В WINDOWS 11)
# =============================================================================

class IntCounter(QWidget):
    """Числовой счётчик: кнопка [−] слева, поле без стрелок по центру, [+] справа."""

    valueChanged = pyqtSignal(int)

    def __init__(
        self,
        minimum: int = 0,
        maximum: int = 100,
        value: int = 0,
        suffix: str = "",
        step: int = 1,
        parent=None,
    ):
        super().__init__(parent)
        self._step = max(1, int(step))
        self._icon_color = "#E6EDF3"

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)

        self.btn_minus = QPushButton()
        self.btn_minus.setFixedSize(26, 26)
        self.btn_minus.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_minus.clicked.connect(lambda: self.setValue(self.value() - self._step))

        self.spin = QSpinBox()
        self.spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.spin.setRange(minimum, maximum)
        self.spin.setValue(value)
        if suffix:
            self.spin.setSuffix(suffix)
        self.spin.setFixedHeight(26)
        self.spin.setMinimumWidth(54)
        self.spin.valueChanged.connect(self.valueChanged.emit)

        self.btn_plus = QPushButton()
        self.btn_plus.setFixedSize(26, 26)
        self.btn_plus.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_plus.clicked.connect(lambda: self.setValue(self.value() + self._step))

        lay.addWidget(self.btn_minus)
        lay.addWidget(self.spin)
        lay.addWidget(self.btn_plus)
        self.update_icon_theme(True)

    def update_icon_theme(self, is_dark: bool) -> None:
        self._icon_color = "#FFFFFF" if is_dark else "#1F2328"
        self.btn_minus.setIcon(make_vector_icon("minus", self._icon_color, 14))
        self.btn_minus.setIconSize(QSize(14, 14))
        self.btn_plus.setIcon(make_vector_icon("plus", self._icon_color, 14))
        self.btn_plus.setIconSize(QSize(14, 14))

    def value(self) -> int:
        return int(self.spin.value())

    def setValue(self, val: int) -> None:
        clamped = max(self.spin.minimum(), min(self.spin.maximum(), int(val)))
        if clamped != self.spin.value():
            self.spin.setValue(clamped)

    def setRange(self, minimum: int, maximum: int) -> None:
        self.spin.setRange(minimum, maximum)


class IntervalCounter(QWidget):
    """Счётчик интервала автообновления по нелинейной шкале (0.15с → 0.2с → ... → 60с)."""

    valueChanged = pyqtSignal(float)

    def __init__(self, value: float = 3.0, parent=None):
        super().__init__(parent)
        self._value = clamp_interval(value)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)

        self.btn_minus = QPushButton()
        self.btn_minus.setFixedSize(26, 26)
        self.btn_minus.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_minus.clicked.connect(lambda: self._shift(-1))

        self.edit = QLineEdit(format_interval(self._value))
        self.edit.setReadOnly(True)
        self.edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.edit.setFixedSize(58, 26)

        self.btn_plus = QPushButton()
        self.btn_plus.setFixedSize(26, 26)
        self.btn_plus.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_plus.clicked.connect(lambda: self._shift(1))

        lay.addWidget(self.btn_minus)
        lay.addWidget(self.edit)
        lay.addWidget(self.btn_plus)
        self.update_icon_theme(True)

    def update_icon_theme(self, is_dark: bool) -> None:
        color = "#FFFFFF" if is_dark else "#1F2328"
        self.btn_minus.setIcon(make_vector_icon("minus", color, 14))
        self.btn_minus.setIconSize(QSize(14, 14))
        self.btn_plus.setIcon(make_vector_icon("plus", color, 14))
        self.btn_plus.setIconSize(QSize(14, 14))

    def _shift(self, delta: int) -> None:
        new_val = step_interval(self._value, delta)
        if new_val != self._value:
            self._value = new_val
            self.edit.setText(format_interval(self._value))
            self.valueChanged.emit(self._value)

    def value(self) -> float:
        return self._value

    def setValue(self, val: float) -> None:
        clamped = clamp_interval(val)
        if clamped != self._value:
            self._value = clamped
            self.edit.setText(format_interval(self._value))
            self.valueChanged.emit(self._value)
        else:
            self.edit.setText(format_interval(self._value))


# =============================================================================
# ЭКРАННАЯ ПИПЕТКА И ПАЛИТРА С ЖИВЫМ ПРЕДПРОСМОТРОМ
# =============================================================================

class ScreenEyedropper(QWidget):
    """Полноэкранная пипетка с лупой 9x9 пикселей для захвата цвета с экрана."""

    color_picked = pyqtSignal(str)
    cancelled = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setMouseTracking(True)
        self._virtual_geo = QRect()
        self._snapshot: Optional[QPixmap] = None
        self._image = None
        self._dpr = 1.0
        self._cursor_local = QPoint()
        self._current_color = QColor("#FFFFFF")

    def start(self) -> None:
        screens = QGuiApplication.screens()
        vgeo = QRect()
        max_dpr = 1.0
        for scr in screens:
            vgeo = vgeo.united(scr.geometry())
            max_dpr = max(max_dpr, float(scr.devicePixelRatio()))
        self._virtual_geo = vgeo
        self._dpr = max_dpr

        phys_w = max(1, int(round(vgeo.width() * max_dpr)))
        phys_h = max(1, int(round(vgeo.height() * max_dpr)))
        pm = QPixmap(phys_w, phys_h)
        pm.fill(QColor(0, 0, 0))
        pm.setDevicePixelRatio(max_dpr)

        painter = QPainter(pm)
        for scr in screens:
            g = scr.geometry()
            grab = scr.grabWindow(0, 0, 0, g.width(), g.height())
            painter.drawPixmap(
                QRect(g.x() - vgeo.x(), g.y() - vgeo.y(), g.width(), g.height()), grab
            )
        painter.end()

        self._snapshot = pm
        self._image = pm.toImage()
        self.setGeometry(vgeo)
        self.show()
        self.raise_()
        self.activateWindow()

    def _sample_at(self, local_pos: QPoint) -> QColor:
        if self._image is None:
            return QColor("#FFFFFF")
        px = max(0, min(self._image.width() - 1, int(round(local_pos.x() * self._dpr))))
        py = max(0, min(self._image.height() - 1, int(round(local_pos.y() * self._dpr))))
        return self._image.pixelColor(px, py)

    def mouseMoveEvent(self, event) -> None:
        self._cursor_local = event.pos()
        self._current_color = self._sample_at(self._cursor_local)
        self.update()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            col = self._sample_at(event.pos())
            self.hide()
            self.color_picked.emit(col.name())
        elif event.button() == Qt.MouseButton.RightButton:
            self.hide()
            self.cancelled.emit()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            self.cancelled.emit()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        if self._snapshot is not None:
            painter.drawPixmap(self.rect(), self._snapshot)

        if self._image is None:
            return

        cell = 11
        grid_n = 9
        box_size = cell * grid_n
        lx = self._cursor_local.x() + 20
        ly = self._cursor_local.y() + 20
        if lx + box_size + 10 > self.width():
            lx = self._cursor_local.x() - box_size - 20
        if ly + box_size + 36 > self.height():
            ly = self._cursor_local.y() - box_size - 44

        bg_rect = QRect(lx - 4, ly - 4, box_size + 8, box_size + 32)
        painter.fillRect(bg_rect, QColor(20, 24, 32, 235))
        painter.setPen(QPen(QColor("#00B4FF"), 1.5))
        painter.drawRect(bg_rect)

        cpx = int(round(self._cursor_local.x() * self._dpr))
        cpy = int(round(self._cursor_local.y() * self._dpr))
        half = grid_n // 2
        for dy in range(-half, half + 1):
            for dx in range(-half, half + 1):
                sx = max(0, min(self._image.width() - 1, cpx + dx))
                sy = max(0, min(self._image.height() - 1, cpy + dy))
                pcol = self._image.pixelColor(sx, sy)
                r = QRect(lx + (dx + half) * cell, ly + (dy + half) * cell, cell, cell)
                painter.fillRect(r, pcol)

        center_rect = QRect(lx + half * cell, ly + half * cell, cell, cell)
        painter.setPen(QPen(QColor("#FFFFFF"), 2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(center_rect)

        info_rect = QRect(lx, ly + box_size + 4, box_size, 22)
        painter.fillRect(QRect(lx, ly + box_size + 6, 18, 18), self._current_color)
        painter.setPen(QColor("#FFFFFF"))
        painter.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        painter.drawText(
            info_rect.adjusted(24, 0, 0, 0),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            self._current_color.name().upper(),
        )


class LiveColorPickerDialog(QDialog):
    """Палитра выбора цвета с пипеткой и обновлением плашек на экране в реальном времени."""

    color_preview = pyqtSignal(str)

    def __init__(self, initial_hex: str, title: str = "Выбор цвета", is_dark: bool = True, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self._initial_hex = QColor(initial_hex).name()
        self._selected_hex = self._initial_hex
        self._is_dark = is_dark
        self._eyedropper: Optional[ScreenEyedropper] = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)

        self.color_dlg = QColorDialog(QColor(self._initial_hex), self)
        self.color_dlg.setWindowFlags(Qt.WindowType.Widget)
        self.color_dlg.setOption(QColorDialog.ColorDialogOption.DontUseNativeDialog, True)
        self.color_dlg.setOption(QColorDialog.ColorDialogOption.NoButtons, True)
        self.color_dlg.currentColorChanged.connect(self._on_live_color)
        lay.addWidget(self.color_dlg)

        bottom = QHBoxLayout()
        self.btn_pipette = QPushButton("  Пипетка с экрана")
        icon_col = "#FFFFFF" if is_dark else "#1F2328"
        self.btn_pipette.setIcon(make_vector_icon("eyedropper", icon_col, 16))
        self.btn_pipette.setIconSize(QSize(16, 16))
        self.btn_pipette.clicked.connect(self._start_pipette)

        self.lbl_hex = QLabel(self._selected_hex.upper())
        self.lbl_hex.setStyleSheet("font-weight: bold; padding: 0 8px;")

        self.btn_ok = QPushButton("Применить")
        self.btn_ok.setStyleSheet(
            "QPushButton { background: #1F6FEB; color: white; border-color: #388BFD; font-weight: bold; }"
            "QPushButton:hover { background: #388BFD; }"
        )
        self.btn_ok.clicked.connect(self.accept)

        self.btn_cancel = QPushButton("Отмена")
        self.btn_cancel.clicked.connect(self.reject)

        bottom.addWidget(self.btn_pipette)
        bottom.addWidget(self.lbl_hex)
        bottom.addStretch(1)
        bottom.addWidget(self.btn_ok)
        bottom.addWidget(self.btn_cancel)
        lay.addLayout(bottom)

    def _on_live_color(self, color: QColor) -> None:
        if color.isValid():
            self._selected_hex = color.name()
            self.lbl_hex.setText(self._selected_hex.upper())
            self.color_preview.emit(self._selected_hex)

    def _start_pipette(self) -> None:
        self.hide()
        self._eyedropper = ScreenEyedropper()
        self._eyedropper.color_picked.connect(self._on_pipette_picked)
        self._eyedropper.cancelled.connect(self._on_pipette_cancelled)
        self._eyedropper.start()

    def _on_pipette_picked(self, hex_color: str) -> None:
        self.show()
        self.raise_()
        self.activateWindow()
        self.color_dlg.setCurrentColor(QColor(hex_color))
        self._on_live_color(QColor(hex_color))

    def _on_pipette_cancelled(self) -> None:
        self.show()
        self.raise_()
        self.activateWindow()

    def reject(self) -> None:
        self.color_preview.emit(self._initial_hex)
        super().reject()

    def selected_hex(self) -> str:
        return self._selected_hex