# Dota 2 Assistant

Voice reminders for the Dota 2 timings that are easy to miss: when to stack a camp, when a power rune or wisdom shrine is coming, when the Tormentor spawns. A calm voice calls each one out, so you can keep your eyes on the fight instead of the clock.

It follows the match clock that Dota 2 itself sends out, so the calls stay correct through pauses.

<img src="docs/match.png" width="840" alt="Dota 2 Assistant during a match: the match clock, the next call with a countdown, the calls after it, a switch for each alert, voice volume and the overlay switch">

## What it calls out

| Alert | What you hear | When |
| --- | --- | --- |
| Stack camps | "Prepare to stack", then "Stack now" | :43 and :51 of every minute, from 1:00 |
| Power runes | "Power rune spawning" | 30 seconds before each rune: 5:30, 7:30, 9:30 and so on |
| Wisdom shrines | "Prepare for wisdom shrine", then "Wisdom shrine is active" | 6:30 and 7:00, then every 7 minutes |
| Tormentor | "Prepare for Tormentor", then "Tormentor has spawned" | 14:30 and 15:00 |
| Creep drag (off by default) | "Prepare to drag creeps" | :10 and :40 for the first six minutes |

Each alert has its own switch. The defaults follow patch 7.42. When a patch moves something, press **Timings…** and change the number yourself; there is no need to wait for an update.

<img src="docs/timings.png" width="520" alt="The Timings window: first spawn, repeat and warning time for power runes, wisdom shrines and Tormentor, and the two stack seconds">

## Get started

1. Download `Dota2Assistant.zip` from the [latest release](https://github.com/clisdan/Dota2-Assistant/releases/latest) and unzip it.
2. Open `Dota2Assistant.exe`. It finds Dota 2 on your PC and puts its Game State Integration file in place by itself. Windows may show a "Windows protected your PC" notice because the app is not signed; choose **More info**, then **Run anyway**.
3. Give Dota 2 the launch option `-gamestateintegration`. Dota 2 only sends its clock when it is started with this. You can do it either way:
   - Once, in Steam: right-click Dota 2, choose **Properties**, and type it into **Launch Options**. The app notices when this is done.
   - Or press **Start Dota 2** in the app, which starts the game with the option for that session.
4. Start a match, or open any live game in the Watch tab. The window shows the match clock and the next call.

If Dota 2 was already open when you first started the app, restart Dota 2 once so it loads the new file.

<img src="docs/setup.png" width="840" alt="The first screen: the Game State Integration file is installed automatically, and the launch option step has a Start Dota 2 button">

<details>
<summary>Where the launch option goes in Steam</summary>
<br>
<img width="833" height="469" alt="Steam, Dota 2 properties, Launch Options with -gamestateintegration" src="https://github.com/user-attachments/assets/177d6edb-c8f2-4ec2-aeb2-9c5c9d3774d6" />
</details>

## The voice

The alerts are short recorded clips in a calm, level, lower-pitched female voice, in the style of an aircraft cockpit callout: a few fixed phrases, always worded the same way, with the one urgent call ("Stack now") spoken a little faster than the advisory ones. Press **Test** to hear it, and set the volume with the slider.

The clips were generated with [Kokoro](https://github.com/hexgrad/kokoro), an open-source speech model (voice `bf_emma`), by `tools/make_voice.py`. They ship with the app, so it sounds the same on every PC. A phrase without a clip falls back to the Windows voice.

## The overlay

Switch on **On-screen overlay** for a small strip that stays on top of the game with the match clock, the next call and a countdown. Drag it wherever you like; it remembers the spot. It needs Dota 2 in borderless window mode, and it never takes keyboard focus from the game.

<img src="docs/overlay.png" width="292" alt="The overlay: match clock, next call, countdown">

There is also a dark mode.

<img src="docs/match-dark.png" width="840" alt="Dota 2 Assistant in dark mode">

## What it does and does not touch

- It reads Game State Integration, the interface Valve provides for companion tools. It does not read the game's memory and does not change how the game runs.
- It adds one small file, `gamestate_integration_stack.cfg`, to Dota's `cfg\gamestate_integration` folder. That file tells Dota 2 to send the match clock to this app. Delete it to undo.
- It listens only on this computer (`127.0.0.1:3000`) and sends nothing over the internet.
- The code is all here to read.

## Troubleshooting

- **"Waiting for Dota 2" while you are in a match.** Check the launch option (step 3), and restart Dota 2 once after the first run of the app.
- **"Dota 2 was not found automatically."** Press **Find Dota 2…** and choose the folder where Dota 2 is installed (the one named `dota 2 beta`, or the Steam folder it is in).
- **"Not listening".** Port 3000 is in use, usually because the app is already open.
- **No sound.** Press **Test** and raise the volume slider.
- **Something else.** Run `Dota2Assistant.exe --check report.txt` to write a short report of what works on your PC (plus a picture of the window, `report.png`).

## How it works

```mermaid
flowchart LR
    A[Dota 2] -- "match clock, about once a second<br>(Game State Integration)" --> B["Listener<br>gsi.py"]
    B --> C["Alert schedule<br>timings.py"]
    C --> D["Voice<br>voice.py"]
    C --> E["Window and overlay<br>Dota2Assistant.py"]
```

- `gsi.py` receives the game's messages on a background thread, finds the Dota 2 folder (registry, every Steam library, common install folders) and installs the config file.
- `timings.py` holds the schedule. It is plain Python with no interface code, so the rules can be read and tested on their own.
- `voice.py` plays the recorded clips one after another, so two alerts at the same second do not talk over each other.
- `Dota2Assistant.py` and `widgets.py` are the window.

Two details that matter in a real match:

- An alert fires when the clock *passes* its time, not when it *equals* it. Messages from the game can skip or repeat a second; this way an alert is neither lost nor spoken twice.
- Nothing fires for time that was jumped over. Joining a match late or scrubbing through a replay does not replay old alerts.

## Run from source

Needs Windows and Python 3.10 or newer.

```
pip install -r requirements.txt
python Dota2Assistant.py
```

Run the tests (no game needed; they use a pretend Steam folder, throwaway settings and no sound):

```
python -m unittest
```

Build the `.exe`:

```
pip install pyinstaller
pyinstaller Dota2Assistant.spec
```

`tools/make_screenshots.py` renders the pictures in this README, and `tools/make_voice.py` re-records the voice clips.
