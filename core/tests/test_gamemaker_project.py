"""GameMaker, Fase 3: proyectos fuente (.yyp). El proyecto de ejemplo (samples/gm_demo_src) es el mismo juego que
samples/gm_demo (data.win), así que leer uno u otro tiene que dar lo mismo."""

from __future__ import annotations

import shutil
import sys
import zipfile
from pathlib import Path

import pytest

from rmview import gmproj, gmwin
from rmview.loader import open_game

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "samples" / "gm_demo_src"
WIN = ROOT / "samples" / "gm_demo"
sys.path.insert(0, str(ROOT / "samples"))


@pytest.fixture(scope="module")
def proj():
    return open_game(SRC)


@pytest.fixture(scope="module")
def win():
    return open_game(WIN)


def test_loads_trailing_commas():
    text = '{"a":[1,2,],"b":{"c":"x,}",},"d":"\\",]",}'
    assert gmproj.loads(text) == {"a": [1, 2], "b": {"c": "x,}"}, "d": '",]'}
    assert gmproj.loads("﻿{}") == {}


def test_decode_tiles():
    empty = -2147483648
    packed = {"SerialiseWidth": 3, "SerialiseHeight": 2, "TileDataFormat": 1,
              "TileCompressedData": [-3, empty, 2, 5, 1 << 28 | 6, -1, 7]}
    assert gmproj.decode_tiles(packed) == [0, 0, 0, 5, 1 << 28 | 6, 7]
    raw = {"SerialiseWidth": 2, "SerialiseHeight": 1, "TileSerialiseData": [empty, 9]}
    assert gmproj.decode_tiles(raw) == [0, 9]
    short = {"SerialiseWidth": 2, "SerialiseHeight": 2, "TileSerialiseData": [1]}
    assert gmproj.decode_tiles(short) == [1, 0, 0, 0]  # rellena lo que falta


def test_detects_project(proj):
    assert proj.engine == "gamemaker"
    assert proj.gm.kind == "project" and proj.gm_error is None and proj.gm.warnings == []
    assert open_game(SRC / "Aventura.yyp").gm.kind == "project"  # abrir el .yyp directamente


def test_summary_same_as_data_win(proj, win):
    p, w = proj.gm.summary(), win.gm.summary()
    assert p["source"] == "project" and p["version"].startswith("Proyecto de GameMaker 2024")
    for key in ("name", "internal_name", "start_room", "room_order", "window", "scripts", "audio_groups"):
        assert p[key] == w[key], key
    assert [(r["name"], r["width"], r["height"]) for r in p["rooms"]] == \
        [(r["name"], r["width"], r["height"]) for r in w["rooms"]]
    assert [{k: o[k] for k in ("name", "sprite", "visible", "events", "parent", "persistent")}
            for o in p["objects"]] == w["objects"]
    wsp = {s["name"]: s for s in w["sprites"]}
    for s in p["sprites"]:
        if s["name"] in wsp:  # el proyecto además tiene el sprite del tileset
            assert s == wsp[s["name"]], s["name"]
    assert [(f["name"], f["display"], f["size"]) for f in p["fonts"]] == \
        [(f["name"], f["display"], f["size"]) for f in w["fonts"]]
    assert {s["name"]: s["group"] for s in p["sounds"]} == {s["name"]: s["group"] for s in w["sounds"]}
    assert all(s["file"] for s in p["sounds"])
    assert p["counts"]["code"] == 8  # 1 script + 6 eventos + el código de creación de una room
    ctrl = next(o for o in p["objects"] if o["name"] == "obj_control")
    assert ctrl["events"] == ["Create_0", "Draw_64"]
    assert next(o for o in p["objects"] if o["name"] == "obj_cofre")["events"] == ["Collision_obj_jugador"]


def _room(r: dict) -> tuple:
    layers = []
    for lay in r["layers"]:
        d = {k: lay[k] for k in ("name", "type", "depth", "visible", "x", "y")}
        if "tiles" in lay:
            t = lay["tiles"]
            d["tiles"] = (t["tileset"], t["file"], t["tile"], t["columns"], t["w"], t["h"], t["data"], t["origin"],
                          t["step"])
        if "background" in lay:
            d["background"] = lay["background"]
        if "assets" in lay:
            d["sprites"] = [{k: v for k, v in s.items() if k != "name"} for s in lay["assets"]["sprites"]]
        if "instances" in lay:
            d["instances"] = len(lay["instances"])
        layers.append(d)
    insts = [{k: v for k, v in i.items() if k not in ("id", "name")} for i in r["instances"]]
    return (layers, insts, r["views"], r["width"], r["height"], r["views_enabled"], r["persistent"],
            r["creation_code"])


