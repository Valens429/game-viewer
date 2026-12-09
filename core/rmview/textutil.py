"""Utilidades de texto: decodificar strings de Ren'Py, quitar tags y contar palabras."""

from __future__ import annotations

import re

_WS = re.compile(r"[ \t\n]+")
_ESCAPES = {"n": "\n", '"': '"', "'": "'", "\\": "\\", " ": " ", "%": "%", "`": "`", "t": "\t"}
_TAG = re.compile(r"\{[^{}]*\}")
_WORD = re.compile(r"\w+(?:['’]\w+)*")
_INTERP = re.compile(r"\[([A-Za-z_][\w.]*)(?:![a-z]+)?(?::[^\]]*)?\]")


def decode_string(raw: str) -> str:
    """Convierte un literal de Ren'Py ("...", '...', triple) en su texto."""
    if not raw:
        return ""
    if raw[:3] in ('"""', "'''", "```") and len(raw) >= 6:
        body = raw[3:-3]
    elif len(raw) >= 2 and raw[0] == raw[-1]:
        body = raw[1:-1]
    else:
        body = raw[1:]
    # Ren'Py colapsa los espacios y saltos de línea reales.
    body = _WS.sub(" ", body)
    out: list[str] = []
    i = 0
    while i < len(body):
        c = body[i]
        if c == "\\" and i + 1 < len(body):
            nxt = body[i + 1]
            out.append(_ESCAPES.get(nxt, nxt))
            i += 2
            continue
        out.append(c)
        i += 1
    return "".join(out)


def plain_text(text: str) -> str:
    """Quita tags de texto ({b}, {w=1}...) y escapes de llaves/corchetes."""
    text = text.replace("{{", "\x00").replace("[[", "\x01")
    text = _TAG.sub("", text)
    return text.replace("\x00", "{").replace("\x01", "[")


# chino, japonés (kana) y coreano: sin espacios entre palabras, se cuenta cada carácter
_CJK = re.compile(r"[぀-ヿ㐀-䶿一-鿿豈-﫿가-힯]")


def word_count(text: str) -> int:
    t = plain_text(text)
    cjk = len(_CJK.findall(t))
    if cjk:
        t = _CJK.sub(" ", t)
    return cjk + len(_WORD.findall(t))


def interpolated_names(text: str) -> list[str]:
    """Variables usadas como [variable] dentro de un texto."""
    text = text.replace("[[", "")
    return _INTERP.findall(text)
