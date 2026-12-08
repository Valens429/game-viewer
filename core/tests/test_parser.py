from rpyview import model as m
from rpyview.parser import parse_source
from rpyview.textutil import decode_string, word_count


def parse(src: str):
    stmts, warns = parse_source(src, "t.rpy")
    return stmts, warns


def test_say_forms():
    stmts, _ = parse(
        'label start:\n'
        '    "Narración."\n'
        '    e "Hola."\n'
        '    e happy -sad @ angry "Con atributos."\n'
        '    "Bedel" "Literal."\n'
        "    e 'Comillas simples' with dissolve\n"
    )
    body = stmts[0].block
    assert [type(s) for s in body] == [m.Say] * 5
    assert body[0].who is None and body[0].text == "Narración."
    assert body[1].who == "e"
    assert body[2].attributes == ["happy", "-sad", "@", "angry"]
    assert body[3].who == "Bedel" and body[3].who_literal
    assert body[4].text == "Comillas simples"


def test_multiline_string_and_comments():
    stmts, _ = parse(
        'label start:\n'
        '    # comentario\n'
        '    e "Uno # no es comentario\n'
        '       dos."  # sí es comentario\n'
    )
    say = stmts[0].block[0]
    assert say.text == "Uno # no es comentario dos."


def test_menu_with_condition_caption_and_set():
    stmts, _ = parse(
        'label start:\n'
        '    menu elegir:\n'
        '        set visto\n'
        '        e "¿Qué hacés?"\n'
        '        "Ir" if dinero > 0:\n'
        '            jump ir\n'
        '        "Quedarse":\n'
        '            pass\n'
    )
    menu = stmts[0].block[0]
    assert isinstance(menu, m.Menu)
    assert menu.name == "elegir" and menu.set_var == "visto"
    assert menu.captions[0].who == "e"
    assert [c.text for c in menu.choices] == ["Ir", "Quedarse"]
    assert menu.choices[0].condition == "dinero > 0"
    assert isinstance(menu.choices[0].block[0], m.Jump)


def test_if_chain_and_local_labels():
    stmts, _ = parse(
        'label cap1:\n'
        '    if a:\n'
        '        jump .sub\n'
        '    elif b:\n'
        '        "b"\n'
        '    else:\n'
        '        "c"\n'
        'label .sub:\n'
        '    return\n'
    )
    st = stmts[0].block[0]
    assert isinstance(st, m.If)
    assert [e.condition for e in st.entries] == ["a", "b", None]
    assert st.entries[0].block[0].target == "cap1.sub"
    assert stmts[1].name == "cap1.sub"


def test_define_default_python_and_call():
    stmts, _ = parse(
        'define e = Character("Eileen", color="#fff")\n'
        'default puntos = 0\n'
        'init python:\n'
        '    def f(x):\n'
        '        return x\n'
        'label start:\n'
        '    $ puntos += 1\n'
        '    call sub(1, 2) from _c1\n'
        '    call expression destino pass (3)\n'
        '    call screen mapa\n'
        '    jump expression "fin"\n'
    )
    assert isinstance(stmts[0], m.Define) and stmts[0].name == "e"
    assert isinstance(stmts[1], m.Default) and stmts[1].expr == "0"
    assert isinstance(stmts[2], m.Python) and stmts[2].init and "def f(x):" in stmts[2].code
    body = stmts[3].block
    assert body[0].code == "puntos += 1"
    assert body[1].target == "sub" and body[1].args == "(1, 2)" and body[1].from_label == "_c1"
    assert body[2].expression and body[2].target == "destino"
    assert isinstance(body[3], m.CallScreen) and body[3].screen == "mapa"
    assert body[4].expression


def test_show_scene_audio():
    stmts, _ = parse(
        'label start:\n'
        '    scene bg room with fade\n'
        '    show eileen happy at left with dissolve\n'
        '    play music "a.ogg" fadein 1.0\n'
        '    stop music\n'
    )
    b = stmts[0].block
    assert (b[0].action, b[0].image, b[0].with_) == ("scene", "bg room", "fade")
    assert (b[1].image, b[1].at, b[1].with_) == ("eileen happy", "left", "dissolve")
    assert (b[2].channel, b[2].sound) == ("music", '"a.ogg"')
    assert b[3].action == "stop"


def test_bad_line_does_not_break_file():
    stmts, warns = parse('label start:\n    menu:\n        sin_comillas:\n            "x"\n    "sigue"\n')
    assert isinstance(stmts[0].block[-1], m.Say)
    assert warns


def test_text_helpers():
    assert decode_string(r'"Dijo \"hola\"\n"') == 'Dijo "hola"\n'
    assert word_count("{b}Hola{/b} mundo, ¿qué tal? [nombre]") == 5


def test_show_at_list_layer_and_tag():
    from rpyview import model as m
    from rpyview.parser import parse_source
    stmts, _ = parse_source(
        "label a:\n    show eileen happy at left, flip onlayer over as e with dissolve\n    scene black onlayer inventory\n",
        "x.rpy")
    body = [s for s in stmts if isinstance(s, m.Label)][0].block
    sh, sc = body[0], body[1]
    assert (sh.image, sh.at, sh.layer, sh.tag, sh.with_) == ("eileen happy", "left, flip", "over", "e", "dissolve")
    assert (sc.action, sc.image, sc.layer) == ("scene", "black", "inventory")
