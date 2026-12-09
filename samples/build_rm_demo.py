"""Genera samples/rm_demo/: un juego mínimo de RPG Maker MZ para los tests.

Tiene un caso de cada cosa que lee el analizador: mapas con eventos de varias
páginas (condiciones de interruptores, interruptores locales, ítems), mensajes
con nombre y rostro, opciones con cancelar, condicionales, bucles con salida,
etiquetas, cambios de mapa, eventos comunes, una batalla con ramas,
Game Over / volver al título, script y comandos de plugin, y una imagen cifrada.

    python samples/build_rm_demo.py
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pixelart as art

HERE = Path(__file__).resolve().parent
OUT = HERE / "rm_demo"
IMAGES = HERE / "demo" / "game" / "images"
KEY = "d41d8cd98f00b204e9800998ecf8427e"
HEADER = bytes.fromhex("5250474d560000000003010000000000")


# --------------------------------------------------------------- comandos
class Cmds:
    """Arma una lista de comandos de evento con la sangría que usa RPG Maker."""

    def __init__(self) -> None:
        self.out: list[dict] = []
        self.ind = 0

    def c(self, code: int, *params) -> "Cmds":
        self.out.append({"code": code, "indent": self.ind, "parameters": list(params)})
        return self

    def text(self, lines: list[str], face: str = "", idx: int = 0, name: str = "") -> "Cmds":
        self.c(101, face, idx, 0, 2, name)
        for ln in lines:
            self.c(401, ln)
        return self

    def end_block(self) -> None:
        self.c(0)
        self.ind -= 1

    def choices(self, options: list[str], cancel: int, branches: list) -> "Cmds":
        """branches: una función por opción (y una más si cancel == -2, para "cancelar")."""
        self.c(102, options, cancel, 0, 2, 0)
        for i, fn in enumerate(branches):
            if i < len(options):
                self.c(402, i, options[i])
            else:
                self.c(403, 6, None)
            self.ind += 1
            fn(self)
            self.end_block()
        self.c(404)
        return self

    def cond(self, params: list, then, otherwise=None) -> "Cmds":
        self.c(111, *params)
        self.ind += 1
        then(self)
        self.end_block()
        if otherwise:
            self.c(411)
            self.ind += 1
            otherwise(self)
            self.end_block()
        self.c(412)
        return self

    def loop(self, body) -> "Cmds":
        self.c(112)
        self.ind += 1
        body(self)
        self.end_block()
        self.c(413)
        return self

    def battle(self, troop: int, win, lose) -> "Cmds":
        self.c(301, 0, troop, False, True)
        self.c(601)
        self.ind += 1
        win(self)
        self.end_block()
        self.c(603)
        self.ind += 1
        lose(self)
        self.end_block()
        self.c(604)
        return self

    def done(self) -> list[dict]:
        return self.out + [{"code": 0, "indent": 0, "parameters": []}]


def cond_none(**kw) -> dict:
    c = {
        "actorId": 1, "actorValid": False, "itemId": 1, "itemValid": False,
        "selfSwitchCh": "A", "selfSwitchValid": False,
        "switch1Id": 1, "switch1Valid": False, "switch2Id": 1, "switch2Valid": False,
        "variableId": 1, "variableValid": False, "variableValue": 0,
    }
    c.update(kw)
    return c


def page(cmds: list[dict], trigger: int = 0, image: dict | None = None, **conds) -> dict:
    return {
        "conditions": cond_none(**conds),
        "directionFix": False,
        "image": image or {"characterIndex": 0, "characterName": "", "direction": 2, "pattern": 1, "tileId": 0},
        "list": cmds, "moveFrequency": 3,
        "moveRoute": {"list": [{"code": 0, "parameters": []}], "repeat": True, "skippable": False, "wait": False},
        "moveSpeed": 3, "moveType": 0, "priorityType": 1, "stepAnime": False, "through": False,
        "trigger": trigger, "walkAnime": True,
    }


def event(eid: int, name: str, x: int, y: int, pages: list[dict]) -> dict:
    return {"id": eid, "name": name, "note": "", "pages": pages, "x": x, "y": y}


def mv_tile(name: str | None, ground: bool) -> int:
    """Tiles del dibujo → ids de MV: el suelo sale de A5 (1536+), los objetos de B (0-255)."""
    if not name:
        return 0
    return 1536 + art.ID[name] if ground else art.ID[name]


def mv_data(display: str) -> list[int]:
    z0, z1, z2 = art.map_layers(display)
    W, H = art.W, art.H
    data = [0] * (W * H * 6)
    for y in range(H):
        for x in range(W):
            data[(0 * H + y) * W + x] = mv_tile(z0[y][x], True)
            data[(2 * H + y) * W + x] = mv_tile(z1[y][x], False)
            data[(3 * H + y) * W + x] = mv_tile(z2[y][x], False)
    return data


def char(index: int, direction: int = 2) -> dict:
    return {"characterIndex": index, "characterName": "Actor1", "direction": direction, "pattern": 1, "tileId": 0}


def tile(name: str) -> dict:
    return {"characterIndex": 0, "characterName": "", "direction": 2, "pattern": 0, "tileId": art.ID[name]}


def tilesets() -> list:
    flags = [0] * 8192
    for name in art.HIGH:
        flags[art.ID[name]] |= 0x10  # se dibuja encima de los personajes
    return [None, {"id": 1, "name": "Demo", "mode": 1, "note": "", "flags": flags,
                   "tilesetNames": ["", "", "", "", "Demo_A5", "Demo_B", "", "", ""]}]


def game_map(display: str, bgm: str, events: list[dict]) -> dict:
    return {
        "autoplayBgm": bool(bgm), "autoplayBgs": False, "battleback1Name": "", "battleback2Name": "",
        "bgm": {"name": bgm, "pan": 0, "pitch": 100, "volume": 90},
        "bgs": {"name": "", "pan": 0, "pitch": 100, "volume": 90},
        "disableDashing": False, "displayName": display, "encounterList": [], "encounterStep": 30,
        "height": art.H, "note": "", "parallaxLoopX": False, "parallaxLoopY": False, "parallaxName": "",
        "parallaxShow": True, "parallaxSx": 0, "parallaxSy": 0, "scrollType": 0, "specifyBattleback": False,
        "tilesetId": 1, "width": art.W, "data": mv_data(display),
        "events": [None] + events,
    }


# ------------------------------------------------------------------ mapas
def map_pueblo() -> dict:
    intro = (Cmds()
             .c(241, {"name": "Pueblo", "volume": 90, "pitch": 100, "pan": 0})
             .c(231, 1, "Pueblo", 0, 0, 0, 0, 100, 100, 255, 0)
             .text(["¡Qué lindo día para salir!"], "Actor1", 0)
             .text(["(Debería hablar con Mara antes de ir al bosque.)"])
             .c(235, 1)
             .c(121, 4, 4, 0)
             .c(123, "A", 0)
             .done())

    def mara_si(c: Cmds) -> None:
        c.c(122, 1, 1, 1, 0, 2)  # Amistad += 2
        c.c(121, 3, 3, 0)  # Mara se unió = ON
        c.c(129, 2, 0, 0)  # Mara entra al grupo
        c.text(["¡Genial! Vamos juntos."], "Actor1", 1, "Mara")

    def mara_no(c: Cmds) -> None:
        c.c(122, 1, 1, 2, 0, 1)  # Amistad -= 1
        c.text(["Bueno... otra vez será."], "Actor1", 1, "Mara")

    def mara_cancel(c: Cmds) -> None:
        c.text(["¿Eh? ¿No vas a contestar?"], "Actor1", 1, "Mara")

    mara1 = (Cmds()
             .text(["Hola, \\N[1]. ¿Venís conmigo al bosque?"], "Actor1", 1, "Mara")
             .choices(["Sí, vamos", "Ahora no"], -2, [mara_si, mara_no, mara_cancel])
             .done())
    mara2 = Cmds().text(["¡Vamos al bosque! Te sigo."], "Actor1", 1, "Mara").done()

    cofre1 = (Cmds()
              .text(["Hay un cofre viejo."])
              .c(126, 2, 0, 0, 1)  # + Llave vieja
              .c(125, 0, 0, 50)  # + 50 de oro
              .c(250, {"name": "Chest", "volume": 90, "pitch": 100, "pan": 0})
              .text(["¡Encontraste una \\C[2]Llave vieja\\C[0] y 50 monedas!"])
              .c(123, "A", 0)
              .done())
    cofre2 = Cmds().text(["El cofre está vacío."]).done()

    salida = (Cmds()
              .cond([0, 3, 0],
                    lambda c: c.c(201, 0, 2, 3, 6, 2, 0).text(["El bosque está oscuro."], "Actor1", 0),
                    lambda c: c.text(["No quiero ir solo..."], "Actor1", 0))
              .done())

    def anciano_loop(c: Cmds) -> None:
        c.text(["¿Querés que te cuente otra vez?"], "Actor1", 2, "Anciano")
        c.choices(["Contame", "Chau"], 1, [
            lambda d: d.c(117, 1),
            lambda d: d.c(113),
        ])

    anciano = (Cmds()
               .text(["Monedas tiradas al pozo: \\V[2]."], "Actor1", 2, "Anciano")
               .cond([1, 1, 0, 2, 1],  # Amistad >= 2
                     lambda c: c.text(["Veo que Mara confía en vos."], "Actor1", 2, "Anciano"))
               .loop(anciano_loop)
               .c(118, "fin")
               .text(["Cuidate en el bosque."], "Actor1", 2, "Anciano")
               .done())

    pozo = (Cmds()
            .text(["Un pozo de los deseos."])
            .choices(["Tirar una moneda", "Irse"], 1, [
                lambda c: c.cond([7, 1, 0],  # oro >= 1
                                 lambda d: d.c(125, 1, 0, 1).c(122, 2, 2, 1, 0, 1).c(119, "deseo"),
                                 lambda d: d.text(["No tenés monedas."])),
                lambda c: c.c(115),  # salir del evento
            ])
            .c(118, "deseo")
            .text(["Pediste un deseo."])
            .done())

    return game_map("Pueblo", "Pueblo", [
        event(1, "Intro", 8, 6, [page(intro, trigger=3), page(Cmds().done(), selfSwitchValid=True)]),
        event(2, "Mara", 5, 5, [page(mara1, image=char(1)), page(mara2, image=char(1, 6), switch1Valid=True, switch1Id=3)]),
        event(3, "Cofre", 10, 4, [page(cofre1, image=tile("cofre")), page(cofre2, image=tile("cofre_abierto"), selfSwitchValid=True)]),
        event(4, "Salida al bosque", 16, 6, [page(salida, trigger=1)]),
        event(5, "Anciano", 3, 8, [page(anciano, image=char(2))]),
        event(6, "Pozo", 12, 9, [page(pozo, image=tile("pozo"))]),
        event(7, "Decoración", 1, 1, [page(Cmds().done())]),
    ])


def map_bosque() -> dict:
    lobo = (Cmds()
            .text(["¡Un lobo te corta el paso!"])
            .battle(1,
                    lambda c: c.text(["El lobo huye."]).c(123, "A", 0),
                    lambda c: c.text(["Todo se vuelve negro..."]).c(353))
            .done())

    def con_llave(c: Cmds) -> None:
        c.c(121, 2, 2, 0)  # Puerta abierta
        c.c(231, 2, "Bosque", 0, 0, 0, 0, 100, 100, 255, 0)
        c.text(["La llave gira. La puerta se abre."])
        c.cond([1, 1, 0, 3, 1],  # Amistad >= 3
               lambda d: d.text(["Lo logramos juntos, \\N[1]."], "Actor1", 1, "Mara")
                          .text(["FIN — Final feliz"]).c(354),
               lambda d: d.text(["Entrás solo a la oscuridad."]).text(["FIN — Final solitario"]).c(354))

    puerta = (Cmds()
              .cond([8, 2], con_llave, lambda c: c.text(["La puerta está cerrada con llave."]))
              .done())

    volver = Cmds().c(201, 0, 1, 15, 6, 4, 0).done()
    return game_map("Bosque", "", [
        event(1, "Lobo", 6, 6, [page(lobo, trigger=1, image=char(3, 4)), page(Cmds().done(), selfSwitchValid=True)]),
        event(2, "Puerta antigua", 8, 1, [page(puerta, image=tile("portal")),
                                          page(Cmds().text(["La puerta ya está abierta."]).done(), image=tile("portal_abierto"),
                                               switch1Valid=True, switch1Id=2)]),
        event(3, "Volver al pueblo", 2, 6, [page(volver, trigger=1)]),
    ])


def common_events() -> list:
    consejo = Cmds().text(["La llave está en el cofre, al norte del pueblo."], "Actor1", 2, "Anciano").done()
    lluvia = Cmds().c(236, "rain", 5, 60, False).done()
    script = (Cmds()
              .c(355, "$gameVariables.setValue(2, 0);")
              .c(655, "console.log('reinicio');")
              .c(357, "TextPlugin", "show", "Mostrar", {"text": "hola"})
              .c(108, "Este evento lo usa un plugin.")
              .done())
    return [None,
            {"id": 1, "list": consejo, "name": "Consejo del anciano", "switchId": 1, "trigger": 0},
            {"id": 2, "list": lluvia, "name": "Lluvia", "switchId": 4, "trigger": 2},
            {"id": 3, "list": script, "name": "Código raro", "switchId": 1, "trigger": 0}]


def troops() -> list:
    grito = Cmds().text(["¡El lobo aúlla!"]).done()
    return [None, {
        "id": 1, "name": "Lobo", "members": [{"enemyId": 1, "x": 400, "y": 300, "hidden": False}],
        "pages": [{"conditions": {"turnEnding": False, "turnValid": True, "enemyValid": False, "actorValid": False,
                                  "switchValid": False, "turnA": 0, "turnB": 0, "enemyIndex": 0, "enemyHp": 50,
                                  "actorId": 1, "actorHp": 50, "switchId": 1},
                   "list": grito, "span": 0}],
    }]


def system() -> dict:
    switches = ["", "", "Puerta abierta", "Mara se unió", "Intro vista"]
    variables = ["", "Amistad Mara", "Monedas tiradas"]
    return {
        "gameTitle": "Demo del Bosque", "locale": "es_ES", "versionId": 12345678,
        "startMapId": 1, "startX": 8, "startY": 7, "partyMembers": [1],
        "switches": switches, "variables": variables,
        "currencyUnit": "G", "hasEncryptedImages": True, "hasEncryptedAudio": False, "encryptionKey": KEY,
        "advanced": {"gameId": 1, "screenWidth": 816, "screenHeight": 624, "uiAreaWidth": 816,
                     "uiAreaHeight": 624, "numberFontFilename": "", "fallbackFonts": "", "fontSize": 26,
                     "mainFontFilename": "", "windowOpacity": 192},
        "titleBgm": {"name": "Pueblo", "pan": 0, "pitch": 100, "volume": 90},
        "title1Name": "", "title2Name": "",
    }


def actors() -> list:
    def actor(aid, name, face, idx):
        return {"id": aid, "name": name, "nickname": "", "profile": "", "faceName": face, "faceIndex": idx,
                "characterName": face, "characterIndex": idx, "classId": 1, "initialLevel": 1, "maxLevel": 99,
                "equips": [0, 0, 0, 0, 0], "note": "", "traits": [], "battlerName": ""}
    return [None, actor(1, "Leo", "Actor1", 0), actor(2, "Mara", "Actor1", 1)]


def items() -> list:
    def item(iid, name, desc):
        return {"id": iid, "name": name, "description": desc, "iconIndex": 0, "price": 10, "consumable": True,
                "itypeId": 1 if iid != 2 else 2, "note": ""}
    return [None, item(1, "Poción", "Cura 50 PV."), item(2, "Llave vieja", "Abre una puerta del bosque.")]


def map_infos() -> list:
    return [None,
            {"id": 1, "expanded": True, "name": "Pueblo", "order": 1, "parentId": 0, "scrollX": 0, "scrollY": 0},
            {"id": 2, "expanded": True, "name": "Bosque", "order": 2, "parentId": 1, "scrollX": 0, "scrollY": 0}]


def encrypt(data: bytes) -> bytes:
    key = bytes.fromhex(KEY)
    head = bytes(b ^ k for b, k in zip(data[:16], key))
    return HEADER + head + data[16:]


def main() -> None:
    if OUT.exists():
        shutil.rmtree(OUT)
    data = OUT / "data"
    data.mkdir(parents=True)
    files = {
        "System.json": system(), "MapInfos.json": map_infos(), "Map001.json": map_pueblo(),
        "Map002.json": map_bosque(), "CommonEvents.json": common_events(), "Troops.json": troops(),
        "Actors.json": actors(), "Items.json": items(), "Weapons.json": [None], "Armors.json": [None],
        "Enemies.json": [None, {"id": 1, "name": "Lobo", "battlerName": "Wolf"}],
        "Tilesets.json": tilesets(),
    }
    for name, content in files.items():
        (data / name).write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")
    for sub in ("img/pictures", "img/faces", "img/characters", "img/tilesets", "audio/bgm", "audio/se", "js"):
        (OUT / sub).mkdir(parents=True)
    shutil.copy(IMAGES / "bg parque.png", OUT / "img/pictures/Pueblo.png")
    (OUT / "img/pictures/Bosque.png_").write_bytes(encrypt((IMAGES / "bg atardecer.png").read_bytes()))
    # dibujos propios, agrandados a tiles de 48 px
    (OUT / "img/faces/Actor1.png").write_bytes(art.faces_sheet().scaled(1.5).png())
    (OUT / "img/characters/Actor1.png").write_bytes(art.characters_sheet().scaled(1.5).png())
    ts = art.tileset().scaled(1.5)
    a5, b = art.Img(384, 768), art.Img(768, 768)
    a5.blit(ts, 0, 0)
    b.blit(ts, 0, 0)
    (OUT / "img/tilesets/Demo_A5.png").write_bytes(a5.png())
    (OUT / "img/tilesets/Demo_B.png").write_bytes(b.png())
    beep = HERE / "demo" / "game" / "audio" / "beep.wav"
    shutil.copy(beep, OUT / "audio/bgm/Pueblo.wav")
    shutil.copy(beep, OUT / "audio/se/Chest.wav")
    (OUT / "js/plugins.js").write_text(
        "var $plugins = [\n{\"name\":\"TextPlugin\",\"status\":true,\"description\":\"\",\"parameters\":{}}\n];\n",
        encoding="utf-8")
    (OUT / "index.html").write_text("<!DOCTYPE html><title>Demo del Bosque</title>", encoding="utf-8")
    print(f"Listo: {OUT}")


if __name__ == "__main__":
    main()
