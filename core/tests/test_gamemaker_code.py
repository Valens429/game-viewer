"""GameMaker, código GML: el parser del fuente (.gml), el decompilador del bytecode y la pestaña Código.

El bytecode de prueba se arma con samples/gm_compile.py (un compilador mínimo que imita al de GameMaker) y se
comprueba que el decompilador devuelve el mismo código que se compiló.
"""

import dataclasses
import sys
from pathlib import Path

import pytest

from rmview import gml, gmcode, gmwin
from rmview.analyze import analyze_path
from rmview.loader import open_game

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "samples"))

import build_gm_demo  # noqa: E402
import gm_compile  # noqa: E402
import gm_demo_code  # noqa: E402

DEMO = ROOT / "samples" / "gm_demo"
DEMO_SRC = ROOT / "samples" / "gm_demo_src"


# ---------------------------------------------------------------- utilidades
def shape(n):
    """El árbol sin números de línea, para comparar."""
    if isinstance(n, gml.Node):
        return (type(n).__name__,) + tuple(shape(getattr(n, f.name)) for f in dataclasses.fields(n) if f.name != "line")
    if isinstance(n, (list, tuple)):
        return tuple(shape(x) for x in n)
    if isinstance(n, float) and n.is_integer():
        return int(n)
    return n


def normalize_source(code: gml.Node, params: dict[str, str] | None = None) -> gml.Node:
    """Lo que el compilador de GameMaker pierde: las constantes (`vk_left` → 37) y los nombres de los parámetros."""

    def fix(e):
        if isinstance(e, gml.Name) and e.name in gm_compile.CONSTANTS:
            return gml.Const(gm_compile.CONSTANTS[e.name])
        if isinstance(e, gml.Name) and params and e.name in params:
            return gml.Name(params[e.name])
        return None

    for st in code.body:
        gmcode._rewrite(st, fix)
        if isinstance(st, gml.Function):
            names = {p: f"argument{i}" for i, (p, _) in enumerate(st.params)}
            st.params = [(f"argument{i}", d) for i, (_, d) in enumerate(st.params)]
            normalize_source(st.body, {**(params or {}), **names})
    return code


def normalize_decompiled(code: gml.Node) -> gml.Node:
    """Las referencias a recursos salen como constantes "asset": en el fuente son nombres."""

    def fix(e):
        if isinstance(e, gml.Const) and e.kind == "asset":
            return gml.Name(e.value)
        return None

    for st in code.body:
        gmcode._rewrite(st, fix)
    return code


ASSETS = {"object": ["obj_a", "obj_b"], "sprite": ["spr_a", "spr_b"], "room": ["rm_uno", "rm_dos"],
          "sound": ["snd_a"], "font": ["fnt_a"]}


def compile_game(sources: dict[str, str], scripts=()) -> gmcode.GameCode:
    """Compila código a un data.win mínimo (solo CODE, VARI, FUNC y STRG) y lo abre con el decompilador."""
    w = build_gm_demo.Writer()
    w.buf += b"FORM"
    w.u32(0)

    def string_index(text: str) -> int:
        w.strings.setdefault(text, None)
        return list(w.strings).index(text)

    prog = gm_compile.Program(ASSETS, string_index)
    prog.scripts = set(scripts)
    for name, src in sources.items():
        prog.add(name, src)
    prog.write(w)
    strings = list(w.strings)
    with w.chunk("STRG"):
        w.ptr_list([("strg", i) for i in range(len(strings))])
        for i, text in enumerate(strings):
            w.align(4)
            w.mark(("strg", i))
            raw = text.encode()
            w.u32(len(raw))
            w.mark(("str", text))
            w.buf += raw + b"\0"
    data = w.finish()
    r = gmwin._R(data)
    return gmcode.GameCode(r, gmwin.read_chunks(r), 17, ASSETS)


def roundtrip(src: str) -> tuple[str, str]:
    """(fuente normalizado, código reconstruido) como texto, para comparar."""
    game = compile_game({"gml_Object_obj_a_Step_0": src})
    out = game.get("gml_Object_obj_a_Step_0")
    back, errors = gml.parse(out["text"])
    assert not errors, out["text"]
    want, errors = gml.parse(src)
    assert not errors
    want = normalize_source(want)
    back = normalize_decompiled(back)
    return gml.format_code(want), gml.format_code(back)


