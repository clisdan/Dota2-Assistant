"""Talking to Dota 2: the Game State Integration listener and its setup file.

Dota 2 posts a small JSON message to http://127.0.0.1:3000 about once a second
when a `gamestate_integration_*.cfg` file tells it to. This module receives those
messages, and can find the Dota 2 folder to install that file. It only reads what
the game chooses to send; it never touches the game's memory or files it does not
own.
"""
from __future__ import annotations

import json
import math
import os
import re
import subprocess
import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

HOST = "127.0.0.1"
PORT = 3000
LAUNCH_OPTION = "-gamestateintegration"
DOTA_APP_ID = "570"

CONFIG_NAME = "gamestate_integration_stack.cfg"
CONFIG_TEXT = f'''"stack_timer"
{{
    "uri"       "http://{HOST}:{PORT}"
    "timeout"   "5.0"
    "buffer"    "0.1"
    "throttle"  "0.1"
    "heartbeat" "10.0"
    "data"
    {{
        "map"      "1"
        "provider" "1"
        "player"   "1"
    }}
}}
'''

MAX_BODY = 1_000_000  # bytes; real messages are a few kilobytes

STATE_LABELS = {
    "DOTA_GAMERULES_STATE_INIT": "Loading",
    "DOTA_GAMERULES_STATE_WAIT_FOR_PLAYERS_TO_LOAD": "Players loading",
    "DOTA_GAMERULES_STATE_CUSTOM_GAME_SETUP": "Game setup",
    "DOTA_GAMERULES_STATE_HERO_SELECTION": "Hero selection",
    "DOTA_GAMERULES_STATE_STRATEGY_TIME": "Strategy time",
    "DOTA_GAMERULES_STATE_TEAM_SHOWCASE": "Team showcase",
    "DOTA_GAMERULES_STATE_WAIT_FOR_MAP_TO_LOAD": "Loading map",
    "DOTA_GAMERULES_STATE_PRE_GAME": "Pre-game",
    "DOTA_GAMERULES_STATE_GAME_IN_PROGRESS": "Match in progress",
    "DOTA_GAMERULES_STATE_POST_GAME": "Match over",
    "DOTA_GAMERULES_STATE_DISCONNECT": "Disconnected",
}
# The clock means something else in these phases, so no alerts are spoken.
# Anything not listed (including a name Valve adds later) is treated as playing.
QUIET_STATES = frozenset(STATE_LABELS) - {
    "DOTA_GAMERULES_STATE_PRE_GAME",
    "DOTA_GAMERULES_STATE_GAME_IN_PROGRESS",
}


@dataclass(frozen=True)
class GameState:
    in_match: bool = False
    clock: int = 0
    phase: str = ""             # raw game_state name from Dota
    paused: bool = False
    daytime: bool | None = None

    @property
    def phase_label(self) -> str:
        if self.phase in STATE_LABELS:
            return STATE_LABELS[self.phase]
        return "Match in progress" if self.in_match else "In the menu"

    @property
    def alerts_allowed(self) -> bool:
        return self.in_match and self.phase not in QUIET_STATES


def parse_payload(raw: bytes) -> GameState:
    """Read one message from Dota. Raises ValueError if it is not valid JSON."""
    data = json.loads(raw)
    game_map = data.get("map") if isinstance(data, dict) else None
    if not isinstance(game_map, dict):
        return GameState()  # heartbeat from the menu: connected, no match
    clock = game_map.get("clock_time")
    if isinstance(clock, bool) or not isinstance(clock, (int, float)) or not math.isfinite(clock):
        return GameState()
    daytime = game_map.get("daytime")
    return GameState(
        in_match=True,
        clock=math.floor(clock),
        phase=str(game_map.get("game_state", "")),
        paused=game_map.get("paused") is True,
        daytime=daytime if isinstance(daytime, bool) else None,
    )


class _Server(HTTPServer):
    # The default lets a second copy of the app bind the same port on Windows and
    # silently split the messages. Refuse instead, so the app can say so.
    allow_reuse_address = False


