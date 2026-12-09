<p align="center">
  <img src="docs/cover.png" alt="RPG Maker Viewer: analyze and play any RPG Maker game" width="100%">
</p>

# RPG Maker Viewer

**Look inside any RPG Maker game and play through its events.** Point it at a game folder (or a `.zip`) and get an overview,
a world view with every map drawn and linked by its transfers, a flow map of every event, every choice with its conditions and
effects, route simulation to each ending, every character and line of dialogue, all switches and variables, and a built-in
player that draws the map with its tiles, event sprites and faces.

Works with **RPG Maker XP, VX, VX Ace, MV and MZ**. Everything runs on your machine: nothing is uploaded and **no game code
is ever executed** (Ruby scripts and plugins are listed, never run).

🌐 [rmv.valens429.site](https://rmv.valens429.site) · 🇪🇸 [Leer en español](README.es.md) · The interface itself is bilingual (ES / EN switch in the corner).

![World](docs/img/02-world.png)

## Features

| | |
|---|---|
| **Overview** | Words, estimated reading time, messages, choices, endings, maps, event pages, who talks the most, events with the most text. |
| **World** | Every map drawn with its own tileset and linked by its transfers (including transfers by variable). Click one to see it whole, play from it or jump to its events. Filter to the maps reachable from the start. |
| **Map** | Interactive flow graph of every event page, common event and battle, with choices and endings marked. |
| **Choices** | Every *Show Choices* with each option's condition, its effects on switches and variables, where it leads and which endings it can reach. |
| **Routes** | Simulates the game to find the shortest path to each ending (Game Over, return to title…) and what you have to do. |
| **Play** | Runs any event in the browser on top of its map: tiles, autotiles, event sprites (the right page for the current switches), faces, pictures and music. No walking around on purpose: you pick the event and read. |
| **Notifications** | While playing, a popup shows switches and variables that change (`+1 → 2`, `OFF → ON`). Mute noisy ones. |
| **Characters** | Actors and names that appear in messages, with their face, line counts, events where they speak and every line. |
| **Script** | Every page of every event as a readable script, searchable, titled by map and event name. |
| **Variables** | Switches, variables, self switches, items, weapons, armor and gold, with their database names: where each one changes and where it's read. |
| **Assets** | Gallery of used images and audio (encrypted MV/MZ files are decrypted in memory). |
| **Warnings** | What the analyzer couldn't fully follow: script calls, plugin commands, parallel events, unreachable maps… |
| **Export** | Script as Markdown or printable HTML/PDF, full analysis as JSON. |

Reads loose data files and packed archives — `Game.rgssad` (XP), `.rgss2a` (VX), `.rgss3a` (VX Ace) — in memory, and MV/MZ
encrypted images and audio (`.rpgmvp`, `.png_`, `.rpgmvo`, `.ogg_`…). Nothing is extracted to disk.

### Screenshots

*(All screenshots use the sample game in `samples/`, with art drawn by code for it.)*

| | |
|---|---|
| ![Play](docs/img/03-play.png) | ![Routes](docs/img/04-routes.png) |
| **Play** — the map, the event sprites and the speaker's face | **Routes** — shortest path to each ending |
| ![Choices](docs/img/05-choices.png) | ![Characters](docs/img/06-characters.png) |
| **Choices** — conditions, effects and reachable endings | **Characters** — lines and faces per character |

## Install and use

**Easiest:** download `RPGMakerViewer.exe` from the [Releases](https://github.com/Valens429/rpgmaker-viewer/releases) page and double-click it. Your browser opens the viewer; paste the path to a game folder (the one with `Game.exe`) or drag a `.zip` onto the page. Close the console window to quit.

Saved analyses live in `%LOCALAPPDATA%\rmview\analyses` (override with the `RMVIEW_DATA` environment variable).

### Command line (optional)

```powershell
RPGMakerViewer.exe analyze "C:\Games\MyRPG" -o analysis.json
RPGMakerViewer.exe serve --port 9000 --no-browser
```

### From source

Requires Python 3.10+ and Node.js (only to build the interface).

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e "core[dev]"
cd web; npm install; npm run build; cd ..
.\.venv\Scripts\rmview           # opens the viewer
.\build_exe.ps1                  # builds dist\RPGMakerViewer.exe
```

`npm run build` puts the compiled interface in `core/rmview/web_dist`, which is what the server serves.

## Development

| What | Command |
|---|---|
| API (Python) | `.\.venv\Scripts\rmview serve --no-browser` |
| Interface with hot reload | `cd web; npm run dev` → `http://localhost:5173` (proxies `/api` to port 8777) |
| Tests | `cd core; ..\.venv\Scripts\python -m pytest` |
| Sample games | `python samples\build_rm_demo.py` (MZ) and `python samples\build_xp_demo.py` (XP, loose and packed) |

```
core/rmview/    Python analyzer + FastAPI server
  loader.py            finds the game, reads archives and encrypted files
  rgss.py              Ruby Marshal reader (.rxdata/.rvdata/.rvdata2) and RGSS archives
  rmdata.py            events → statement model (messages, choices, branches, transfers, battles…)
  rmmap.py             map data for the player and the world view (tiles, events, sprites)
  analyze.py           flow graph, endings, dialogue, variables, assets
  simulate.py          route simulation
core/tests/     pytest suite (uses the sample games in samples/)
web/src/        React + TypeScript interface (graphs with Cytoscape)
  rmmap.tsx            canvas renderer for XP and MV/MZ maps
  pages/World.tsx      the world view
samples/        sample game generators; pixelart.py draws all of its art
```

The analysis engine is shared with the sister project [Ren'Py Viewer](https://github.com/Valens429/renpy-viewer), and it
still opens Ren'Py games too.

### Known gaps

- Event commands are followed statically: moving around, touch/region triggers and timing are not simulated; the player lets
  you pick which event to run instead.
- Anything decided by Ruby scripts (XP/VX/VX Ace) or plugins (MV/MZ) can't be followed without running them; the analyzer
  lists those spots under Warnings.
- Parallel and autorun common events are analyzed as if they ran once, when their switch is turned on.

## License

[MIT](LICENSE). Not affiliated with the makers of RPG Maker. The sample game's tiles, characters and faces are drawn by
`samples/pixelart.py` and is covered by the same license.
