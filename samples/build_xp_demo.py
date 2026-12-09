"""Genera samples/xp_demo/ y samples/xp_demo_packed/: el juego de rm_demo en formato RPG Maker XP.

- xp_demo: `Data/*.rxdata` sueltos (Marshal de Ruby 1.8), `Game.ini`, `Graphics/`, `Audio/`.
- xp_demo_packed: lo mismo, pero `Data/` y `Graphics/` dentro de un `Game.rgssad` cifrado,
  como se publican la mayoría de los juegos de XP.

Las diferencias con MV son las de XP: los mensajes no tienen rostro ni cuadro de nombre
(el nombre va con `\\name[...]` de un script de mensajes, o en la primera línea), la batalla
no tiene "tipo", el cancelar de las opciones se numera distinto y no hay comandos de plugin.

    python samples/build_xp_demo.py
"""

from __future__ import annotations

import shutil
import struct
import sys
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "core"))

import build_rm_demo as mv  # noqa: E402
import pixelart as art  # noqa: E402
from rmview.rgss import encrypt_archive_v1  # noqa: E402

OUT = HERE / "xp_demo"
OUT_PACKED = HERE / "xp_demo_packed"


# ------------------------------------------------------------ escritor Marshal
class Obj:
    def __init__(self, cls: str, **ivars) -> None:
        self.cls = cls
        self.ivars = ivars


class UserDump:
    def __init__(self, cls: str, data: bytes) -> None:
        self.cls = cls
        self.data = data


class Writer:
    def __init__(self) -> None:
        self.out = bytearray(b"\x04\x08")
        self.syms: dict[str, int] = {}

    def long(self, n: int) -> None:
        if n == 0:
            self.out.append(0)
        elif 0 < n < 123:
            self.out.append(n + 5)
        elif -124 < n < 0:
            self.out.append((n - 5) & 0xFF)
        else:
            k = 1
            while k < 4 and not (-(1 << (8 * k)) <= n < (1 << (8 * k))):
                k += 1
            v = n if n > 0 else n + (1 << (8 * k))
            self.out.append(k if n > 0 else (-k) & 0xFF)
            self.out += v.to_bytes(k, "little")

    def symbol(self, s: str) -> None:
        if s in self.syms:
            self.out += b";"
            self.long(self.syms[s])
            return
        self.syms[s] = len(self.syms)
        b = s.encode()
        self.out += b":"
        self.long(len(b))
        self.out += b

    def write(self, v) -> None:
        if v is None:
            self.out += b"0"
        elif v is True:
            self.out += b"T"
        elif v is False:
            self.out += b"F"
        elif isinstance(v, int):
            self.out += b"i"
            self.long(v)
        elif isinstance(v, float):
            b = repr(v).encode()
            self.out += b"f"
            self.long(len(b))
            self.out += b
        elif isinstance(v, (str, bytes)):
            b = v.encode("utf-8") if isinstance(v, str) else v
            self.out += b'"'
            self.long(len(b))
            self.out += b
        elif isinstance(v, list):
            self.out += b"["
            self.long(len(v))
            for x in v:
                self.write(x)
        elif isinstance(v, dict):
            self.out += b"{"
            self.long(len(v))
            for k, x in v.items():
                self.write(k)
                self.write(x)
        elif isinstance(v, UserDump):
            self.out += b"u"
            self.symbol(v.cls)
            self.long(len(v.data))
            self.out += v.data
        elif isinstance(v, Obj):
            self.out += b"o"
            self.symbol(v.cls)
            self.long(len(v.ivars))
            for k, x in v.ivars.items():
                self.symbol("@" + k)
                self.write(x)
        else:
            raise TypeError(type(v))


def dumps(v) -> bytes:
    w = Writer()
    w.write(v)
    return bytes(w.out)


# ------------------------------------------------------------ MV → XP
def audio(a: dict | None) -> Obj:
    a = a or {}
    return Obj("RPG::AudioFile", name=a.get("name", ""), volume=a.get("volume", 100), pitch=a.get("pitch", 100))


