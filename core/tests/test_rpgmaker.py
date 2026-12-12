"""Juegos de RPG Maker MV/MZ: lectura, conversión de eventos y análisis (usa samples/rm_demo)."""

import io
import shutil
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from rmview import model as m
from rmview.analyze import analyze_path
from rmview.loader import open_game
from rmview.rmdata import Converter
from rmview.server import create_app

ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "samples" / "rm_demo"
ORIGINAL_BOSQUE = ROOT / "samples" / "demo" / "game" / "images" / "bg atardecer.png"


@pytest.fixture(scope="module")
def ir():
    return analyze_path(DEMO)


def _label(ir, name):
    return next(lb for lb in ir["labels"] if lb["name"] == name)


def _flat(body):
    for n in body:
        yield n
        for b in n.get("branches", []):
            yield from _flat(b["body"])
        for c in n.get("choices", []):
            yield from _flat(c["body"])


# ------------------------------------------------------------------ lectura
def test_detects_and_decrypts():
    src = open_game(DEMO)
    files = src.files()
    assert src.engine == "rpgmaker"
    assert "img/pictures/Bosque.png" in files and "img/pictures/Bosque.png_" not in files
    assert src.read_bytes("img/pictures/Bosque.png") == ORIGINAL_BOSQUE.read_bytes()
    assert src.size("img/pictures/Bosque.png") == ORIGINAL_BOSQUE.stat().st_size


def test_mv_layout_and_zip(tmp_path):
    # MV publicado: todo dentro de www/
    shutil.copytree(DEMO, tmp_path / "Juego" / "www")
    src = open_game(tmp_path / "Juego")
    assert src.engine == "rpgmaker" and src.name == "Juego"
    assert "data/Map001.json" in src.files()
    # también abriendo el .exe / System.json directamente
    assert open_game(tmp_path / "Juego" / "www" / "data" / "System.json").files() == src.files()

    buf = tmp_path / "j.zip"
    with zipfile.ZipFile(buf, "w") as z:
        for f in DEMO.rglob("*"):
            if f.is_file():
                z.write(f, "MiJuego/" + f.relative_to(DEMO).as_posix())
    zsrc = open_game(buf)
    assert zsrc.name == "MiJuego"
    assert zsrc.read_bytes("img/pictures/Bosque.png") == ORIGINAL_BOSQUE.read_bytes()


# --------------------------------------------------------------- conversión
def test_converter_text_and_names():
    cv = Converter(open_game(DEMO))
    assert cv.text(r"Hola \N[1], tenés \V[2]\G. \C[2]Ojo\C[0] [nota] {x}") == \
        "Hola Leo, tenés [v2_monedas_tiradas]G. Ojo [[nota] {{x}"
    assert cv.sw(3) == "s3_mara_se_unio" and cv.var(1) == "v1_amistad_mara"
    assert cv.vars["s3_mara_se_unio"] == ("False", "Interruptor 0003: Mara se unió")
    # nombre en la primera línea (MV sin cuadro de nombre)
    who, literal, lines = cv.speaker(["", 0, 0, 2], ["\\C[6]Guardia\\C[0]", "¡Alto!"])
    assert (who, literal, lines) == ("Guardia", True, ["¡Alto!"])
    who, literal, lines = cv.speaker(["Actor1", 1, 0, 2], ["Hola"])
    assert (who, literal) == ("actor2", False)


def test_transfer_runs_after_the_rest_of_the_block():
    cv = Converter(open_game(DEMO))
    cv.run()
    pueblo = next(f for f in cv.files if f["path"] == "data/Map001.json")
    salida = next(s for s in pueblo["stmts"] if isinstance(s, m.Label) and s.name == "map001_ev4_p1")
    cond = salida.block[0]
    then = cond.entries[0].block
    assert isinstance(then[0], m.Say) and isinstance(then[-1], m.Jump) and then[-1].target == "map002"


# ------------------------------------------------------------------ análisis
def test_overview(ir):
    g, s = ir["game"], ir["stats"]
    assert g["engine"] == "rpgmaker" and g["engine_version"] == "MZ" and g["name"] == "Demo del Bosque"
    assert g["entry"] == "start"
    assert (s["maps"], s["events"], s["common_events"]) == (2, 12, 3)
    assert s["menus"] == 3 and s["choices"] == 7  # el menú "explorar" de cada mapa no cuenta
    assert {f["path"]: f["title"] for f in ir["files"]}["data/Map001.json"] == "Pueblo"
    assert not [w for w in ir["warnings"] if w["level"] == "error"]


def test_maps_are_hubs(ir):
    hub = next(mn for mn in ir["menus"] if mn["label"] == "map001")
    assert hub["kind"] == "map"
    by_text = {c["text"]: c for c in hub["choices"]}
    assert by_text["Mara (página 1)"]["condition"] == "not s3_mara_se_unio"
    assert by_text["Mara (página 2)"]["condition"] == "s3_mara_se_unio"
    assert "Salida al bosque (al tocar)" in by_text
    assert "Intro" not in by_text  # automático: va antes del menú
    assert "Decoración" not in str(by_text)  # evento sin comandos
    assert _label(ir, "map001")["title"] == "Pueblo"
    node = next(n for n in ir["graph"]["nodes"] if n["id"] == "map001_ev2_p1")
    assert node["title"] == "Mara (página 1)"