@pytest.mark.parametrize("name", ["rm_pueblo", "rm_bosque", "rm_final"])
def test_rooms_same_as_data_win(proj, win, name):
    p, w = proj.gm.room(name), win.gm.room(name)
    assert p["warnings"] == []
    assert _room(p) == _room(w)
    # las capas de instancias apuntan a instancias que existen
    ids = {i["id"] for i in p["instances"]}
    assert all(i in ids for lay in p["layers"] for i in lay.get("instances", []))


def _rgba(src, rel: str) -> tuple:
    """Tamaño y píxeles (los transparentes, todos iguales)."""
    w, h, px = gmwin.decode_png(src.read_bytes(rel))
    return (w, h), bytes(b for p in zip(*[iter(px)] * 4) for b in (p if p[3] else (0, 0, 0, 0)))


def test_images_same_as_data_win(proj, win):
    for spr in win.gm.summary()["sprites"]:
        for i in range(spr["frames"]):
            rel = f"sprites/{spr['name']}/{i}.png"
            assert _rgba(proj, rel) == _rgba(win, rel), rel
    assert _rgba(proj, "backgrounds/ts_campo.png") == _rgba(win, "backgrounds/ts_campo.png")
    assert _rgba(proj, "fonts/fnt_pixel.png") == _rgba(win, "fonts/fnt_pixel.png")
    assert proj.read_bytes("sounds/snd_cofre.wav")[:4] == b"RIFF"


def test_zip(tmp_path):
    z = tmp_path / "proyecto.zip"
    with zipfile.ZipFile(z, "w") as zf:
        for f in SRC.rglob("*"):
            if f.is_file():
                zf.write(f, "Aventura/" + f.relative_to(SRC).as_posix())
    src = open_game(z)
    assert src.engine == "gamemaker" and src.gm.kind == "project"
    assert len(src.gm.room("rm_pueblo")["instances"]) == 5
    assert src.read_bytes("sprites/spr_mara/0.png")[:4] == b"\x89PNG"


def test_missing_and_broken(tmp_path):
    bad = tmp_path / "roto"
    shutil.copytree(SRC, bad)
    shutil.rmtree(bad / "objects" / "obj_mara")
    src = open_game(bad)
    assert any("obj_mara" in w for w in src.gm.warnings)
    room = src.gm.room("rm_pueblo")
    assert any("obj_mara" in w for w in room["warnings"])
    (bad / "Aventura.yyp").write_text("{ esto no es json", encoding="utf-8")
    src = open_game(bad)
    assert src.engine == "gamemaker" and src.gm is None
    assert "no es JSON" in src.gm_error


def test_analysis_and_server(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from rmview import server
    monkeypatch.setenv("RMVIEW_DATA", str(tmp_path))
    client = TestClient(server.create_app(), base_url="http://127.0.0.1")
    res = client.post("/api/analyze/path", json={"path": str(SRC)}).json()
    data = client.get(f"/api/analyses/{res['id']}").json()
    assert data["game"]["engine"] == "gamemaker" and data["gamemaker"]["source"] == "project"
    assert any("proyecto fuente" in w["message"] for w in data["warnings"])
    r = client.get(f"/api/analyses/{res['id']}/gmroom", params={"name": "rm_bosque"})
    assert r.status_code == 200 and r.json()["layers"][1]["tiles"]["step"] == [32, 32]
    img = client.get(f"/api/analyses/{res['id']}/asset", params={"path": "backgrounds/ts_campo.png"})
    assert img.status_code == 200 and img.content[:4] == b"\x89PNG"


def test_gmwin_tiles_have_geometry(win):
    t = next(lay for lay in win.gm.room("rm_pueblo")["layers"] if lay["type"] == "tiles")["tiles"]
    assert (t["origin"], t["step"]) == ([0, 0], [32, 32])
    assert gmwin.GameMakerData.kind == "data.win"