# ---------------------------------------------------------------- parser del fuente
def test_parse_statements_and_expressions():
    src = """
#macro VIDA 3
#macro WIN:ANCHO 1280
enum Estado { quieto, camina = 5, corre }
var a = 1, b = $FF + 0x10 + #FF0000;
globalvar puntos;
x = a ? b : -c
if a and not b then y = 2 else { y = 3 }
for (var i = 0; i < 10; i++;) { continue }
do { a-- } until (a <= 0)
while a < 5 a += 1
repeat (3) show_debug_message(@'sin \\escape')
with (obj_jugador) { other.x = x; }
switch (estado) { case Estado.quieto: case 1: break; default: exit }
try { throw "error" } catch (e) { show_debug_message(e) } finally { a = 0 }
function Punto(_x = 0, _y = 0) constructor { static mover = function(d) { return x + d; } }
var p = new Punto(1, 2), s = {nombre: "Mara", vida: VIDA, p}, t = $"hp {vida + 1}";
lista[| 0] = mapa[? "clave"] ?? grilla[# 1, 2];
delete p;
"""
    code, errors = gml.parse(src)
    assert errors == []
    kinds = [type(s).__name__ for s in code.body]
    assert kinds == ["Macro", "Macro", "Enum", "VarDecl", "VarDecl", "Assign", "If", "Loop", "Loop", "Loop", "Loop",
                     "Loop", "Switch", "Try", "Function", "VarDecl", "Assign", "Jump"]
    assert code.body[1].config == "WIN" and code.body[1].name == "ANCHO"
    b = code.body[3].items[1][1]
    assert gml.fmt_expr(b) == "255 + 16 + 255"  # #FF0000 es BGR: rojo = 0x0000FF
    fn = code.body[14]
    assert fn.constructor and fn.params[0][0] == "_x"
    acc = code.body[16]
    assert acc.target.accessor == "|" and acc.value.op == "??"


def test_parse_precedence_and_old_operators():
    code, errors = gml.parse("r = 1 + 2 * 3 - 4 div 2 mod 3; q = a || b && c; z = a == b and c <> d; w = -a.b[2]")
    assert errors == []
    texts = [gml.fmt_expr(s.value) for s in code.body]
    assert texts == ["1 + 2 * 3 - 4 div 2 mod 3", "a || b && c", "a == b && c != d", "-a.b[2]"]
    assert code.body[1].value.op == "||"  # && agrupa primero
    assert code.body[0].value.left.right.op == "*"


def test_parse_without_semicolons_and_error_recovery():
    code, errors = gml.parse("a = 1\nb = 2\nc = = 3\nd = 4\nshow_debug_message(a)\n")
    assert len(errors) == 1 and errors[0].line == 3
    assert [gml.target_name(s.target) for s in code.body if isinstance(s, gml.Assign)] == ["a", "b", "d"]
    assert isinstance(code.body[-1], gml.ExprStmt)


def test_format_roundtrip():
    src = """
if (a) { b = 1; } else if (c) { b = 2; } else { b = 3; }
var f = function(x) { return x * 2; };
switch (k) { case 1: a = 1; break; default: a = 0; }
for (var i = 0; i < 3; i++) { lista[i] = {n: i, t: "x\\"y"}; }
"""
    code, _ = gml.parse(src)
    again, errors = gml.parse(gml.format_code(code))
    assert errors == []
    assert shape(again) == shape(code)
    assert "} else if (c) {" in gml.format_code(code)


def test_facts():
    code, _ = gml.parse('room_goto(rm_bosque); global.oro += 5; scr_dialogo("Hola", spr_cara); var n = 3; k++')
    f = gml.facts(code)
    assert ("room_goto", [{"name": "rm_bosque"}], 1) in f["calls"]
    assert ("scr_dialogo", ["Hola", {"name": "spr_cara"}], 1) in f["calls"]
    assert ("global.oro", "+=", 5, 1) in f["assigns"]
    assert ("n", "=", 3, 1) in f["assigns"] and ("k", "+=", 1, 1) in f["assigns"]
    assert f["strings"] == [("Hola", 1)]


