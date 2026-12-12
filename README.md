<p align="center">
  <img src="docs/cover.png" alt="Game Viewer: Ren'Py, RPG Maker, GameMaker and Clickteam Fusion in one app" width="100%">
</p>

# Game Viewer

**One viewer for four engines: open a game and see how it's built.** Point it at a game folder (or a `.zip`) and it detects the
engine, switches its texts and its colour — **pink for Ren'Py, blue for RPG Maker, red for GameMaker, amber for Clickteam Fusion** — and shows you the
flow, every choice, the routes to each ending, every character and line of dialogue, the variables and the assets.

Everything runs on your machine: nothing is uploaded (except the texts, if you choose to translate them online) and **no game code is ever executed** (Ruby scripts, plugins, GML code
and Fusion events are read and shown, never run).

🇪🇸 [Leer en español](README.es.md) · The interface itself is bilingual (ES / EN switch in the corner).

| Engine | Colour | What it opens |
|---|---|---|
| **Ren'Py** | pink | `.rpy` scripts, compiled `.rpyc`, `.rpa` archives, translations |
| **RPG Maker** | blue | XP, VX, VX Ace (`.rxdata`/`.rvdata`/`.rvdata2`, packed archives), MV and MZ (JSON, encrypted images and audio) |
| **GameMaker** | red | compiled games (`data.win`, bytecode 15+, VM) and source projects (`.yyp` + `.gml`) |
| **Clickteam Fusion** | amber | Fusion 2.5 games: the `.exe` (appended `PAME`/`PAMU` data) or a loose `.ccn` / `.dat` |

### Screenshots

*(Sample games from `samples/`, with art drawn by code. The colour follows the engine.)*

