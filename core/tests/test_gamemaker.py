"""GameMaker: lector del data.win, texturas (QOI, BZip2, PNG, externas), audio y análisis (usa samples/gm_demo)."""

import random
import struct
import sys
import zipfile
import zlib
from pathlib import Path

import pytest

from rmview import gmwin
from rmview.analyze import analyze_path
from rmview.loader import open_game

ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "samples" / "gm_demo"
sys.path.insert(0, str(ROOT / "samples"))


# ------------------------------------------------------------------ texturas
def _image(w: int, h: int, seed: int = 1) -> bytes:
    rnd = random.Random(seed)
    px = bytearray()
    for y in range(h):
        for x in range(w):
            if y < 3:  # repeticiones largas
                px += bytes((10, 20, 30, 255))
            elif x % 7 == 0:  # colores sueltos, con alfa
                px += bytes(rnd.randrange(256) for _ in range(4))
            elif x % 5 == 0:  # diferencias chicas
                px += bytes((100 + x % 3, 50 + y % 4, 200 - x % 2, 255))
            else:
                px += bytes((x * 3 & 255, y * 5 & 255, (x + y) & 255, 255 - (x % 30)))
    return bytes(px)


def test_qoi_roundtrip():
    for w, h in ((1, 1), (17, 9), (300, 40), (128, 128)):
        px = _image(w, h, w)
        assert gmwin.decode_qoi(gmwin.encode_qoi(w, h, px)) == (w, h, px)


def test_qoi_long_run():
    px = bytes((1, 2, 3, 4)) * 20000  # más que una repetición larga (8224)
    assert gmwin.decode_qoi(gmwin.encode_qoi(200, 100, px))[2] == px


def test_2zoq_roundtrip():
    px = _image(64, 32)
    assert gmwin.decode_texture(gmwin.encode_2zoq(64, 32, px)) == (64, 32, px)


def _png_with_filters(w: int, h: int, rgba: bytes) -> bytes:
    """PNG con un filtro distinto en cada fila (GameMaker guarda PNG de cualquier programa)."""
    stride = w * 4
    prev = bytearray(stride)
    raw = bytearray()
    for y in range(h):
        line = rgba[y * stride:(y + 1) * stride]
        f = y % 5
        enc = bytearray(stride)
        for x in range(stride):
            a = line[x - 4] if x >= 4 else 0
            b = prev[x]
            c = prev[x - 4] if x >= 4 else 0
            if f == 0:
                p = 0
            elif f == 1:
                p = a
            elif f == 2:
                p = b
            elif f == 3:
                p = (a + b) >> 1
            else:
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                p = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
            enc[x] = (line[x] - p) & 255
        raw += bytes((f,)) + enc
        prev = bytearray(line)

    def chunk(t: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + t + body + struct.pack(">I", zlib.crc32(t + body) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw))) + chunk(b"IEND", b""))


def test_png_decode_all_filters():
    px = _image(23, 11)
    assert gmwin.decode_texture(_png_with_filters(23, 11, px)) == (23, 11, px)
    assert gmwin.decode_png(gmwin.encode_png(23, 11, px)) == (23, 11, px)


def test_unknown_texture_format():
    with pytest.raises(gmwin.GmError):
        gmwin.decode_texture(b"JUNKxxxxxxxx")


def test_compose_trimmed_frame():
    tex = (4, 2, bytes(range(32)))
    page = gmwin.TexPage(sx=1, sy=0, sw=2, sh=2, tx=1, ty=1, tw=2, th=2, bw=4, bh=3, tex=0)
    w, h, px = gmwin.compose(page, tex)
    assert (w, h) == (4, 3)
    assert px[:16] == bytes(16)  # fila de margen
    assert px[16 + 4:16 + 12] == bytes(range(4, 12))  # (1,0) y (2,0) de la textura
    assert px[32 + 4:32 + 12] == bytes(range(20, 28))


# ------------------------------------------------------------------ data.win
@pytest.fixture(scope="module")
def demo():
    src = open_game(DEMO)
    assert src.engine == "gamemaker"
    yield src
    src.close()


def test_rejects_non_gamemaker():
    with pytest.raises(gmwin.GmError):
        gmwin.parse(b"RIFF\x00\x00\x00\x00")


