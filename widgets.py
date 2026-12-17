"""Look and small building blocks: the two colour themes and the custom widgets."""
from __future__ import annotations

from string import Template

from PyQt5.QtCore import (QEasingCurve, QPoint, QPropertyAnimation, QRectF, QSize, Qt,
                          pyqtProperty, pyqtSignal)
from PyQt5.QtGui import (QColor, QFont, QGuiApplication, QIcon, QPainter, QPainterPath, QPen,
                         QPixmap)
from PyQt5.QtWidgets import (QAbstractButton, QApplication, QFrame, QHBoxLayout, QLabel,
                             QToolButton, QWidget)

THEMES = {
    "light": dict(
        bg="#f1f2f4", card="#ffffff", line="#e2e5ea", ink="#10141a", muted="#5b6470",
        faint="#8b939f", hover="#f5f6f8", press="#eceef1",
        accent="#bf3a2b", accent_soft="#fbeeeb", on_accent="#ffffff",
        ok="#1b7f46", ok_soft="#e4f3ea", warn="#96590a", warn_soft="#fcf0d9",
        idle="#5b6470", idle_soft="#e9ebee", bad="#b3261e", bad_soft="#fbe9e7",
        control="#151a22", control_hover="#2b323d", on_control="#ffffff",
        track="#c9ced6", knob="#ffffff",
    ),
    "dark": dict(
        bg="#0d1014", card="#15191f", line="#262c35", ink="#eceff3", muted="#9aa3b0",
        faint="#6c7582", hover="#1b2028", press="#222831",
        accent="#ec5e48", accent_soft="#2a1613", on_accent="#ffffff",
        ok="#4fcf88", ok_soft="#11281b", warn="#f0b451", warn_soft="#2b210e",
        idle="#9aa3b0", idle_soft="#1d222a", bad="#ff8a7d", bad_soft="#2c1512",
        control="#e9ecf1", control_hover="#ffffff", on_control="#12161b",
        track="#3b434e", knob="#c9cfd8",
    ),
}
colors = dict(THEMES["light"])  # the palette in use; updated in place by apply_theme

STYLE = Template("""
QWidget { color: $ink; font-family: "Segoe UI Variable Text", "Segoe UI"; font-size: 13px; }
#window, QDialog { background: $bg; }
QLabel { background: transparent; }
QToolTip { color: $ink; background: $card; border: 1px solid $line; padding: 4px 6px; }

#card { background: $card; border: 1px solid $line; border-radius: 14px; }
#divider { background: $line; border: 0; min-height: 1px; max-height: 1px; }
#appTitle { font-family: "Segoe UI Variable Display", "Segoe UI"; font-size: 17px; font-weight: 600; }
#eyebrow { color: $muted; font-size: 11px; font-weight: 600; }
#muted { color: $muted; }
#small { color: $muted; font-size: 12px; }

#clock { font-family: "Bahnschrift", "Segoe UI"; font-size: 84px; font-weight: 600; }
#phase { color: $muted; font-size: 14px; }
#next { background: $accent_soft; border-radius: 10px; }
#nextLabel { font-size: 18px; font-weight: 600; }
#nextCount { font-family: "Bahnschrift", "Segoe UI"; font-size: 30px; font-weight: 600; color: $accent; }
#rowLabel { font-size: 13.5px; }
#rowTime { color: $muted; }
#rowCount { font-family: "Bahnschrift", "Segoe UI"; font-size: 15px; font-weight: 600; }

#title { font-family: "Segoe UI Variable Display", "Segoe UI"; font-size: 22px; font-weight: 600; }
#stepNumber { background: $idle_soft; color: $ink; border-radius: 12px; font-weight: 600;
              min-width: 24px; max-width: 24px; min-height: 24px; max-height: 24px; }
#stepDone { background: $ok_soft; color: $ok; border-radius: 12px; font-weight: 600;
            min-width: 24px; max-width: 24px; min-height: 24px; max-height: 24px; }
#stepName { font-size: 14px; font-weight: 600; }
#code { font-family: "Cascadia Mono", "Consolas"; font-size: 12px; background: $idle_soft;
        border-radius: 5px; padding: 2px 6px; }
#good { color: $ok; }
#bad { color: $bad; }

#alertName { font-size: 14px; font-weight: 600; }
#value { font-family: "Bahnschrift", "Segoe UI"; font-size: 15px; font-weight: 600; }

QPushButton { background: $card; border: 1px solid $line; border-radius: 8px;
              padding: 6px 13px; font-weight: 600; }
QPushButton:hover { background: $hover; }
QPushButton:pressed { background: $press; }
QPushButton:focus { border-color: $accent; }
QPushButton#primary { background: $control; border-color: $control; color: $on_control; }
QPushButton#primary:hover, QPushButton#primary:pressed { background: $control_hover; border-color: $control_hover; }
QPushButton#primary:focus { border-color: $accent; }
QPushButton#quiet { border-color: transparent; background: transparent; color: $muted; padding: 6px 8px; }
QPushButton#quiet:hover { color: $ink; background: $press; }
QPushButton#quiet:focus { border-color: $accent; }

QToolButton { background: $card; border: 1px solid $line; border-radius: 6px; font-size: 15px;
              font-weight: 600; padding: 0 0 2px 0; }
QToolButton:hover { background: $hover; }
QToolButton:pressed { background: $press; }
QToolButton:focus { border-color: $accent; }
QToolButton:disabled { color: $faint; }

QSlider::groove:horizontal { height: 4px; border-radius: 2px; background: $track; }
QSlider::sub-page:horizontal { height: 4px; border-radius: 2px; background: $control; }
QSlider::handle:horizontal { width: 14px; height: 14px; margin: -7px 0; border-radius: 9px;
                             background: $card; border: 2px solid $control; }
""")


