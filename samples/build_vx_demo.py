"""Genera los juegos de ejemplo de RPG Maker VX y VX Ace (el mismo juego que rm_demo):

- vx_demo: `Data/*.rvdata` sueltos (Ruby 1.8), tiles en `Graphics/System/TileA5.png` y `TileB.png`.
- vx_demo_packed: lo mismo dentro de un `Game.rgss2a` cifrado.
- vxace_demo: `Data/*.rvdata2` sueltos (Ruby 1.9: textos con codificación), `Data/Tilesets.rvdata2`.
- vxace_demo_packed: lo mismo dentro de un `Game.rgss3a` cifrado.

Diferencias con MV que se reproducen: el mensaje no tiene cuadro de nombre (el nombre sale del rostro
o va en la primera línea), el cancelar de las opciones se numera como en XP, la batalla de VX no tiene
"tipo", no hay comandos de plugin, y los tiles son de 32 px.

    python samples/build_vx_demo.py
"""

from __future__ import annotations

import shutil
import sys
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "core"))

import build_rm_demo as mv  # noqa: E402
import build_xp_demo as xp  # noqa: E402
import pixelart as art  # noqa: E402
from build_xp_demo import Obj, table  # noqa: E402
from rmview.rgss import encrypt_archive_v1, encrypt_archive_v3  # noqa: E402

ACE, VX = "VX Ace", "VX"
OUT = {VX: HERE / "vx_demo", ACE: HERE / "vxace_demo"}
PACKED = {VX: HERE / "vx_demo_packed", ACE: HERE / "vxace_demo_packed"}
EXT = {VX: ".rvdata", ACE: ".rvdata2"}
TITLE = {VX: "Demo del Bosque VX", ACE: "Demo del Bosque VX Ace"}
FACES = {("Actor1", 0): "Leo", ("Actor1", 1): "Mara"}  # rostros que son de un actor


class Writer19(xp.Writer):
    """Ruby 1.9 (VX Ace): los textos van envueltos en `I` con `E: true` (UTF-8)."""

    def write(self, v) -> None:
        if isinstance(v, str):
            b = v.encode("utf-8")
            self.out += b'I"'
            self.long(len(b))
            self.out += b
            self.long(1)
            self.symbol("E")
            self.out += b"T"
            return
        super().write(v)


def dumps(v, ver: str) -> bytes:
    w = Writer19() if ver == ACE else xp.Writer()
    w.write(v)
    return bytes(w.out)


def audio(a: dict | None, cls: str) -> Obj:
    a = a or {}
    return Obj(cls, name=a.get("name", ""), volume=a.get("volume", 100), pitch=a.get("pitch", 100))


AUDIO_CLS = {241: "RPG::BGM", 245: "RPG::BGS", 249: "RPG::ME", 250: "RPG::SE"}


def commands(cmds: list[dict], ver: str) -> list[Obj]:
    out: list[Obj] = []
    for c in cmds:
        code, ind, p = c["code"], c["indent"], list(c["parameters"])
        if code == 101:
            name = p[4] if len(p) > 4 else ""
            p = p[:4]
            out.append(Obj("RPG::EventCommand", code=101, indent=ind, parameters=p))
            if name and FACES.get((p[0], p[1])) != name:
                out.append(Obj("RPG::EventCommand", code=401, indent=ind, parameters=[f"{name}:"]))
            continue
        if code == 102:
            cancel = {-2: len(p[0]) + 1, -1: 0}.get(p[1], p[1] + 1)
            p = [p[0], cancel]
        elif code == 301 and ver == VX:
            p = p[1:]
        elif code in (356, 357, 657):
            continue
        elif code in AUDIO_CLS:
            p = [audio(p[0], AUDIO_CLS[code])]
        out.append(Obj("RPG::EventCommand", code=code, indent=ind, parameters=p))
    return out


