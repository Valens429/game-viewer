"""Textos de un juego RPG Maker MV/MZ, leídos directo de `data/*.json`.

El mismo recorrido sirve para extraer y para armar el parche: `text(valor, tipo, archivo, quién)` devuelve lo que
tiene que quedar en ese lugar (al extraer, el mismo valor).
"""

from __future__ import annotations

import copy
import json
import re
import textwrap
from typing import Callable, Iterator

from ..loader import GameSource
from .units import Catalog

Text = Callable[..., str]

# archivo → {campo: tipo}
_DATABASE = {
    "Actors": {"name": "nombre", "nickname": "nombre", "profile": "descripcion"},
    "Classes": {"name": "nombre"},
    "Skills": {"name": "nombre", "description": "descripcion", "message1": "interfaz", "message2": "interfaz"},
    "Items": {"name": "nombre", "description": "descripcion"},
    "Weapons": {"name": "nombre", "description": "descripcion"},
    "Armors": {"name": "nombre", "description": "descripcion"},
    "Enemies": {"name": "nombre"},
    "States": {"name": "nombre", "message1": "interfaz", "message2": "interfaz", "message3": "interfaz",
               "message4": "interfaz"},
}
_MAP_FILE = re.compile(r"^data/Map\d+\.json$", re.I)


def extract_rpgmaker(src: GameSource, files: list[str], cat: Catalog) -> None:
    def text(value, kind, rel, speaker=None):
        cat.add(value, kind, rel, speaker)
        return value

    for _ in walk(src, files, text, cat.warnings):
        pass


def walk(src: GameSource, files: list[str], text: Text, warnings: list[str]) -> Iterator[tuple[str, object, bool]]:
    """Recorre los textos. Devuelve (archivo, datos ya reemplazados, si cambió algo)."""
    lower = {f.lower(): f for f in files}
    if "data/system.json" not in lower:
        from . import Unsupported

        raise Unsupported("La traducción de RPG Maker solo admite MV y MZ (XP, VX y VX Ace todavía no)")

    names = [f for f in files if _MAP_FILE.match(f)]
    names.sort()
    for name in ("CommonEvents", "Troops", *_DATABASE, "System"):
        rel = lower.get(f"data/{name}.json".lower())
        if rel:
            names.append(rel)

    changed = False

    def put(value, kind, rel, speaker=None):
        nonlocal changed
        new = text(value, kind, rel, speaker)
        changed = changed or new != value
        return new

    for rel in names:
        try:
            data = json.loads(src.read_text(rel)[0])
        except (OSError, KeyError, ValueError, RecursionError) as exc:
            warnings.append(f"No se pudo leer {rel}: {exc}")
            continue
        changed = False
        name = rel.rsplit("/", 1)[-1][:-5]
        fields = next((v for k, v in _DATABASE.items() if k.lower() == name.lower()), None)
        if _MAP_FILE.match(rel):
            if isinstance(data, dict):
                _field(data, "displayName", "interfaz", rel, put)
                for ev in _dicts(data.get("events")):
                    for page in _dicts(ev.get("pages")):
                        _commands(page.get("list"), rel, put)
        elif name.lower() == "commonevents":
            for ev in _dicts(data):
                _commands(ev.get("list"), rel, put)
        elif name.lower() == "troops":
            for troop in _dicts(data):
                for page in _dicts(troop.get("pages")):
                    _commands(page.get("list"), rel, put)
        elif fields:
            for row in _dicts(data):
                for key, kind in fields.items():
                    _field(row, key, kind, rel, put)
        elif isinstance(data, dict):
            _system(data, rel, put)
        yield rel, data, changed


def _dicts(value) -> list[dict]:
    return [x for x in value if isinstance(x, dict)] if isinstance(value, list) else []


def _field(obj, key, kind: str, rel: str, put: Text) -> None:
    value = obj[key] if isinstance(obj, list) else obj.get(key)
    if isinstance(value, str):
        obj[key] = put(value, kind, rel)


def _items(obj, kind: str, rel: str, put: Text) -> None:
    if isinstance(obj, list):
        for i in range(len(obj)):
            _field(obj, i, kind, rel, put)


def _system(system: dict, rel: str, put: Text) -> None:
    _field(system, "gameTitle", "interfaz", rel, put)
    _field(system, "currencyUnit", "interfaz", rel, put)
    for key in ("elements", "skillTypes", "weaponTypes", "armorTypes", "equipTypes"):
        _items(system.get(key), "interfaz", rel, put)
    terms = system.get("terms") or {}
    for key in ("basic", "commands", "params"):
        _items(terms.get(key), "interfaz", rel, put)
    messages = terms.get("messages")
    if isinstance(messages, dict):
        for key in messages:
            _field(messages, key, "interfaz", rel, put)


def _commands(cmds, rel: str, put: Text) -> None:
    if not isinstance(cmds, list):
        return
    out: list = []
    header: dict | None = None  # el último "Mostrar texto" (101)
    speaker: str | None = None
    choices: dict[int, dict] = {}  # sangría → {opción original: nueva}, para los "Cuando [opción]" (402)
    i = 0
    while i < len(cmds):
        cmd = cmds[i]
        if not isinstance(cmd, dict):
            out.append(cmd)
            i += 1
            continue
        code, p = cmd.get("code"), cmd.get("parameters") or []
        if code in (401, 405):  # líneas seguidas de un mismo mensaje
            run = []
            while i < len(cmds) and isinstance(cmds[i], dict) and cmds[i].get("code") == code:
                run.append(cmds[i])
                i += 1
            lines = [str((c.get("parameters") or [""])[0]) for c in run]
            source = "\n".join(lines)
            new = put(source, "dialogo", rel, speaker)
            out += run if new == source else _message(run, lines, new, header if code == 401 else None)
            continue
        if code == 101:
            header, speaker = cmd, None
            if len(p) > 4 and isinstance(p[4], str) and p[4]:  # MZ
                speaker = p[4]
                p[4] = put(p[4], "nombre", rel)
        elif code == 105:
            header = speaker = None
        elif code == 102 and p and isinstance(p[0], list):
            old = list(p[0])
            _items(p[0], "opcion", rel, put)
            choices[cmd.get("indent", 0)] = {a: b for a, b in zip(old, p[0]) if isinstance(a, str)}
        elif code == 402 and len(p) > 1 and isinstance(p[1], str):
            p[1] = choices.get(cmd.get("indent", 0), {}).get(p[1], p[1])
        elif code in (320, 324, 325) and len(p) > 1:
            _field(p, 1, "descripcion" if code == 325 else "nombre", rel, put)
        out.append(cmd)
        i += 1
    cmds[:] = out


def _message(run: list, original: list[str], new: str, header: dict | None) -> list:
    """Los comandos de un mensaje traducido: corta las líneas largas y, si no entran en el cuadro (4 líneas),
    agrega otro cuadro igual."""
    face = bool(header and (header.get("parameters") or [""])[0])
    width = max(38 if face else 52, max(map(len, original)))
    lines: list[str] = []
    for line in new.split("\n"):
        lines += textwrap.wrap(line, width, break_long_words=False, break_on_hyphens=False) or [""]
    out: list = []
    for n, line in enumerate(lines):
        if header is not None and n and n % 4 == 0:
            out.append(copy.deepcopy(header))
        cmd = copy.deepcopy(run[0])
        cmd["parameters"] = [line]
        out.append(cmd)
    return out
