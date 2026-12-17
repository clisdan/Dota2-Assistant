"""The voice that speaks the alerts.

Alerts are played from recorded clips in `voice/` (made by tools/make_voice.py),
so the app sounds the same on every PC. A phrase with no clip falls back to the
Windows text-to-speech voice.
"""
from __future__ import annotations

import time
from collections import deque
from pathlib import Path

from PyQt5.QtCore import QObject, QTimer, QUrl, pyqtSignal

from timings import clip_name


def default_output() -> str:
    """Name of the sound device Windows is using right now ('' if there is none)."""
    try:
        from PyQt5.QtMultimedia import QAudioDeviceInfo
    except ImportError:
        return ""
    return QAudioDeviceInfo.defaultOutputDevice().deviceName()


class ClipPlayer(QObject):
    """Plays the recorded .wav clips, one at a time."""

    finished = pyqtSignal()

    def __init__(self, folder: Path, parent: QObject | None = None, output=default_output):
        super().__init__(parent)
        self._folder = Path(folder)
        self._output = output
        self._effects: dict = {}
        self.completed = 0  # clips played to the end
        self._load()

    def _load(self) -> None:
        """Open every clip on the current sound device."""
        for effect in self._effects.values():
            effect.deleteLater()
        self._effects = {}
        self._device = self._output()
        try:
            from PyQt5.QtMultimedia import QSoundEffect
        except ImportError:
            return
        self._error = QSoundEffect.Error
        for path in sorted(self._folder.glob("*.wav")):
            effect = QSoundEffect(self)
            effect.setSource(QUrl.fromLocalFile(str(path)))
            effect.playingChanged.connect(lambda effect=effect: self._playing_changed(effect))
            self._effects[path.name] = effect

    def names(self) -> list[str]:
        return [name for name, effect in self._effects.items() if effect.status() != self._error]

    def has(self, name: str) -> bool:
        if self._output() != self._device:
            self._load()  # headphones plugged in or speakers switched: follow Windows
        return name in self._effects and self._effects[name].status() != self._error

    def play(self, name: str, volume: float) -> None:
        effect = self._effects[name]
        effect.setVolume(volume)
        effect.play()

    def _playing_changed(self, effect) -> None:
        if not effect.isPlaying() and effect in self._effects.values():
            self.completed += 1
            self.finished.emit()


def windows_voice(parent: QObject):
    """Qt's text-to-speech engine, or None if this PC has no voice installed."""
    try:
        from PyQt5.QtTextToSpeech import QTextToSpeech
    except ImportError:
        return None
    return QTextToSpeech(parent) if QTextToSpeech.availableEngines() else None


class Speaker(QObject):
    """Speaks alerts one after another.

    Starting a new phrase would cut off the one being spoken, so alerts that land
    together (a rune and a shrine at the same second) wait in a short queue.
    """

    STALE_AFTER = 6.0       # seconds; a queued alert older than this is no longer useful
    READY, SPEAKING = 0, 1  # the text-to-speech engine's states (QTextToSpeech.State)

    def __init__(self, parent: QObject | None = None, clips: Path | None = None,
                 player=None, engine=None):
        super().__init__(parent)
        self._queue: deque = deque()
        self._volume = 1.0
        self._busy = False
        self._started = False
        self._player = player or (ClipPlayer(clips, self) if clips else None)
        if self._player:
            self._player.finished.connect(self._finished)
        self._tts = engine or windows_voice(self)
        if self._tts:
            self._tts.stateChanged.connect(self._on_state)
        # If a sound never reports that it finished, do not block later alerts.
        self._watchdog = QTimer(self)
        self._watchdog.setSingleShot(True)
        self._watchdog.setInterval(8000)
        self._watchdog.timeout.connect(self._finished)

    @property
    def available(self) -> bool:
        return bool(self._tts or (self._player and self._player.names()))

    def describe(self) -> str:
        clips = len(self._player.names()) if self._player else 0
        played = self._player.completed if self._player else 0
        return (f"{clips} recorded clips ({played} played to the end), "
                f"Windows voice {'available' if self._tts else 'not available'}")

    def set_volume(self, percent: int) -> None:
        self._volume = min(max(percent, 0), 100) / 100

    def say(self, text: str, rate: int = 0) -> None:
        """Queue a phrase. `rate` (-10 slow ... 10 fast) only applies to the Windows voice."""
        self._queue.append((text, rate, time.monotonic()))
        self._next()

    def _next(self) -> None:
        while self._queue and not self._busy:
            text, rate, queued = self._queue.popleft()
            if time.monotonic() - queued > self.STALE_AFTER:
                continue
            clip = clip_name(text)
            if self._player and self._player.has(clip):
                self._busy = True
                self._player.play(clip, self._volume)
            elif self._tts:
                self._busy, self._started = True, False
                self._tts.setVolume(self._volume)
                self._tts.setRate(rate / 10)  # the engine takes -1.0 to 1.0
                self._tts.say(text)
            else:
                continue  # no way to make a sound on this PC
            self._watchdog.start()

    def _on_state(self, state) -> None:
        if int(state) == self.SPEAKING:
            self._started = True
        elif int(state) == self.READY and self._started:
            self._started = False
            self._finished()

    def _finished(self) -> None:
        self._watchdog.stop()
        self._busy = False
        self._next()
