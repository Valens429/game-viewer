"""Códigos que la traducción tiene que conservar tal cual (variables, etiquetas de formato, pausas...)."""

from __future__ import annotations

import re
from collections import Counter

CODES = {
    "renpy": re.compile(
        r"\[\[|\{\{|\[(?:[^\[\]]|\[[^\]]*\])*\]|\{[^{}]*\}|%\([^)]*\)[-#0+]*\d*(?:\.\d+)?[sdifr]|%[sdifr]"),
    # \V[1], \N[2], \C[3], códigos de plugins con [..] o <..>, \G, \. \| \! \> \< \^ \$ \{ \} y %1
    "rpgmaker": re.compile(r"\\(?:[A-Za-z]+(?:\[[^\]]*\]|<[^<>]*>)|[Gg]|[\\{}$.|!><^])|%\d+"),
}


def codes(text: str, engine: str) -> Counter:
    return Counter(CODES[engine].findall(text))


def has_words(text: str, engine: str) -> bool:
    """¿Queda alguna letra para traducir al sacar los códigos?"""
    return any(c.isalpha() for c in CODES[engine].sub("", text))


def problems(source: str, target: str, engine: str) -> list[str]:
    a, b = codes(source, engine), codes(target, engine)
    return [f"Falta {c}" for c in (a - b).elements()] + [f"Sobra {c}" for c in (b - a).elements()]
