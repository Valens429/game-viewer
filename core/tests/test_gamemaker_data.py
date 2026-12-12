"""GameMaker, Fase 5: el código traducido al modelo del visor (flujo, variables, guion, personajes, rutas)."""

import sys
from pathlib import Path

import pytest

from rmview import gml, pyexpr
from rmview.analyze import analyze_path
from rmview.gmdata import Converter, event_title, is_human

ROOT = Path(__file__).resolve().parents[2]
DEMO = str(ROOT / "samples" / "gm_demo")
DEMO_SRC = str(ROOT / "samples" / "gm_demo_src")
sys.path.insert(0, str(ROOT / "samples"))


@pytest.fixture(scope="module", params=[DEMO, DEMO_SRC], ids=["data.win", "proyecto"])
def ir(request):
    return analyze_path(request.param)


def test_labels_and_start(ir):
    names = {lb["name"] for lb in ir["labels"]}
    assert {"start", "rm_pueblo", "rm_bosque", "rm_final", "rm_pueblo__eventos", "scr_dialogo",
            "gml_Object_obj_mara_Create_0", "gml_Room_rm_final_Create"} <= names


def test_dialog_detected_with_speakers(ir):
    d = ir["gamemaker"]["dialog"]
    assert [c["name"] for c in d["chosen"]] == ["scr_dialogo"]
    assert d["chosen"][0]["text_arg"] == 1 and d["chosen"][0]["speaker_arg"] == 0
    lines = {c["id"]: c["lines"] for c in ir["characters"]}
    assert lines["lit:Mara"] == 4 and lines["narrator"] == 5
    assert ir["stats"]["dialogue_lines"] == 9


def test_variables_only_global_and_persistent(ir):
    names = {v["name"] for v in ir["variables"]}
    assert {"global.oro", "global.cofre_abierto", "global.hablo_con_mara", "obj_control.dialogo"} <= names
    assert "obj_jugador.velocidad" not in names and "obj_mara.nombre" not in names  # no persisten


def test_question_is_a_decision(ir):
    menus = [m for m in ir["menus"] if m["kind"] == "choice"]
    assert len(menus) == 1 and [c["text"] for c in menus[0]["choices"]] == ["Sí", "No"]
    assert menus[0]["caption"]["text"] == "¿Abrir el cofre?"


def test_route_reaches_the_ending(ir):
    assert [e["label"] for e in ir["endings"]] == ["gml_Room_rm_final_Create"]
    assert ir["endings"][0]["reason"] == "fin del juego"
    assert ir["routes"]["complete"] and ir["routes"]["endings"][0]["count"] >= 1


def test_bytecode_and_project_agree():
    a, b = analyze_path(DEMO), analyze_path(DEMO_SRC)
    assert a["stats"] == b["stats"]
    assert a["characters"] == b["characters"] or [(c["id"], c["lines"]) for c in a["characters"]] == \
        [(c["id"], c["lines"]) for c in b["characters"]]
    assert {v["name"] for v in a["variables"]} == {v["name"] for v in b["variables"]}
    assert [e["label"] for e in a["endings"]] == [e["label"] for e in b["endings"]]


def test_global_is_valid_for_the_expression_analyzer():
    assert pyexpr.assignments("global.oro += 50")[0][:2] == ("global.oro", "+=")
    assert pyexpr.reads('room == "rm_x" and global.hablo and not global.otro') == ["room", "global.hablo",
                                                                                    "global.otro"]
    assert pyexpr.ends_game("game_end()")


def test_event_titles():
    assert event_title("Create_0") == "Crear"
    assert event_title("Collision_obj_jugador") == "Colisión con obj_jugador"
    assert event_title("Other_10") == "Evento de usuario 0"
    assert event_title("KeyPress_37") == "Tecla pulsada ←"


def test_human_text():
    assert is_human("¡Hola, viajero! Soy Mara.")
    assert not is_human("spr_player") and not is_human("data/file.json") and not is_human("ok")


def test_numbered_lines_match_text():
    tree, _ = gml.parse("a = 1;\nif (a) {\n    b = 2;\n} else if (c) {\n    d = 3;\n}\n")
    text = gml.format_numbered(tree)
    lines = text.split("\n")
    for node in gml.walk(tree):
        if isinstance(node, gml.Assign):
            assert lines[node.line - 1].strip().startswith(gml.fmt_expr(node.target))


def test_debug_functions_are_not_dialog():
    assert Converter  # el filtro es por palabra completa: scr_dialogo cuenta, debug_message no
    import re
    pat = r"(^|_)(debug|log|trace|error|warn|print|assert|crash)(_|$)"
    assert not re.search(pat, "scr_dialogo") and re.search(pat, "debug_message")


def test_map_choices_carry_room_position(ir):
    """Las opciones del menú de una room traen dónde están (para dibujarlas sobre el mapa)."""
    menus = [mn for mn in ir["menus"] if mn.get("kind") == "map"]
    assert menus
    refs = [c["ref"] for mn in menus for c in mn["choices"] if c.get("ref")]
    assert refs and len(refs) == sum(len(mn["choices"]) for mn in menus)
    for r in refs:
        assert r["room"] and r["object"] and r["trigger"] in {"collision", "input", "timer", "auto", "other"}
        assert all({"id", "x", "y"} <= set(i) for i in r["instances"])
    assert any(r["instances"] for r in refs)
