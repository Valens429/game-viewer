"""RPG Maker XP: Marshal de Ruby, Game.rgssad y análisis (usa samples/xp_demo y xp_demo_packed)."""

import io
import zipfile
from pathlib import Path

import pytest

from rmview import model as m
from rmview.analyze import analyze_path
from rmview.loader import open_game
from rmview.rgss import (
    MarshalError, encrypt_archive_v1, loads, read_archive_index, read_archive_member,
)
from rmview.rmdata import Converter, Ctx

ROOT = Path(__file__).resolve().parents[2]
XP = ROOT / "samples" / "xp_demo"
PACKED = ROOT / "samples" / "xp_demo_packed"


# ------------------------------------------------------------------ Marshal
def test_marshal_basics():
    # [1, true, nil, "abc", :x, :x (symlink), -200, 300]
    data = b'\x04\x08[\x0di\x06T0"\x08abc:\x06x;\x00i\xfe\x38\xffi\x02\x2c\x01'
    assert loads(data) == [1, True, None, "abc", "x", "x", -200, 300]


def test_marshal_objects_and_links():
    # o:Foo @a=1 @b=@0 (el mismo objeto) dentro de un array
    data = b"\x04\x08[\x07o:\x08Foo\x07:\x07@ai\x06:\x07@b@\x06@\x06"
    arr = loads(data)
    assert arr[0]["__class__"] == "Foo" and arr[0]["a"] == 1
    assert arr[0]["b"] is arr[0] and arr[1] is arr[0]


def test_marshal_rejects_garbage():
    with pytest.raises(MarshalError):
        loads(b"\x04\x08[\x0a")
    with pytest.raises(MarshalError):
        loads(b"PK\x03\x04")


def test_archive_round_trip():
    files = {"Data/A.rxdata": b"hola", "Graphics/Pictures/x.png": bytes(range(256)) * 3}
    blob = io.BytesIO(encrypt_archive_v1(files))
    version, index = read_archive_index(blob)
    assert version == "RGSSAD v1" and set(index) == set(files)
    for name, data in files.items():
        assert read_archive_member(blob, index[name]) == data


# ------------------------------------------------------------------ lectura
@pytest.mark.parametrize("root", [XP, PACKED])
def test_detects_xp(root):
    src = open_game(root)
    assert src.engine == "rpgmaker"
    files = src.files()
    assert "Data/Map001.rxdata" in files and "Graphics/Pictures/Bosque.png" in files
    assert src.read_bytes("Graphics/Pictures/Bosque.png") == (XP / "Graphics/Pictures/Bosque.png").read_bytes()


def test_xp_zip_and_entry_points(tmp_path):
    buf = tmp_path / "xp.zip"
    with zipfile.ZipFile(buf, "w") as z:
        for f in PACKED.rglob("*"):
            if f.is_file():
                z.write(f, "Juego XP/" + f.relative_to(PACKED).as_posix())
    src = open_game(buf)
    assert src.name == "Juego XP" and "Data/System.rxdata" in src.files()
    assert open_game(PACKED / "Game.ini").files() == open_game(PACKED).files()
    assert open_game(XP / "Data").files() == open_game(XP).files()


# --------------------------------------------------------------- conversión
def test_ruby_script_changes_are_followed():
    cv = Converter(open_game(XP))
    ctx = Ctx(file="Data/Map001.rxdata", base="x", exit="map001", map_id=1, ev_id=3, where="Pueblo / Cofre")
    out = cv.script(["$game_switches[3] = true", "$game_variables[1] += 2",
                     "$game_self_switches[[@map_id, @event_id, 'B']] = true", "p 'hola'"], ctx)
    codes = [st.code for st in out if isinstance(st, m.Python)]
    assert codes == ["s3_mara_se_unio = True", "v1_amistad_mara += 2", "ss_m1_e3_B = True"]
    assert isinstance(out[-1], m.Other) and out[-1].text == "Script: p 'hola'"


# ------------------------------------------------------------------ análisis
@pytest.fixture(scope="module", params=[XP, PACKED], ids=["suelto", "rgssad"])
def ir(request):
    return analyze_path(request.param)


def test_overview(ir):
    g, s = ir["game"], ir["stats"]
    assert g["engine"] == "rpgmaker" and g["engine_version"] == "XP"
    assert g["name"] == "Demo del Bosque XP"  # sale de Game.ini
    assert (s["maps"], s["events"], s["common_events"]) == (2, 12, 3)
    assert (s["menus"], s["choices"], s["endings"]) == (3, 7, 2)
    assert {f["path"]: f["title"] for f in ir["files"]}["Data/Map002.rxdata"] == "Bosque"
    assert not [w for w in ir["warnings"] if w["level"] == "error"]


