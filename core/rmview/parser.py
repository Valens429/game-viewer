"""Parser de scripts `.rpy` al modelo de sentencias.

No ejecuta nada del juego: el código Python solo se guarda como texto.
Si una línea no se entiende, se registra un aviso y se sigue.
"""

from __future__ import annotations

import re

from . import model as m
from .lexer import (
    LABEL_RE,
    WORD_RE,
    Lex,
    Line,
    block_source,
    find_top_level,
    group_blocks,
    logical_lines,
    strip_colon,
    tokens,
)
from .textutil import decode_string

FIRST_RE = re.compile(r"\$|[A-Za-z_]\w*")
NUM_RE = re.compile(r"-?\d+")
DEFINE_RE = re.compile(r"(?:(-?\d+)\s+)?([A-Za-z_][\w.]*)\s*(\+=|\|=|=)\s*(.*)", re.S)
ATTR_RE = re.compile(r"@|-?[A-Za-z_0-9][\w]*")
WHO_RE = re.compile(r"[A-Za-z_][\w.]*")

# Sentencias que se reconocen pero solo se guardan como "Other".
OTHER_KEYWORDS = {
    "pause", "window", "nvl", "transform", "style", "translate", "layeredimage",
    "camera", "testcase", "rpy", "pass", "show_layer", "centered_text", "voice_sustain",
    "early", "at", "on",
}
SHOW_STOP = {"at", "as", "behind", "onlayer", "with", "zorder"}
AUDIO_STOP = {"fadein", "fadeout", "loop", "noloop", "if_changed", "volume", "in", "sync"}