def apply_theme(app: QApplication, name: str) -> None:
    colors.clear()
    colors.update(THEMES.get(name, THEMES["light"]))
    app.setStyleSheet(STYLE.substitute(colors))


def blend(start: str, end: str, amount: float) -> QColor:
    """The colour `amount` (0..1) of the way from `start` to `end`."""
    a, b = QColor(start), QColor(end)
    return QColor(*(round(x + (y - x) * amount)
                    for x, y in ((a.red(), b.red()), (a.green(), b.green()), (a.blue(), b.blue()))))


def round_icon(icon: QIcon, size: int) -> QPixmap:
    """The app icon cropped to a circle, so its square corners do not show."""
    ratio = QGuiApplication.primaryScreen().devicePixelRatio()
    source = icon.pixmap(QSize(128, 128)).scaled(
        round(size * ratio), round(size * ratio), Qt.KeepAspectRatio, Qt.SmoothTransformation)
    result = QPixmap(source.size())
    result.fill(Qt.transparent)
    painter = QPainter(result)
    painter.setRenderHint(QPainter.Antialiasing)
    path = QPainterPath()
    path.addEllipse(QRectF(result.rect()))
    painter.setClipPath(path)
    painter.drawPixmap(0, 0, source)
    painter.end()
    result.setDevicePixelRatio(ratio)
    return result


def label(text: str = "", name: str = "", wrap: bool = False) -> QLabel:
    widget = QLabel(text)
    if name:
        widget.setObjectName(name)
    widget.setWordWrap(wrap)
    return widget


def restyle(widget: QWidget, name: str) -> None:
    """Give a widget another style name (say muted -> good) and apply it."""
    if widget.objectName() != name:
        widget.setObjectName(name)
        widget.style().unpolish(widget)
        widget.style().polish(widget)


def eyebrow(text: str) -> QLabel:
    widget = label(text.upper(), "eyebrow")
    font = widget.font()
    font.setLetterSpacing(QFont.AbsoluteSpacing, 1.0)
    widget.setFont(font)
    return widget


def divider() -> QFrame:
    line = QFrame()
    line.setObjectName("divider")
    return line


def card(layout) -> QFrame:
    frame = QFrame()
    frame.setObjectName("card")
    frame.setLayout(layout)
    return frame


class Switch(QAbstractButton):
    """An on/off switch. Space or a click toggles it."""

    def __init__(self, name: str, checked: bool = False):
        super().__init__()
        self.setCheckable(True)
        self.setChecked(checked)
        self.setAccessibleName(name)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setFixedSize(46, 30)  # 40x24 track plus room for the focus ring
        self._slide = 1.0 if checked else 0.0
        self._animation = QPropertyAnimation(self, b"slide", self)
        self._animation.setDuration(130)
        self._animation.setEasingCurve(QEasingCurve.OutCubic)
        self.toggled.connect(self._on_toggled)

    def _on_toggled(self, checked: bool) -> None:
        target = 1.0 if checked else 0.0
        if not self.isVisible():
            self.slide = target
            return
        self._animation.stop()
        self._animation.setStartValue(self._slide)
        self._animation.setEndValue(target)
        self._animation.start()

    def _get_slide(self) -> float:
        return self._slide

    def _set_slide(self, value: float) -> None:
        self._slide = value
        self.update()

    slide = pyqtProperty(float, _get_slide, _set_slide)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(blend(colors["track"], colors["control"], self._slide))
        painter.drawRoundedRect(QRectF(3, 3, 40, 24), 12, 12)
        painter.setBrush(blend(colors["knob"], colors["on_control"], self._slide))
        painter.drawEllipse(QRectF(6 + 16 * self._slide, 6, 18, 18))
        if self.hasFocus():
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor(colors["accent"]), 1.5))
            painter.drawRoundedRect(QRectF(1, 1, 44, 28), 14, 14)