def page(pg: dict, ver: str) -> Obj:
    c = pg["conditions"]
    cond = dict(switch1_valid=c["switch1Valid"], switch2_valid=c["switch2Valid"],
                variable_valid=c["variableValid"], self_switch_valid=c["selfSwitchValid"],
                switch1_id=c["switch1Id"], switch2_id=c["switch2Id"], variable_id=c["variableId"],
                variable_value=c["variableValue"], self_switch_ch=c["selfSwitchCh"])
    if ver == ACE:
        cond.update(item_valid=c.get("itemValid", False), actor_valid=c.get("actorValid", False),
                    item_id=c.get("itemId", 1), actor_id=c.get("actorId", 1))
    img = pg.get("image") or {}
    graphic = Obj("RPG::Event::Page::Graphic", tile_id=img.get("tileId", 0),
                  character_name=img.get("characterName", ""), character_index=img.get("characterIndex", 0),
                  direction=img.get("direction", 2), pattern=img.get("pattern", 1))
    return Obj("RPG::Event::Page", condition=Obj("RPG::Event::Page::Condition", **cond), graphic=graphic,
               move_type=0, move_speed=3, move_frequency=3, walk_anime=True, step_anime=False,
               direction_fix=False, through=False, trigger=pg["trigger"], list=commands(pg["list"], ver),
               priority_type=pg.get("priorityType", 1))


def map_data(display: str, ver: str):
    """VX: 3 capas de tiles; VX Ace: 4 (la cuarta es sombras y regiones)."""
    W, H = art.W, art.H
    z = 3 if ver == VX else 4
    vals = [0] * (W * H * z)
    for k, layer in enumerate(art.map_layers(display)):
        for y in range(H):
            for x in range(W):
                vals[(k * H + y) * W + x] = mv.mv_tile(layer[y][x], k == 0)
    return table(W, H, z, vals)


def high_flags(n: int) -> list[int]:
    flags = [0] * n
    for name in art.HIGH:
        flags[art.ID[name]] |= 0x10  # se dibuja encima de los personajes (la "estrella")
    return flags


def game_map(m: dict, ver: str) -> Obj:
    events = {ev["id"]: Obj("RPG::Event", id=ev["id"], name=ev["name"], x=ev["x"], y=ev["y"],
                            pages=[page(pg, ver) for pg in ev["pages"]])
              for ev in m["events"] if ev}
    fields = dict(width=art.W, height=art.H, scroll_type=0, autoplay_bgm=m["autoplayBgm"],
                  bgm=audio(m["bgm"], "RPG::BGM"), autoplay_bgs=False, bgs=audio(None, "RPG::BGS"),
                  disable_dashing=False, encounter_list=[], encounter_step=30, parallax_name="",
                  parallax_loop_x=False, parallax_loop_y=False, parallax_sx=0, parallax_sy=0,
                  parallax_show=False, data=map_data(m["displayName"], ver), events=events)
    if ver == ACE:
        fields.update(display_name=m["displayName"], tileset_id=1, note="", specify_battleback=False,
                      battleback1_name="", battleback2_name="")
    return Obj("RPG::Map", **fields)


