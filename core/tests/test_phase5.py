"""Fase 5: simulador de rutas, traducciones, mapas de assets y endpoint de assets."""

from pathlib import Path

from fastapi.testclient import TestClient

from rpyview.analyze import analyze_path
from rpyview.server import create_app

DEMO = Path(__file__).resolve().parents[2] / "samples" / "demo"


def game(tmp_path: Path, script: str) -> dict:
    g = tmp_path / "game"
    g.mkdir()
    (g / "script.rpy").write_text(script, encoding="utf-8")
    return analyze_path(tmp_path)


def choice(ir, text):
    for m in ir["menus"]:
        for c in m["choices"]:
            if c["text"] == text:
                return c
    raise KeyError(text)


# ---- simulador -------------------------------------------------------------

def test_demo_routes():
    ir = analyze_path(DEMO)
    r = ir["routes"]
    assert r["complete"]
    assert {e["label"] for e in r["endings"]} == {e["label"] for e in ir["endings"]}
    for e in r["endings"]:
        assert e["examples"] and e["count"] >= 1
    assert set(choice(ir, "Ayudar a Leo con el proyecto")["leads_to"]) == {"final_amigos", "final_leo", "sotano"}
    assert all(e["sim_routes"] for e in ir["endings"])


def test_variables_decide_ending(tmp_path):
    ir = game(tmp_path, """
default puntos = 0
label start:
    menu:
        "Ser amable":
            $ puntos += 1
        "Ser grosero":
            $ puntos -= 1
    if puntos > 0:
        jump bueno
    jump malo
label bueno:
    "Final bueno."
    return
label malo:
    "Final malo."
    return
""")
    assert choice(ir, "Ser amable")["leads_to"] == ["bueno"]
    assert choice(ir, "Ser grosero")["leads_to"] == ["malo"]
    bueno = next(e for e in ir["routes"]["endings"] if e["label"] == "bueno")
    assert bueno["min_choices"] == 1
    assert bueno["examples"][0]["vars"]["puntos"] == 1


def test_choice_never_offered(tmp_path):
    ir = game(tmp_path, """
default llave = False
label start:
    menu:
        "Abrir la puerta" if llave:
            jump secreto
        "Irse":
            return
label secreto:
    "Nunca llegás acá."
    return
""")
    c = choice(ir, "Abrir la puerta")
    assert c["offered"] is False and c["menu_reached"] is True
    assert "secreto" not in {e["label"] for e in ir["routes"]["endings"]}


def test_unknown_condition_forks(tmp_path):
    ir = game(tmp_path, """
label start:
    if renpy.random.randint(0, 1):
        jump a
    jump b
label a:
    return
label b:
    return
""")
    r = ir["routes"]
    assert {e["label"] for e in r["endings"]} == {"a", "b"}
    steps = r["endings"][0]["examples"][0]["steps"]
    assert steps and steps[0]["t"] == "assume"


def test_loop_terminates(tmp_path):
    ir = game(tmp_path, """
default n = 0
label start:
    menu bucle:
        "Otra vez":
            $ n += 1
            jump bucle
        "Salir":
            return
""")
    r = ir["routes"]
    assert r["endings"]  # llega a algún final y no se cuelga
    assert r["steps"] > 0


def test_many_ifs_do_not_explode(tmp_path):
    # Antes, cada `if` sin `else` duplicaba los caminos del grafo (2^40) y colgaba la PC.
    ifs = "".join(f"    if v{i}:\n        \"Rama {i}.\"\n" for i in range(40))
    defaults = "".join(f"default v{i} = False\n" for i in range(40))
    import time
    t = time.time()
    ir = game(tmp_path, defaults + "label start:\n" + ifs + "    jump fin\nlabel fin:\n    return\n")
    assert time.time() - t < 10
    assert any(e["source"] == "start" and e["target"] == "fin" for e in ir["graph"]["edges"])
    assert ir["routes"]["endings"][0]["label"] == "fin"


def test_many_point_variables_stay_bounded(tmp_path):
    # 12 menús seguidos que suman puntos a 4 personajes: millones de combinaciones.
    chars = ["a", "b", "c", "d"]
    body = ""
    for i in range(12):
        body += "    menu:\n" + "".join(f"        \"{c} {i}\":\n            $ p_{c} += 1\n" for c in chars)
    script = (
        "".join(f"default p_{c} = 0\n" for c in chars)
        + "label start:\n" + body
        + "".join(f"    if p_{c} >= 10:\n        jump fin_{c}\n" for c in chars)
        + "    jump fin_nadie\n"
        + "".join(f"label fin_{c}:\n    return\n" for c in chars + ["nadie"])
    )
    ir = game(tmp_path, script)
    r = ir["routes"]
    found = {e["label"] for e in r["endings"]}
    assert "fin_nadie" in found and found & {"fin_a", "fin_b", "fin_c", "fin_d"}
    assert r["states"] < 5000


def test_screen_return_drives_dynamic_jump(tmp_path):
    ir = game(tmp_path, """
screen mapa():
    textbutton "Cocina" action Return("cocina")
    textbutton "Patio" action Return("patio")

label start:
    $ destino = renpy.call_screen("mapa")
    jump expression destino
label cocina:
    return
label patio:
    call screen mapa
    jump expression _return
""")
    assert {e["label"] for e in ir["routes"]["endings"]} == {"cocina"}
    steps = ir["routes"]["endings"][0]["examples"][0]["steps"]
    assert steps[0] == {"t": "screen", "screen": "mapa", "target": "cocina", "label": "start"}
    # el mapa también conecta las labels que devuelve la pantalla
    out = {(e["target"], e["type"]) for e in ir["graph"]["edges"] if e["source"] == "start"}
    assert {("cocina", "screen"), ("patio", "screen")} <= out
    assert not any(n["kind"] == "dynamic" for n in ir["graph"]["nodes"])


