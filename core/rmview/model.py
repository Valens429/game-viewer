"""Modelo de sentencias.

Lo producen el conversor de eventos de RPG Maker (`rmdata.py`), el parser de `.rpy`
y el lector de `.rpyc`, así el análisis es uno solo.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Stmt:
    file: str
    line: int


@dataclass
class Label(Stmt):
    name: str
    params: str | None = None
    block: list[Stmt] = field(default_factory=list)
    title: str | None = None  # nombre para mostrar (mapa, evento, evento común…)
    kind: str | None = None  # RPG Maker: map | page | common | troop | loop | local


@dataclass
class Say(Stmt):
    who: str | None
    text: str
    who_literal: bool = False
    attributes: list[str] = field(default_factory=list)
    face: str | None = None  # RPG Maker: archivo del rostro ("img/faces/Actor1.png#2" = rostro 2 de la hoja)


@dataclass
class MenuChoice:
    line: int
    text: str
    condition: str | None = None
    args: str | None = None
    block: list[Stmt] = field(default_factory=list)
    # opciones de un menú "map": dónde está lo que se activa (room/mapa, objeto, instancias con su posición, tipo de
    # disparador). Lo usa la interfaz para dibujar la opción sobre el mapa en vez de una lista de botones.
    ref: dict | None = None


@dataclass
class Menu(Stmt):
    name: str | None = None
    captions: list[Say] = field(default_factory=list)
    choices: list[MenuChoice] = field(default_factory=list)
    set_var: str | None = None
    kind: str = "choice"  # choice | map (RPG Maker: qué evento del mapa activa el jugador)


@dataclass
class Jump(Stmt):
    target: str
    expression: bool = False


@dataclass
class Call(Stmt):
    target: str
    expression: bool = False
    args: str | None = None
    from_label: str | None = None


@dataclass
class CallScreen(Stmt):
    screen: str
    show_only: bool = False  # True para `show screen`


@dataclass
class Return(Stmt):
    expr: str | None = None


@dataclass
class IfEntry:
    line: int
    condition: str | None  # None = else
    block: list[Stmt] = field(default_factory=list)


@dataclass
class If(Stmt):
    entries: list[IfEntry] = field(default_factory=list)


@dataclass
class While(Stmt):
    condition: str
    block: list[Stmt] = field(default_factory=list)


@dataclass
class Python(Stmt):
    code: str
    mode: str = "line"  # line | block
    init: bool = False


@dataclass
class Define(Stmt):
    name: str
    expr: str
    op: str = "="


@dataclass
class Default(Stmt):
    name: str
    expr: str
    title: str | None = None  # nombre original (RPG Maker: "Interruptor 0003: Puerta abierta")


@dataclass
class ShowImage(Stmt):
    action: str  # scene | show | hide
    image: str
    at: str | None = None
    with_: str | None = None
    layer: str | None = None  # onlayer
    tag: str | None = None  # as
    zorder: str | None = None  # zorder (número o nombre de un define)


@dataclass
class With(Stmt):
    expr: str


@dataclass
class Audio(Stmt):
    action: str  # play | queue | stop | voice
    channel: str
    sound: str | None = None


@dataclass
class ImageDef(Stmt):
    name: str
    expr: str | None = None


@dataclass
class Init(Stmt):
    priority: int = 0
    block: list[Stmt] = field(default_factory=list)


@dataclass
class Screen(Stmt):
    name: str
    source: str = ""


@dataclass
class Other(Stmt):
    keyword: str
    text: str