class GsiListener:
    """Receives Dota's messages on a background thread.

    `on_state` is called from that thread with a GameState for every valid
    message, so it must be thread-safe (the app passes a Qt signal's emit).
    """

    def __init__(self, on_state, host: str = HOST, port: int = PORT) -> None:
        self._on_state = on_state
        self._address = (host, port)
        self._server: HTTPServer | None = None
        self.port = port

    def start(self) -> None:
        """Start listening. Raises OSError if the port is already taken."""
        on_state = self._on_state

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                try:
                    length = int(self.headers.get("Content-Length", 0))
                    if 0 < length <= MAX_BODY:
                        on_state(parse_payload(self.rfile.read(length)))
                except (ValueError, OSError):
                    pass  # a malformed message must never stop the listener
                self._reply(b"")

            def do_GET(self):
                self._reply(b"Dota 2 Assistant is listening for Game State Integration.\n")

            def _reply(self, body: bytes):
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass  # no console in the packaged app

        self._server = _Server(self._address, Handler)
        self.port = self._server.server_address[1]
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def stop(self) -> None:
        if self._server:
            self._server.shutdown()
            self._server.server_close()
            self._server = None


# ---------------------------------------------------------------------------
# Setup: find Dota 2, install the config file, check the Steam launch option
# ---------------------------------------------------------------------------

DOTA_CFG = Path("steamapps", "common", "dota 2 beta", "game", "dota", "cfg")

# Where Steam or a Steam library usually lives. Tried on every fixed drive, in
# case the registry does not say where Steam is.
COMMON_FOLDERS = ("Program Files (x86)/Steam", "Program Files/Steam", "Steam",
                  "SteamLibrary", "Games/Steam", "Games/SteamLibrary")


_VDF_TOKEN = re.compile(r'"((?:[^"\\]|\\.)*)"|([{}])')


def vdf_pairs(text: str):
    """Every "key" "value" pair in one of Steam's .vdf files.

    Yields (sections, key, value): the names of the sections the pair sits inside
    and the key, all in lower case, then the value.
    """
    inside: list[str] = []
    key = None
    for match in _VDF_TOKEN.finditer(text):
        word, brace = match.groups()
        if brace == "{":
            inside.append((key or "").lower())
            key = None
        elif brace == "}":
            if inside:
                inside.pop()
            key = None
        elif key is None:
            key = word
        else:
            yield tuple(inside), key.lower(), word.replace('\\"', '"').replace("\\\\", "\\")
            key = None


def vdf_value(text: str, path: tuple[str, ...]) -> str | None:
    """The value stored at `path` (section names, then the key) in a .vdf file."""
    for inside, key, value in vdf_pairs(text):
        if (*inside, key) == path:
            return value
    return None


def _fixed_drives() -> list[Path]:
    try:
        import ctypes
        kernel = ctypes.windll.kernel32
    except (ImportError, AttributeError):
        return []  # not Windows
    present = kernel.GetLogicalDrives()
    drives = [f"{chr(ord('A') + index)}:\\" for index in range(26) if present >> index & 1]
    return [Path(drive) for drive in drives if kernel.GetDriveTypeW(drive) == 3]  # 3: fixed disk