def test_parse_demo(demo):
    dw = demo.gm.dw
    assert dw.info["bytecode"] == 17
    assert dw.info["display_name"] == "Aventura en el Bosque"
    assert dw.info["version_guess"] == "2022.9+"
    assert not dw.info["yyc"]
    assert [r.name for r in dw.rooms] == ["rm_bosque", "rm_pueblo", "rm_final"]
    assert dw.room_order == [1, 0, 2]
    assert [(s.name, len(s.frames), s.origin) for s in dw.sprites] == [
        ("spr_leo_abajo", 4, (16, 47)), ("spr_mara", 1, (16, 47)), ("spr_cofre", 2, (0, 0))]
    assert dw.sprites[0].speed == 8.0
    assert [b.tile for b in dw.backgrounds] == [(32, 32)]
    assert dw.fonts[0].display == "Pixel 8"
    assert [t.external for t in dw.textures] == [None, "data/tex/mundo_0.yytex", None]
    assert [o.name for o in dw.objects][-2:] == ["obj_control", "obj_pared"]
    assert not dw.objects[-1].visible
    ts = dw.backgrounds[0]
    assert (ts.columns, ts.border, ts.count) == (8, (0, 0), 32)
    assert dw.code_entries == 9  # 6 eventos, el script, su función y el código de una room and dw.warnings == []


def test_virtual_files(demo):
    files = demo.files()
    assert "sprites/spr_leo_abajo/0.png" in files and "sprites/spr_leo_abajo/3.png" not in files
    assert demo.allows("sprites/spr_leo_abajo/3.png")
    assert not demo.allows("sprites/spr_leo_abajo/4.png") and not demo.allows("sprites/nada/0.png")
    assert {"backgrounds/ts_campo.png", "fonts/fnt_pixel.png", "textures/1.png",
            "sounds/snd_cofre.wav", "sounds/mus_pueblo.wav"} <= set(files)


def test_sprite_frames_match_art(demo):
    import pixelart as art
    leo = art.character("Leo")
    for frame in range(4):
        w, h, px = gmwin.decode_png(demo.read_bytes(f"sprites/spr_leo_abajo/{frame}.png"))
        assert (w, h) == (32, 48)
        expected = b"".join(bytes(leo.px[((y * leo.w) + frame * 32) * 4:((y * leo.w) + frame * 32 + 32) * 4])
                            for y in range(48))
        assert px == expected


def test_trimmed_sprite_from_png_texture(demo):
    from build_gm_demo import chest
    w, h, px = gmwin.decode_png(demo.read_bytes("sprites/spr_cofre/0.png"))
    assert (w, h) == (32, 32)
    full = chest(False)
    # la parte que se guardó (24×20 desde 4,8) está en su lugar; el resto queda transparente
    for y in range(32):
        for x in range(32):
            i = (y * 32 + x) * 4
            if 4 <= x < 28 and 8 <= y < 28:
                assert px[i:i + 4] == bytes(full.px[i:i + 4])
            else:
                assert px[i + 3] == 0


def test_external_texture(demo):
    import pixelart as art
    w, h, px = gmwin.decode_png(demo.read_bytes("backgrounds/ts_campo.png"))
    assert (w, h, px) == (256, 128, bytes(art.tileset().px))


def test_audio(demo):
    chest = (ROOT / "samples" / "rm_demo" / "audio" / "se" / "Chest.wav").read_bytes()
    town = (ROOT / "samples" / "rm_demo" / "audio" / "bgm" / "Pueblo.wav").read_bytes()
    assert demo.read_bytes("sounds/snd_cofre.wav") == chest  # en el data.win
    assert demo.read_bytes("sounds/mus_pueblo.wav") == town  # en audiogroup1.dat
    sounds = {s["name"]: s for s in demo.gm.summary()["sounds"]}
    assert sounds["mus_bosque"]["file"] == "mus/bosque.wav" and not sounds["mus_bosque"]["embedded"]
    assert sounds["mus_pueblo"]["group"] == "audiogroup_musica"


def test_open_by_data_win_path():
    src = open_game(DEMO / "data.win")
    assert src.engine == "gamemaker" and src.name == "gm_demo"
    src.close()


def test_zip_source(tmp_path):
    zp = tmp_path / "juego.zip"
    with zipfile.ZipFile(zp, "w") as zf:
        for f in DEMO.rglob("*"):
            if f.is_file():
                zf.write(f, "Aventura/" + f.relative_to(DEMO).as_posix())
    src = open_game(zp)
    assert src.engine == "gamemaker"
    assert gmwin.decode_png(src.read_bytes("backgrounds/ts_campo.png"))[:2] == (256, 128)
    assert src.read_bytes("sounds/mus_pueblo.wav")[:4] == b"RIFF"
    src.close()