# ---------------------------------------------------------------- decompilador
@pytest.mark.parametrize("src", [
    # if / else if / else, comparaciones y aritmética
    "if (x > 3) { y = 1; } else if (x == 2) { y = 2; } else { y = x * 2 + 1; }",
    # && y || con varias condiciones (saltos al mismo lugar)
    "var ok = a && b && c;\nif (ok || d > 2) { show_debug_message(\"si\"); }",
    "if (a > 1 && (b || c)) { z = 1; }",
    # ?:
    "z = a > 1 ? \"mucho\" : \"poco\";",
    # while, for con continue, do/until
    "var i = 0;\nwhile (i < 10) { i += 2; }",
    "for (var i = 0; i < 5; i++) { if (i == 2) { continue; } total += i; }",
    "do { n--; } until (n <= 0);",
    # repeat con el contador en la pila
    "repeat (4) { x += 8; }",
    # switch con default y break, y un switch adentro de un bucle
    "switch (estado) { case 0: velocidad = 1; break; case 1: case 2: velocidad = 3; break; default: velocidad = 0; }",
    # (el último `break` de un switch salta a la instrucción siguiente: al compilar no queda rastro de él)
    "while (true) { switch (k) { case 1: k = 2; } if (k > 1) { break; } }",
    # with, other, objeto.campo, global, arreglos
    "with (obj_b) { other.puntos += vida; vida = 0; }",
    "obj_a.velocidad = 4;\nglobal.lista[3] = obj_b.x;\nvar arr = [1, 2, \"tres\"];\narr[0] = arr[1] + 1;",
    # recursos como argumentos y en variables
    "sprite_index = spr_b;\nroom_goto(rm_dos);\naudio_play_sound(snd_a, 1, false);\ndraw_set_font(fnt_a);",
    "if (instance_exists(obj_b)) { exit; }\nreturn -x;",
])
def test_decompile_roundtrip(src):
    want, got = roundtrip(src)
    assert got == want


def test_decompile_script_functions():
    game = compile_game({"gml_GlobalScript_util": "function doble(_n) { return _n * 2; }\n"
                                                  "function saludo() { show_message(\"hola\"); }\n"},
                        scripts=["doble", "saludo"])
    names = [e["name"] for e in game.entries()]
    assert names == ["gml_GlobalScript_util"]  # las funciones van adentro del script
    out = game.get("gml_GlobalScript_util")
    assert out["text"] == ("function doble(argument0) {\n    return argument0 * 2;\n}\n"
                           "function saludo() {\n    show_message(\"hola\");\n}")
    assert out["unresolved"] == 0 and out["warnings"] == []
    call = compile_game({"gml_Object_obj_a_Create_0": "x = doble(4);"}, scripts=["doble"])
    assert call.get("gml_Object_obj_a_Create_0")["text"] == "x = doble(4);"


def test_decompile_marks_what_it_cannot_structure():
    # un salto que no forma ningún if/while conocido queda como comentario, no se inventa nada
    items = [gmcode._Goto(0x40, None, 0x10), ExprStmt := gml.ExprStmt(gml.Call(gml.Name("f"), []))]
    body = gmcode._Structurer(items).build()
    assert isinstance(body[0], gml.Unknown) and "salta a 0x40" in body[0].text
    assert body[1] is ExprStmt


def test_describe_names():
    objs = {"obj_a", "obj_a_b"}
    assert gmcode.describe("gml_Object_obj_a_b_Step_0", objs)["owner"] == "obj_a_b"
    d = gmcode.describe("gml_Object_obj_a_Collision_obj_a_b", objs)
    assert (d["kind"], d["owner"], d["event"]) == ("object", "obj_a", "Collision_obj_a_b")
    assert gmcode.describe("gml_GlobalScript_scr_x", objs)["kind"] == "script"
    d = gmcode.describe("gml_RoomCC_rm_uno_5_Create", objs, {"rm_uno"})
    assert (d["kind"], d["owner"], d["event"]) == ("room", "rm_uno", "instancia 5")


