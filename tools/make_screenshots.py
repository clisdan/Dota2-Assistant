"""Render the README screenshots without Dota 2 running.

Feeds made-up game messages through the same code path the real game uses and
saves what the window draws. Uses throwaway settings, a pretend Steam folder and a
silent voice, so it never touches an installed copy or the real game.

    python tools/make_screenshots.py [output folder]
"""
import os
import sys
import tempfile
from pathlib import Path

os.environ["QT_SCALE_FACTOR"] = "2"  # sharp images
os.environ["QT_AUTO_SCREEN_SCALE_FACTOR"] = "0"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PyQt5.QtCore import QSettings, Qt  # noqa: E402
from PyQt5.QtWidgets import QApplication  # noqa: E402

import Dota2Assistant as app_module  # noqa: E402
from gsi import DOTA_CFG, GameState, Setup  # noqa: E402

PLAYING = "DOTA_GAMERULES_STATE_GAME_IN_PROGRESS"


class SilentSpeaker:
    available = True

    def set_volume(self, percent):
        pass

    def say(self, text, rate=0):
        pass

    def describe(self):
        return "silent"


def main() -> None:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "docs")
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv)
    scratch = Path(tempfile.mkdtemp())

    def window(theme: str, name: str):
        settings = QSettings(str(scratch / f"{name}.ini"), QSettings.IniFormat)
        settings.setValue("volume", 70)
        settings.setValue("theme", theme)
        app_module.apply_theme(app, theme)
        steam = scratch / name / "Steam"  # a first launch: Dota 2 installed, nothing set up
        (steam / DOTA_CFG).mkdir(parents=True)
        (steam / "steam.exe").write_bytes(b"")
        win = app_module.MainWindow(settings, SilentSpeaker(), Setup(roots=[steam]))
        win.setAttribute(Qt.WA_DontShowOnScreen)
        win.show()
        return win

    def save(widget, name: str) -> None:
        app.processEvents()
        widget.grab().save(str(out / name))
        print("saved", out / name)

    win = window("light", "setup")
    save(win, "setup.png")
    win.close()

    win = window("light", "match")
    for tick in range(13 * 60 - 12, 13 * 60 + 25):
        win.handle_state(GameState(True, tick, PLAYING, False, True))
    save(win, "match.png")

    dialog = app_module.TimingsDialog(win.timings, win)
    dialog.setAttribute(Qt.WA_DontShowOnScreen)
    dialog.show()
    save(dialog, "timings.png")
    dialog.close()

    win.overlay.setAttribute(Qt.WA_DontShowOnScreen)
    win.overlay.show()
    save(win.overlay, "overlay.png")
    win.close()

    win = window("dark", "dark")
    for tick in range(14 * 60 + 30, 14 * 60 + 46):
        win.handle_state(GameState(True, tick, PLAYING, False, False))
    save(win, "match-dark.png")
    win.close()


if __name__ == "__main__":
    main()