def data_files(ver: str) -> dict[str, bytes]:
    sysj = mv.system()
    sys_fields = dict(game_title=TITLE[ver], party_members=sysj["partyMembers"],
                      switches=[None] + sysj["switches"][1:], variables=[None] + sysj["variables"][1:],
                      start_map_id=sysj["startMapId"], start_x=sysj["startX"], start_y=sysj["startY"],
                      title_bgm=audio(sysj["titleBgm"], "RPG::BGM"), elements=[None], test_battlers=[],
                      test_troop_id=1, edit_map_id=1, version_id=1)
    if ver == ACE:
        sys_fields.update(currency_unit=sysj["currencyUnit"], japanese=False, window_tone=None)
    else:
        sys_fields.update(terms=Obj("RPG::System::Terms", gold=sysj["currencyUnit"], hp="PV", mp="PM"),
                          passages=table(8192, 1, 1, high_flags(8192)))
    system = Obj("RPG::System", **sys_fields)
    infos = {mi["id"]: Obj("RPG::MapInfo", name=mi["name"], parent_id=mi["parentId"], order=mi["order"],
                           expanded=True, scroll_x=0, scroll_y=0)
             for mi in mv.map_infos() if mi}
    actors = [None] + [Obj("RPG::Actor", id=a["id"], name=a["name"], class_id=1, initial_level=1,
                           character_name=a["characterName"], character_index=a["characterIndex"],
                           face_name=a["faceName"], face_index=a["faceIndex"],
                           **({"nickname": "", "max_level": 99, "note": ""} if ver == ACE
                              else {"exp_basis": 25, "exp_inflation": 35}))
                       for a in mv.actors() if a]
    items = [None] + [Obj("RPG::Item", id=it["id"], name=it["name"], icon_index=0,
                          description=it["description"], price=it["price"], consumable=True)
                      for it in mv.items() if it]
    commons = [None] + [Obj("RPG::CommonEvent", id=c["id"], name=c["name"], trigger=c["trigger"],
                            switch_id=c["switchId"], list=commands(c["list"], ver))
                        for c in mv.common_events() if c]
    troops = [None] + [Obj("RPG::Troop", id=t["id"], name=t["name"], members=[],
                           pages=[Obj("RPG::Troop::Page", condition=Obj("RPG::Troop::Page::Condition",
                                                                        turn_valid=True, turn_a=0, turn_b=0),
                                      span=0, list=commands(pg["list"], ver)) for pg in t["pages"]])
                       for t in mv.troops() if t]
    scripts = [[1, "Main", zlib.compress(b"rgss_main { SceneManager.run }\n")]]
    files = {
        "System": system, "MapInfos": infos, "Map001": game_map(mv.map_pueblo(), ver),
        "Map002": game_map(mv.map_bosque(), ver), "CommonEvents": commons, "Troops": troops,
        "Actors": actors, "Items": items, "Weapons": [None], "Armors": [None], "Scripts": scripts,
    }
    if ver == ACE:
        files["Tilesets"] = [None, Obj("RPG::Tileset", id=1, mode=1, name="Demo", note="",
                                       tileset_names=["", "", "", "", "Demo_A5", "Demo_B", "", "", ""],
                                       flags=table(8192, 1, 1, high_flags(8192)))]
    return {f"Data/{k}{EXT[ver]}": dumps(v, ver) for k, v in files.items()}


def graphics(ver: str) -> dict[str, bytes]:
    ts = art.tileset()
    a5, b = art.Img(256, 512), art.Img(512, 512)
    a5.blit(ts, 0, 0)
    b.blit(ts, 0, 0)
    tiles = ({"Graphics/System/TileA5.png": a5.png(), "Graphics/System/TileB.png": b.png()} if ver == VX
             else {"Graphics/Tilesets/Demo_A5.png": a5.png(), "Graphics/Tilesets/Demo_B.png": b.png()})
    return {
        "Graphics/Pictures/Pueblo.png": (mv.IMAGES / "bg parque.png").read_bytes(),
        "Graphics/Pictures/Bosque.png": (mv.IMAGES / "bg atardecer.png").read_bytes(),
        "Graphics/Faces/Actor1.png": art.faces_sheet().png(),
        "Graphics/Characters/Actor1.png": art.characters_sheet().png(),
        **tiles,
    }


def common(out: Path, ver: str) -> None:
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    lib = "RGSS202E.dll" if ver == VX else "System\\RGSS301.dll"
    (out / "Game.ini").write_text(f"[Game]\r\nRTP=RPGVX{'Ace' if ver == ACE else ''}\r\nLibrary={lib}\r\n"
                                  f"Scripts=Data\\Scripts{EXT[ver]}\r\nTitle={TITLE[ver]}\r\n", encoding="utf-8")
    beep = HERE / "demo" / "game" / "audio" / "beep.wav"
    for rel in ("Audio/BGM/Pueblo.wav", "Audio/SE/Chest.wav"):
        (out / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(beep, out / rel)


def main() -> None:
    for ver in (VX, ACE):
        files = {**data_files(ver), **graphics(ver)}
        common(OUT[ver], ver)
        for rel, b in files.items():
            (OUT[ver] / rel).parent.mkdir(parents=True, exist_ok=True)
            (OUT[ver] / rel).write_bytes(b)
        common(PACKED[ver], ver)
        if ver == VX:
            (PACKED[ver] / "Game.rgss2a").write_bytes(encrypt_archive_v1(files))
        else:
            (PACKED[ver] / "Game.rgss3a").write_bytes(encrypt_archive_v3(files))
        print(f"Listo: {OUT[ver]} y {PACKED[ver]}")


if __name__ == "__main__":
    main()
