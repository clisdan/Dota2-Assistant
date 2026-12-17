"""Reading Dota's messages, the listener, and installing the config file."""
import json
import os
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

import gsi

PLAYING = "DOTA_GAMERULES_STATE_GAME_IN_PROGRESS"


def message(**game_map) -> bytes:
    return json.dumps({"provider": {"name": "Dota 2"}, "map": game_map}).encode()


class ParseTests(unittest.TestCase):
    def test_a_match_message(self):
        state = gsi.parse_payload(message(clock_time=803, game_state=PLAYING,
                                          paused=False, daytime=True))
        self.assertEqual(state, gsi.GameState(True, 803, PLAYING, False, True))
        self.assertTrue(state.alerts_allowed)
        self.assertEqual(state.phase_label, "Match in progress")

    def test_a_menu_heartbeat_is_connected_but_not_in_a_match(self):
        state = gsi.parse_payload(json.dumps({"provider": {"name": "Dota 2"}}).encode())
        self.assertFalse(state.in_match)
        self.assertFalse(state.alerts_allowed)
        self.assertEqual(state.phase_label, "In the menu")

    def test_the_clock_is_negative_before_the_horn(self):
        state = gsi.parse_payload(message(clock_time=-45, game_state="DOTA_GAMERULES_STATE_PRE_GAME"))
        self.assertEqual((state.clock, state.phase_label), (-45, "Pre-game"))

    def test_a_fractional_clock_is_rounded_down(self):
        self.assertEqual(gsi.parse_payload(message(clock_time=59.9)).clock, 59)
        self.assertEqual(gsi.parse_payload(message(clock_time=-0.5)).clock, -1)

    def test_a_missing_or_strange_clock_is_not_a_match(self):
        for clock in ("12", None, True, [1]):
            with self.subTest(clock=clock):
                self.assertFalse(gsi.parse_payload(message(clock_time=clock)).in_match)
        self.assertFalse(gsi.parse_payload(message(game_state=PLAYING)).in_match)
        self.assertFalse(gsi.parse_payload(b"[1, 2, 3]").in_match)

    def test_text_that_is_not_json_is_rejected(self):
        with self.assertRaises(ValueError):
            gsi.parse_payload(b"not json")

    def test_no_alerts_while_picking_heroes_or_after_the_match(self):
        for phase in ("DOTA_GAMERULES_STATE_HERO_SELECTION", "DOTA_GAMERULES_STATE_STRATEGY_TIME",
                      "DOTA_GAMERULES_STATE_POST_GAME"):
            with self.subTest(phase=phase):
                self.assertFalse(gsi.parse_payload(message(clock_time=103, game_state=phase)).alerts_allowed)

    def test_an_unknown_phase_still_counts_as_playing(self):
        state = gsi.parse_payload(message(clock_time=103, game_state="DOTA_GAMERULES_STATE_NEW_THING"))
        self.assertTrue(state.alerts_allowed)


class ListenerTests(unittest.TestCase):
    def setUp(self):
        self.received = []
        self.listener = gsi.GsiListener(self.received.append, port=0)  # 0: any free port
        self.listener.start()
        self.addCleanup(self.listener.stop)
        self.url = f"http://{gsi.HOST}:{self.listener.port}"

    def post(self, body: bytes) -> int:
        with urllib.request.urlopen(urllib.request.Request(self.url, data=body), timeout=5) as reply:
            return reply.status

    def test_a_posted_message_is_passed_on(self):
        self.assertEqual(self.post(message(clock_time=103, game_state=PLAYING)), 200)
        self.assertEqual(self.received, [gsi.GameState(True, 103, PLAYING)])

    def test_a_bad_message_is_ignored_and_the_listener_keeps_working(self):
        self.assertEqual(self.post(b"{broken"), 200)
        self.assertEqual(self.received, [])
        self.assertEqual(self.post(message(clock_time=5)), 200)
        self.assertEqual(len(self.received), 1)

    def test_a_browser_visit_gets_a_plain_answer(self):
        with urllib.request.urlopen(self.url, timeout=5) as reply:
            self.assertIn(b"Dota 2 Assistant", reply.read())

    def test_a_second_copy_cannot_take_the_same_port(self):
        second = gsi.GsiListener(self.received.append, port=self.listener.port)
        with self.assertRaises(OSError):
            second.start()


class FindDotaTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.steam = self.root / "Steam"
        (self.steam / "steamapps").mkdir(parents=True)

    def make_dota(self, library: Path) -> Path:
        cfg = library / gsi.DOTA_CFG
        cfg.mkdir(parents=True)
        return cfg

    def test_finds_dota_in_the_main_steam_folder(self):
        cfg = self.make_dota(self.steam)
        self.assertEqual(gsi.find_dota_cfg_dir([self.steam]), cfg)

    def test_finds_dota_in_a_second_steam_library_on_another_drive(self):
        games = self.root / "Games Drive"
        cfg = self.make_dota(games)
        escaped = str(games).replace("\\", "\\\\")
        (self.steam / "steamapps" / "libraryfolders.vdf").write_text(
            f'"libraryfolders"\n{{\n\t"0"\n\t{{\n\t\t"path"\t\t"{escaped}"\n'
            '\t\t"apps"\n\t\t{\n\t\t\t"570"\t\t"61234567890"\n\t\t}\n\t}\n}\n', "utf-8")
        self.assertEqual(gsi.steam_libraries(self.steam), [self.steam, games])
        self.assertEqual(gsi.find_dota_cfg_dir([self.steam]), cfg)

    def test_reads_the_library_list_older_steam_versions_wrote(self):
        games = self.root / "Old Library"
        cfg = self.make_dota(games)
        escaped = str(games).replace("\\", "\\\\")
        (self.steam / "config").mkdir()
        (self.steam / "config" / "libraryfolders.vdf").write_text(
            f'"LibraryFolders"\n{{\n\t"TimeNextStatsReport"\t\t"1700000000"\n\t"1"\t\t"{escaped}"\n}}\n',
            "utf-8")
        self.assertEqual(gsi.find_dota_cfg_dir([self.steam]), cfg)

    def test_tries_each_possible_steam_folder_in_turn(self):
        cfg = self.make_dota(self.root / "SteamLibrary")
        roots = [self.root / "missing", self.steam, self.root / "SteamLibrary"]
        self.assertEqual(gsi.find_dota_cfg_dir(roots), cfg)

    def test_reports_nothing_when_dota_is_not_installed(self):
        self.assertIsNone(gsi.find_dota_cfg_dir([self.steam]))
        self.assertIsNone(gsi.find_dota_cfg_dir([self.root / "missing"]))
        self.assertIsNone(gsi.find_dota_cfg_dir([]))

    def test_the_real_search_list_has_no_duplicates(self):
        roots = [str(root).lower() for root in gsi.steam_roots()]
        self.assertEqual(len(roots), len(set(roots)))

    def test_a_folder_picked_by_hand_is_understood_at_any_level(self):
        cfg = self.make_dota(self.steam)
        dota = self.steam / "steamapps" / "common" / "dota 2 beta"
        (dota / "game" / "bin" / "win64").mkdir(parents=True)
        for picked in (self.steam, self.steam / "steamapps", self.steam / "steamapps" / "common",
                       dota, dota / "game", dota / "game" / "bin" / "win64", cfg):
            with self.subTest(picked=picked.name):
                self.assertEqual(gsi.cfg_dir_from(picked), cfg)
        self.assertIsNone(gsi.cfg_dir_from(self.root / "missing"))
        self.assertIsNone(gsi.cfg_dir_from(self.root))


class ConfigFileTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.steam = Path(folder.name) / "Steam"
        self.cfg = self.steam / gsi.DOTA_CFG
        self.cfg.mkdir(parents=True)
        self.setup = gsi.Setup(roots=[self.steam])

    def test_the_first_launch_adds_the_file_and_later_launches_leave_it(self):
        self.assertEqual(self.setup.ensure_config(), gsi.ConfigStatus("added"))
        path = self.cfg / "gamestate_integration" / gsi.CONFIG_NAME
        self.assertIn('"uri"       "http://127.0.0.1:3000"', path.read_text("utf-8"))
        path.write_text(path.read_text("utf-8") + "// edited by the player\n", "utf-8")
        self.assertEqual(gsi.Setup(roots=[self.steam]).ensure_config(), gsi.ConfigStatus("ready"))
        self.assertIn("edited by the player", path.read_text("utf-8"))  # not overwritten

    def test_a_config_under_another_name_counts_as_installed(self):
        folder = self.cfg / "gamestate_integration"
        folder.mkdir()
        (folder / "gamestate_integration_other.cfg").write_text('"uri" "http://127.0.0.1:9999"', "utf-8")
        self.assertFalse(gsi.config_installed(self.cfg))
        (folder / "gamestate_integration_mine.cfg").write_text('"uri" "http://127.0.0.1:3000"', "utf-8")
        self.assertEqual(self.setup.ensure_config(), gsi.ConfigStatus("ready"))
        self.assertFalse((folder / gsi.CONFIG_NAME).exists())

    def test_dota_missing(self):
        self.assertEqual(gsi.Setup(roots=[]).ensure_config(), gsi.ConfigStatus("missing"))

    def test_a_write_error_is_reported_not_raised(self):
        (self.cfg / "gamestate_integration").write_text("in the way", "utf-8")
        status = self.setup.ensure_config()
        self.assertEqual(status.state, "failed")
        self.assertTrue(status.detail)
        self.assertFalse(status.ok)

    def test_a_remembered_folder_that_is_gone_falls_back_to_searching(self):
        setup = gsi.Setup(roots=[self.steam], cfg_dir=self.steam / "moved away")
        self.assertTrue(setup.ensure_config().ok)
        self.assertEqual(setup.cfg_dir, self.cfg)

    def test_pointing_at_a_folder_by_hand(self):
        setup = gsi.Setup(roots=[])
        wrong = setup.use_folder(self.steam.parent)
        self.assertEqual(wrong.state, "missing")
        self.assertIn("not in that folder", wrong.detail)
        self.assertTrue(setup.use_folder(self.steam / "steamapps" / "common" / "dota 2 beta").ok)
        self.assertEqual(setup.cfg_dir, self.cfg)


class LaunchOptionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.steam = Path(folder.name) / "Steam"
        self.setup = gsi.Setup(roots=[self.steam])

    def account(self, name: str, apps: str, age: float = 0) -> None:
        config = self.steam / "userdata" / name / "config"
        config.mkdir(parents=True)
        path = config / "localconfig.vdf"
        path.write_text('"UserLocalConfigStore"\n{\n\t"friends"\n\t{\n\t\t"570"\n\t\t{\n\t\t\t'
                        '"LaunchOptions"\t\t"-gamestateintegration"\n\t\t}\n\t}\n\t"Software"\n\t{\n'
                        '\t\t"Valve"\n\t\t{\n\t\t\t"Steam"\n\t\t\t{\n\t\t\t\t"apps"\n\t\t\t\t{\n'
                        + apps + "\n\t\t\t\t}\n\t\t\t}\n\t\t}\n\t}\n}\n", "utf-8")
        stamp = time.time() - age
        os.utime(path, (stamp, stamp))

    def test_unknown_when_steam_has_no_accounts(self):
        self.assertIsNone(self.setup.launch_option_set())

    def test_set(self):
        self.account("1", '"570" { "LastPlayed" "1" "LaunchOptions" "-novid -GameStateIntegration -high" }')
        self.assertIs(self.setup.launch_option_set(), True)

    def test_not_set_when_dota_has_other_options_or_none(self):
        self.account("1", '"570" { "LaunchOptions" "-novid" }')
        self.assertIs(self.setup.launch_option_set(), False)
        self.account("2", '"570" { "LastPlayed" "1" }')
        self.assertIs(self.setup.launch_option_set(), False)

    def test_another_games_option_does_not_count(self):
        self.account("1", '"730" { "LaunchOptions" "-gamestateintegration" }\n"570" { "LastPlayed" "1" }')
        self.assertIs(self.setup.launch_option_set(), False)

    def test_the_account_used_most_recently_decides(self):
        self.account("old", '"570" { "LaunchOptions" "-gamestateintegration" }', age=5000)
        self.account("new", '"570" { "LastPlayed" "1" }')
        self.assertIs(self.setup.launch_option_set(), False)

    def test_quotes_inside_a_value_are_read_correctly(self):
        text = '"a" { "b" "say \\"hi\\" there" "c" "C:\\\\Games" }'
        self.assertEqual(gsi.vdf_value(text, ("a", "b")), 'say "hi" there')
        self.assertEqual(gsi.vdf_value(text, ("a", "c")), "C:\\Games")
        self.assertIsNone(gsi.vdf_value(text, ("a", "missing")))

    def test_starting_dota_goes_through_steam_with_the_option(self):
        started = []
        original = gsi.subprocess.Popen
        gsi.subprocess.Popen = started.append
        self.addCleanup(setattr, gsi.subprocess, "Popen", original)
        self.assertFalse(self.setup.start_dota())  # no steam.exe yet
        self.steam.mkdir(parents=True, exist_ok=True)
        (self.steam / "steam.exe").write_bytes(b"")
        self.assertTrue(self.setup.start_dota())
        self.assertEqual(started, [[str(self.steam / "steam.exe"), "-applaunch", "570",
                                    "-gamestateintegration"]])


if __name__ == "__main__":
    unittest.main()
