"""Modelo de sentencias Ren'Py.

Tanto el parser de `.rpy` como (en el futuro) el lector de `.rpyc` producen
estas mismas estructuras, así el análisis es uno solo.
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


@dataclass
class Say(Stmt):
    who: str | None
    text: str
    who_literal: bool = False
    attributes: list[str] = field(default_factory=list)


@dataclass
class MenuChoice:
    line: int
    text: str
    condition: str | None = None
    args: str | None = None
    block: list[Stmt] = field(default_factory=list)


@dataclass
class Menu(Stmt):
    name: str | None = None
    captions: list[Say] = field(default_factory=list)
    choices: list[MenuChoice] = field(default_factory=list)
    set_var: str | None = None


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


@dataclass
class ShowImage(Stmt):
    action: str  # scene | show | hide
    image: str
    at: str | None = None
    with_: str | None = None
    layer: str | None = None  # onlayer
    tag: str | None = None  # as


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
