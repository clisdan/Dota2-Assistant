"""Dota 2 Assistant: spoken reminders for key Dota 2 timings.

Dota 2 sends the match clock to this app through Game State Integration. The app
checks the clock against the alert schedule in `timings.py` and speaks the alerts
that are due, so the player does not have to watch the clock.

Run with:  python Dota2Assistant.py
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

from PyQt5.QtCore import QEvent, QObject, QPoint, QSettings, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QGuiApplication, QIcon
from PyQt5.QtWidgets import (QApplication, QDialog, QFileDialog, QFrame, QGridLayout,
                             QHBoxLayout, QLabel, QLayout, QPushButton, QSlider,
                             QStackedWidget, QVBoxLayout, QWidget)

import gsi
from timings import AlertEngine, Timings, format_clock, upcoming
from voice import Speaker
from widgets import (Overlay, Stepper, Switch, apply_theme, card, colors, divider, eyebrow,
                     label, restyle, round_icon)

APP_NAME = "Dota 2 Assistant"
VERSION = "2.0"

# Dota sends a heartbeat every 10 seconds even in the menu. Longer silence than
# this means the game is closed or not set up.
CONNECTION_TIMEOUT = 25.0

# name, settings key, default
ALERTS = (
    ("Stack camps", "stack", True),
    ("Power runes", "power", True),
    ("Wisdom shrines", "wisdom", True),
    ("Tormentor", "tormentor", True),
    ("Creep drag", "drag", False),
)


def resource(name: str) -> Path:
    """A file shipped with the app, both from source and inside the packaged .exe."""
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / name


class TimingsDialog(QDialog):
    """Lets the player correct the schedule when a game patch moves a timing."""

    changed = pyqtSignal()

    ROWS = (  # name, then the Timings field behind each column (None: no such setting)
        ("Power runes", "power_first", "power_every", "power_lead"),
        ("Wisdom shrines", "wisdom_first", "wisdom_every", "wisdom_lead"),
        ("Tormentor", "tormentor_first", None, "tormentor_lead"),
    )

    def __init__(self, timings: Timings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Timings")
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        self._timings = timings
        self._steppers: dict[str, Stepper] = {}

        grid = QGridLayout()
        grid.setHorizontalSpacing(22)
        grid.setVerticalSpacing(10)
        for column, text in enumerate(("First at", "Then every", "Warn before"), start=1):
            grid.addWidget(eyebrow(text), 0, column, Qt.AlignHCenter)
        shows = (lambda v: f"{v}:00", lambda v: f"{v} min", lambda v: f"{v} s")
        for row, (name, *names) in enumerate(self.ROWS, start=1):
            grid.addWidget(label(name, "alertName"), row, 0)
            for column, (field, show) in enumerate(zip(names, shows), start=1):
                if field is None:
                    once = label("once", "muted")
                    once.setAlignment(Qt.AlignCenter)
                    grid.addWidget(once, row, column)
                else:
                    grid.addWidget(self._stepper(f"{name}, {field.split('_')[1]}", field, show), row, column)

        grid.addWidget(divider(), 4, 0, 1, 4)
        grid.addWidget(eyebrow("Warn at"), 5, 1, Qt.AlignHCenter)
        grid.addWidget(eyebrow("Stack at"), 5, 2, Qt.AlignHCenter)
        grid.addWidget(label("Stack camps", "alertName"), 6, 0)
        second = lambda v: f":{v:02d}"
        grid.addWidget(self._stepper("Stack camps, warning second", "stack_warn", second), 6, 1)
        grid.addWidget(self._stepper("Stack camps, stack second", "stack_go", second), 6, 2)
        grid.addWidget(label("each minute", "muted"), 6, 3, Qt.AlignCenter)

        reset = QPushButton("Reset to defaults")
        reset.clicked.connect(self._reset)
        done = QPushButton("Done")
        done.setObjectName("primary")
        done.setDefault(True)
        done.clicked.connect(self.accept)
        buttons = QHBoxLayout()
        buttons.addWidget(reset)
        buttons.addStretch(1)
        buttons.addWidget(done)

        body = QVBoxLayout(self)
        body.setContentsMargins(24, 22, 24, 20)
        body.setSpacing(16)
        body.addWidget(label("Timings", "title"))
        body.addWidget(label("Game patches move these now and then. If an alert comes at the "
                             "wrong time,\ncorrect it here. Changes apply straight away.", "muted"))
        body.addWidget(card(self._padded(grid)))
        body.addLayout(buttons)
        body.setSizeConstraint(QLayout.SetFixedSize)  # sized to its contents, not resizable

    @staticmethod
    def _padded(layout):
        layout.setContentsMargins(20, 18, 20, 18)
        return layout

    def _stepper(self, name: str, field: str, show) -> Stepper:
        low, high = Timings.LIMITS[field]
        stepper = Stepper(name, getattr(self._timings, field), low, high, show)
        stepper.changed.connect(lambda value, field=field: self._set(field, value))
        self._steppers[field] = stepper
        return stepper

    def _set(self, field: str, value: int) -> None:
        setattr(self._timings, field, value)
        self.changed.emit()

    def _reset(self) -> None:
        for field, value in Timings().as_dict().items():
            setattr(self._timings, field, value)
            self._steppers[field].set_value(value, announce=False)
        self.changed.emit()


class MainWindow(QWidget):
    def __init__(self, settings: QSettings, speaker: Speaker, setup: gsi.Setup):
        super().__init__()
        self.setObjectName("window")
        self.setWindowTitle(APP_NAME)
        self.settings = settings
        self.speaker = speaker
        self.setup = setup
        self.config = setup.ensure_config()  # puts the Game State Integration file in place
        self.engine = AlertEngine()
        self.state = gsi.GameState()
        self.last_seen: float | None = None
        self.last_call = ""
        self.listener_error = ""

        self.timings = Timings.from_dict(
            {name: settings.value(f"timings/{name}") for name in Timings().as_dict()})
        self.enabled = {key for _, key, default in ALERTS
                        if settings.value(key, default, type=bool)}
        self.volume = min(max(int(settings.value("volume", 100)), 0), 100)
        self.theme = settings.value("theme", "light")
        self.speaker.set_volume(self.volume)

        self.overlay = Overlay()
        self.overlay.moved.connect(lambda point: settings.setValue("hud_pos", point))

        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 18, 22, 14)
        outer.setSpacing(14)
        outer.addLayout(self._build_header())
        columns = QHBoxLayout()
        columns.setSpacing(14)
        columns.addWidget(self._build_live_card(), 10)
        right = QVBoxLayout()
        right.setSpacing(14)
        right.addWidget(self._build_alerts_card(), 1)
        right.addWidget(self._build_sound_card())
        columns.addLayout(right, 11)
        outer.addLayout(columns, 1)
        outer.addLayout(self._build_footer())

        self._heartbeat = QTimer(self)
        self._heartbeat.setInterval(1000)
        self._heartbeat.timeout.connect(self.refresh)
        self._heartbeat.start()

        self.refresh_hints()
        self.refresh_setup()
        self.refresh()
        self.setMinimumSize(900, 600)
        self.resize(940, 600)
        if settings.value("hud", False, type=bool):
            self._show_overlay()

    # ----- building ---------------------------------------------------------

    def _build_header(self):
        row = QHBoxLayout()
        row.setSpacing(10)
        icon = QIcon(str(resource("icon.ico")))
        if not icon.isNull():
            self.setWindowIcon(icon)
            mark = QLabel()
            mark.setPixmap(round_icon(icon, 34))
            row.addWidget(mark)
        row.addWidget(label(APP_NAME, "appTitle"))
        row.addStretch(1)
        self.pill = QLabel()
        self.pill.setAlignment(Qt.AlignCenter)
        row.addWidget(self.pill)
        self.theme_button = QPushButton()
        self.theme_button.setObjectName("quiet")
        self.theme_button.setCursor(Qt.PointingHandCursor)
        self.theme_button.clicked.connect(self.toggle_theme)
        row.addWidget(self.theme_button)
        self._label_theme_button()
        return row

    def _build_live_card(self):
        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_setup_page())
        self.pages.addWidget(self._build_live_page())
        wrap = QVBoxLayout()
        wrap.setContentsMargins(24, 22, 24, 20)
        wrap.addWidget(self.pages)
        return card(wrap)

    def _build_live_page(self):
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)

        column.addWidget(eyebrow("Match clock"))
        self.clock = label("--:--", "clock")
        self.clock.setFixedHeight(92)
        column.addWidget(self.clock)
        self.phase = label(name="phase")
        column.addWidget(self.phase)
        column.addSpacing(20)

        self.next_box = QFrame()
        self.next_box.setObjectName("next")
        box = QGridLayout(self.next_box)
        box.setContentsMargins(16, 13, 16, 14)
        box.setVerticalSpacing(3)
        box.addWidget(eyebrow("Next call"), 0, 0)
        self.next_label = label(name="nextLabel")
        self.next_at = label(name="muted")
        self.next_count = label(name="nextCount")
        box.addWidget(self.next_label, 1, 0)
        box.addWidget(self.next_at, 2, 0)
        box.addWidget(self.next_count, 0, 1, 3, 1, Qt.AlignRight | Qt.AlignVCenter)
        box.setColumnStretch(0, 1)
        column.addWidget(self.next_box)
        column.addSpacing(18)

        rows = QGridLayout()
        rows.setHorizontalSpacing(18)
        rows.setVerticalSpacing(10)
        rows.setColumnStretch(0, 1)
        self.then_heads = (eyebrow("Then"), eyebrow("At"), eyebrow("In"))
        for column_index, head in enumerate(self.then_heads):
            rows.addWidget(head, 0, column_index, Qt.AlignLeft if column_index == 0 else Qt.AlignRight)
        self.then_rows = []
        for row in range(1, 4):
            name, at, count = label(name="rowLabel"), label(name="rowTime"), label(name="rowCount")
            count.setMinimumWidth(40)
            count.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            rows.addWidget(name, row, 0)
            rows.addWidget(at, row, 1, Qt.AlignRight)
            rows.addWidget(count, row, 2, Qt.AlignRight)
            self.then_rows.append((name, at, count))
        column.addLayout(rows)
        column.addSpacing(18)

        column.addStretch(1)
        self.last_line = divider()
        column.addWidget(self.last_line)
        column.addSpacing(10)
        self.last = label(name="small")
        column.addWidget(self.last)
        return page

    def _build_setup_page(self):
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        self.setup_title = label(name="title")
        column.addWidget(self.setup_title)
        column.addSpacing(4)
        self.setup_intro = label(name="muted", wrap=True)
        column.addWidget(self.setup_intro)
        column.addSpacing(18)
        self.badges = []

        def step(name, body, action=None):
            row = QHBoxLayout()
            row.setSpacing(12)
            badge = label(name="stepNumber")
            badge.setAlignment(Qt.AlignCenter)
            self.badges.append(badge)
            row.addWidget(badge, 0, Qt.AlignTop)
            text = QVBoxLayout()
            text.setSpacing(3)
            head = QHBoxLayout()
            head.addWidget(label(name, "stepName"), 1)
            if action:
                head.addWidget(action)
            text.addLayout(head)
            for widget in body:
                text.addWidget(widget)
            row.addLayout(text, 1)
            column.addLayout(row)
            column.addSpacing(16)

        self.config_status = label(name="muted", wrap=True)
        self.config_button = QPushButton()
        self.config_button.clicked.connect(self._config_clicked)
        step("Game State Integration file", [self.config_status], self.config_button)

        self.launch_status = label(name="muted", wrap=True)
        self.start_button = QPushButton("Start Dota 2")
        self.start_button.setToolTip("Start Dota 2 through Steam with the option added for this session")
        self.start_button.clicked.connect(self._start_dota)
        option = label(gsi.LAUNCH_OPTION, "code")
        option.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.copy_button = QPushButton("Copy")
        self.copy_button.setObjectName("quiet")
        self.copy_button.clicked.connect(self._copy_launch_option)
        self.option_row = QWidget()
        option_row = QHBoxLayout(self.option_row)
        option_row.setContentsMargins(0, 2, 0, 0)
        option_row.setSpacing(4)
        option_row.addWidget(option)
        option_row.addWidget(self.copy_button)
        option_row.addStretch(1)
        step("Steam launch option", [self.launch_status, self.option_row], self.start_button)

        step("Start or watch a match",
             [label("Open any live game in the Watch tab to test. Alerts follow the match "
                    "clock, so they stay correct through pauses.", "muted", wrap=True)])
        column.addStretch(1)
        return page

    def _build_alerts_card(self):
        column = QVBoxLayout()
        column.setContentsMargins(22, 18, 22, 10)
        column.setSpacing(0)
        head = QHBoxLayout()
        head.addWidget(eyebrow("Alerts"))
        head.addStretch(1)
        timings_button = QPushButton("Timings…")
        timings_button.setToolTip("Correct a timing after a game patch")
        timings_button.clicked.connect(self.open_timings)
        head.addWidget(timings_button)
        column.addLayout(head)
        column.addSpacing(6)

        self.hints: dict[str, QLabel] = {}
        self.switches: dict[str, Switch] = {}
        for index, (name, key, _) in enumerate(ALERTS):
            if index:
                column.addWidget(divider())
            row = QHBoxLayout()
            row.setContentsMargins(0, 9, 0, 9)
            text = QVBoxLayout()
            text.setSpacing(1)
            text.addWidget(label(name, "alertName"))
            self.hints[key] = label(name="small")
            text.addWidget(self.hints[key])
            row.addLayout(text, 1)
            switch = Switch(name, key in self.enabled)
            switch.toggled.connect(lambda on, key=key: self.set_alert(key, on))
            self.switches[key] = switch
            row.addWidget(switch)
            column.addLayout(row)
        column.addStretch(1)
        return card(column)

    def _build_sound_card(self):
        column = QVBoxLayout()
        column.setContentsMargins(22, 16, 22, 12)
        column.setSpacing(0)

        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(eyebrow("Voice volume"))
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, 100)
        self.slider.setValue(self.volume)
        self.slider.setAccessibleName("Voice volume")
        self.slider.setMinimumHeight(24)
        self.slider.valueChanged.connect(self.set_volume)
        row.addWidget(self.slider, 1)
        self.volume_value = label(str(self.volume), "value")
        self.volume_value.setMinimumWidth(28)
        self.volume_value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        row.addWidget(self.volume_value)
        self.test_button = QPushButton("Test")
        self.test_button.setToolTip("Hear how an alert sounds")
        self.test_button.clicked.connect(lambda: self.speaker.say("Stack now", 2))
        row.addWidget(self.test_button)
        column.addLayout(row)
        if not self.speaker.available:
            self.test_button.setEnabled(False)
            column.addSpacing(4)
            column.addWidget(label("No Windows voice was found, so alerts cannot be spoken. "
                                   "Add one in Windows Settings, Time & language, Speech.",
                                   "bad", wrap=True))
        column.addSpacing(10)
        column.addWidget(divider())

        row = QHBoxLayout()
        row.setContentsMargins(0, 9, 0, 2)
        text = QVBoxLayout()
        text.setSpacing(1)
        text.addWidget(label("On-screen overlay", "alertName"))
        text.addWidget(label("Clock and next alert over the game, in borderless window mode", "small"))
        row.addLayout(text, 1)
        self.overlay_switch = Switch("On-screen overlay", self.settings.value("hud", False, type=bool))
        self.overlay_switch.toggled.connect(self.set_overlay)
        row.addWidget(self.overlay_switch)
        column.addLayout(row)
        return card(column)

    def _build_footer(self):
        row = QHBoxLayout()
        self.footer = label(name="small")
        row.addWidget(self.footer)
        row.addStretch(1)
        row.addWidget(label(f"Version {VERSION}  ·  Reads Game State Integration only", "small"))
        return row

    # ----- game data --------------------------------------------------------

    def handle_state(self, state: gsi.GameState) -> None:
        """Called on the Qt thread for every message from Dota."""
        self.last_seen = time.monotonic()
        self.state = state
        if state.alerts_allowed:
            for alert in self.engine.advance(state.clock, self.timings, self.enabled):
                self.speaker.say(alert.text, alert.rate)
                self.last_call = f"Last call: “{alert.text}” at {format_clock(alert.time)}"
        else:
            self.engine.reset()
            if not state.in_match:
                self.last_call = ""
        self.refresh()

    def set_listener_error(self, message: str) -> None:
        self.listener_error = message
        self.refresh()

    @property
    def connected(self) -> bool:
        return (self.last_seen is not None
                and time.monotonic() - self.last_seen < CONNECTION_TIMEOUT)

    # ----- showing ----------------------------------------------------------

    def refresh(self) -> None:
        state, connected = self.state, self.connected
        if self.listener_error:
            self._set_pill("Not listening", "bad")
        elif not connected:
            self._set_pill("Waiting for Dota 2", "idle")
        elif not state.in_match:
            self._set_pill("Connected", "ok")
        elif state.paused:
            self._set_pill("Paused", "warn")
        else:
            self._set_pill("In match", "ok")
        self.footer.setText(self.listener_error or f"Listening on {gsi.HOST}:{gsi.PORT}")
        restyle(self.footer, "bad" if self.listener_error else "small")

        self.pages.setCurrentIndex(1 if connected else 0)
        if not connected:
            self.overlay.show_state("--:--", "Waiting for Dota 2")
            return
        if not state.in_match:
            self.clock.setText("--:--")
            self.phase.setText("In the menu. Alerts start with the match clock.")
            self._show_calls([], 0)
            self.next_label.setText("No match running")
            self.next_at.setText("Start or watch a match")
            self._show_last("")
            self.overlay.show_state("--:--", "No match running")
            return

        self.clock.setText(format_clock(state.clock))
        phase = "Paused" if state.paused else state.phase_label
        if state.daytime is not None and state.alerts_allowed:
            phase += "  ·  " + ("Day" if state.daytime else "Night")
        self.phase.setText(phase)
        self._show_last(self.last_call)
        calls = upcoming(state.clock, self.timings, self.enabled) if state.alerts_allowed else []
        self._show_calls(calls, state.clock)
        if calls:
            wait = calls[0].time - state.clock
            self.overlay.show_state(format_clock(state.clock), calls[0].label,
                                    format_clock(wait), wait <= 5)
        else:
            self.next_label.setText("Nothing scheduled" if state.alerts_allowed else "Alerts are waiting")
            self.next_at.setText("Every alert is switched off" if state.alerts_allowed
                                 else "They start when the match does")
            self.overlay.show_state(format_clock(state.clock), state.phase_label)

    def _show_calls(self, calls, clock: int) -> None:
        if calls:
            first = calls[0]
            self.next_label.setText(first.label)
            self.next_at.setText(f"at {format_clock(first.time)}")
            self.next_count.setText(format_clock(first.time - clock))
        else:
            self.next_count.setText("")
        rest = calls[1:]
        for head in self.then_heads:
            head.setVisible(bool(rest))
        for index, (name, at, count) in enumerate(self.then_rows):
            alert = rest[index] if index < len(rest) else None
            name.setText(alert.label if alert else "")
            at.setText(format_clock(alert.time) if alert else "")
            count.setText(format_clock(alert.time - clock) if alert else "")

    def _show_last(self, text: str) -> None:
        self.last.setText(text)
        self.last.setVisible(bool(text))
        self.last_line.setVisible(bool(text))

    def _set_pill(self, text: str, tone: str) -> None:
        self.pill.setText(f"●  {text}")
        self.pill.setStyleSheet(
            f"color: {colors[tone]}; background: {colors[tone + '_soft']}; border-radius: 13px;"
            "padding: 5px 13px 6px 11px; font-weight: 600; font-size: 12.5px;")

    def refresh_hints(self) -> None:
        t = self.timings

        def before(seconds: int) -> str:
            return f"{seconds} s before" if seconds else "At"

        self.hints["stack"].setText(
            f"Warns at :{t.stack_warn:02d}, calls the stack at :{t.stack_go:02d}, every minute")
        self.hints["power"].setText(
            f"{before(t.power_lead)} each rune, from {t.power_first}:00 every {t.power_every} min")
        self.hints["wisdom"].setText(
            f"{before(t.wisdom_lead)} and when active, from {t.wisdom_first}:00 every {t.wisdom_every} min")
        self.hints["tormentor"].setText(
            f"{before(t.tormentor_lead)} and at the first spawn, {t.tormentor_first}:00")
        self.hints["drag"].setText("At :10 and :40 for the first six minutes")

    def refresh_setup(self) -> None:
        """Show how far setup is. The file is installed by the app; the option is Steam's."""
        config, option_set = self.config, bool(self.setup.launch_option_set())
        self.config_status.setText(config.detail if config.state == "missing" and config.detail else {
            "ready": "Installed. Dota 2 knows where to send the match clock.",
            "added": "Installed just now. If Dota 2 is already open, restart it once.",
            "missing": "Dota 2 was not found automatically. Show the app where it is installed.",
            "failed": f"The file could not be written: {config.detail}",
        }[config.state])
        restyle(self.config_status, "good" if config.ok else "bad" if config.state == "failed" else "muted")
        self.config_button.setText("Try again" if config.state == "failed" else "Find Dota 2…")
        self.config_button.setVisible(not config.ok)

        self.launch_status.setText(
            "Already set in Steam." if option_set else
            "Dota 2 sends its clock only when started with this option. Add it once in Steam "
            "(right-click Dota 2, Properties, Launch Options), or start the game from here.")
        restyle(self.launch_status, "good" if option_set else "muted")
        self.option_row.setVisible(not option_set)
        self.start_button.setVisible(not option_set and self.setup.steam_exe() is not None)

        for index, done in enumerate((config.ok, option_set, False)):
            self.badges[index].setText("✓" if done else str(index + 1))
            restyle(self.badges[index], "stepDone" if done else "stepNumber")
        ready = config.ok and option_set
        self.setup_title.setText("Ready for Dota 2" if ready else "Waiting for Dota 2")
        self.setup_intro.setText(
            "Setup is complete on this PC. Start Dota 2 and the alerts begin with the match clock."
            if ready else
            "Nothing has arrived from the game yet. These steps connect it to this app.")

    # ----- actions ----------------------------------------------------------

    def set_alert(self, key: str, on: bool) -> None:
        (self.enabled.add if on else self.enabled.discard)(key)
        self.settings.setValue(key, on)
        self.refresh()

    def set_volume(self, value: int) -> None:
        self.volume = value
        self.volume_value.setText(str(value))
        self.speaker.set_volume(value)
        self.settings.setValue("volume", value)

    def set_overlay(self, on: bool) -> None:
        self.settings.setValue("hud", on)
        if on:
            self._show_overlay()
        else:
            self.overlay.hide()

    def _show_overlay(self) -> None:
        point = self.settings.value("hud_pos")
        screens = QGuiApplication.screens()
        visible = isinstance(point, QPoint) and any(
            screen.availableGeometry().contains(point + QPoint(40, 20)) for screen in screens)
        if not visible:
            area = QGuiApplication.primaryScreen().availableGeometry()
            point = QPoint(area.center().x() - self.overlay.width() // 2, area.top() + 70)
        self.overlay.move(point)
        self.overlay.show()

    def toggle_theme(self) -> None:
        self.theme = "light" if self.theme == "dark" else "dark"
        self.settings.setValue("theme", self.theme)
        apply_theme(QApplication.instance(), self.theme)
        self._label_theme_button()
        self.refresh()

    def _label_theme_button(self) -> None:
        self.theme_button.setText("Light mode" if self.theme == "dark" else "Dark mode")

    def open_timings(self) -> None:
        dialog = TimingsDialog(self.timings, self)
        dialog.changed.connect(self._timings_changed)
        dialog.exec_()

    def _timings_changed(self) -> None:
        for name, value in self.timings.as_dict().items():
            self.settings.setValue(f"timings/{name}", value)
        self.refresh_hints()
        self.refresh()

    def _config_clicked(self) -> None:
        if self.config.state == "missing":
            folder = QFileDialog.getExistingDirectory(self, "Choose the folder where Dota 2 is installed")
            if not folder:
                return
            self.config = self.setup.use_folder(Path(folder))
            if self.config.ok:
                self.settings.setValue("dota_cfg_dir", str(self.setup.cfg_dir))
        else:
            self.config = self.setup.ensure_config()
        self.refresh_setup()

    def _start_dota(self) -> None:
        if self.setup.start_dota():
            self.start_button.setText("Starting…")
            self.start_button.setEnabled(False)
            QTimer.singleShot(8000, lambda: (self.start_button.setText("Start Dota 2"),
                                             self.start_button.setEnabled(True)))
        else:
            self.launch_status.setText("Steam could not be started from here. "
                                       "Add the option in Steam by hand:")

    def _copy_launch_option(self) -> None:
        QApplication.clipboard().setText(gsi.LAUNCH_OPTION)
        self.copy_button.setText("Copied")
        QTimer.singleShot(1600, lambda: self.copy_button.setText("Copy"))

    def changeEvent(self, event) -> None:
        # Coming back from Steam: look again, in case the launch option was just added.
        if event.type() == QEvent.ActivationChange and self.isActiveWindow():
            if not self.config.ok:
                self.config = self.setup.ensure_config()
            self.refresh_setup()
        super().changeEvent(event)

    def closeEvent(self, event) -> None:
        self.overlay.close()
        super().closeEvent(event)
        QApplication.quit()


class Bridge(QObject):
    """Carries game messages from the listener thread onto the Qt thread."""

    state = pyqtSignal(object)


def write_check(path: Path, window: MainWindow, listening: bool) -> None:
    """Write what works on this PC to a text file, for troubleshooting."""
    option = window.setup.launch_option_set()
    app = QApplication.instance()
    path.write_text("\n".join([
        f"{APP_NAME} {VERSION}",
        f"voice: {window.speaker.describe()}",
        f"listening on port {gsi.PORT}: {'yes' if listening else 'no, the port is in use'}",
        f"game state integration file: {window.config.state} {window.config.detail}".rstrip(),
        f"dota 2 folder: {window.setup.cfg_dir or 'not found'}",
        f"steam launch option: {'set' if option else 'not set' if option is False else 'unknown'}",
        f"icon: {'found' if resource('icon.ico').is_file() else 'missing'}",
        f"display: {app.platformName()}, scale {window.devicePixelRatioF():g}",
    ]) + "\n", "utf-8")


def main() -> int:
    """Start the app.

    `--check report.txt` writes a troubleshooting report, and a picture of the
    window next to it (report.png), without showing anything, then exits.
    """
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps)
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)

    settings = QSettings("Clisdan", "Dota2Assistant")
    apply_theme(app, settings.value("theme", "light"))
    dota_folder = settings.value("dota_cfg_dir", "")
    setup = gsi.Setup(cfg_dir=Path(dota_folder) if dota_folder else None)
    window = MainWindow(settings, Speaker(app, clips=resource("voice")), setup)

    bridge = Bridge()
    bridge.state.connect(window.handle_state)
    listener = gsi.GsiListener(bridge.state.emit)
    listening = True
    try:
        listener.start()
    except OSError:
        listening = False
        window.set_listener_error(
            f"Port {gsi.PORT} is already in use. Is Dota 2 Assistant already open?")

    if "--check" in sys.argv[1:-1]:
        report = Path(sys.argv[sys.argv.index("--check") + 1])
        window.overlay.hide()
        window.setAttribute(Qt.WA_DontShowOnScreen)
        window.show()

        def finish() -> None:
            write_check(report, window, listening)
            window.grab().save(str(report.with_suffix(".png")))
            app.quit()

        window.speaker.set_volume(0)  # a silent sound test: does a clip really play?
        QTimer.singleShot(700, lambda: window.speaker.say("Stack now"))
        QTimer.singleShot(2800, finish)
        return app.exec_()

    window.show()
    return app.exec_()


if __name__ == "__main__":
    sys.exit(main())