def commands(cmds: list[dict]) -> list[Obj]:
    out: list[Obj] = []
    i = 0
    while i < len(cmds):
        c = cmds[i]
        code, ind, p = c["code"], c["indent"], list(c["parameters"])
        i += 1
        if code == 101:  # en XP el primer renglón va en el 101 y no hay rostro ni nombre
            lines = []
            while i < len(cmds) and cmds[i]["code"] == 401:
                lines.append(cmds[i]["parameters"][0])
                i += 1
            name = p[4] if len(p) > 4 else ""
            if name == "Anciano":
                lines = ["Anciano:"] + lines  # nombre en la primera línea
            elif name:
                lines[0] = f"\\name[{name}]" + lines[0]  # script de mensajes
            out.append(Obj("RPG::EventCommand", code=101, indent=ind, parameters=[lines[0]]))
            for ln in lines[1:]:
                out.append(Obj("RPG::EventCommand", code=401, indent=ind, parameters=[ln]))
            continue
        if code == 102:
            cancel = {-2: 5, -1: 0}.get(p[1], p[1] + 1)
            p = [p[0], cancel]
        elif code == 301:
            p = p[1:]
        elif code in (357, 657):
            continue
        elif code in (241, 245, 249, 250):
            p = [audio(p[0])]
        out.append(Obj("RPG::EventCommand", code=code, indent=ind, parameters=p))
    return out


def page(pg: dict) -> Obj:
    c = pg["conditions"]
    cond = Obj("RPG::Event::Page::Condition",
               switch1_valid=c["switch1Valid"], switch2_valid=c["switch2Valid"],
               variable_valid=c["variableValid"], self_switch_valid=c["selfSwitchValid"],
               switch1_id=c["switch1Id"], switch2_id=c["switch2Id"], variable_id=c["variableId"],
               variable_value=c["variableValue"], self_switch_ch=c["selfSwitchCh"])
    img = pg.get("image") or {}
    char_name = XP_CHARS[img.get("characterIndex", 0)] if img.get("characterName") else ""
    tile_id = 384 + img["tileId"] if img.get("tileId") else 0
    return Obj("RPG::Event::Page", condition=cond,
               graphic=Obj("RPG::Event::Page::Graphic", tile_id=tile_id, character_name=char_name, character_hue=0,
                           direction=img.get("direction", 2), pattern=0, opacity=255, blend_type=0),
               move_type=0, move_speed=3, move_frequency=3, walk_anime=True, step_anime=False,
               direction_fix=False, through=False, always_on_top=False,
               trigger=pg["trigger"], list=commands(pg["list"]))


XP_CHARS = ["Leo", "Mara", "Anciano", "Lobo"]  # en XP cada personaje es una imagen


def table(xs: int, ys: int, zs: int, values: list[int]) -> UserDump:
    dim = 1 if ys == 1 and zs == 1 else 3
    return UserDump("Table", struct.pack("<5I", dim, xs, ys, zs, xs * ys * zs) + struct.pack(f"<{len(values)}h", *values))


def xp_data(display: str) -> UserDump:
    W, H = art.W, art.H
    vals = [0] * (W * H * 3)
    for z, layer in enumerate(art.map_layers(display)):
        for y in range(H):
            for x in range(W):
                if layer[y][x]:
                    vals[(z * H + y) * W + x] = 384 + art.ID[layer[y][x]]
    return table(W, H, 3, vals)


def tilesets() -> list:
    pri = [0] * (384 + len(art.TILES))
    for name in art.HIGH:
        pri[384 + art.ID[name]] = 1
    return [None, Obj("RPG::Tileset", id=1, name="Demo", tileset_name="Demo", autotile_names=[""] * 7,
                      panorama_name="", panorama_hue=0, fog_name="", fog_hue=0, fog_opacity=64, fog_blend_type=0,
                      fog_zoom=200, fog_sx=0, fog_sy=0, battleback_name="", priorities=table(len(pri), 1, 1, pri),
                      passages=table(len(pri), 1, 1, [0] * len(pri)), terrain_tags=table(len(pri), 1, 1, [0] * len(pri)))]


def game_map(m: dict) -> Obj:
    events = {}
    for ev in m["events"]:
        if ev:
            events[ev["id"]] = Obj("RPG::Event", id=ev["id"], name=ev["name"], x=ev["x"], y=ev["y"],
                                   pages=[page(pg) for pg in ev["pages"]])
    return Obj("RPG::Map", tileset_id=1, width=art.W, height=art.H, autoplay_bgm=m["autoplayBgm"],
               bgm=audio(m["bgm"]), autoplay_bgs=False, bgs=audio(None), encounter_list=[], encounter_step=30,
               data=xp_data(m["displayName"]), events=events)


