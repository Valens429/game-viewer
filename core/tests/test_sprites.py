"""Personajes que el juego arma con LiveComposite / ConditionSwitch / layeredimage."""

from rpyview.analyze import analyze_path
from rpyview.sprites import parse_image_expr, parse_layeredimages

SCRIPT = '''
default aeyes = None
default amagic = False
image angeleyes = LiveComposite (
    (543, 722),
    (140, 140), ConditionSwitch(
        "aeyes == 'angry'", "images/angel/aeyesangry.webp",
        "True", Null()))
image angel neutraldoll = LiveComposite (
    (543, 722),
    (-30, 0), "images/angel/abody.webp",
    (-30, 0), "angeleyes")
label start:
    show angel neutraldoll
    return
'''


def test_parse_composite():
    n = parse_image_expr('LiveComposite((10, 20), (1, 2), "a.png", (-3, 4), "otra")')
    assert n["k"] == "comp" and n["size"] == [10, 20]
    assert n["layers"][0] == {"pos": [1, 2], "n": {"k": "file", "path": "a.png"}}
    assert n["layers"][1]["pos"] == [-3, 4] and n["layers"][1]["n"] == {"k": "ref", "name": "otra"}


def test_parse_switch():
    n = parse_image_expr('ConditionSwitch("x == 1", "a.png", "True", Null())')
    assert n["k"] == "switch" and n["cases"][1]["n"] == {"k": "null"}


def test_plain_string_is_not_a_sprite_tree_of_comp():
    assert parse_image_expr('"images/a.png"')["k"] == "file"


def test_layeredimage():
    out = parse_layeredimages('''
layeredimage eileen:
    always:
        "eileen_base"
    group eyes:
        attribute open default
        attribute closed:
            "eileen_closed"
    attribute glasses null
''')
    assert len(out) == 1
    li = out[0]
    assert li["name"] == "eileen" and li["always"] == [{"k": "ref", "name": "eileen_base"}]
    eyes = next(g for g in li["groups"] if g["name"] == "eyes")
    assert [a["name"] for a in eyes["attrs"]] == ["open", "closed"]
    assert eyes["attrs"][0]["default"] is True
    assert eyes["attrs"][1]["n"] == {"k": "ref", "name": "eileen_closed"}


def test_characters_grouped(tmp_path):
    g = tmp_path / "game"
    (g / "images" / "angel").mkdir(parents=True)
    (g / "script.rpy").write_text(SCRIPT, encoding="utf-8")
    for n in ("abody", "aeyesangry"):
        (g / "images" / "angel" / f"{n}.webp").write_bytes(b"x")
    sp = analyze_path(tmp_path)["assets"]["sprites"]
    assert set(sp["defs"]) == {"angeleyes", "angel neutraldoll"}
    (c,) = sp["characters"]
    assert c["tag"] == "angel" and c["dolls"] == ["angel neutraldoll"] and c["parts"] == ["angeleyes"]
    assert c["vars"] == {"aeyes": ["angry"]}
    assert "images/angel/abody.webp" in c["files"]


def test_standalone_poses_grouped_by_prefix(tmp_path):
    g = tmp_path / "game"
    (g / "images").mkdir(parents=True)
    poses = "".join(f'image gg_{n} = LiveComposite((10, 10), (0, 0), "gg/{n}.png")\n' for n in ("a", "b", "c"))
    (g / "script.rpy").write_text(poses + "label start:\n    return\n", encoding="utf-8")
    (g / "images" / "gg").mkdir()
    for n in ("a", "b", "c"):
        (g / "images" / "gg" / f"{n}.png").write_bytes(b"x")
    sp = analyze_path(tmp_path)["assets"]["sprites"]
    (c,) = sp["characters"]
    assert c["tag"] == "gg" and len(c["dolls"]) == 3
    # las rutas son relativas a images/
    assert "images/gg/a.png" in c["files"]


def test_scale_and_transform_wrappers():
    from rpyview.sprites import parse_image_expr
    n = parse_image_expr('im.Scale("bg.png", 1920, 1080)')
    assert n == {"k": "xform", "n": {"k": "file", "path": "bg.png"}, "size": [1920, 1080]}
    n = parse_image_expr('Transform("a.png", zoom=2.0)')
    assert n["k"] == "xform" and n["zoom"] == 2.0 and n["n"] == {"k": "file", "path": "a.png"}
    assert parse_image_expr('im.Flip("a.png", horizontal=True)')["xzoom"] == -1.0


def test_parse_transforms():
    from rpyview.sprites import parse_transforms
    t = parse_transforms('''
transform izq(a=1):
    xalign 0.2 yalign 1.0
    zoom 1.5
    linear 1.0 xalign 0.9
transform pos2:
    pos (100, 50)
    anchor (0.5, 1.0)
''')
    assert t["izq"] == {"xalign": "0.2", "yalign": "1.0", "zoom": "1.5"}
    assert t["pos2"] == {"xpos": "100", "ypos": "50", "xanchor": "0.5", "yanchor": "1.0"}


def test_while_speaking_uses_closed_mouth():
    from rpyview.sprites import parse_image_expr
    n = parse_image_expr('LiveComposite((10, 10), (0, 0), "a.png", (0, 0), WhileSpeaking("gg", "mouth_talk", "m_closed.png"))')
    assert n["layers"][1]["n"] == {"k": "file", "path": "m_closed.png"}


def test_transform_colorize_solid():
    from rpyview.sprites import parse_image_expr
    n = parse_image_expr('Transform("images/color.webp", matrixcolor=ColorizeMatrix("#000", "#000"))')
    assert n == {"k": "xform", "n": {"k": "file", "path": "images/color.webp"}, "solid": "#000"}


def test_atl_image_first_frame_and_place():
    from rpyview.sprites import parse_atl_images
    src = '''image chapter_animated:
    xanchor 1.0 yanchor 0.0 xpos 1148 ypos 493
    "images/chapter_frame1.webp"
    pause 0.2
    "images/chapter_frame2.webp"
    repeat
image flicker black:
    "blackscreen"
    pause 0.1
'''
    out = parse_atl_images(src)
    assert out["chapter_animated"] == {"k": "xform", "n": {"k": "file", "path": "images/chapter_frame1.webp"},
                                       "place": {"xanchor": "1.0", "yanchor": "0.0", "xpos": "1148", "ypos": "493"}}
    assert out["flicker black"]["n"] == {"k": "ref", "name": "blackscreen"}


def test_more_displayables():
    from rpyview.sprites import parse_image_expr as p
    assert p('"#0000cc"') == {"k": "color", "color": "#0000cc"}
    assert p('Solid("#336", xysize=(200, 200))') == {"k": "color", "color": "#336", "size": [200, 200]}
    assert p('Text(_("Hola"), size=30)') == {"k": "text", "text": "Hola"}
    assert p('im.Composite((10, 10), (0, 0), "a.png")')["k"] == "comp"
    sw = p('ConditionSwitch("x", "a.png", True, Null())')
    assert sw["cases"][1]["cond"] == "True"
