"""The window, wired the way the real app is, without Dota 2 or sound.

Runs with throwaway settings and a recording voice, so it never changes the
settings of an installed copy and never makes a noise.
"""
import json
import os
import tempfile
import time
import unittest
import urllib.request
import wave
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import QObject, QSettings, pyqtSignal  # noqa: E402
from PyQt5.QtWidgets import QApplication  # noqa: E402

import Dota2Assistant as assistant  # noqa: E402
import gsi  # noqa: E402
import voice  # noqa: E402
from timings import all_phrases, clip_name  # noqa: E402

app = QApplication.instance() or QApplication([])

PLAYING = "DOTA_GAMERULES_STATE_GAME_IN_PROGRESS"


def at(minute: int, second: int = 0) -> int:
    return minute * 60 + second


class RecordingSpeaker:
    available = True

    def __init__(self):
        self.spoken, self.volume = [], None

    def set_volume(self, percent):
        self.volume = percent

    def say(self, text, rate=0):
        self.spoken.append(text)

    def describe(self):
        return "recording"


class WindowTestCase(unittest.TestCase):
    """Each test gets its own settings file and its own pretend Steam folder."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.settings_path = str(self.folder / "settings.ini")
        self.speaker = RecordingSpeaker()
        self.steam = self.folder / "Steam"
        self.dota_cfg = self.steam / gsi.DOTA_CFG
        self.dota_cfg.mkdir(parents=True)

    def settings(self) -> QSettings:
        return QSettings(self.settings_path, QSettings.IniFormat)

    def window(self, setup: gsi.Setup | None = None) -> assistant.MainWindow:
        window = assistant.MainWindow(self.settings(), self.speaker,
                                      setup or gsi.Setup(roots=[self.steam]))
        self.addCleanup(window.overlay.close)
        return window

    def play(self, window, readings, phase=PLAYING, **extra) -> None:
        for clock in readings:
            window.handle_state(gsi.GameState(True, clock, phase, **extra))


class GameToVoiceTests(WindowTestCase):
    def test_messages_from_the_game_reach_the_voice_and_the_screen(self):
        """The real path: HTTP message -> listener thread -> Qt thread -> voice."""
        window = self.window()
        bridge = assistant.Bridge()
        bridge.state.connect(window.handle_state)
        listener = gsi.GsiListener(bridge.state.emit, port=0)
        listener.start()
        self.addCleanup(listener.stop)

        for clock in range(at(13, 20), at(13, 32)):
            body = json.dumps({"map": {"clock_time": clock, "game_state": PLAYING,
                                       "paused": False, "daytime": True}}).encode()
            request = urllib.request.Request(f"http://{gsi.HOST}:{listener.port}", data=body)
            with urllib.request.urlopen(request, timeout=5) as reply:
                self.assertEqual(reply.status, 200)
            app.processEvents()

        self.assertEqual(self.speaker.spoken, ["Power rune spawning", "Prepare for wisdom shrine"])
        self.assertEqual(window.clock.text(), "13:31")
        self.assertIn("In match", window.pill.text())
        self.assertIn("Day", window.phase.text())
        self.assertEqual(window.next_label.text(), "Prepare to stack")
        self.assertEqual(window.next_count.text(), "0:12")
        self.assertIn("Prepare for wisdom shrine", window.last.text())

    def test_nothing_is_spoken_while_heroes_are_picked(self):
        window = self.window()
        self.play(window, range(at(1, 40), at(1, 55)), phase="DOTA_GAMERULES_STATE_HERO_SELECTION")
        self.assertEqual(self.speaker.spoken, [])

    def test_the_first_reading_after_the_menu_never_speaks(self):
        window = self.window()
        self.play(window, [at(1, 42)])
        window.handle_state(gsi.GameState())  # back in the menu
        self.play(window, [at(1, 43)])
        self.assertEqual(self.speaker.spoken, [])

    def test_a_new_match_after_the_menu_starts_clean(self):
        window = self.window()
        self.play(window, range(at(1, 40), at(1, 46)))
        window.handle_state(gsi.GameState())  # back in the menu
        self.assertEqual(window.last.text(), "")
        self.play(window, range(at(1, 40), at(1, 46)))
        self.assertEqual(self.speaker.spoken, ["Prepare to stack", "Prepare to stack"])


class StatusTests(WindowTestCase):
    def test_before_any_message_the_setup_steps_show(self):
        window = self.window()
        self.assertEqual(window.pages.currentIndex(), 0)
        self.assertIn("Waiting for Dota 2", window.pill.text())

    def test_in_the_menu(self):
        window = self.window()
        window.handle_state(gsi.GameState())
        self.assertEqual(window.pages.currentIndex(), 1)
        self.assertIn("Connected", window.pill.text())
        self.assertEqual(window.clock.text(), "--:--")
        self.assertEqual(window.next_label.text(), "No match running")

    def test_paused(self):
        window = self.window()
        self.play(window, [at(4)], paused=True)
        self.assertIn("Paused", window.pill.text())
        self.assertEqual(window.phase.text(), "Paused")

    def test_before_the_horn(self):
        window = self.window()
        self.play(window, [-45], phase="DOTA_GAMERULES_STATE_PRE_GAME")
        self.assertEqual(window.clock.text(), "-0:45")
        self.assertEqual(window.next_label.text(), "Prepare to stack")
        self.assertEqual(window.next_at.text(), "at 1:43")

    def test_silence_from_the_game_goes_back_to_waiting(self):
        window = self.window()
        self.play(window, [at(4)])
        window.last_seen -= assistant.CONNECTION_TIMEOUT + 1
        window.refresh()
        self.assertEqual(window.pages.currentIndex(), 0)
        self.assertIn("Waiting for Dota 2", window.pill.text())

    def test_a_busy_port_is_reported(self):
        window = self.window()
        window.set_listener_error("Port 3000 is already in use.")
        self.assertIn("Not listening", window.pill.text())
        self.assertIn("Port 3000", window.footer.text())

    def test_every_alert_switched_off(self):
        window = self.window()
        for switch in window.switches.values():
            switch.setChecked(False)
        self.play(window, [at(4)])
        self.assertEqual(window.next_label.text(), "Nothing scheduled")


class SetupTests(WindowTestCase):
    def config_file(self) -> Path:
        return self.dota_cfg / "gamestate_integration" / gsi.CONFIG_NAME

    def set_launch_option(self, options: str) -> None:
        config = self.steam / "userdata" / "1001" / "config"
        config.mkdir(parents=True, exist_ok=True)
        (config / "localconfig.vdf").write_text(
            '"UserLocalConfigStore"{"Software"{"Valve"{"Steam"{"apps"{"570"{'
            f'"LastPlayed" "1" "LaunchOptions" "{options}"' + "}}}}}}", "utf-8")

    def test_the_game_file_is_installed_just_by_opening_the_app(self):
        self.assertFalse(self.config_file().exists())
        window = self.window()
        self.assertIn("127.0.0.1:3000", self.config_file().read_text("utf-8"))
        self.assertIn("Installed just now", window.config_status.text())
        self.assertEqual(window.badges[0].text(), "\u2713")
        self.assertTrue(window.config_button.isHidden())
        self.assertIn("Installed.", self.window().config_status.text())  # second launch

    def test_dota_not_found_offers_to_point_at_it(self):
        window = self.window(gsi.Setup(roots=[self.folder / "nowhere"]))
        self.assertIn("not found automatically", window.config_status.text())
        self.assertEqual(window.config_button.text(), "Find Dota 2\u2026")
        self.assertFalse(window.config_button.isHidden())
        self.assertEqual(window.badges[0].text(), "1")

    def test_pointing_at_dota_by_hand_installs_and_is_remembered(self):
        window = self.window(gsi.Setup(roots=[]))
        picked = self.steam / "steamapps" / "common" / "dota 2 beta"
        original = assistant.QFileDialog.getExistingDirectory
        assistant.QFileDialog.getExistingDirectory = staticmethod(lambda *args, **kwargs: str(picked))
        self.addCleanup(setattr, assistant.QFileDialog, "getExistingDirectory", original)
        window._config_clicked()
        self.assertTrue(self.config_file().exists())
        self.assertTrue(window.config.ok)
        remembered = Path(self.settings().value("dota_cfg_dir"))
        self.assertEqual(remembered, self.dota_cfg)
        self.assertTrue(self.window(gsi.Setup(roots=[], cfg_dir=remembered)).config.ok)

    def test_picking_a_folder_without_dota_says_so(self):
        window = self.window(gsi.Setup(roots=[]))
        original = assistant.QFileDialog.getExistingDirectory
        assistant.QFileDialog.getExistingDirectory = staticmethod(
            lambda *args, **kwargs: str(self.folder))
        self.addCleanup(setattr, assistant.QFileDialog, "getExistingDirectory", original)
        window._config_clicked()
        self.assertIn("not in that folder", window.config_status.text())
        self.assertFalse(window.config_button.isHidden())

    def test_a_file_that_cannot_be_written_is_reported(self):
        (self.dota_cfg / "gamestate_integration").write_text("in the way", "utf-8")
        window = self.window()
        self.assertEqual(window.config.state, "failed")
        self.assertIn("could not be written", window.config_status.text())
        self.assertEqual(window.config_button.text(), "Try again")

    def test_launch_option_already_in_steam_means_setup_is_complete(self):
        self.set_launch_option("-novid -gamestateintegration")
        window = self.window()
        self.assertEqual(window.launch_status.text(), "Already set in Steam.")
        self.assertEqual(window.setup_title.text(), "Ready for Dota 2")
        self.assertTrue(window.option_row.isHidden())
        self.assertTrue(window.start_button.isHidden())
        self.assertEqual([badge.text() for badge in window.badges], ["\u2713", "\u2713", "3"])

    def test_launch_option_missing_shows_how_to_add_it(self):
        self.set_launch_option("-novid")
        window = self.window()
        self.assertEqual(window.setup_title.text(), "Waiting for Dota 2")
        self.assertFalse(window.option_row.isHidden())
        window._copy_launch_option()
        self.assertEqual(app.clipboard().text(), "-gamestateintegration")

    def test_start_button_asks_steam_to_start_dota_with_the_option(self):
        (self.steam / "steam.exe").write_bytes(b"")
        started = []
        original = gsi.subprocess.Popen
        gsi.subprocess.Popen = started.append
        self.addCleanup(setattr, gsi.subprocess, "Popen", original)
        window = self.window()
        self.assertFalse(window.start_button.isHidden())
        window.start_button.click()
        self.assertEqual(started, [[str(self.steam / "steam.exe"), "-applaunch", "570",
                                    "-gamestateintegration"]])

    def test_no_start_button_without_steam(self):
        self.assertTrue(self.window().start_button.isHidden())

    def test_the_check_report_lists_what_works(self):
        window = self.window()
        report = self.folder / "report.txt"
        assistant.write_check(report, window, listening=True)
        text = report.read_text("utf-8")
        for expected in ("Dota 2 Assistant", "voice: recording", "port 3000: yes",
                         "game state integration file: added", "steam launch option: unknown"):
            self.assertIn(expected, text)


class SettingsTests(WindowTestCase):
    def test_switching_an_alert_off_silences_it_and_is_remembered(self):
        window = self.window()
        window.switches["power"].setChecked(False)
        self.play(window, range(at(13, 25), at(13, 32)))
        self.assertEqual(self.speaker.spoken, ["Prepare for wisdom shrine"])
        self.assertNotIn("power", self.window().enabled)

    def test_settings_saved_by_the_old_version_still_work(self):
        old = self.settings()
        for key, value in {"stack": "true", "power": "false", "drag": "true",
                           "wisdom": "true", "tormentor": "false", "volume": 39}.items():
            old.setValue(key, value)
        old.sync()
        window = self.window()
        self.assertEqual(window.enabled, {"stack", "drag", "wisdom"})
        self.assertEqual((window.volume, self.speaker.volume), (39, 39))
        self.assertFalse(window.switches["power"].isChecked())

    def test_volume_is_applied_and_remembered(self):
        window = self.window()
        window.slider.setValue(25)
        self.assertEqual(self.speaker.volume, 25)
        self.assertEqual(self.window().volume, 25)

    def test_the_test_button_speaks(self):
        window = self.window()
        window.test_button.click()
        self.assertEqual(self.speaker.spoken, ["Stack now"])

    def test_changing_a_timing_moves_the_alert_and_is_remembered(self):
        window = self.window()
        dialog = assistant.TimingsDialog(window.timings, window)
        dialog.changed.connect(window._timings_changed)
        dialog._steppers["tormentor_first"].set_value(20)
        self.assertIn("20:00", window.hints["tormentor"].text())
        self.play(window, range(at(14, 25), at(15, 5)))
        self.assertNotIn("Tormentor has spawned", self.speaker.spoken)
        self.play(window, range(at(19, 25), at(20, 5)))
        self.assertIn("Tormentor has spawned", self.speaker.spoken)
        self.assertEqual(self.window().timings.tormentor_first, 20)

        dialog._reset()
        self.assertEqual(self.window().timings.tormentor_first, 15)
        self.assertIn("15:00", window.hints["tormentor"].text())

    def test_the_overlay_follows_the_match_and_is_remembered(self):
        window = self.window()
        self.assertFalse(window.overlay.isVisible())
        window.overlay_switch.setChecked(True)
        self.assertTrue(window.overlay.isVisible())
        self.play(window, range(at(13, 20), at(13, 25)))
        self.assertEqual((window.overlay._clock, window.overlay._label, window.overlay._count),
                         ("13:24", "Power rune warning", "0:06"))
        self.assertTrue(self.window().overlay.isVisible())
        window.overlay_switch.setChecked(False)
        self.assertFalse(window.overlay.isVisible())

    def test_dark_mode_is_remembered(self):
        window = self.window()
        window.toggle_theme()
        self.addCleanup(assistant.apply_theme, app, "light")
        self.assertEqual(self.window().theme, "dark")
        self.assertEqual(window.theme_button.text(), "Light mode")


class FakeEngine(QObject):
    """Stands in for the Windows voice: records what it was asked to say."""

    stateChanged = pyqtSignal(int)

    def __init__(self):
        super().__init__()
        self.said, self.volume, self.rate = [], None, None

    def setVolume(self, volume):
        self.volume = volume

    def setRate(self, rate):
        self.rate = rate

    def say(self, text):
        self.said.append(text)

    def finish(self):
        self.stateChanged.emit(voice.Speaker.SPEAKING)
        self.stateChanged.emit(voice.Speaker.READY)


class FakePlayer(QObject):
    """Stands in for the sound card: records which clips were played."""

    finished = pyqtSignal()

    def __init__(self, clips):
        super().__init__()
        self.clips, self.played, self.volume = set(clips), [], None

    def names(self):
        return sorted(self.clips)

    def has(self, name):
        return name in self.clips

    def play(self, name, volume):
        self.played.append(name)
        self.volume = volume


class SpeakerTests(unittest.TestCase):
    def setUp(self):
        self.engine = FakeEngine()
        self.player = FakePlayer(["stack-now.wav", "prepare-to-stack.wav", "power-rune-spawning.wav"])
        self.speaker = voice.Speaker(player=self.player, engine=self.engine)

    def test_a_phrase_with_a_recorded_clip_plays_the_clip(self):
        self.speaker.set_volume(39)
        self.speaker.say("Stack now", 2)
        self.assertEqual((self.player.played, self.player.volume), (["stack-now.wav"], 0.39))
        self.assertEqual(self.engine.said, [])

    def test_a_second_alert_waits_for_the_first_to_finish(self):
        self.speaker.say("Power rune spawning", 1)
        self.speaker.say("Prepare to stack")
        self.assertEqual(self.player.played, ["power-rune-spawning.wav"])
        self.player.finished.emit()
        self.assertEqual(self.player.played, ["power-rune-spawning.wav", "prepare-to-stack.wav"])
        self.player.finished.emit()
        self.speaker.say("Stack now", 2)
        self.assertEqual(self.player.played[-1], "stack-now.wav")

    def test_a_phrase_without_a_clip_uses_the_windows_voice(self):
        self.speaker.set_volume(39)
        self.speaker.say("Something new", 2)
        self.assertEqual(self.engine.said, ["Something new"])
        self.assertEqual((self.engine.volume, self.engine.rate), (0.39, 0.2))
        self.speaker.say("Stack now")
        self.assertEqual(self.player.played, [])  # waits for the Windows voice
        self.engine.finish()
        self.assertEqual(self.player.played, ["stack-now.wav"])

    def test_an_alert_that_waited_too_long_is_dropped(self):
        self.speaker.say("Stack now")
        self.speaker.say("Prepare to stack")
        real_clock = time.monotonic
        voice.time.monotonic = lambda: real_clock() + voice.Speaker.STALE_AFTER + 1
        self.addCleanup(setattr, voice.time, "monotonic", real_clock)
        self.player.finished.emit()
        self.assertEqual(self.player.played, ["stack-now.wav"])

    def test_a_sound_that_never_reports_back_does_not_block_forever(self):
        self.speaker.say("Stack now")
        self.speaker.say("Prepare to stack")
        self.speaker._watchdog.timeout.emit()
        self.assertEqual(self.player.played, ["stack-now.wav", "prepare-to-stack.wav"])

    def test_with_no_way_to_make_sound_nothing_breaks(self):
        silent = voice.Speaker(player=FakePlayer([]), engine=FakeEngine())
        silent._tts = None
        silent.say("Stack now")
        silent.say("Prepare to stack")
        self.assertFalse(silent._busy)
        self.assertFalse(silent.available)


def default_device_present() -> bool:
    return bool(voice.default_output())


class RecordedVoiceTests(unittest.TestCase):
    """The clips that ship with the app."""

    CLIPS = assistant.resource("voice")

    def test_every_phrase_the_app_can_say_has_a_clip(self):
        for phrase in all_phrases():
            with self.subTest(phrase=phrase):
                with wave.open(str(self.CLIPS / clip_name(phrase)), "rb") as clip:
                    self.assertEqual((clip.getnchannels(), clip.getsampwidth()), (1, 2))
                    seconds = clip.getnframes() / clip.getframerate()
                    self.assertTrue(0.4 < seconds < 2.5, seconds)

    def test_the_stack_call_is_short_enough_to_act_on(self):
        with wave.open(str(self.CLIPS / "stack-now.wav"), "rb") as clip:
            self.assertLess(clip.getnframes() / clip.getframerate(), 1.0)

    def test_switching_sound_device_reopens_the_clips_and_still_plays(self):
        """Headphones plugged in mid-session: the next alert follows the new device."""
        device = ["Speakers"]
        player = voice.ClipPlayer(self.CLIPS, output=lambda: device[0])
        speaker = voice.Speaker(player=player, engine=FakeEngine())
        before = player._effects["stack-now.wav"]
        self.assertTrue(player.has("stack-now.wav"))
        self.assertIs(player._effects["stack-now.wav"], before)  # nothing changed, nothing reloaded
        device[0] = "Headset"
        speaker.set_volume(0)
        speaker.say("Stack now")  # asked for straight after the switch
        self.assertIsNot(player._effects["stack-now.wav"], before)
        deadline = time.monotonic() + 10
        while speaker._busy and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.005)
        if not default_device_present():
            self.skipTest("no sound output on this machine")
        self.assertEqual(player.completed, 1)

    def test_the_sound_card_plays_two_clips_in_turn(self):
        """Real playback, silent (volume 0): the second clip waits for the first."""
        speaker = voice.Speaker(clips=self.CLIPS, engine=FakeEngine())
        deadline = time.monotonic() + 5
        while len(speaker._player.names()) < len(all_phrases()) and time.monotonic() < deadline:
            app.processEvents()
        if not speaker._player.has("stack-now.wav"):
            self.skipTest("no sound output on this machine")
        speaker.set_volume(0)
        ends = []
        speaker._player.finished.connect(lambda: ends.append(time.monotonic()))
        started = time.monotonic()
        speaker.say("Prepare to stack")
        speaker.say("Stack now")
        deadline = time.monotonic() + 15
        while (speaker._busy or speaker._queue) and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.005)
        self.assertEqual(len(ends), 2)
        self.assertGreater(ends[0] - started, 0.9)   # "Prepare to stack" is about 1.2 s
        self.assertGreater(ends[1] - ends[0], 0.5)   # then "Stack now", about 0.8 s
        self.assertLess(ends[1] - started, 4.0)


if __name__ == "__main__":
    unittest.main()