def test_old_bytecode_is_reported():
    with pytest.raises(gmcode.BytecodeError):
        gmcode.read(gmwin._R(b"\0" * 16), {"CODE": (0, 8)}, 14)
    with pytest.raises(gmcode.BytecodeError):
        gmcode.read(gmwin._R(b"\0" * 16), {}, 17)


# ---------------------------------------------------------------- juego de ejemplo: data.win y proyecto
def test_demo_bytecode_equals_source():
    gm = open_game(str(DEMO)).gm
    for key, src in [*gm_demo_code.SCRIPTS.items(), *gm_demo_code.EVENTS.items()]:
        out = gm.code_text(gm_demo_code.compiled_name(key))
        assert out["source"] == "bytecode" and out["unresolved"] == 0 and out["warnings"] == []
        back, errors = gml.parse(out["text"])
        assert errors == []
        want, _ = gml.parse(src)
        assert gml.format_code(normalize_decompiled(back)) == gml.format_code(normalize_source(want)), key


def test_demo_code_lists_match():
    win = open_game(str(DEMO)).gm
    proj = open_game(str(DEMO_SRC)).gm
    key = lambda e: e["name"]  # noqa: E731
    assert sorted(win.code_list(), key=key) == sorted(proj.code_list(), key=key)
    assert {o["name"]: o["events"] for o in win.summary()["objects"]} == \
        {o["name"]: o["events"] for o in proj.summary()["objects"]}
    out = proj.code_text("gml_Object_obj_mara_Create_0")
    assert out["source"] == "project" and out["file"] == "objects/obj_mara/Create_0.gml"
    assert out["text"] == gm_demo_code.EVENTS[("obj_mara", "Create_0")]
    assert proj.code_text("gml_Object_obj_nada_Create_0") is None


def test_project_syntax_errors_are_warnings(tmp_path):
    import shutil
    dst = tmp_path / "proy"
    shutil.copytree(DEMO_SRC, dst)
    (dst / "objects" / "obj_mara" / "Create_0.gml").write_text("a = = 1\nb = 2\n", encoding="utf-8")
    out = open_game(str(dst)).gm.code_text("gml_Object_obj_mara_Create_0")
    assert out["warnings"] and out["warnings"][0].startswith("línea 1:")


def test_analysis_messages():
    ir = analyze_path(str(DEMO))
    infos = [w["message"] for w in ir["warnings"] if w["level"] == "info"]
    assert any("se reconstruye a partir del bytecode" in m for m in infos)
    ir = analyze_path(str(DEMO_SRC))
    assert any("se ven tal cual en la pestaña Código" in w["message"] for w in ir["warnings"])


def test_code_endpoint():
    from fastapi.testclient import TestClient

    from rmview.server import create_app

    client = TestClient(create_app(), base_url="http://127.0.0.1")
    aid = client.post("/api/analyze/path", json={"path": str(DEMO)}).json()["id"]
    lst = client.get(f"/api/analyses/{aid}/gmcode").json()
    assert lst["error"] is None
    assert {e["name"] for e in lst["entries"]} >= {"gml_GlobalScript_scr_dialogo", "gml_Object_obj_mara_Create_0"}
    one = client.get(f"/api/analyses/{aid}/gmcode", params={"name": "gml_Object_obj_mara_Create_0"}).json()
    assert 'scr_dialogo("Mara", "¡Buen viaje!");' in one["text"]
    assert client.get(f"/api/analyses/{aid}/gmcode", params={"name": "nada"}).status_code == 404


def test_pushref_table_is_chosen_by_use():
    # el tipo 6 es "font" en la numeración de 2024 y "script" en la de 2023: se decide por cómo se usa
    game = compile_game({"gml_Object_obj_a_Draw_0": "draw_set_font(fnt_a);"})
    assert game.dc.ref_types is gmcode.REF_TYPES_2024
    assert game.get("gml_Object_obj_a_Draw_0")["text"] == "draw_set_font(fnt_a);"
