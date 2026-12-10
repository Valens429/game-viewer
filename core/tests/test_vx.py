"""RPG Maker VX y VX Ace (usa samples/vx_demo*, vxace_demo*; se generan con samples/build_vx_demo.py)."""

import io
from pathlib import Path

import pytest

from rmview.analyze import analyze_path
from rmview.loader import open_game
from rmview.rgss import encrypt_archive_v3, read_archive_index, read_archive_member
from rmview.rmdata import Converter
from rmview.rmmap import MapViews

ROOT = Path(__file__).resolve().parents[2] / "samples"
GAMES = {
    "vx": ("VX", ROOT / "vx_demo", ".rvdata"),
    "vx_rgss2a": ("VX", ROOT / "vx_demo_packed", ".rvdata"),
    "ace": ("VX Ace", ROOT / "vxace_demo", ".rvdata2"),
    "ace_rgss3a": ("VX Ace", ROOT / "vxace_demo_packed", ".rvdata2"),
}


def test_rgss3a_round_trip():
    files = {"Data/A.rvdata2": b"hola" * 9, "Graphics/x.png": bytes(range(256)) * 3, "Data/B.rvdata2": b"z"}
    blob = io.BytesIO(encrypt_archive_v3(files))
    version, index = read_archive_index(blob)
    assert version == "RGSSAD v3" and list(index) == list(files)
    for name, data in files.items():
        assert read_archive_member(blob, index[name]) == data


@pytest.fixture(scope="module", params=list(GAMES), ids=list(GAMES))
def game(request):
    ver, root, ext = GAMES[request.param]
    return ver, root, ext, analyze_path(root)


def test_overview(game):
    ver, root, ext, ir = game
    g, s = ir["game"], ir["stats"]
    assert g["engine"] == "rpgmaker" and g["engine_version"] == ver
    assert g["name"] == f"Demo del Bosque {ver}"
    assert (s["maps"], s["events"], s["common_events"]) == (2, 12, 3)
    assert (s["menus"], s["choices"], s["endings"]) == (3, 7, 2)
    assert {f["path"]: f["title"] for f in ir["files"]}[f"Data/Map002{ext}"] == "Bosque"
    assert not [w for w in ir["warnings"] if w["level"] == "error"]


def test_speakers_and_faces(game):
    _, _, _, ir = game
    chars = {c["id"]: c["lines"] for c in ir["characters"]}
    assert chars["actor2"] == 6 and chars["lit:Anciano"] == 5  # Mara por el rostro; Anciano en la primera línea
    leo = next(n for lb in ir["labels"] for n in lb["body"] if n["t"] == "say" and n.get("who") == "actor1")
    assert leo["face"] == "Graphics/Faces/Actor1.png#0"  # hoja de 4×2 rostros, como MV


def test_routes_and_endings(game):
    _, _, _, ir = game
    assert {e["label"] for e in ir["endings"]} == {"map002_ev1_p1", "map002_ev2_p1"}
    assert ir["routes"]["complete"]


def test_currency(game):
    ver, root, _, _ = game
    assert Converter(open_game(root)).currency == "G"  # VX: System::Terms#gold; VX Ace: currency_unit


def test_map_view(game):
    ver, root, _, _ = game
    src = open_game(root)
    views = MapViews(src)
    v = views.view(1)
    assert (v["tile"], v["layers"], v["width"], v["height"]) == (32, 3, 20, 15)
    folder = "Graphics/System/Tile" if ver == "VX" else "Graphics/Tilesets/Demo_"
    assert v["tileset"]["images"][4:6] == [folder + "A5.png", folder + "B.png"]
    assert sum(1 for f in v["tileset"]["flags"] if f & 0x10) == 5  # techos y copas de árbol, encima
    assert any(x >= 1536 for x in v["data"])  # suelo de A5
    mara = next(e for e in v["events"] if e["name"] == "Mara")
    assert mara["pages"][0]["char"] == "Graphics/Characters/Actor1.png" and mara["pages"][0]["index"] == 1
    for f in views.files(v):
        assert src.read_bytes(f)


def test_battle_troop(game):
    """VX ya trae [designación, tropa, escapar, perder] como VX Ace: la batalla llama a la tropa 1."""
    _, _, _, ir = game
    calls = [n for lb in ir["labels"] for n in lb["body"] if n.get("t") == "call" and n.get("target", "").startswith("troop")]
    assert calls and all(n["target"] == "troop001" for n in calls)


def test_commands_to_mv_por_version():
    from rmview.rgss import commands_to_mv

    def conv(cmd, ver):
        return commands_to_mv([{"code": cmd[0], "indent": 0, "parameters": cmd[1]}], ver)

    # batalla: XP no tiene designación; VX y VX Ace sí
    assert conv((301, [5, True, False]), "XP")[0]["parameters"] == [0, 5, True, False]
    assert conv((301, [0, 5, True, False]), "VX")[0]["parameters"] == [0, 5, True, False]
    assert conv((301, [0, 5, True, False]), "VX Ace")[0]["parameters"] == [0, 5, True, False]
    # XP: 104 (opciones de texto) y 106 (esperar) no son "Seleccionar ítem" ni nada de MV
    assert conv((104, [2, 0]), "XP") == [] and conv((106, [20]), "XP") == []
    # XP: 105 "Procesar botón" guarda la tecla en la variable (no es texto desplazable)
    assert conv((105, [7]), "XP")[0] == {"code": 122, "indent": 0, "parameters": [7, 7, 0, 4, "Input.trigger?"]}
    # VX Ace: 104 sí es "Seleccionar ítem" y 105 es texto desplazable
    assert conv((104, [3]), "VX Ace")[0]["code"] == 104 and conv((105, [2, False]), "VX Ace")[0]["code"] == 105
