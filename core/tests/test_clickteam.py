"""Clickteam Fusion: lector (chunks, cifrado, frames, imágenes) y análisis. Usa samples/cf_demo (se genera solo)."""

import struct
import sys
import zipfile
from pathlib import Path

import pytest

from rmview import cfwin
from rmview.analyze import analyze_path
from rmview.loader import open_game

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "samples"))
import build_cf_demo  # noqa: E402


@pytest.fixture(scope="module")
def demo(tmp_path_factory) -> Path:
    d = tmp_path_factory.mktemp("cf_demo")
    (d / "demo.ccn").write_bytes(build_cf_demo.build())
    return d


def test_rc4_roundtrip():
    assert cfwin.rc4(b"k", cfwin.rc4(b"k", b"hola mundo")) == b"hola mundo"


def test_lz4_literals():
    data = bytes(range(40))
    assert cfwin.lz4_block(build_cf_demo.lz4_literals(data), 40) == data


def test_probe(demo):
    with open(demo / "demo.ccn", "rb") as fh:
        assert cfwin.probe(fh)
    other = demo / "otro.dat"
    other.write_bytes(b"nada que ver" * 100)
    with open(other, "rb") as fh:
        assert not cfwin.probe(fh)


def test_read_game(demo):
    buf = (demo / "demo.ccn").read_bytes()
    g = cfwin.CfGame(buf, "demo.ccn")
    assert (g.name, g.author, g.unicode, g.build) == ("Demo Fusion", "Autor de prueba", True, 292)
    assert g.window == (320, 240)
    assert [(f.name, f.width, f.height, f.instances) for f in g.frames] == [("Intro", 320, 240, 2), ("Nivel 1", 640, 480, 5)]
    assert g.frames[0].background == (0, 64, 128)
    assert not g.warnings
    assert sorted(g.virtual) == ["images/0.png", "images/4.png", "images/8.png"]


def test_images_both_layouts(demo):
    g = cfwin.CfGame((demo / "demo.ccn").read_bytes(), "demo.ccn")
    for rel, size in (("images/0.png", (4, 4)), ("images/4.png", (2, 2)), ("images/8.png", (3, 1))):
        png = g.read(rel)
        assert png[:8] == b"\x89PNG\r\n\x1a\n"
        assert struct.unpack(">II", png[16:24]) == size


def test_loader_and_analyze(demo):
    src = open_game(demo / "demo.ccn")
    assert src.engine == "clickteam"
    assert "images/0.png" in src.files()
    assert src.read_bytes("images/0.png")[:4] == b"\x89PNG"
    ir = analyze_path(demo)
    assert ir["game"]["engine"] == "clickteam"
    assert ir["game"]["name"] == "Demo Fusion"
    assert len(ir["clickteam"]["frames"]) == 2 and len(ir["clickteam"]["images"]) == 3


def test_zip(demo, tmp_path):
    z = tmp_path / "juego.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.write(demo / "demo.ccn", "Mi Juego/demo.ccn")
    ir = analyze_path(z, display_name="juego.zip")
    assert ir["game"]["engine"] == "clickteam" and len(ir["clickteam"]["frames"]) == 2


REAL = Path(r"C:\Users\valme\Desktop\Varios\Proyectos No- Activos\MarioWantsYourPc\Data\Chap2End.exe")


@pytest.mark.skipif(not REAL.exists(), reason="no hay un juego real de Fusion en esta PC")
def test_real_game():
    ir = analyze_path(REAL)
    assert ir["game"]["engine"] == "clickteam"
    assert len(ir["clickteam"]["frames"]) >= 1 and len(ir["clickteam"]["images"]) == 15


REAL2 = Path(r"C:\Users\valme\Desktop\Varios\Proyectos No- Activos\Clickteam FUSION\AbuelasOS\OS.exe")


@pytest.mark.skipif(not REAL2.exists(), reason="no hay un juego real de Fusion en esta PC")
def test_real_frame_view():
    g = cfwin.CfGame(REAL2.read_bytes(), str(REAL2))
    assert len(g.objects) == 44
    v = g.frame_view(0)
    assert v["name"] == "Intro" and (v["width"], v["height"]) == (1336, 675)
    assert any(i["image"] for i in v["instances"])
    assert all(g.allows(i["image"]) for i in v["instances"] if i["image"])
    assert g.frame_view(999) is None


def test_expression_parser():
    from rmview import cfevents
    # operador 2 (≤), constante entera 10, texto "hola", fin
    data = struct.pack("<H", 2) + struct.pack("<hhHi", -1, 0, 10, 10)
    text = "hola\0".encode("utf-16le")
    data += struct.pack("<hhH", -1, 3, 6 + len(text)) + text + struct.pack("<hh", 0, 0)
    op, toks = cfevents.expression(data)
    assert op == 2 and toks == [(-1, 0, 10), (-1, 3, "hola")]


@pytest.mark.skipif(not REAL2.exists(), reason="no hay un juego real de Fusion en esta PC")
def test_real_events_translate():
    from rmview.analyze import analyze_path
    ir = analyze_path(str(REAL2))
    names = {lb["name"] for lb in ir["labels"]}
    assert {"start", "frame_0", "frame_1", "frame_4"} <= names
    edges = {(e["source"], e["target"]) for e in ir["graph"]["edges"]}
    assert ("start", "frame_0") in edges  # se empieza por el primer frame del archivo (el del storyboard)
    assert ("menu:frames/04 Google:1", "frame_1") in edges  # "Ir al frame" guarda un identificador, no una posición
    assert ("frame_4", "frame_5") in edges
    assert ir["stats"]["menus"] >= 3
    assert any(v["name"].startswith("contador_") for v in ir["variables"])