def test_jump_only_screen_never_falls_through(tmp_path):
    ir = game(tmp_path, """
screen mapa():
    textbutton "Cocina" action Jump("cocina")

label start:
    call screen mapa
    return
label cocina:
    "Fin en la cocina."
    return
""")
    assert {e["label"] for e in ir["endings"]} == {"cocina"}
    assert {e["label"] for e in ir["routes"]["endings"]} == {"cocina"}


def test_shared_game_over_screen(tmp_path):
    ir = game(tmp_path, """
label start:
    menu:
        "A":
            jump final_a
        "B":
            jump final_b
        "C":
            jump final_c
label final_a:
    "Te comió el zombi."
    jump tryagain
label final_b:
    "Te caíste."
    jump tryagain
label final_c:
    "Ganaste."
    jump tryagain
label tryagain:
    menu:
        "¿Otra vez?"
        "Sí":
            $ renpy.full_restart()
        "No":
            $ renpy.quit()
""")
    ends = {e["label"]: e for e in ir["endings"]}
    assert set(ends) == {"final_a", "final_b", "final_c"}
    assert ends["final_a"]["via"] == "tryagain"
    assert {e["label"] for e in ir["routes"]["endings"]} == {"final_a", "final_b", "final_c"}
    assert all(e["sim_routes"] == 1 for e in ir["endings"])


def test_repeated_warnings_grouped(tmp_path):
    jumps = "".join(f"label l{i}:\n    jump expression x\n" for i in range(10))
    ir = game(tmp_path, "default x = 'l0'\nlabel start:\n    jump l0\n" + jumps)
    dyn = [w for w in ir["warnings"] if w["message"].startswith("Salto dinámico")]
    assert len(dyn) == 1 and "10 lugares" in dyn[0]["message"]


# ---- traducciones y assets -------------------------------------------------

def test_translations_detected():
    ir = analyze_path(DEMO)
    tl = {t["lang"]: t for t in ir["translations"]}
    assert "english" in tl
    assert tl["english"]["dialogue"] == 2 and tl["english"]["strings"] == 2
    assert 0 < tl["english"]["coverage"] < 1
    # los archivos de tl/ no cuentan como guion
    assert not any(f["path"].startswith("tl/") for f in ir["files"])


def test_asset_maps():
    a = analyze_path(DEMO)["assets"]
    assert a["image_map"]["bg aula"] == "images/bg aula.png"
    assert a["image_map"]["mara feliz"] == "images/mara feliz.png"
    assert a["audio_map"]["audio/beep.wav"] == "audio/beep.wav"


# ---- endpoint de assets ----------------------------------------------------

def test_asset_endpoint(tmp_path, monkeypatch):
    monkeypatch.setenv("RPYVIEW_DATA", str(tmp_path))
    client = TestClient(create_app(), base_url="http://127.0.0.1")
    meta = client.post("/api/analyze/path", json={"path": str(DEMO)}).json()
    aid = meta["id"]
    r = client.get(f"/api/analyses/{aid}/asset", params={"path": "images/bg aula.png"})
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/png"
    assert r.content[:8] == b"\x89PNG\r\n\x1a\n"
    assert client.get(f"/api/analyses/{aid}/asset", params={"path": "audio/beep.wav"}).status_code == 200
    # solo sirve imágenes/audio del juego: nada de scripts ni rutas fuera
    for bad in ["script.rpy", "../../README.md", "options.rpy", "C:/Windows/win.ini"]:
        assert client.get(f"/api/analyses/{aid}/asset", params={"path": bad}).status_code == 404
    assert client.get("/api/analyses/zzz/asset", params={"path": "images/bg aula.png"}).status_code == 404


# ---- juegos point-and-click ------------------------------------------------

def test_show_screen_with_ui_interact_does_not_end_label(tmp_path):
    ir = game(tmp_path, """
screen cuarto():
    textbutton "Salir" action Function(saltar, jump_label="pasillo")
label start:
    jump cuarto_a
label cuarto_a:
    python:
        renpy.show_screen ("cuarto")
        ui.interact()
label pasillo:
    "Llegaste."
    return
""")
    ends = {e["label"] for e in ir["endings"]}
    assert "cuarto_a" not in ends and "pasillo" in ends
    assert {e["label"] for e in ir["routes"]["endings"]} == {"pasillo"}


def test_jump_with_space_before_parenthesis(tmp_path):
    ir = game(tmp_path, """
label start:
    $ renpy.jump ("fin")
label fin:
    return
""")
    assert {e["label"] for e in ir["endings"]} == {"fin"}


def test_router_label_is_not_an_ending_hub(tmp_path):
    rooms = "".join(f'    if sala == "{c}":\n        jump sala_{c}\n' for c in "abcd")
    labels = "".join(f"label sala_{c}:\n    \"Sala {c}.\"\n    jump router\n" for c in "abcd")
    ir = game(tmp_path, f"""
default sala = "a"
label start:
    jump router
label router:
{rooms}    return
{labels}""")
    ends = {e["label"] for e in ir["endings"]}
    assert not ends & {"sala_a", "sala_b", "sala_c", "sala_d"}