def steam_roots() -> list[Path]:
    """Folders that may hold Steam or a Steam library, most likely first."""
    roots: list[Path] = []
    try:
        import winreg
    except ImportError:
        winreg = None
    if winreg:
        for hive, key, value in (
            (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath"),
        ):
            try:
                with winreg.OpenKey(hive, key) as handle:
                    roots.append(Path(winreg.QueryValueEx(handle, value)[0]))
            except OSError:
                continue
    roots += [drive / folder for drive in _fixed_drives() for folder in COMMON_FOLDERS]
    seen, unique = set(), []
    for root in roots:
        key = os.path.normcase(os.path.normpath(root))
        if key not in seen:
            seen.add(key)
            unique.append(root)
    return unique


def steam_libraries(steam_root: Path) -> list[Path]:
    """The Steam folder plus its extra library folders (games kept on other drives)."""
    libraries = [steam_root]
    for name in ("steamapps/libraryfolders.vdf", "config/libraryfolders.vdf"):
        try:
            text = (steam_root / name).read_text("utf-8", "replace")
        except OSError:
            continue
        # Current Steam writes  "path" "D:\\Games";  older Steam wrote  "1" "D:\\Games".
        for _, key, value in vdf_pairs(text):
            folder = Path(value)
            if (key == "path" or key.isdigit()) and folder.is_absolute() and folder not in libraries:
                libraries.append(folder)
    return libraries


def find_dota_cfg_dir(roots: list[Path] | None = None) -> Path | None:
    """Dota 2's `game/dota/cfg` folder, or None if Dota 2 was not found."""
    for root in steam_roots() if roots is None else roots:
        for library in steam_libraries(root):
            cfg = library / DOTA_CFG
            if cfg.is_dir():
                return cfg
    return None


def cfg_dir_from(folder: Path) -> Path | None:
    """Dota's cfg folder, given any folder the player picked in or around the game.

    Accepts the Steam folder, a Steam library, `dota 2 beta` itself, or a folder
    somewhere inside the game.
    """
    below = (DOTA_CFG, Path(*DOTA_CFG.parts[1:]), Path(*DOTA_CFG.parts[2:]), Path(*DOTA_CFG.parts[3:]))
    for start in (folder, *folder.parents):
        for part in below:
            cfg = start / part
            if cfg.is_dir() and (cfg.parent.parent / "dota").is_dir():
                return cfg
    return None


def config_installed(cfg_dir: Path) -> bool:
    """True if any Game State Integration file there already points at this app."""
    target = f"{HOST}:{PORT}"
    for path in (cfg_dir / "gamestate_integration").glob("gamestate_integration_*.cfg"):
        try:
            if target in path.read_text("utf-8", "replace"):
                return True
        except OSError:
            continue
    return False


def install_config(cfg_dir: Path) -> Path:
    """Write the config file into Dota's folder. Raises OSError if it cannot."""
    folder = cfg_dir / "gamestate_integration"
    folder.mkdir(exist_ok=True)
    path = folder / CONFIG_NAME
    path.write_text(CONFIG_TEXT, "utf-8")
    return path


@dataclass(frozen=True)
class ConfigStatus:
    """What happened to the Game State Integration file.

    state: "ready" (it was already there), "added" (written just now),
    "missing" (Dota 2 was not found) or "failed" (the file could not be written).
    """

    state: str
    detail: str = ""

    @property
    def ok(self) -> bool:
        return self.state in ("ready", "added")


class Setup:
    """Finds Dota 2 on this PC and keeps the Game State Integration file in place."""

    def __init__(self, roots: list[Path] | None = None, cfg_dir: Path | None = None) -> None:
        self._roots = roots     # None: look in the registry and the usual folders
        self.cfg_dir = cfg_dir  # set when the player pointed at the folder by hand

    def _steam_roots(self) -> list[Path]:
        return steam_roots() if self._roots is None else self._roots

    def ensure_config(self) -> ConfigStatus:
        """Install the config file if it is not there yet. Safe to call every launch."""
        if self.cfg_dir is None or not self.cfg_dir.is_dir():
            self.cfg_dir = find_dota_cfg_dir(self._steam_roots())
        if self.cfg_dir is None:
            return ConfigStatus("missing")
        if config_installed(self.cfg_dir):
            return ConfigStatus("ready")
        try:
            install_config(self.cfg_dir)
        except OSError as error:
            return ConfigStatus("failed", error.strerror or str(error))
        return ConfigStatus("added")

    def use_folder(self, folder: Path) -> ConfigStatus:
        """The player picked where Dota 2 is. Install there if it really is Dota."""
        cfg_dir = cfg_dir_from(folder)
        if cfg_dir is None:
            return ConfigStatus("missing", "Dota 2 is not in that folder. Pick the folder "
                                           "named \u201cdota 2 beta\u201d, or the Steam folder it is in.")
        self.cfg_dir = cfg_dir
        return self.ensure_config()

    def launch_option_set(self) -> bool | None:
        """Whether Dota 2 has the launch option in Steam. None if it cannot be told."""
        newest, newest_time = None, 0.0
        for root in self._steam_roots():
            for path in (root / "userdata").glob("*/config/localconfig.vdf"):
                try:
                    modified = path.stat().st_mtime
                except OSError:
                    continue
                if modified > newest_time:  # the Steam account used most recently
                    newest, newest_time = path, modified
        if newest is None:
            return None
        try:
            text = newest.read_text("utf-8", "replace")
        except OSError:
            return None
        options = vdf_value(text, ("userlocalconfigstore", "software", "valve", "steam",
                                   "apps", DOTA_APP_ID, "launchoptions"))
        return LAUNCH_OPTION in (options or "").lower()

    def steam_exe(self) -> Path | None:
        for root in self._steam_roots():
            if (root / "steam.exe").is_file():
                return root / "steam.exe"
        return None

    def start_dota(self) -> bool:
        """Ask Steam to start Dota 2 with the launch option added for this session."""
        steam = self.steam_exe()
        if steam is None:
            return False
        try:
            subprocess.Popen([str(steam), "-applaunch", DOTA_APP_ID, LAUNCH_OPTION])
        except OSError:
            return False
        return True
