<p align="center">
  <img src="docs/cover.png" alt="Ren'Py Viewer: analyze and play any Ren'Py visual novel" width="100%">
</p>

# Ren'Py Viewer

**Analyze and play through any Ren'Py visual novel from its script files.** Point it at a game folder (or a `.zip`) and get
an overview, a flow map, every choice with its conditions and effects, route simulation to each ending, every character and
line of dialogue, all variables and assets, and a built-in player that runs the script with the game's own images.

Everything runs on your machine: nothing is uploaded and **no game code is ever executed**.

🇪🇸 [Leer en español](README.es.md) · The interface itself is bilingual (ES / EN switch in the corner).

![Overview](docs/img/01-overview.png)

## Features

| | |
|---|---|
| **Overview** | Words, estimated reading time, dialogue lines, choices, endings, who talks the most, longest scenes, translation coverage. |
| **Map** | Interactive flow graph of every label, jump, call and menu, with a per-file view for big games. |
| **Choices** | Every menu with each option's condition, its effects on variables, where it leads and which endings it can reach. |
| **Routes** | Simulates the script to find the shortest path to each ending and what you have to pick, or which endings can never be reached. |
| **Play** | Runs the script in the browser from any label, with backgrounds, characters (including sprites assembled from layers), music, choices and a variable panel. Starting mid-chapter rebuilds the screen from the labels that lead there. |
| **Notifications** | While playing, a popup shows variables that change (`+1 → 2`, `False → True`). Mute noisy ones. |
| **Characters** | Everyone with lines, word counts, scenes where they speak, and every line they say. |
| **Script** | The whole script, searchable, with optional code/effects and image/audio previews. |
| **Variables** | Where each variable is modified and where it is read. |
| **Assets** | Gallery of used images, audio, and characters assembled from pieces. |
| **Warnings** | Things the analyzer couldn't fully follow (dynamic jumps, missing labels, unreachable scenes…). |
| **Export** | Script as Markdown or printable HTML/PDF, full analysis as JSON. |

Reads plain `.rpy` scripts, compiled `.rpyc` files and packed `.rpa` archives (read in memory, nothing is extracted to disk).

### Screenshots

*(Shown with Purrfect Apawcalypse: Purrgatory Furever. The game's art belongs to its creators and appears here only to illustrate the tool.)*

| | |
|---|---|
| ![Play](docs/img/05-play.png) | ![Notifications](docs/img/06-play-notifications.png) |
| **Play** — script running with the game's images | **Notifications** — variables changing as you play |
| ![Map](docs/img/02-map.png) | ![Routes](docs/img/04-routes.png) |
| **Map** — flow between script files (click one to open its label map) | **Routes** — shortest path to each ending |
| ![Choices](docs/img/03-choices.png) | ![Characters](docs/img/07-characters.png) |
| **Choices** — conditions, effects and reachable endings | **Characters** — lines and scenes per character |
| ![Script](docs/img/08-script.png) | ![Assets](docs/img/09-assets.png) |
| **Script** — searchable, with conditions inline | **Assets** — gallery and assembled characters |

## Install

Requires Python 3.10+ and Node.js (only to build the interface).

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e "core[dev]"
cd web; npm install; npm run build; cd ..
```

`npm run build` puts the compiled interface in `core/rpyview/web_dist`, which is what the server serves.

## Use

```powershell
.\.venv\Scripts\rpyview serve
```

It opens `http://127.0.0.1:8777`. Paste the path to a game folder, or drag a `.zip` onto the page.

Without the interface:

```powershell
.\.venv\Scripts\rpyview analyze "C:\Games\MyNovel" -o analysis.json
```

Saved analyses live in `%LOCALAPPDATA%\rpyview\analyses` (override with the `RPYVIEW_DATA` environment variable).

## Development

| What | Command |
|---|---|
| API (Python) | `.\.venv\Scripts\rpyview serve --no-browser` |
| Interface with hot reload | `cd web; npm run dev` → `http://localhost:5173` (proxies `/api` to port 8777) |
| Tests | `cd core; ..\.venv\Scripts\python -m pytest` |

```
core/rpyview/   Python analyzer + FastAPI server
  lexer.py parser.py   .rpy → statement model
  rpyc.py rpa.py       compiled scripts and archives
  safepickle.py        pickle reader that never runs code
  pyexpr.py            static analysis of embedded Python
  analyze.py           flow graph, endings, dialogue, variables, assets
  simulate.py          route simulation
  sprites.py           image definitions (layered / composite sprites)
core/tests/     pytest suite (uses the sample game in samples/)
web/src/        React + TypeScript interface (map with Cytoscape)
  en.ts serverMsgs.ts  English strings and translations of analyzer messages
```

Notes in Spanish about design decisions, the review against real games and known gaps: [docs/NOTAS.es.md](docs/NOTAS.es.md).
The original plan is in [PLAN.md](PLAN.md).

### Known gaps

- Animations (ATL) show only their first frame, and `zorder` is ignored in the player.
- Games that advance with their own screens or custom code (point-and-click, story read from external files) can't be fully
  followed without running them; the analyzer says so in the warnings.

## License

[MIT](LICENSE). The screenshots show a third-party game whose art is not covered by this license.