def data_files() -> dict[str, bytes]:
    sysj = mv.system()
    system = Obj("RPG::System", magic_number=1, party_members=sysj["partyMembers"],
                 elements=[None], switches=[None] + sysj["switches"][1:],
                 variables=[None] + sysj["variables"][1:], windowskin_name="001-Blue01",
                 title_name="", gameover_name="", battle_transition="", title_bgm=audio(sysj["titleBgm"]),
                 start_map_id=sysj["startMapId"], start_x=sysj["startX"], start_y=sysj["startY"],
                 words=Obj("RPG::System::Words", gold=sysj["currencyUnit"], hp="HP", sp="SP"),
                 test_battlers=[], test_troop_id=1, battleback_name="", battler_name="", battler_hue=0,
                 edit_map_id=1)
    infos = {mi["id"]: Obj("RPG::MapInfo", name=mi["name"], parent_id=mi["parentId"], order=mi["order"],
                           expanded=True, scroll_x=0, scroll_y=0)
             for mi in mv.map_infos() if mi}
    actors = [None] + [Obj("RPG::Actor", id=a["id"], name=a["name"], class_id=1, initial_level=1,
                           final_level=99, character_name=XP_CHARS[a["characterIndex"]], character_hue=0,
                           battler_name="", battler_hue=0)
                       for a in mv.actors() if a]
    items = [None] + [Obj("RPG::Item", id=it["id"], name=it["name"], icon_name="", description=it["description"],
                          price=it["price"], consumable=True) for it in mv.items() if it]
    commons = [None] + [Obj("RPG::CommonEvent", id=c["id"], name=c["name"], trigger=c["trigger"],
                            switch_id=c["switchId"], list=commands(c["list"]))
                        for c in mv.common_events() if c]
    troops = [None] + [Obj("RPG::Troop", id=t["id"], name=t["name"], members=[],
                           pages=[Obj("RPG::Troop::Page", condition=Obj("RPG::Troop::Page::Condition",
                                                                        turn_valid=True, turn_a=0, turn_b=0),
                                      span=0, list=commands(pg["list"])) for pg in t["pages"]])
                       for t in mv.troops() if t]
    scripts = [[1, "Main", zlib.compress(b"begin\n  $scene = Scene_Title.new\nend\n")],
               [2, "Mensajes con nombre", zlib.compress(b"# \\name[...]\n")]]
    files = {
        "Data/System.rxdata": system, "Data/MapInfos.rxdata": infos,
        "Data/Map001.rxdata": game_map(mv.map_pueblo()), "Data/Map002.rxdata": game_map(mv.map_bosque()),
        "Data/CommonEvents.rxdata": commons, "Data/Troops.rxdata": troops, "Data/Actors.rxdata": actors,
        "Data/Items.rxdata": items, "Data/Weapons.rxdata": [None], "Data/Armors.rxdata": [None],
        "Data/Scripts.rxdata": scripts, "Data/Tilesets.rxdata": tilesets(),
    }
    return {k: dumps(v) for k, v in files.items()}


def graphics() -> dict[str, bytes]:
    return {
        "Graphics/Pictures/Pueblo.png": (mv.IMAGES / "bg parque.png").read_bytes(),
        "Graphics/Pictures/Bosque.png": (mv.IMAGES / "bg atardecer.png").read_bytes(),
        "Graphics/Tilesets/Demo.png": art.tileset().png(),
        **{f"Graphics/Characters/{n}.png": art.character(n).png() for n in XP_CHARS},
    }


def common(out: Path) -> None:
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    (out / "Game.ini").write_text("[Game]\r\nLibrary=RGSS104E.dll\r\nScripts=Data\\Scripts.rxdata\r\n"
                                  "Title=Demo del Bosque XP\r\nRTP1=Standard\r\n", encoding="utf-8")
    beep = HERE / "demo" / "game" / "audio" / "beep.wav"
    for rel in ("Audio/BGM/Pueblo.wav", "Audio/SE/Chest.wav"):
        (out / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(beep, out / rel)


def main() -> None:
    data = data_files()
    common(OUT)
    for rel, b in {**data, **graphics()}.items():
        (OUT / rel).parent.mkdir(parents=True, exist_ok=True)
        (OUT / rel).write_bytes(b)
    common(OUT_PACKED)
    (OUT_PACKED / "Game.rgssad").write_bytes(encrypt_archive_v1({**data, **graphics()}))
    print(f"Listo: {OUT} y {OUT_PACKED}")


if __name__ == "__main__":
    main()
