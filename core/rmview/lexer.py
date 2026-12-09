"""Lexer de Ren'Py: líneas lógicas, bloques por sangría y lectura de tokens."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

QUOTES = "\"'`"


@dataclass
class Line:
    file: str
    number: int
    indent: int
    text: str
    children: list["Line"] = field(default_factory=list)


def scan_string(src: str, pos: int, n: int) -> tuple[int, int, bool]:
    """`pos` apunta a la comilla de apertura.

    Devuelve (posición después del cierre, saltos de línea dentro, terminado).
    Ren'Py permite strings de varias líneas, también con comillas simples.
    """
    q = src[pos]
    delim = q * 3 if src.startswith(q * 3, pos) else q
    p = pos + len(delim)
    newlines = 0
    while p < n:
        c = src[p]
        if c == "\\":
            if p + 1 < n and src[p + 1] == "\n":
                newlines += 1
            p += 2
            continue
        if src.startswith(delim, p):
            return p + len(delim), newlines, True
        if c == "\n":
            newlines += 1
        p += 1
    return n, newlines, False


def logical_lines(source: str, filename: str, warnings: list | None = None) -> list[Line]:
    """Parte el archivo en líneas lógicas: une paréntesis abiertos, strings
    multilínea y continuaciones con `\\`, y quita comentarios."""
    source = source.replace("\r\n", "\n").replace("\r", "\n")
    if source.startswith("﻿"):
        source = source[1:]
    n = len(source)
    pos = 0
    number = 1
    out: list[Line] = []
    while pos < n:
        start_number = number
        buf: list[str] = []
        depth = 0
        while pos < n:
            c = source[pos]
            if c == "\n":
                number += 1
                pos += 1
                if depth == 0:
                    break
                buf.append("\n")
                continue
            if c == "#":
                end = source.find("\n", pos)
                pos = n if end == -1 else end
                continue
            if c == "\\" and pos + 1 < n and source[pos + 1] == "\n":
                pos += 2
                number += 1
                buf.append(" ")
                continue
            if c in QUOTES:
                end, nl, ok = scan_string(source, pos, n)
                if not ok and warnings is not None:
                    warnings.append((filename, number, "String sin cerrar"))
                buf.append(source[pos:end])
                number += nl
                pos = end
                continue
            if c in "([{":
                depth += 1
            elif c in ")]}":
                depth = max(0, depth - 1)
            buf.append(c)
            pos += 1
        text = "".join(buf)
        if text.strip():
            expanded = text.expandtabs(4)
            indent = len(expanded) - len(expanded.lstrip(" "))
            out.append(Line(filename, start_number, indent, expanded.strip()))
    return out


def group_blocks(lines: list[Line]) -> list[Line]:
    """Arma el árbol de bloques según la sangría."""
    root: list[Line] = []
    stack: list[tuple[int, list[Line]]] = [(-1, root)]
    for ln in lines:
        while ln.indent <= stack[-1][0]:
            stack.pop()
        stack[-1][1].append(ln)
        stack.append((ln.indent, ln.children))
    return root


def block_source(lines: list[Line]) -> str:
    """Reconstruye el código de un bloque (para `python:` y `screen`)."""
    rows: list[tuple[int, str]] = []

    def rec(ls: list[Line]) -> None:
        for ln in ls:
            rows.append((ln.indent, ln.text))
            rec(ln.children)

    rec(lines)
    if not rows:
        return ""
    base = min(i for i, _ in rows)
    return "\n".join(" " * (i - base) + t for i, t in rows)


WORD_RE = re.compile(r"[A-Za-z_]\w*")
LABEL_RE = re.compile(r"\.?[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)?")


class Lex:
    """Lector de tokens sobre una sola línea lógica."""

    def __init__(self, text: str):
        self.s = text
        self.p = 0
        self.n = len(text)

    def ws(self) -> None:
        while self.p < self.n and self.s[self.p] in " \t\n":
            self.p += 1

    def eol(self) -> bool:
        self.ws()
        return self.p >= self.n

    def peek(self) -> str:
        self.ws()
        return self.s[self.p] if self.p < self.n else ""

    def match(self, rx: re.Pattern) -> str | None:
        self.ws()
        m = rx.match(self.s, self.p)
        if m and m.end() > self.p:
            self.p = m.end()
            return m.group(0)
        return None

    def keyword(self, kw: str) -> bool:
        self.ws()
        if self.s.startswith(kw, self.p):
            e = self.p + len(kw)
            if e >= self.n or not (self.s[e].isalnum() or self.s[e] == "_"):
                self.p = e
                return True
        return False

    def word(self) -> str | None:
        return self.match(WORD_RE)

    def string(self) -> str | None:
        self.ws()
        if self.p < self.n and self.s[self.p] in QUOTES:
            end, _, _ = scan_string(self.s, self.p, self.n)
            raw = self.s[self.p:end]
            self.p = end
            return raw
        return None

    def balanced(self) -> str | None:
        self.ws()
        if self.p >= self.n or self.s[self.p] not in "([":
            return None
        start = p = self.p
        depth = 0
        while p < self.n:
            c = self.s[p]
            if c in QUOTES:
                p, _, _ = scan_string(self.s, p, self.n)
                continue
            if c in "([{":
                depth += 1
            elif c in ")]}":
                depth -= 1
                if depth == 0:
                    p += 1
                    break
            p += 1
        self.p = p
        return self.s[start:p]

    def rest(self) -> str:
        self.ws()
        r = self.s[self.p:].strip()
        self.p = self.n
        return r


def strip_colon(text: str) -> str:
    text = text.strip()
    return text[:-1].rstrip() if text.endswith(":") else text


def tokens(text: str) -> list[str]:
    """Separa por espacios respetando strings y paréntesis."""
    out: list[str] = []
    lx = Lex(text)
    while not lx.eol():
        c = lx.peek()
        if c in QUOTES:
            out.append(lx.string() or "")
        elif c in "([":
            out.append(lx.balanced() or "")
        else:
            start = lx.p
            while lx.p < lx.n and lx.s[lx.p] not in " \t\n" + QUOTES + "([":
                lx.p += 1
            if lx.p == start:
                lx.p += 1
            out.append(lx.s[start:lx.p])
    return out


def find_top_level(text: str, ch: str) -> int:
    """Primera posición de `ch` fuera de strings y paréntesis, o -1."""
    depth = 0
    p = 0
    n = len(text)
    while p < n:
        c = text[p]
        if c in QUOTES:
            p, _, _ = scan_string(text, p, n)
            continue
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        elif c == ch and depth == 0:
            return p
        p += 1
    return -1
