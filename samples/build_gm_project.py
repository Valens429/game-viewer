"""Genera samples/gm_demo_src/: el mismo juego que samples/gm_demo/ pero como proyecto fuente de GameMaker
(un `.yyp` con un `.yy` por recurso, en el formato de GameMaker 2024: claves `%Name`, comas finales).

Sirve para comprobar que leer el proyecto y leer el `data.win` compilado dan lo mismo (ver los tests).

    python samples/build_gm_project.py
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "core"))

import build_gm_demo as demo  # noqa: E402
import gm_demo_code  # noqa: E402
import pixelart as art  # noqa: E402
from rmview.gmwin import encode_png  # noqa: E402

OUT = HERE / "gm_demo_src"
NAME = "Aventura"
EMPTY = -2147483648  # tile vacío, como lo guarda el editor


def yy(value, indent: int = 0) -> str:
    """JSON como lo escribe el IDE: una clave por línea arriba, objetos internos en una línea, comas al final."""
    pad = "  " * indent
    if isinstance(value, dict) and indent == 0:
        body = "".join(f'{pad}  "{k}":{yy(v, indent + 1)},\n' for k, v in value.items())
        return "{\n" + body + "}"
    if isinstance(value, dict):
        return "{" + "".join(f'"{k}":{yy(v, indent + 1)},' for k, v in value.items()) + "}"
    if isinstance(value, list):
        if not value:
            return "[]"
        return "[\n" + "".join(f"{pad}  {yy(v, indent + 1)},\n" for v in value) + pad + "]"
    return json.dumps(value)


def ref(kind: str, name: str) -> dict:
    return {"name": name, "path": f"{kind}/{name}/{name}.yy"}


def png(img: art.Img) -> bytes:
    return encode_png(img.w, img.h, bytes(img.px))


def build() -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    resources: list[dict] = []

    def put(kind: str, name: str, data: dict) -> None:
        files[f"{kind}/{name}/{name}.yy"] = yy(data).encode()
        resources.append({"id": ref(kind, name)})

    # --- sprites (el cofre entero, sin recortar: el recorte lo hace GameMaker al compilar)
    leo, mara = art.character("Leo"), art.character("Mara")
    sprites = {
        "spr_leo_abajo": ([demo.crop(leo, c * 32, 0, 32, 48) for c in range(4)], (16, 47)),
        "spr_mara": ([demo.crop(mara, 0, 0, 32, 48)], (16, 47)),
        "spr_cofre": ([demo.chest(False), demo.chest(True)], (0, 0)),
        "spr_tiles": ([art.tileset()], (0, 0)),
    }
    for name, (frames, (ox, oy)) in sprites.items():
        ids = [f"{name}-{i:04d}-0000-0000-000000000000" for i in range(len(frames))]
        for fid, im in zip(ids, frames):
            files[f"sprites/{name}/{fid}.png"] = png(im)
            files[f"sprites/{name}/layers/{fid}/{name}-layer.png"] = png(im)
        put("sprites", name, {
            "$GMSprite": "v2", "%Name": name, "bboxMode": 0, "collisionKind": 1,
            "frames": [{"$GMSpriteFrame": "v1", "%Name": fid, "name": fid, "resourceType": "GMSpriteFrame",
                        "resourceVersion": "2.0"} for fid in ids],
            "height": frames[0].h, "width": frames[0].w, "name": name, "origin": 9,
            "resourceType": "GMSprite", "resourceVersion": "2.0",
            "sequence": {"$GMSequence": "v1", "%Name": name, "length": float(len(frames)), "name": name,
                         "playback": 1, "playbackSpeed": 8.0, "playbackSpeedType": 0,
                         "xorigin": ox, "yorigin": oy},
        })

    # --- tileset, fuente, sonidos, scripts
    put("tilesets", "ts_campo", {
        "$GMTileSet": "v1", "%Name": "ts_campo", "name": "ts_campo", "out_columns": 8, "out_tilehborder": 2,
        "out_tilevborder": 2, "resourceType": "GMTileSet", "resourceVersion": "2.0",
        "spriteId": ref("sprites", "spr_tiles"), "tileHeight": 32, "tilehsep": 0, "tilevsep": 0, "tileWidth": 32,
        "tilexoff": 0, "tileyoff": 0, "tile_count": 32,
    })
    files["fonts/fnt_pixel/fnt_pixel.png"] = png(demo.font_sheet())
    put("fonts", "fnt_pixel", {"$GMFont": "", "%Name": "fnt_pixel", "fontName": "Pixel 8", "name": "fnt_pixel",
                               "resourceType": "GMFont", "resourceVersion": "2.0", "size": 8.0})
    for name, src, group, compression in (("snd_cofre", demo.WAV_A, "audiogroup_default", 0),
                                          ("mus_pueblo", demo.WAV_B, "audiogroup_musica", 0),
                                          ("mus_bosque", demo.WAV_B, "audiogroup_default", 1)):
        files[f"sounds/{name}/{name}.wav"] = src.read_bytes()
        put("sounds", name, {"$GMSound": "v2", "%Name": name, "audioGroupId": {"name": group,
                                                                              "path": f"audiogroups/{group}"},
                             "compression": compression, "name": name, "resourceType": "GMSound",
                             "resourceVersion": "2.0", "soundFile": f"{name}.wav", "volume": 0.8})
    files["scripts/scr_dialogo/scr_dialogo.gml"] = gm_demo_code.SCRIPTS["scr_dialogo"].encode()
    put("scripts", "scr_dialogo", {"$GMScript": "v1", "%Name": "scr_dialogo", "isCompatibility": False,
                                   "isDnD": False, "name": "scr_dialogo", "resourceType": "GMScript",
                                   "resourceVersion": "2.0"})

    # --- objetos, con algunos eventos
    objects = {"obj_jugador": ("spr_leo_abajo", True, [(0, 0), (3, 0)]),
               "obj_mara": ("spr_mara", True, [(0, 0)]),
               "obj_cofre": ("spr_cofre", True, [(4, 0)]),
               "obj_control": (None, True, [(0, 0), (8, 64)]),
               "obj_pared": ("spr_cofre", False, [])}
    for name, (spr, visible, events) in objects.items():
        evs = []
        for et, num in events:
            coll = ref("objects", "obj_jugador") if et == 4 else None
            evs.append({"$GMEvent": "v1", "%Name": "", "collisionObjectId": coll, "eventNum": num, "eventType": et,
                        "isDnD": False, "name": "", "resourceType": "GMEvent", "resourceVersion": "2.0"})
            prefix = {0: "Create", 3: "Step", 4: "Collision", 8: "Draw"}[et]
            fname = f"{prefix}_obj_jugador.gml" if et == 4 else f"{prefix}_{num}.gml"
            files[f"objects/{name}/{fname}"] = gm_demo_code.EVENTS[(name, fname[:-4])].encode()
        put("objects", name, {"$GMObject": "", "%Name": name, "eventList": evs, "name": name,
                              "parentObjectId": None, "persistent": name == "obj_control",
                              "resourceType": "GMObject", "resourceVersion": "2.0",
                              "spriteId": ref("sprites", spr) if spr else None, "visible": visible})

    # --- rooms: las mismas capas, tiles e instancias que el data.win
    for name, caption, rw, rh in (("rm_bosque", "Bosque", 640, 480), ("rm_pueblo", "Pueblo", 640, 480),
                                  ("rm_final", "", 320, 240)):
        rm = room(name, rw, rh, demo.ROOMS[name])
        if name in gm_demo_code.ROOMS:
            rm["creationCodeFile"] = f"rooms/{name}/RoomCreationCode.gml"
            files[f"rooms/{name}/RoomCreationCode.gml"] = gm_demo_code.ROOMS[name].encode()
        put("rooms", name, rm)

    yyp = {
        "$GMProject": "v1", "%Name": NAME,
        "AudioGroups": [{"$GMAudioGroup": "v1", "%Name": g, "name": g, "resourceType": "GMAudioGroup",
                         "resourceVersion": "2.0", "targets": -1} for g in ("audiogroup_default", "audiogroup_musica")],
        "Folders": [], "IncludedFiles": [], "isEcma": False, "MetaData": {"IDEVersion": "2024.14.2.212"},
        "name": NAME, "resources": resources,
        "RoomOrderNodes": [{"roomId": ref("rooms", r)} for r in ("rm_pueblo", "rm_bosque", "rm_final")],
        "resourceType": "GMProject", "resourceVersion": "2.0",
    }
    files[f"{NAME}.yyp"] = yy(yyp).encode()
    files["options/windows/options_windows.yy"] = yy({
        "$GMWindowsOptions": "v1", "%Name": "Windows", "name": "Windows",
        "option_windows_display_name": "Aventura en el Bosque", "resourceType": "GMWindowsOptions",
        "resourceVersion": "2.0"}).encode()
    return files


def rle(vals: list[int]) -> list[int]:
    """Compresión de tiles del editor: −n = n veces el siguiente valor, +n = n valores sueltos."""
    out: list[int] = []
    i = 0
    while i < len(vals):
        j = i
        while j < len(vals) and vals[j] == vals[i]:
            j += 1
        if j - i >= 2:
            out += [-(j - i), vals[i]]
            i = j
            continue
        k = i
        while k < len(vals) and not (k + 1 < len(vals) and vals[k] == vals[k + 1]):
            k += 1
        out += [k - i] + vals[i:k]
        i = k
    return out


def room(name: str, rw: int, rh: int, spec: dict) -> dict:
    def layer(kind: str, lname: str, depth: int, **extra) -> dict:
        return {f"$GMR{kind}Layer": "", "%Name": lname, "depth": depth, "effectEnabled": True, "effectType": None,
                "layers": [], "name": lname, "properties": [], "resourceType": f"GMR{kind}Layer",
                "resourceVersion": "2.0", "visible": True, **extra}

    objects = ["obj_jugador", "obj_mara", "obj_cofre", "obj_control", "obj_pared"]
    insts = [{"$GMRInstance": "v4", "%Name": f"inst_{iid}", "colour": 4294967295, "hasCreationCode": False,
              "imageIndex": frame, "imageSpeed": 1.0, "name": f"inst_{iid}", "objectId": ref("objects", obj),
              "resourceType": "GMRInstance", "resourceVersion": "2.0", "rotation": rot, "scaleX": sx, "scaleY": sy,
              "x": float(x), "y": float(y)}
             for iid, obj, x, y, sx, sy, rot, frame in spec["instances"] if obj in objects]
    bg_sprite = spec.get("background_sprite")
    fondo = layer("Background", "Fondo", 1000,
                  colour=4294967295 if bg_sprite is not None else (spec["color"] or 0xFF000000),
                  htiled=True, vtiled=True, stretch=False, animationFPS=15.0, hspeed=0.0, vspeed=0.0, x=0, y=0,
                  spriteId=ref("sprites", ["spr_leo_abajo", "spr_mara", "spr_cofre"][bg_sprite])
                  if bg_sprite is not None else None)
    layers = [fondo]
    if spec["map"]:
        for i, vals in enumerate(demo.tile_layers(spec["map"])):
            vals = [v if v else EMPTY for v in vals]
            tiles = ({"SerialiseHeight": art.H, "SerialiseWidth": art.W, "TileCompressedData": rle(vals),
                      "TileDataFormat": 1} if spec["compressed"] else
                     {"SerialiseHeight": art.H, "SerialiseWidth": art.W, "TileSerialiseData": vals})
            layers.append(layer("Tile", ("Suelo", "Objetos", "Encima")[i], 500 - 100 * i if i < 2 else -100,
                                tiles=tiles, tilesetId=ref("tilesets", "ts_campo"), x=0, y=0))
    deco = [{"$GMRSpriteGraphic": "v1", "%Name": f"graphic_{i}", "animationSpeed": 1.0, "colour": 4294967295,
             "headPosition": float(frame), "name": f"graphic_{i}", "resourceType": "GMRSpriteGraphic",
             "resourceVersion": "2.0", "rotation": 0.0, "scaleX": sx, "scaleY": sy, "spriteId": ref("sprites", spr),
             "x": float(x), "y": float(y)} for i, (spr, x, y, sx, sy, frame) in enumerate(spec["deco"])]
    layers.append(layer("Asset", "Deco", 250, assets=deco))
    layers.append(layer("Instance", "Instancias", 0, instances=insts))
    view = spec["view"]
    views = []
    for i in range(8):
        x, y, vw, vh = view if view and i == 0 else (0, 0, rw, rh)
        views.append({"hborder": 32, "hport": vh * 2 if view and i == 0 else rh, "hspeed": -1, "hview": vh,
                      "inherit": False, "objectId": None, "vborder": 32, "visible": bool(view and i == 0),
                      "vspeed": -1, "wport": vw * 2 if view and i == 0 else rw, "wview": vw, "xport": 0, "xview": x,
                      "yport": 0, "yview": y})
    return {
        "$GMRoom": "v1", "%Name": name, "creationCodeFile": "", "inheritLayers": False,
        "instanceCreationOrder": [{"name": i["name"], "path": f"rooms/{name}/{name}.yy"} for i in insts],
        "isDnd": False, "layers": sorted(layers, key=lambda lay: lay["depth"]), "name": name, "parentRoom": None,
        "resourceType": "GMRoom", "resourceVersion": "2.0",
        "roomSettings": {"Height": rh, "inheritRoomSettings": False, "persistent": False, "Width": rw},
        "sequenceId": None, "views": views,
        "viewSettings": {"clearDisplayBuffer": True, "clearViewBackground": False, "enableViews": bool(view),
                         "inheritViewSettings": False},
        "volume": 1.0,
    }


def main() -> None:
    if OUT.exists():
        shutil.rmtree(OUT)
    for rel, data in build().items():
        p = OUT / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    print(f"Listo: {OUT}")


if __name__ == "__main__":
    main()