# ------------------------------------------------------------------ análisis
def test_analysis():
    ir = analyze_path(DEMO)
    assert ir["game"]["engine"] == "gamemaker"
    assert ir["game"]["name"] == "Aventura en el Bosque"
    assert ir["game"]["engine_version"].startswith("GameMaker 2022.9+")
    g = ir["gamemaker"]
    assert g["start_room"] == "rm_pueblo"
    assert g["room_order"] == ["rm_pueblo", "rm_bosque", "rm_final"]
    assert g["counts"]["sprites"] == 3 and g["counts"]["external_textures"] == 1
    assert g["scripts"] == ["scr_dialogo"]  # sin los nombres internos gml_Script_…
    assert {"name": "obj_cofre", "sprite": "spr_cofre", "visible": True, "events": ["Collision_obj_jugador"],
            "parent": None, "persistent": False} in g["objects"]
    assert "sprites/spr_cofre/0.png" in ir["assets"]["files"]["image"]
    assert "mus/bosque.wav" in ir["assets"]["files"]["audio"]
    # el código se traduce al modelo del visor (detalles en test_gamemaker_data.py)
    assert {lb["name"] for lb in ir["labels"]} >= {"start", "rm_pueblo", "gml_Object_obj_mara_Create_0"}
    assert any("se reconstruye a partir del bytecode" in w["message"] for w in ir["warnings"])


def test_broken_data_win(tmp_path):
    (tmp_path / "data.win").write_bytes(b"FORM\x10\x00\x00\x00GEN8\x00\x00\x00\x00junk")
    ir = analyze_path(tmp_path)
    assert ir["game"]["engine"] == "gamemaker"
    assert any(w["level"] in ("warning", "error") for w in ir["warnings"])


def test_garbage_data_win(tmp_path):
    (tmp_path / "data.win").write_bytes(b"esto no es un juego")
    ir = analyze_path(tmp_path)
    assert ir["game"]["engine"] == "gamemaker"
    assert any(w["level"] == "error" and "data.win" in w["message"] for w in ir["warnings"])