class Parser:
    def __init__(self, filename: str):
        self.file = filename
        self.warnings: list[dict] = []
        self.global_label: str | None = None

    # ---- utilidades ----
    def warn(self, line: int, msg: str) -> None:
        self.warnings.append({"level": "warning", "file": self.file, "line": line, "message": msg})

    def qualify(self, name: str) -> str:
        if name.startswith(".") and self.global_label:
            return self.global_label + name
        return name

    # ---- entrada ----
    def parse(self, source: str) -> list[m.Stmt]:
        lex_warn: list = []
        lines = logical_lines(source, self.file, lex_warn)
        for _, line, msg in lex_warn:
            self.warn(line, msg)
        return self.block(group_blocks(lines))

    def block(self, lines: list[Line]) -> list[m.Stmt]:
        out: list[m.Stmt] = []
        i = 0
        while i < len(lines):
            ln = lines[i]
            try:
                st, i = self.statement(lines, i)
            except Exception as exc:  # nunca cortar el archivo entero
                self.warn(ln.number, f"No se pudo interpretar la línea: {exc}")
                st = m.Other(self.file, ln.number, "error", ln.text)
                i += 1
            if st is not None:
                out.append(st)
        return out

    # ---- sentencias ----
    def statement(self, lines: list[Line], i: int) -> tuple[m.Stmt | None, int]:
        ln = lines[i]
        t = ln.text
        f, n = self.file, ln.number
        fm = FIRST_RE.match(t)
        kw = fm.group(0) if fm else ""

        if kw == "$":
            return m.Python(f, n, t[1:].strip(), "line"), i + 1
        if kw == "label":
            return self.label(ln), i + 1
        if kw == "menu" and (t.rstrip().endswith(":") or ln.children):
            return self.menu(ln), i + 1
        if kw == "jump":
            return self.jump(ln), i + 1
        if kw == "call":
            return self.call(ln), i + 1
        if kw == "return":
            rest = t[len("return"):].strip()
            return m.Return(f, n, rest or None), i + 1
        if kw == "if":
            return self.if_chain(lines, i)
        if kw in ("elif", "else"):
            self.warn(n, f"'{kw}' sin 'if' previo")
            return None, i + 1
        if kw == "while":
            cond = strip_colon(t[len("while"):])
            return m.While(f, n, cond, self.block(ln.children)), i + 1
        if kw == "python":
            return m.Python(f, n, block_source(ln.children), "block"), i + 1
        if kw == "init":
            return self.init(ln), i + 1
        if kw in ("define", "default"):
            return self.define(ln, kw), i + 1
        if kw in ("scene", "show", "hide"):
            return self.show(ln, kw), i + 1
        if kw == "with":
            return m.With(f, n, t[4:].strip()), i + 1
        if kw in ("play", "queue", "stop"):
            return self.audio(ln, kw), i + 1
        if kw == "voice":
            rest = t[5:].strip()
            if rest.startswith("sustain"):
                return m.Other(f, n, "voice", t), i + 1
            return m.Audio(f, n, "voice", "voice", self._audio_file(rest)), i + 1
        if kw == "image":
            return self.image(ln), i + 1
        if kw == "screen":
            lx = Lex(t)
            lx.keyword("screen")
            name = lx.word() or "?"
            return m.Screen(f, n, name, block_source(ln.children)), i + 1
        if kw == "pass":
            return None, i + 1
        if kw in OTHER_KEYWORDS:
            return m.Other(f, n, kw, t), i + 1

        say = self.say(t, n)
        if say is not None:
            return say, i + 1
        return m.Other(f, n, kw or "?", t), i + 1

    def label(self, ln: Line) -> m.Label:
        lx = Lex(ln.text)
        lx.keyword("label")
        name = lx.match(LABEL_RE) or "?"
        params = lx.balanced() if lx.peek() == "(" else None
        if not name.startswith("."):
            self.global_label = name.split(".")[0]
        full = self.qualify(name)
        return m.Label(self.file, ln.number, full, params, self.block(ln.children))

    def menu(self, ln: Line) -> m.Menu:
        lx = Lex(ln.text)
        lx.keyword("menu")
        name = lx.match(LABEL_RE)
        menu = m.Menu(self.file, ln.number, self.qualify(name) if name else None)
        for ch in ln.children:
            ct = ch.text
            if re.match(r"set\s", ct):
                menu.set_var = ct[3:].strip()
                continue
            if ct.rstrip().endswith(":"):
                clx = Lex(ct)
                raw = clx.string()
                if raw is None:
                    self.warn(ch.number, "Opción de menú sin texto entre comillas")
                    continue
                args = clx.balanced() if clx.peek() == "(" else None
                cond = None
                if clx.keyword("if"):
                    cond = strip_colon(clx.rest())
                menu.choices.append(
                    m.MenuChoice(ch.number, decode_string(raw), cond, args, self.block(ch.children))
                )
            else:
                say = self.say(ct, ch.number)
                if say is not None:
                    menu.captions.append(say)
                else:
                    self.warn(ch.number, f"Línea no reconocida dentro de menú: {ct[:60]}")
        return menu

    def jump(self, ln: Line) -> m.Jump:
        lx = Lex(ln.text)
        lx.keyword("jump")
        if lx.keyword("expression"):
            return m.Jump(self.file, ln.number, lx.rest(), True)
        name = lx.match(LABEL_RE) or lx.rest()
        return m.Jump(self.file, ln.number, self.qualify(name))

    def call(self, ln: Line) -> m.Stmt:
        lx = Lex(ln.text)
        lx.keyword("call")
        if lx.keyword("screen"):
            return m.CallScreen(self.file, ln.number, lx.word() or "?")
        text = lx.rest()
        from_label = None
        fm = re.search(r"\s+from\s+([A-Za-z_][\w.]*)\s*$", text)
        if fm:
            from_label = fm.group(1)
            text = text[: fm.start()]
        if text.startswith("expression") and re.match(r"expression\b", text):
            expr = text[len("expression"):].strip()
            pm = re.search(r"\s+pass\s*\(.*\)\s*$", expr, re.S)
            args = None
            if pm:
                args = expr[pm.start():].strip()[4:].strip()
                expr = expr[: pm.start()]
            return m.Call(self.file, ln.number, expr.strip(), True, args, from_label)
        clx = Lex(text)
        name = clx.match(LABEL_RE) or text
        args = clx.balanced() if clx.peek() == "(" else None
        return m.Call(self.file, ln.number, self.qualify(name), False, args, from_label)

    def if_chain(self, lines: list[Line], i: int) -> tuple[m.If, int]:
        ln = lines[i]
        st = m.If(self.file, ln.number)
        st.entries.append(m.IfEntry(ln.number, strip_colon(ln.text[2:]), self.block(ln.children)))
        j = i + 1
        while j < len(lines):
            nx = lines[j]
            if re.match(r"elif\b", nx.text):
                st.entries.append(m.IfEntry(nx.number, strip_colon(nx.text[4:]), self.block(nx.children)))
            elif re.match(r"else\s*:", nx.text):
                st.entries.append(m.IfEntry(nx.number, None, self.block(nx.children)))
                j += 1
                break
            else:
                break
            j += 1
        return st, j

    def init(self, ln: Line) -> m.Stmt:
        lx = Lex(ln.text)
        lx.keyword("init")
        prio_s = lx.match(NUM_RE)
        prio = int(prio_s) if prio_s else 0
        if lx.keyword("python"):
            return m.Python(self.file, ln.number, block_source(ln.children), "block", init=True)
        if lx.keyword("offset"):
            return m.Other(self.file, ln.number, "init offset", ln.text)
        rest = lx.rest()
        if rest and rest != ":":
            # `init 1 define x = ...` u otras formas en una sola línea
            sub = Line(ln.file, ln.number, ln.indent, rest, ln.children)
            st, _ = self.statement([sub], 0)
            return m.Init(self.file, ln.number, prio, [st] if st else [])
        return m.Init(self.file, ln.number, prio, self.block(ln.children))

    def define(self, ln: Line, kw: str) -> m.Stmt:
        body = ln.text[len(kw):].strip()
        dm = DEFINE_RE.match(body)
        if not dm:
            self.warn(ln.number, f"'{kw}' con formato no reconocido")
            return m.Other(self.file, ln.number, kw, ln.text)
        _, name, op, expr = dm.groups()
        if kw == "default":
            return m.Default(self.file, ln.number, name, expr.strip())
        return m.Define(self.file, ln.number, name, expr.strip(), op)

    def show(self, ln: Line, kw: str) -> m.Stmt:
        rest = ln.text[len(kw):].strip()
        if kw in ("show", "hide") and re.match(r"screen\b", rest):
            name = rest[6:].strip().split("(")[0].split()[0] if rest[6:].strip() else "?"
            return m.CallScreen(self.file, ln.number, name, show_only=True)
        if re.match(r"layer\b", rest):
            return m.Other(self.file, ln.number, kw, ln.text)
        rest = strip_colon(rest)
        toks = tokens(rest)
        image: list[str] = []
        at = with_ = layer = tag = zorder = None
        k = 0
        if toks and toks[0] == "expression":
            k = 1
            if k < len(toks):
                image.append(toks[k])
                k += 1
        while k < len(toks) and toks[k] not in SHOW_STOP:
            image.append(toks[k])
            k += 1
        while k < len(toks):
            tk = toks[k]
            if tk == "with" and k + 1 < len(toks):
                with_ = " ".join(toks[k + 1:])
                break
            if tk == "at" and k + 1 < len(toks):
                # `at left, flip`: lista de transforms hasta la próxima palabra clave
                j = k + 1
                while j < len(toks) and toks[j] not in SHOW_STOP:
                    j += 1
                at = " ".join(toks[k + 1:j]).replace(" ,", ",")
                k = j
                continue
            if tk == "as" and k + 1 < len(toks):
                tag = toks[k + 1]
                k += 2
                continue
            if tk == "onlayer" and k + 1 < len(toks):
                layer = toks[k + 1]
                k += 2
                continue
            if tk == "zorder" and k + 1 < len(toks):
                # `zorder -1`: el signo puede venir como token aparte
                j = k + 1
                zorder = toks[j]
                if zorder in ("-", "+") and j + 1 < len(toks):
                    zorder += toks[j + 1]
                    j += 1
                k = j + 1
                continue
            k += 1
        return m.ShowImage(self.file, ln.number, kw, " ".join(image), at, with_, layer, tag, zorder)

    def _audio_file(self, rest: str) -> str | None:
        toks = tokens(rest)
        parts = []
        for tk in toks:
            if tk in AUDIO_STOP:
                break
            parts.append(tk)
        return " ".join(parts) or None

    def audio(self, ln: Line, kw: str) -> m.Audio:
        lx = Lex(ln.text)
        lx.keyword(kw)
        channel = lx.word() or "?"
        if kw == "stop":
            return m.Audio(self.file, ln.number, kw, channel)
        return m.Audio(self.file, ln.number, kw, channel, self._audio_file(lx.rest()))

    def image(self, ln: Line) -> m.ImageDef:
        body = ln.text[len("image"):].strip()
        eq = find_top_level(body, "=")
        if eq >= 0:
            return m.ImageDef(self.file, ln.number, " ".join(body[:eq].split()), body[eq + 1:].strip())
        return m.ImageDef(self.file, ln.number, " ".join(strip_colon(body).split()), None)

    def say(self, text: str, line: int) -> m.Say | None:
        lx = Lex(text)
        first = lx.string()
        if first is not None:
            second = lx.string()
            if second is not None:
                return m.Say(self.file, line, decode_string(first), decode_string(second), who_literal=True)
            return m.Say(self.file, line, None, decode_string(first))
        who = lx.match(WHO_RE)
        if not who:
            return None
        attrs: list[str] = []
        while True:
            raw = lx.string()
            if raw is not None:
                return m.Say(self.file, line, who, decode_string(raw), attributes=attrs)
            tok = lx.match(ATTR_RE)
            if tok is None:
                return None
            attrs.append(tok)


def parse_source(source: str, filename: str) -> tuple[list[m.Stmt], list[dict]]:
    p = Parser(filename)
    stmts = p.parse(source)
    return stmts, p.warnings