def test_nested_exe_folder_prefix():
    # al elegir una carpeta en el navegador, las rutas llevan el nombre de la carpeta delante
    from rmview.loader import _zip_game_prefix
    assert _zip_game_prefix(["Juego/OS.exe", "Juego/Assets/a.png"]) == "Juego/"
    assert _zip_game_prefix(["OS.exe"]) == ""


@pytest.mark.skipif(not REAL2.exists(), reason="no hay un juego real de Fusion en esta PC")
def test_real_exe_in_subfolder_zip(tmp_path):
    import zipfile
    from rmview.analyze import analyze_path
    z = tmp_path / "juego.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.write(REAL2, "AbuelasOS/OS.exe")
    ir = analyze_path(str(z))
    assert ir["game"]["engine"] == "clickteam"


@pytest.mark.skipif(not REAL2.exists(), reason="no hay un juego real de Fusion en esta PC")
def test_real_hidden_at_start():
    from rmview.loader import open_game
    g = open_game(str(REAL2)).cf
    assert g.hidden_at_start(2)  # "Carpeta": el frame esconde un objeto al empezar y lo muestra con un clic
    assert not g.hidden_at_start(0)
    assert all("hidden" in i for i in g.frame_view(2)["instances"])


@pytest.mark.skipif(not REAL2.exists(), reason="no hay un juego real de Fusion en esta PC")
def test_real_text_fonts():
    from rmview.loader import open_game
    g = open_game(str(REAL2)).cf
    assert g.fonts and all({"size", "bold", "italic", "face"} <= set(f) for f in g.fonts.values())
    texts = [i for i in g.frame_view(0)["instances"] + g.frame_view(1)["instances"] if i["text"]]
    assert texts and all(i["font"] is None or i["font"]["size"] > 0 for i in texts)


@pytest.mark.skipif(not REAL2.exists(), reason="no hay un juego real de Fusion en esta PC")
def test_real_events_table():
    from rmview import cfdata
    from rmview.loader import open_game
    g = open_game(str(REAL2)).cf
    v = cfdata.frame_events(g, 2)  # "Carpeta"
    assert v["name"] == "Carpeta" and v["total"] and v["columns"]
    keys = {c["key"] for c in v["columns"]}
    flat = [r for r in v["rows"] if "n" in r]
    assert any("inicio del frame" in x["text"] for r in flat for x in r["conditions"])
    assert cfdata.frame_events(g, 999) is None


@pytest.mark.skipif(not REAL2.exists(), reason="no hay un juego real de Fusion en esta PC")
def test_path_of_none_for_plain_objects():
    from rmview.loader import open_game
    g = open_game(str(REAL2)).cf
    paths = [g.path_of(h) for h in g.objects]
    for p in paths:
        if p:
            assert p["steps"] and all(s["length"] >= abs(s["dx"]) - 1 for s in p["steps"])


@pytest.mark.skipif(not REAL2.exists(), reason="no hay un juego real de Fusion en esta PC")
def test_events_groups_nested_or_flat():
    from rmview import cfdata
    from rmview.loader import open_game
    g = open_game(str(REAL2)).cf
    for i in range(len(g.frames)):
        v = cfdata.frame_events(g, i)

        def count(ns):
            return sum(count(n["rows"]) if "group" in n else 1 for n in ns)

        assert count(v["rows"]) == v["total"]


_PPESP = Path(r"C:\Users\valme\Downloads\Paper Please ESPAÑA - V1.0.1")


@pytest.mark.skipif(not _PPESP.exists(), reason="PPESP no está en esta PC")
def test_real_events_match_fusion():
    # lo que muestra el editor de Fusion en el frame "Codigo" del mismo juego
    from rmview import cfdata
    from rmview.loader import open_game
    rows = cfdata.frame_events(open_game(str(_PPESP)).cf, 5)["rows"]
    conds = [[c["text"] for c in r["conditions"]] for r in rows if "n" in r]
    acts = [[a["text"] for a in r["actions"]] for r in rows if "n" in r]
    assert "Ir al frame «Extra» (4)" in acts[0]
    assert conds[1][0] == "se pulsa el botón «Button»"
    assert conds[7] == ["evento de temporizador «a»"]
    assert "Lanzar el evento «a» a los 3 s" in acts[6]


@pytest.mark.skipif(not _PPESP.exists(), reason="PPESP no está en esta PC")
def test_real_buttons_and_edit_boxes():
    from rmview.loader import open_game
    g = open_game(str(_PPESP)).cf
    login = {i["name"]: i for i in g.frame_view(1)["instances"] if i["ext"]}
    assert login["Login"]["caption"] == "Login" and (login["Login"]["w"], login["Login"]["h"]) == (64, 32)
    assert login["Username Box"]["ext"] == "edit" and login["Username Box"]["w"] == 200


@pytest.mark.skipif(not _PPESP.exists(), reason="PPESP no está en esta PC")
def test_real_counter_digits():
    from rmview.loader import open_game
    g = open_game(str(_PPESP)).cf
    ver = next(i for i in g.frame_view(2)["instances"] if i["name"] == "Ver")
    assert ver["digits"] and ver["w"] > 0 and (ver["x"], ver["y"]) == (-28, 218)


def test_empty_folder_says_no_game_found(tmp_path):
    from rmview.analyze import analyze_path
    (tmp_path / "notas.txt").write_text("nada", encoding="utf-8")
    with pytest.raises(ValueError, match="ningún juego"):
        analyze_path(str(tmp_path))