def test_server_serves_frames(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from rmview import server
    monkeypatch.setenv("RMVIEW_DATA", str(tmp_path))
    client = TestClient(server.create_app(), base_url="http://127.0.0.1")
    meta = client.post("/api/analyze/path", json={"path": str(DEMO)}).json()
    aid = meta["id"]
    r = client.get(f"/api/analyses/{aid}/asset", params={"path": "sprites/spr_leo_abajo/2.png"})
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert client.get(f"/api/analyses/{aid}/asset", params={"path": "sprites/spr_leo_abajo/9.png"}).status_code == 404
    assert client.get(f"/api/analyses/{aid}/asset", params={"path": "data.win"}).status_code == 404


# ------------------------------------------------------------------ rooms
def test_tiles_rle():
    from build_gm_demo import rle
    vals = [0] * 300 + [5, 6, 7] + [9] * 3 + [1 << 28 | 4]
    data = rle(vals)
    r = gmwin._R(data)
    assert gmwin._tiles_rle(r, 0, len(vals), len(data)) == vals
    assert gmwin._tiles_rle(r, 0, len(vals) + 1, len(data)) is None  # se acaba antes
    assert gmwin._tiles_rle(gmwin._R(b"\x00\x00"), 0, 1, 2) is None  # cuenta 0: no es una capa comprimida


def test_read_tiles_picks_format():
    from build_gm_demo import rle
    vals = [0, 0, 0, 3, 3, 1, 2, 0] * 8
    dw = gmwin.DataWin("x")
    packed = rle(vals)
    raw = struct.pack(f"<{len(vals)}I", *vals)
    assert gmwin.read_tiles(gmwin._R(packed + bytes(64)), dw, 0, len(vals), 4, len(packed) + 64) == vals
    assert gmwin.read_tiles(gmwin._R(raw), dw, 0, len(vals), 4, len(raw)) == vals
    # la marca de vacío del editor (bit 31) se lee como vacío
    assert gmwin.read_tiles(gmwin._R(struct.pack("<2I", 0x80000000, 2)), dw, 0, 2, 4, 8) == [0, 2]


def test_gm_color():
    assert gmwin.gm_color(0xFF1E3B1A) == [0x1A, 0x3B, 0x1E, 255]


def test_rooms_tiles(demo):
    from build_gm_demo import tile_layers
    for name, mapname in (("rm_pueblo", "Pueblo"), ("rm_bosque", "Bosque")):  # comprimida y sin comprimir
        room = demo.gm.room(name)
        tiles = [lay["tiles"] for lay in room["layers"] if lay["type"] == "tiles"]
        expected = tile_layers(mapname)
        assert [t["data"] for t in tiles] == [expected[0], expected[1], expected[2]]
        assert tiles[0]["file"] == "backgrounds/ts_campo.png"
        assert (tiles[0]["w"], tiles[0]["h"], tiles[0]["tile"], tiles[0]["columns"]) == (20, 15, [32, 32], 8)
        assert room["warnings"] == []
    mirrored = [v for v in demo.gm.room("rm_pueblo")["layers"][2]["tiles"]["data"] if v >> 28]
    assert mirrored == [1 << 28 | 14]  # el cartel espejado


def test_room_layers_and_instances(demo):
    room = demo.gm.room("rm_pueblo")
    assert (room["width"], room["height"], room["color"]) == (640, 480, None)
    assert [lay["name"] for lay in room["layers"]] == ["Fondo", "Suelo", "Objetos", "Deco", "Instancias", "Encima"]
    assert room["views_enabled"] and room["views"][0]["w"] == 320
    inst = {i["object"]: i for i in room["instances"]}
    assert inst["obj_mara"]["sx"] == -1.0 and inst["obj_mara"]["sprite"] == "spr_mara"
    assert inst["obj_cofre"]["frame"] == 1
    assert inst["obj_control"]["sprite"] is None
    assert not inst["obj_pared"]["visible"] and inst["obj_pared"]["sx"] == 20.0
    layer = next(lay for lay in room["layers"] if lay["type"] == "instances")
    assert layer["instances"] == [100004, 100001, 100002, 100003, 100005]  # en orden de creación
    deco = next(lay for lay in room["layers"] if lay["type"] == "assets")["assets"]
    sp = deco["sprites"][0]
    assert (sp["sprite"], sp["x"], sp["y"], sp["sx"], sp["frame"]) == ("spr_cofre", 64, 64, 2.0, 1)
    bosque = demo.gm.room("rm_bosque")
    assert bosque["color"] == [0x1A, 0x3B, 0x1E, 255] and bosque["instances"][0]["rot"] == 90.0
    fondo = demo.gm.room("rm_final")["layers"][0]["background"]
    assert fondo["sprite"] == "spr_cofre" and fondo["htiled"] and fondo["vtiled"]
    assert demo.gm.room("no_existe") is None


def test_server_room(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from rmview import server
    monkeypatch.setenv("RMVIEW_DATA", str(tmp_path))
    client = TestClient(server.create_app(), base_url="http://127.0.0.1")
    aid = client.post("/api/analyze/path", json={"path": str(DEMO)}).json()["id"]
    r = client.get(f"/api/analyses/{aid}/gmroom", params={"name": "rm_pueblo"})
    assert r.status_code == 200 and len(r.json()["instances"]) == 5
    assert client.get(f"/api/analyses/{aid}/gmroom", params={"name": "nada"}).status_code == 404


def test_qoi_signed_deltas():
    """GameMaker guarda las diferencias en complemento a dos: 0b11 es −1, no +1 (con sesgo)."""
    ops = bytes([0xFF, 10, 20, 30, 200,  # color explícito
                 0xBF,  # diferencia de 2 bits: −1, −1, −1
                 0xDF, 0x1F,  # de 16 bits: rojo −1, verde +1, azul −1
                 0xE0, 0x00, 0x1F])  # de 24 bits: solo alfa −1
    data = b"fioq" + struct.pack("<HHI", 4, 1, len(ops)) + ops
    w, h, px = gmwin.decode_qoi(data)
    assert [tuple(px[i:i + 4]) for i in range(0, 16, 4)] == [
        (10, 20, 30, 200), (9, 19, 29, 200), (8, 20, 28, 200), (8, 20, 28, 199)]
    # el índice arranca vacío (transparente): el relleno de los texture pages sale transparente
    data = b"fioq" + struct.pack("<HHI", 1, 1, 1) + b"\x00"
    assert gmwin.decode_qoi(data)[2] == bytes(4)