def test_characters(ir):
    chars = {c["id"]: c for c in ir["characters"]}
    assert chars["actor2"]["name"] == "Mara" and chars["actor2"]["lines"] >= 4
    assert chars["actor1"]["name"] == "Leo"  # por el rostro
    assert chars["lit:Anciano"]["lines"] == 5


def test_variables(ir):
    vs = {v["name"]: v for v in ir["variables"]}
    assert vs["v1_amistad_mara"]["title"] == "Variable 0001: Amistad Mara"
    assert {w["op"] for w in vs["v1_amistad_mara"]["writes"]} == {"+=", "-="}
    assert vs["ss_m1_e3_A"]["default"] == "False"
    assert vs["item2_llave_vieja"]["writes"] and vs["item2_llave_vieja"]["reads"]
    assert vs["v2_monedas_tiradas"]["reads"][0]["via"] == "texto"
    # $gameVariables.setValue(2, 0) en un script
    assert any("= 0" in w["expr"] for w in vs["v2_monedas_tiradas"]["writes"])


def test_endings_and_routes(ir):
    ends = {e["label"]: e for e in ir["endings"]}
    assert ends["map002_ev1_p1"]["reason"] == "Game Over"
    assert ends["map002_ev2_p1"]["reason"] == "volver al título"
    r = ir["routes"]
    assert r["complete"]
    reached = {e["label"]: e for e in r["endings"]}
    assert set(reached) == {"map002_ev1_p1", "map002_ev2_p1"}
    # para el final de la puerta hay que unirse a Mara y abrir el cofre
    steps = [s.get("text") for s in reached["map002_ev2_p1"]["examples"][0]["steps"] if s["t"] == "choice"]
    assert "Cofre (página 1)" in steps and "Sí, vamos" in steps


def test_loops_labels_battles_and_commons(ir):
    anciano = list(_flat(_label(ir, "map001_ev5_p1")["body"]))
    assert [n["name"] for n in anciano if n["t"] == "label"] ==         ["map001_ev5_p1_bucle1", "map001_ev5_p1_bucle1_fin", "map001_ev5_p1_fin"]
    assert any(n["t"] == "call" and n["target"] == "common001" for n in anciano)
    lobo = list(_flat(_label(ir, "map002_ev1_p1")["body"]))
    assert any(n["t"] == "call" and n["target"] == "troop001" for n in lobo)
    assert [b["cond"] for n in lobo if n["t"] == "if" for b in n["branches"]] == \
        ['_resultado_batalla == "victoria"', '_resultado_batalla == "derrota"']
    assert _label(ir, "troop001")["flags"]["subroutine"]
    raro = list(_flat(_label(ir, "common003")["body"]))
    assert any(n["t"] == "other" and n["text"].startswith("Script: console.log") for n in raro)
    assert any(n["t"] == "other" and n["text"].startswith("Plugin: TextPlugin") for n in raro)


def test_assets(ir):
    a = ir["assets"]
    assert a["image_map"]["Bosque"] == "img/pictures/Bosque.png"
    assert a["audio_map"]["bgm/Pueblo"] == "audio/bgm/Pueblo.wav"
    assert {u["tag"] for u in a["images_used"]} == {"Pueblo", "Bosque"}
    assert a["sprites"]["screen"] == [816, 624]


def test_api_serves_decrypted_images(tmp_path, monkeypatch):
    monkeypatch.setenv("RMVIEW_DATA", str(tmp_path))
    client = TestClient(create_app(), base_url="http://127.0.0.1")
    r = client.post("/api/analyze/path", json={"path": str(DEMO)})
    assert r.status_code == 200, r.text
    aid = r.json()["id"]
    r = client.get(f"/api/analyses/{aid}/asset", params={"path": "img/pictures/Bosque.png"})
    assert r.status_code == 200 and r.content == ORIGINAL_BOSQUE.read_bytes()
    assert client.get(f"/api/analyses/{aid}/asset", params={"path": "data/System.json"}).status_code == 404

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for f in (DEMO / "data").iterdir():
            z.write(f, "data/" + f.name)
    r = client.post("/api/analyze/upload", files={"file": ("j.zip", buf.getvalue(), "application/zip")})
    assert r.status_code == 200, r.text


def test_mz_custom_tile_size(tmp_path):
    """MZ deja elegir el tamaño de tile (System.json → tileSize); sin el dato son 48 px."""
    import json
    import shutil

    from rmview.rmmap import MapViews

    assert MapViews(open_game(DEMO)).view(1)["tile"] == 48
    game = tmp_path / "juego"
    shutil.copytree(DEMO, game)
    sysf = game / "data" / "System.json"
    data = json.loads(sysf.read_text(encoding="utf-8"))
    data["tileSize"] = 32
    sysf.write_text(json.dumps(data), encoding="utf-8")
    v = MapViews(open_game(game)).view(1)
    assert v["tile"] == 32 and v["shiftY"] == 6


def test_map_choices_carry_event_position():
    """Las opciones del menú de un mapa traen dónde está el evento (para dibujarlas sobre el mapa)."""
    ir = analyze_path(str(DEMO))
    refs = [c["ref"] for mn in ir["menus"] if mn.get("kind") == "map" for c in mn["choices"]]
    assert refs
    for r in refs:
        assert r["mapId"] >= 1 and r["object"] and r["label"]
        assert r["trigger"] in {"action", "collision", "auto", "other"}
        assert len(r["instances"]) == 1 and {"id", "x", "y"} <= set(r["instances"][0])