| | |
|---|---|
| ![Ren'Py · Map](docs/shots/renpy-mapa.webp) | ![RPG Maker · World](docs/shots/rpgmaker-mundo.webp) |
| **Ren'Py · Map** | **RPG Maker · World** |
| ![GameMaker · World](docs/shots/gamemaker-mundo.webp) | ![GameMaker · Code, rebuilt from the bytecode](docs/shots/gamemaker-codigo.webp) |
| **GameMaker · World** | **GameMaker · Code, rebuilt from the bytecode** |
| ![Ren'Py · Choices](docs/shots/renpy-decisiones.webp) | ![RPG Maker · Routes](docs/shots/rpgmaker-rutas.webp) |
| **Ren'Py · Choices** | **RPG Maker · Routes** |
| ![Clickteam Fusion · Overview](docs/shots/clickteam-resumen.webp) | |
| **Clickteam Fusion · Overview** | |

## What you get

The tabs adapt to the engine; most are shared.

| | |
|---|---|
| **Overview** | Words, reading time, choices, endings, characters, maps or rooms. For GameMaker it also shows the detected dialogue system; for Clickteam, the frames and the runtime version. |
| **World** | RPG Maker: every map drawn and linked by its transfers. GameMaker: every room drawn (tiles, backgrounds, instances, views) with the events of each instance. Clickteam: every frame drawn with its objects (sprites, backgrounds, texts, counters). |
| **Events** | Clickteam only: each frame's event groups (conditions and actions), foldable and nested. |
| **Map** | Interactive flow graph: labels, events, scripts, room changes, choices and endings. |
| **Choices / Routes** | Every choice with its conditions and effects, and a simulation that finds the shortest path to each ending. |
| **Characters / Script** | Who speaks and every line; the script as readable text, searchable. |
| **Variables** | Where each switch, variable, `global.*` or Fusion counter changes and where it's read. |
| **Code** | GameMaker: the GML of every object event, script and room — the `.gml` as written in a project, or **reconstructed from the bytecode** of a compiled game (what can't be reconstructed is marked, never invented). |
| **Play** | RPG Maker: runs any event in the browser on top of its map. (Not available for GameMaker or Clickteam.) |
| **Assets** | Images, sprites, audio, fonts. Encrypted RPG Maker files are decrypted in memory; Fusion's encrypted banks too. |
| **Warnings** | What the analyzer couldn't fully follow. |
| **Export** | Script as Markdown or printable HTML/PDF, full analysis as JSON. |

### How each engine is read

- **Ren'Py:** parses the scripts (or the AST of the compiled ones) into labels, menus, jumps, conditions and dialogue.
- **RPG Maker:** converts event commands (messages, choices, branches, transfers, battles) into the same statement model.
- **GameMaker:** reads `data.win` (assets, rooms, objects, strings, code) or a `.yyp` project, parses or decompiles the GML and
  translates it into the same model: rooms become maps, object events and scripts become labels, `room_goto` becomes a jump,
  and the dialogue system is detected by looking at which function or array receives the most texts. Games compiled with YYC have
  no code, so only their assets and rooms can be shown.
- **Clickteam Fusion:** reads the game container (the `.exe` or a `.ccn`, with its RC4 encryption and zlib/LZ4 banks), draws every
  frame and translates its events into the same model: each frame becomes a label, "jump to frame" / next / previous become
  jumps, "end application" becomes an ending, counters become variables, texts become dialogue and clicks on several zones of a
  screen are read as a menu. Conditions and actions it can't name are shown as "condition type/number" with a warning.

## Translate (Ren'Py and RPG Maker MV/MZ)

The **Review / Translate** switch lists every text of the game so you can translate it by hand, through CSV, or with
Google Translate (free, unofficial), Google Cloud or DeepL (your own key, stored encrypted on your PC). It also works with an LLM: Claude, any
OpenAI-compatible API or a local model (Ollama), which see who is speaking and the previous lines. A **glossary**
fixes names and terms. When building the patch you can **pick the font** (useful when the game's font lacks accented letters). Codes such as
`[name]` or `\C[2]` are protected and the original game is never modified. **Online translation sends the texts to the
service you pick**; you see how many before sending. **Playable patch** downloads a
`.zip` with the translation to extract over a copy of the game.

It works in the web version too, with some differences: Google Translate, Google Cloud and OpenAI-compatible APIs only
(a local model must accept requests from the site, in Ollama via `OLLAMA_ORIGINS`), API keys are kept just while the
tab is open, and your translations are saved in that browser (export the CSV to keep a copy).

## Install and use

**Easiest:** download `GameViewer.exe` from the Releases page and double-click it. Your browser opens the viewer; paste the path
to a game folder (or a GameMaker project) or drag a `.zip` onto the page. Close the console window to quit.

Saved analyses live in `%LOCALAPPDATA%\rmview\analyses` (override with the `RMVIEW_DATA` environment variable).

```powershell
GameViewer.exe analyze "C:\Games\MyGame" -o analysis.json
GameViewer.exe serve --port 9000 --no-browser
```

### From source

Requires Python 3.10+ and Node.js (only to build the interface).

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e "core[dev]"
cd web; npm install; npm run build; cd ..
.\.venv\Scripts\rmview           # opens the viewer
.\build_exe.ps1                  # builds dist\GameViewer.exe
```

## Development

| What | Command |
|---|---|
| API (Python) | `.\.venv\Scripts\rmview serve --no-browser` |
| Interface with hot reload | `cd web; npm run dev` → `http://localhost:5173` (proxies `/api` to the server's port) |
| Tests | `cd core; ..\.venv\Scripts\python -m pytest` |
| Sample games | `python samples\build_gm_demo.py` and `python samples\build_gm_project.py` (GameMaker), `build_rm_demo.py`, `build_xp_demo.py`, `build_vx_demo.py` (RPG Maker), `build_compiled_demo.py` (Ren'Py), `build_cf_demo.py` (Clickteam Fusion) |

```
core/rmview/    Python analyzer + FastAPI server
  loader.py            detects the engine and reads the game (folders, archives, encrypted files)
  parser.py, rpyc.py   Ren'Py scripts and compiled scripts
  rgss.py, rmdata.py   RPG Maker: Ruby Marshal reader, events → statement model
  gmwin.py, gmproj.py  GameMaker: data.win and .yyp projects
  gml.py, gmcode.py    GML parser and bytecode decompiler
  cfwin.py, cfevents.py  Clickteam Fusion: game container, frames, objects and event groups
  cfdata.py            Fusion events → statement model (frames, jumps, counters, texts)
  gmdata.py            GML → statement model (rooms, events, dialogue detection)
  analyze.py           flow graph, endings, dialogue, variables, assets (shared by the four engines)
  simulate.py          route simulation
core/tests/     pytest suite
web/src/        React + TypeScript interface (graphs with Cytoscape); engine.ts holds the per-engine theme
samples/        sample game generators (pixelart.py draws all the art; gm_compile.py is a tiny GML compiler for test games)
PLAN_GAMEMAKER.md   how the GameMaker support was planned and what is left
PLAN_CLICKTEAM.md   the same for Clickteam Fusion
```

### Known gaps

- Event commands and GML code are followed statically: movement, timing and anything computed while playing are not simulated.
- RPG Maker: Ruby scripts and plugins can't be followed without running them; they're listed under Warnings.
- GameMaker: parameter names and constants are lost when a game is compiled (`argument0`, `vk_enter` shows as 13); stories read
  from separate localization files aren't followed; there is no Play tab yet.
- Clickteam Fusion: only Fusion 2.5 builds were tested; sounds, music and fonts aren't shown yet, and third-party extensions and
  protected games show up as "unknown object" with a warning. Games can't be played in the viewer (events are read as data).

## License

[MIT](LICENSE). Not affiliated with the makers of Ren'Py, RPG Maker, GameMaker or Clickteam Fusion. The sample games' art is drawn by
`samples/pixelart.py` and covered by the same license.