def test_speakers(ir):
    chars = {c["id"]: c for c in ir["characters"]}
    assert chars["actor2"]["lines"] == 6  # \name[Mara]
    assert chars["lit:Anciano"]["lines"] == 5  # "Anciano:" en la primera línea
    texts = [d["text"] for d in ir["dialogue"]]
    assert "Hola, Leo. ¿Venís conmigo al bosque?" in texts
    assert not any("\\name" in t or t.startswith("Anciano:") for t in texts)


def test_routes_and_endings(ir):
    assert {e["label"]: e["reason"] for e in ir["endings"]} == {
        "map002_ev1_p1": "Game Over", "map002_ev2_p1": "volver al título"}
    assert ir["routes"]["complete"]
    assert {e["label"] for e in ir["routes"]["endings"]} == {"map002_ev1_p1", "map002_ev2_p1"}
    lobo = next(lb for lb in ir["labels"] if lb["name"] == "map002_ev1_p1")
    assert any(n["t"] == "call" and n["target"] == "troop001" for n in lobo["body"])


def test_assets(ir):
    a = ir["assets"]
    assert a["image_map"]["Pueblo"] == "Graphics/Pictures/Pueblo.png"
    assert a["audio_map"]["bgm/Pueblo"] == "Audio/BGM/Pueblo.wav"


def test_packed_archive_is_reported():
    ir = analyze_path(PACKED)
    assert ir["archives"][0]["path"] == "Game.rgssad" and ir["archives"][0]["ok"]
    assert all(f["archive"] == "Game.rgssad" for f in ir["files"])
    assert any("Game.rgssad" in w["message"] for w in ir["warnings"])


# ------------------------------------------------ casos vistos en juegos XP reales
def test_face_tag_speaker():
    cv = Converter(open_game(XP))
    assert cv.speaker(["", 0, 0, 2], ["@mara_sad Hola"]) == ("actor2", False, ["Hola"])
    assert cv.speaker(["", 0, 0, 2], ["@mara2_happy Hola"])[0] == "actor2"  # otro set de rostros
    assert cv.speaker(["", 0, 0, 2], ["@george3 Bip"]) == ("George3", True, ["Bip"])
    assert cv.text("Espera...\. ¡\p!") == "Espera... ¡!"


def _cmds(*rows):
    return [{"code": code, "indent": ind, "parameters": params} for ind, code, params in rows]


def test_transfer_by_variable_is_resolved():
    cv = Converter(open_game(XP))
    ctx = Ctx(file="Data/Map001.rxdata", base="map001_ev9_p1", exit="map001", map_id=1, ev_id=9, where="x")
    # variable 6 = 2, después "Transferir jugador" al mapa de la variable 6
    out, _ = cv.block(_cmds((0, 122, [6, 6, 0, 0, 2]), (0, 201, [1, 6, 7, 8]), (0, 0, [])), 0, 0, ctx)
    assert isinstance(out[-1], m.Jump) and out[-1].target == "map002"
    # el valor depende de una condición: salto a uno u otro mapa
    out, _ = cv.block(_cmds((0, 111, [0, 1, 0]), (1, 122, [6, 6, 0, 0, 1]), (1, 0, []), (0, 411, []),
                            (1, 122, [6, 6, 0, 0, 2]), (1, 0, []), (0, 412, []),
                            (0, 201, [1, 6, 7, 8]), (0, 0, [])), 0, 0, ctx)
    jump = out[-1]
    assert isinstance(jump, m.If)
    assert [e.block[0].target for e in jump.entries] == ["map001", "map002"]
    # sin valor conocido queda como salto dinámico
    out, _ = cv.block(_cmds((0, 201, [1, 6, 7, 8]), (0, 0, [])), 0, 0, ctx)
    assert out[-1].expression


def test_labels_like_the_engine():
    """Saltar a etiqueta: nombre exacto en la misma página; si no existe no hace nada; repetida, vale la primera."""
    cv = Converter(open_game(XP))
    ctx = Ctx(file="Data/Map001.rxdata", base="map001_ev9_p1", exit="map001", map_id=1, ev_id=9, where="x")
    out, _ = cv.block(_cmds((0, 119, ["Fin"]), (0, 119, ["fin"]), (0, 118, ["Fin"]), (0, 118, ["Fin"]), (0, 0, [])),
                      0, 0, ctx)
    assert [type(s).__name__ for s in out] == ["Jump", "Label"]
    assert out[0].target == out[1].name