class Stepper(QWidget):
    """A number with minus and plus buttons."""

    changed = pyqtSignal(int)

    def __init__(self, name: str, value: int, low: int, high: int, show=str):
        super().__init__()
        self._value, self._low, self._high, self._show = value, low, high, show
        self._text = label(name="value")
        self._text.setAlignment(Qt.AlignCenter)
        self._text.setMinimumWidth(54)
        self._minus, self._plus = QToolButton(), QToolButton()
        for button, text, step, verb in ((self._minus, "−", -1, "Decrease"),
                                         (self._plus, "+", 1, "Increase")):
            button.setText(text)
            button.setFixedSize(26, 26)
            button.setAutoRepeat(True)
            button.setAccessibleName(f"{verb} {name}")
            button.clicked.connect(lambda _=False, step=step: self.set_value(self._value + step))
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(2)
        row.addWidget(self._minus)
        row.addWidget(self._text)
        row.addWidget(self._plus)
        self._render()

    def value(self) -> int:
        return self._value

    def set_value(self, value: int, announce: bool = True) -> None:
        value = min(max(value, self._low), self._high)
        if value == self._value:
            return
        self._value = value
        self._render()
        if announce:
            self.changed.emit(value)

    def _render(self) -> None:
        self._text.setText(self._show(self._value))
        self._minus.setEnabled(self._value > self._low)
        self._plus.setEnabled(self._value < self._high)


class Overlay(QWidget):
    """A small always-on-top strip: match clock, next alert, countdown.

    It is an ordinary window that sits above a borderless-window game. It never
    takes keyboard focus, and it can be dragged anywhere.
    """

    moved = pyqtSignal(QPoint)

    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                         | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setFixedSize(292, 46)
        self.setCursor(Qt.SizeAllCursor)
        self.setToolTip("Drag to move")
        self._clock, self._label, self._count, self._urgent = "--:--", "Waiting for Dota 2", "", False
        self._grab: QPoint | None = None

    def show_state(self, clock: str, text: str, count: str = "", urgent: bool = False) -> None:
        new = (clock, text, count, urgent)
        if new != (self._clock, self._label, self._count, self._urgent):
            self._clock, self._label, self._count, self._urgent = new
            self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor(255, 255, 255, 34), 1))
        painter.setBrush(QColor(11, 14, 18, 218))
        painter.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1), 12, 12)

        digits = QFont("Bahnschrift")
        digits.setPixelSize(21)
        digits.setWeight(QFont.DemiBold)
        painter.setFont(digits)
        painter.setPen(QColor("#ffffff"))
        painter.drawText(QRectF(14, 0, 66, self.height()), Qt.AlignVCenter | Qt.AlignLeft, self._clock)

        painter.setPen(QPen(QColor(255, 255, 255, 46), 1))
        painter.drawLine(84, 12, 84, self.height() - 12)

        text = QFont("Segoe UI")
        text.setPixelSize(13)
        painter.setFont(text)
        painter.setPen(QColor("#d3d8df"))
        room = self.width() - 96 - (62 if self._count else 12)
        painter.drawText(QRectF(96, 0, room, self.height()), Qt.AlignVCenter | Qt.AlignLeft,
                         painter.fontMetrics().elidedText(self._label, Qt.ElideRight, int(room)))

        if self._count:
            digits.setPixelSize(17)
            painter.setFont(digits)
            painter.setPen(QColor("#ff7a63" if self._urgent else "#ffffff"))
            painter.drawText(QRectF(self.width() - 64, 0, 50, self.height()),
                             Qt.AlignVCenter | Qt.AlignRight, self._count)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._grab = event.globalPos() - self.pos()

    def mouseMoveEvent(self, event) -> None:
        if self._grab is not None:
            self.move(event.globalPos() - self._grab)

    def mouseReleaseEvent(self, event) -> None:
        if self._grab is not None:
            self._grab = None
            self.moved.emit(self.pos())
