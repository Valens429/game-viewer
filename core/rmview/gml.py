"""GML (el lenguaje de GameMaker): AST, lexer, parser y "hechos" del código.

Hay dos fuentes de código y las dos terminan en este mismo AST:
- el código fuente de un proyecto (`.gml`), que se lee acá con `parse()`;
- el bytecode de un `data.win`, que `gmcode.py` reconstruye (en parte) a nodos de este módulo.

De los dos se sacan los mismos *hechos* (`facts()`): a qué funciones se llama y con qué argumentos constantes, qué
variables globales se escriben, a qué rooms se salta, qué objetos se crean. Eso es lo que usa el visor.

Sintaxis soportada: la de GameMaker Studio 2.3+ y 2024 (funciones, structs, `new`, `static`, `try/catch`, `??`,
plantillas `$"…{x}…"`, `#macro`, `enum`) y la vieja (`begin/end`, `then`, `and/or/xor/not`, `<>`, `$FF`, comillas
simples, `globalvar`). Sin `;` también funciona, como en GameMaker.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterator


class GmlSyntaxError(Exception):
    def __init__(self, message: str, line: int, col: int = 0):
        super().__init__(f"{message} (línea {line})")
        self.message, self.line, self.col = message, line, col


# ====================================================================== AST
class Node:
    line: int = 0


@dataclass
class Const(Node):
    """Número, texto, true/false o undefined. `kind`: "number", "string", "bool", "undefined", "asset"
    (en el bytecode, una referencia a un recurso: `value` es el nombre)."""
    value: Any
    kind: str = "number"
    asset_type: str | None = None
    line: int = 0


@dataclass
class Name(Node):
    """Una variable o recurso por su nombre: `x`, `global`, `self`, `obj_jugador`, `argument0`."""
    name: str
    line: int = 0


@dataclass
class Field(Node):
    """`obj.campo` (incluye `global.x`, `other.x`, `obj_jugador.hp`)."""
    obj: Node
    name: str
    line: int = 0


@dataclass
class Index(Node):
    """`a[i]`, `a[i, j]`, y los accesores `a[@ i]`, `lista[| i]`, `mapa[? k]`, `grilla[# x, y]`, `s[$ k]`."""
    obj: Node
    index: list[Node]
    accessor: str = ""
    line: int = 0


@dataclass
class Call(Node):
    """Llamada: `func` es un Name (función o script) o cualquier expresión (método)."""
    func: Node
    args: list[Node]
    line: int = 0


@dataclass
class New(Node):
    func: Node
    args: list[Node]
    line: int = 0


@dataclass
class Unary(Node):
    op: str  # "-", "!", "~", "+", "++pre", "--pre", "++post", "--post"
    expr: Node
    line: int = 0


@dataclass
class Binary(Node):
    op: str  # + - * / div mod % == != < <= > >= && || ^^ & | ^ << >> ??
    left: Node
    right: Node
    line: int = 0


@dataclass
class Ternary(Node):
    cond: Node
    then: Node
    other: Node
    line: int = 0


@dataclass
class ArrayLit(Node):
    items: list[Node]
    line: int = 0


@dataclass
class StructLit(Node):
    items: list[tuple[str, Node]]
    line: int = 0


@dataclass
class Template(Node):
    """`$"Hola {nombre}"`: partes de texto (str) y expresiones."""
    parts: list[Any]
    line: int = 0


@dataclass
class Function(Node):
    """Función (declarada o como expresión). `parent` es la llamada al constructor padre (`: Padre(a)`)."""
    name: str | None
    params: list[tuple[str, Node | None]]
    body: "Block"
    constructor: bool = False
    parent: Node | None = None
    line: int = 0


@dataclass
class Block(Node):
    body: list[Node] = field(default_factory=list)
    line: int = 0


@dataclass
class Assign(Node):
    target: Node
    op: str  # "=", "+=", "-=", "*=", "/=", "%=", "|=", "&=", "^=", "??="
    value: Node
    line: int = 0


@dataclass
class ExprStmt(Node):
    expr: Node
    line: int = 0


@dataclass
class VarDecl(Node):
    kind: str  # "var", "static", "globalvar"
    items: list[tuple[str, Node | None]]
    line: int = 0


@dataclass
class If(Node):
    cond: Node
    then: Node
    other: Node | None = None
    line: int = 0


@dataclass
class Loop(Node):
    """while / do-until / repeat / with / for. En `for`, `init` y `step` son sentencias."""
    kind: str  # "while", "do", "repeat", "with", "for"
    cond: Node | None
    body: Node
    init: Node | None = None
    step: Node | None = None
    line: int = 0


@dataclass
class Switch(Node):
    expr: Node
    cases: list[tuple[Node | None, list[Node]]]  # None = default
    line: int = 0


@dataclass
class Jump(Node):
    """break / continue / exit / return x / throw x / delete x."""
    kind: str
    value: Node | None = None
    line: int = 0


@dataclass
class Try(Node):
    body: Block
    var: str | None = None
    catch: Block | None = None
    final: Block | None = None
    line: int = 0


@dataclass
class Enum(Node):
    name: str
    members: list[tuple[str, Node | None]]
    line: int = 0


@dataclass
class Macro(Node):
    name: str
    text: str
    config: str | None = None
    line: int = 0


@dataclass
class Unknown(Node):
    """Lo que no se pudo entender (en el bytecode): `text` dice qué y dónde."""
    text: str
    line: int = 0


# ====================================================================== lexer
KEYWORDS = {
    "var", "globalvar", "if", "then", "else", "while", "do", "until", "for", "repeat", "with", "switch", "case",
    "default", "break", "continue", "exit", "return", "function", "constructor", "new", "delete", "static", "enum",
    "try", "catch", "finally", "throw", "begin", "end", "and", "or", "xor", "not", "div", "mod",
    "true", "false", "undefined",
}
# operadores, del más largo al más corto
OPS = ["??=", "<<=", ">>=", "[@", "[|", "[?", "[#", "[$", "==", "!=", "<>", "<=", ">=", "&&", "||", "^^", "++", "--",
       "+=", "-=", "*=", "/=", "%=", "|=", "&=", "^=", "<<", ">>", "??", ":=", "=", "<", ">", "+", "-", "*", "/", "%",
       "!", "~", "&", "|", "^", "?", ":", ".", ",", ";", "(", ")", "[", "]", "{", "}", "@"]
ESCAPES = {"n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f", "v": "\v", "a": "\a", "0": "\0", "\\": "\\",
           '"': '"', "'": "'", "\n": ""}


@dataclass
class Tok:
    kind: str  # "name", "num", "str", "op", "tmpl", "macro", "eof"
    value: Any
    line: int
    col: int
    nl_before: bool = False  # hubo un salto de línea antes (para sentencias sin ";")


def tokenize(src: str, errors: list | None = None) -> list[Tok]:
    """Texto → tokens. Un carácter que no es de GML se anota en `errors` (si se pasa) y se saltea."""
    out: list[Tok] = []
    i, n, line, line_start = 0, len(src), 1, 0
    nl = False

    def tok(kind: str, value: Any, start: int) -> None:
        nonlocal nl
        out.append(Tok(kind, value, line, start - line_start + 1, nl))
        nl = False

    while i < n:
        c = src[i]
        if c == "\n":
            line += 1
            line_start = i + 1
            nl = True
            i += 1
            continue
        if c in " \t\r\f\v\ufeff":
            i += 1
            continue
        if src.startswith("//", i):
            j = src.find("\n", i)
            i = n if j < 0 else j
            continue
        if src.startswith("/*", i):
            j = src.find("*/", i + 2)
            j = n if j < 0 else j + 2
            line += src.count("\n", i, j)
            if "\n" in src[i:j]:
                line_start = src.rfind("\n", i, j) + 1
                nl = True
            i = j
            continue
        start = i
        if c == "#" and i + 7 <= n and all(ch in "0123456789abcdefABCDEF" for ch in src[i + 1:i + 7]) and not (
                i + 7 < n and (src[i + 7].isalnum() or src[i + 7] == "_")):  # color #RRGGBB
            tok("num", int(src[i + 5:i + 7] + src[i + 3:i + 5] + src[i + 1:i + 3], 16), start)
            i += 7
            continue
        if c == "#" and (i == 0 or src[line_start:i].strip() == ""):  # directiva al principio de una línea
            j = i + 1
            while j < n and (src[j].isalnum() or src[j] == "_"):
                j += 1
            word = src[i + 1:j]
            if word == "macro":
                end = j
                while True:  # una macro sigue en la línea siguiente si termina en "\"
                    k = src.find("\n", end)
                    k = n if k < 0 else k
                    if src[end:k].rstrip("\r").endswith("\\") and k < n:
                        end = k + 1
                        continue
                    break
                text = src[j:k]
                tok("macro", text, start)
                line += text.count("\n")
                i = k
                continue
            if word in ("region", "endregion", "define", "pragma"):
                k = src.find("\n", j)
                i = n if k < 0 else k
                continue
        if c.isdigit() or (c == "." and i + 1 < n and src[i + 1].isdigit()):
            j = i
            if src.startswith(("0x", "0X"), i):
                j = i + 2
                while j < n and (src[j] in "0123456789abcdefABCDEF_"):
                    j += 1
                tok("num", int(src[i + 2:j].replace("_", "") or "0", 16), start)
            elif src.startswith(("0b", "0B"), i):
                j = i + 2
                while j < n and src[j] in "01_":
                    j += 1
                tok("num", int(src[i + 2:j].replace("_", "") or "0", 2), start)
            else:
                while j < n and (src[j].isdigit() or src[j] == "_"):
                    j += 1
                is_float = False
                if j < n and src[j] == "." and not (j + 1 < n and src[j + 1] == "."):
                    is_float = True
                    j += 1
                    while j < n and (src[j].isdigit() or src[j] == "_"):
                        j += 1
                if j < n and src[j] in "eE" and j + 1 < n and (src[j + 1].isdigit() or src[j + 1] in "+-"):
                    is_float = True
                    j += 2
                    while j < n and src[j].isdigit():
                        j += 1
                text = src[i:j].replace("_", "")
                v = float(text) if is_float else int(text)
                tok("num", v, start)
            i = j
            continue
        if c == "$" and i + 1 < n and src[i + 1] in "0123456789abcdefABCDEF" and not src.startswith('$"', i):
            j = i + 1
            while j < n and src[j] in "0123456789abcdefABCDEF_":
                j += 1
            tok("num", int(src[i + 1:j].replace("_", ""), 16), start)
            i = j
            continue
        if c == "$" and i + 1 < n and src[i + 1] == '"':  # plantilla $"…{expr}…"
            parts: list[Any] = []
            buf: list[str] = []
            j = i + 2
            while j < n and src[j] != '"':
                ch = src[j]
                if ch == "\\" and j + 1 < n:
                    buf.append(ESCAPES.get(src[j + 1], src[j + 1]))
                    j += 2
                    continue
                if ch == "{":
                    depth, k = 1, j + 1
                    while k < n and depth:
                        depth += {"{": 1, "}": -1}.get(src[k], 0)
                        k += 1
                    if buf:
                        parts.append("".join(buf))
                        buf = []
                    parts.append(("expr", src[j + 1:k - 1], line))
                    j = k
                    continue
                if ch == "\n":
                    line += 1
                    line_start = j + 1
                buf.append(ch)
                j += 1
            if buf:
                parts.append("".join(buf))
            tok("tmpl", parts, start)
            i = j + 1
            continue
        if c in "\"'" or (c == "@" and i + 1 < n and src[i + 1] in "\"'"):
            verbatim = c == "@"
            q = src[i + 1] if verbatim else c
            j = i + (2 if verbatim else 1)
            buf = []
            while j < n and src[j] != q:
                ch = src[j]
                if ch == "\\" and not verbatim and q == '"' and j + 1 < n:
                    nx = src[j + 1]
                    if nx == "x" and j + 3 < n:
                        try:
                            buf.append(chr(int(src[j + 2:j + 4], 16)))
                            j += 4
                            continue
                        except ValueError:
                            pass
                    if nx == "u" and j + 5 < n:
                        try:
                            buf.append(chr(int(src[j + 2:j + 6], 16)))
                            j += 6
                            continue
                        except ValueError:
                            pass
                    buf.append(ESCAPES.get(nx, nx))
                    if nx == "\n":
                        line += 1
                        line_start = j + 2
                    j += 2
                    continue
                if ch == "\n":
                    line += 1
                    line_start = j + 1
                buf.append(ch)
                j += 1
            tok("str", "".join(buf), start)
            i = j + 1
            continue
        if c.isalpha() or c == "_" or ord(c) > 127:
            j = i
            while j < n and (src[j].isalnum() or src[j] == "_" or ord(src[j]) > 127):
                j += 1
            tok("name", src[i:j], start)
            i = j
            continue
        for op in OPS:
            if src.startswith(op, i):
                tok("op", op, start)
                i += len(op)
                break
        else:
            if errors is not None:
                errors.append(GmlSyntaxError(f"carácter inesperado {c!r}", line, i - line_start + 1))
            i += 1
    out.append(Tok("eof", None, line, 0, True))
    return out


# ====================================================================== parser
ASSIGN_OPS = {"=", "+=", "-=", "*=", "/=", "%=", "|=", "&=", "^=", "??=", "<<=", ">>=", ":="}
# precedencia de los operadores binarios (más alto = se agrupa primero)
BINARY = {
    "??": 1, "||": 2, "or": 2, "&&": 3, "and": 3, "^^": 4, "xor": 4,
    "==": 6, "!=": 6, "<>": 6, "=": 6, "<": 7, "<=": 7, ">": 7, ">=": 7,
    "|": 8, "^": 9, "&": 10, "<<": 11, ">>": 11, "+": 12, "-": 12,
    "*": 13, "/": 13, "div": 13, "mod": 13, "%": 13,
}
NORMAL = {"or": "||", "and": "&&", "xor": "^^", "<>": "!=", "=": "==", "%": "mod", "not": "!"}
STMT_START = {"var", "globalvar", "static", "if", "while", "do", "for", "repeat", "with", "switch", "break",
              "continue", "exit", "return", "function", "enum", "try", "throw", "delete", "{", "begin"}


class Parser:
    def __init__(self, src: str, name: str = ""):
        self.name = name
        self.errors: list[GmlSyntaxError] = []
        self.toks = tokenize(src, self.errors)
        self.i = 0

    # --- tokens
    @property
    def t(self) -> Tok:
        return self.toks[self.i]

    def peek(self, k: int = 1) -> Tok:
        return self.toks[min(self.i + k, len(self.toks) - 1)]

    def next(self) -> Tok:
        tok = self.toks[self.i]
        if tok.kind != "eof":
            self.i += 1
        return tok

    def is_(self, value: str) -> bool:
        t = self.t
        return (t.kind == "op" or (t.kind == "name" and value in KEYWORDS)) and t.value == value

    def accept(self, value: str) -> bool:
        if self.is_(value):
            self.next()
            return True
        return False

    def expect(self, value: str) -> Tok:
        if not self.is_(value):
            got = self.t.value if self.t.kind != "eof" else "el final"
            raise GmlSyntaxError(f"se esperaba {value!r} y hay {got!r}", self.t.line, self.t.col)
        return self.next()

    def ident(self) -> str:
        t = self.t
        if t.kind != "name":
            raise GmlSyntaxError(f"se esperaba un nombre y hay {t.value!r}", t.line, t.col)
        self.next()
        return t.value

    # --- programa
    def program(self) -> Block:
        body = []
        while self.t.kind != "eof":
            start = self.i
            try:
                st = self.statement()
                if st is not None:
                    body.append(st)
            except GmlSyntaxError as exc:
                self.errors.append(exc)
                self.recover(start)
        return Block(body, 1)

    def recover(self, start: int) -> None:
        """Después de un error: saltar hasta el próximo ";" o el comienzo de la línea siguiente."""
        if self.i == start:
            self.next()
        while self.t.kind != "eof":
            if self.is_(";"):
                self.next()
                return
            if self.t.nl_before:
                return
            self.next()

    def block_until(self, *ends: str) -> list[Node]:
        body = []
        while not any(self.is_(e) for e in ends) and self.t.kind != "eof":
            start = self.i
            try:
                st = self.statement()
                if st is not None:
                    body.append(st)
            except GmlSyntaxError as exc:
                self.errors.append(exc)
                self.recover(start)
        return body

    def block(self) -> Block:
        line = self.t.line
        if self.accept("{"):
            body = self.block_until("}")
            self.expect("}")
            return Block(body, line)
        if self.accept("begin"):
            body = self.block_until("end")
            self.expect("end")
            return Block(body, line)
        st = self.statement()
        return Block([st] if st else [], line)

    def end_stmt(self) -> None:
        while self.accept(";"):
            pass

    # --- sentencias
    def statement(self) -> Node | None:
        t = self.t
        line = t.line
        if t.kind == "op" and t.value == ";":
            self.next()
            return None
        if t.kind == "macro":
            self.next()
            text = t.value.strip()
            parts = text.split(None, 1)
            name = parts[0] if parts else ""
            config = None
            if ":" in name:
                config, name = name.split(":", 1)
            return Macro(name, parts[1] if len(parts) > 1 else "", config, line)
        if t.kind == "op" and t.value == "{" or (t.kind == "name" and t.value == "begin"):
            b = self.block()
            return b
        if t.kind == "name":
            kw = t.value
            if kw in ("var", "globalvar") or (kw == "static" and self.peek().kind == "name"):
                self.next()
                items = []
                while True:
                    name = self.ident()
                    value = self.expression() if self.accept("=") else None
                    items.append((name, value))
                    if not self.accept(","):
                        break
                self.end_stmt()
                return VarDecl(kw, items, line)
            if kw == "if":
                self.next()
                cond = self.expression()
                self.accept("then")
                then = self.block()
                self.end_stmt()
                other = None
                if self.accept("else"):
                    other = self.block()
                return If(cond, then, other, line)
            if kw == "while" or kw == "repeat" or kw == "with":
                self.next()
                cond = self.expression()
                self.accept("do")
                body = self.block()
                return Loop(kw, cond, body, line=line)
            if kw == "do":
                self.next()
                body = self.block()
                self.end_stmt()
                if self.accept("until"):
                    cond = self.expression()
                else:
                    self.expect("while")  # do { } while (x) también se acepta
                    cond = Unary("!", self.expression(), line)
                self.end_stmt()
                return Loop("do", cond, body, line=line)
            if kw == "for":
                self.next()
                self.expect("(")
                init = None if self.is_(";") else self.simple_statement()
                self.expect(";")
                cond = None if self.is_(";") else self.expression()
                self.expect(";")
                step = None if self.is_(")") else self.simple_statement()
                self.accept(";")  # for (i = 0; i < n; i++;) también compila
                self.expect(")")
                body = self.block()
                return Loop("for", cond, body, init, step, line)
            if kw == "switch":
                self.next()
                expr = self.expression()
                self.expect("{")
                cases: list[tuple[Node | None, list[Node]]] = []
                while not self.is_("}") and self.t.kind != "eof":
                    if self.accept("case"):
                        value = self.expression()
                        self.expect(":")
                    else:
                        self.expect("default")
                        value = None
                        self.expect(":")
                    cases.append((value, self.block_until("case", "default", "}")))
                self.expect("}")
                return Switch(expr, cases, line)
            if kw in ("break", "continue", "exit"):
                self.next()
                self.end_stmt()
                return Jump(kw, None, line)
            if kw in ("return", "throw", "delete"):
                self.next()
                value = None
                if not (self.is_(";") or self.is_("}") or self.t.nl_before and kw == "return" or self.t.kind == "eof"):
                    value = self.expression()
                self.end_stmt()
                return Jump(kw, value, line)
            if kw == "function" and self.peek().kind == "name":
                fn = self.function()
                self.end_stmt()
                return fn
            if kw == "enum":
                self.next()
                name = self.ident()
                self.expect("{")
                members = []
                while not self.is_("}"):
                    member = self.ident()
                    value = self.expression() if self.accept("=") else None
                    members.append((member, value))
                    if not self.accept(","):
                        break
                self.expect("}")
                self.end_stmt()
                return Enum(name, members, line)
            if kw == "try":
                self.next()
                body = self.block()
                var = catch = final = None
                if self.accept("catch"):
                    self.expect("(")
                    var = self.ident()
                    self.expect(")")
                    catch = self.block()
                if self.accept("finally"):
                    final = self.block()
                return Try(body, var, catch, final, line)
        st = self.simple_statement()
        self.end_stmt()
        return st

    def simple_statement(self) -> Node:
        """Asignación, incremento o llamada (también lo que va en los paréntesis de un `for`)."""
        line = self.t.line
        if self.t.kind == "name" and self.t.value == "var":
            self.next()
            items = []
            while True:
                name = self.ident()
                value = self.expression() if self.accept("=") else None
                items.append((name, value))
                if not self.accept(","):
                    break
            return VarDecl("var", items, line)
        target = self.expression(assign_ok=True)
        if self.t.kind == "op" and self.t.value in ASSIGN_OPS:
            op = self.next().value
            value = self.expression()
            return Assign(target, "=" if op == ":=" else op, value, line)
        return ExprStmt(target, line)

    def function(self) -> Function:
        line = self.expect("function").line
        name = self.ident() if self.t.kind == "name" and not self.is_("(") else None
        self.expect("(")
        params = []
        while not self.is_(")"):
            pname = self.ident()
            default = self.expression() if self.accept("=") else None
            params.append((pname, default))
            if not self.accept(","):
                break
        self.expect(")")
        parent = None
        if self.accept(":"):
            pline = self.t.line
            pfunc = Name(self.ident(), pline)
            self.expect("(")
            parent = Call(pfunc, self.arguments(")"), pline)
        constructor = self.accept("constructor")
        body = self.block()
        return Function(name, params, body, constructor, parent, line)

    def arguments(self, close: str) -> list[Node]:
        args = []
        while not self.is_(close):
            if self.is_(","):  # argumento vacío: f(a, , b)
                args.append(Const(None, "undefined", line=self.t.line))
                self.next()
                continue
            args.append(self.expression())
            if not self.accept(","):
                break
        self.expect(close)
        return args

    # --- expresiones (Pratt)
    def expression(self, min_prec: int = 0, assign_ok: bool = False) -> Node:
        left = self.unary()
        while True:
            t = self.t
            if t.kind == "op" and t.value == "?" and min_prec <= 0:
                self.next()
                then = self.expression()
                self.expect(":")
                other = self.expression()
                left = Ternary(left, then, other, t.line)
                continue
            op = t.value if t.kind in ("op", "name") else None
            if op not in BINARY or (t.kind == "name" and op not in KEYWORDS):
                return left
            if op == "=" and assign_ok and min_prec == 0:
                return left  # en una sentencia, "=" es asignación
            prec = BINARY[op]
            if prec < min_prec:
                return left
            self.next()
            right = self.expression(prec if op == "??" else prec + 1)  # "??" agrupa a la derecha
            left = Binary(NORMAL.get(op, op), left, right, t.line)

    def unary(self) -> Node:
        t = self.t
        if t.kind == "op" and t.value in ("-", "!", "~", "+"):
            self.next()
            return Unary(t.value, self.unary(), t.line)
        if t.kind == "name" and t.value == "not":
            self.next()
            return Unary("!", self.unary(), t.line)
        if t.kind == "op" and t.value in ("++", "--"):
            self.next()
            return Unary(t.value + "pre", self.unary(), t.line)
        if t.kind == "name" and t.value == "new":
            self.next()
            target = self.primary(no_call=True)
            self.expect("(")
            return self.postfix(New(target, self.arguments(")"), t.line))
        return self.postfix(self.primary())

    def primary(self, no_call: bool = False) -> Node:
        t = self.next()
        line = t.line
        if t.kind == "num":
            return Const(t.value, "number", line=line)
        if t.kind == "str":
            return Const(t.value, "string", line=line)
        if t.kind == "tmpl":
            parts: list[Any] = []
            for p in t.value:
                if isinstance(p, tuple):
                    sub = Parser(p[1])
                    parts.append(sub.expression())
                    self.errors += sub.errors
                else:
                    parts.append(p)
            return Template(parts, line)
        if t.kind == "name":
            if t.value in ("true", "false"):
                return Const(t.value == "true", "bool", line=line)
            if t.value == "undefined":
                return Const(None, "undefined", line=line)
            if t.value == "function":
                self.i -= 1
                return self.function()
            if t.value in KEYWORDS and t.value not in ("begin", "end"):
                raise GmlSyntaxError(f"palabra reservada {t.value!r} fuera de lugar", line, t.col)
            return Name(t.value, line)
        if t.kind == "op":
            if t.value == "(":
                e = self.expression()
                self.expect(")")
                return e
            if t.value == "[":
                return ArrayLit(self.arguments("]"), line)
            if t.value == "{":
                items = []
                while not self.is_("}"):
                    key_tok = self.next()
                    if key_tok.kind not in ("name", "str"):
                        raise GmlSyntaxError(f"clave de struct inválida {key_tok.value!r}", key_tok.line, key_tok.col)
                    key = key_tok.value
                    if self.accept(":"):
                        items.append((key, self.expression()))
                    else:  # {x} == {x: x}
                        items.append((key, Name(key, key_tok.line)))
                    if not self.accept(","):
                        break
                self.expect("}")
                return StructLit(items, line)
        got = t.value if t.kind != "eof" else "el final del código"
        raise GmlSyntaxError(f"no se esperaba {got!r}", line, t.col)

    def postfix(self, e: Node) -> Node:
        while True:
            t = self.t
            if t.kind != "op":
                return e
            if t.value == "(" and not t.nl_before or (t.value == "(" and isinstance(e, Name)):
                self.next()
                e = Call(e, self.arguments(")"), t.line)
            elif t.value == ".":
                self.next()
                nt = self.next()
                if nt.kind == "num" and isinstance(nt.value, int):  # 0.x no llega acá; obj.0 no existe
                    raise GmlSyntaxError("nombre de campo inválido", nt.line, nt.col)
                if nt.kind != "name":
                    raise GmlSyntaxError(f"se esperaba un nombre después de '.', hay {nt.value!r}", nt.line, nt.col)
                e = Field(e, nt.value, t.line)
            elif t.value in ("[", "[@", "[|", "[?", "[#", "[$"):
                self.next()
                idx = [self.expression()]
                while self.accept(","):
                    idx.append(self.expression())
                self.expect("]")
                e = Index(e, idx, t.value[1:] if len(t.value) > 1 else "", t.line)
            elif t.value in ("++", "--") and not t.nl_before:
                self.next()
                e = Unary(t.value + "post", e, t.line)
            else:
                return e


def parse(src: str, name: str = "") -> tuple[Block, list[GmlSyntaxError]]:
    """Código GML → (bloque, errores). Los errores no cortan: la sentencia con problemas se saltea."""
    p = Parser(src, name)
    return p.program(), p.errors


# ====================================================================== recorrido y hechos
def walk(node: Any) -> Iterator[Node]:
    """Todos los nodos debajo de `node` (incluido), en orden."""
    stack = [node]
    pop, push = stack.pop, stack.append
    while stack:
        n = pop()
        if isinstance(n, Node):
            yield n
            for v in reversed(list(n.__dict__.values())):
                if isinstance(v, (Node, list, tuple)):
                    push(v)
        elif isinstance(n, (list, tuple)):
            for v in reversed(n):
                if isinstance(v, (Node, list, tuple)):
                    push(v)


def _flatten(items: list) -> list:
    out = []
    for v in items:
        if isinstance(v, Node):
            out.append(v)
        elif isinstance(v, (list, tuple)):
            out.extend(_flatten(list(v)))
    return out


def const_value(e: Node | None) -> Any:
    """Valor de una expresión constante (o un nombre de recurso), o `...` si no es constante."""
    if isinstance(e, Const):
        return e.value
    if isinstance(e, Name):
        return {"name": e.name}
    if isinstance(e, Unary) and e.op == "-" and isinstance(e.expr, Const) and isinstance(e.expr.value, (int, float)):
        return -e.expr.value
    return ...


def target_name(e: Node) -> str | None:
    """`global.x` → "global.x", `x` → "x", `obj.campo` → "obj.campo", `a[i]` → "a[]"."""
    if isinstance(e, Name):
        return e.name
    if isinstance(e, Field):
        base = target_name(e.obj)
        return f"{base}.{e.name}" if base else None
    if isinstance(e, Index):
        base = target_name(e.obj)
        return f"{base}[]" if base else None
    return None


def facts(code: Node) -> dict:
    """Lo que el visor necesita saber de un bloque de código:

    - calls: [(función, [args], línea)] con los argumentos constantes (los demás quedan como `...`)
    - assigns: [(destino, valor constante o ..., línea)] (`global.x = 3`, `hp -= 1`)
    - strings: textos literales con su línea
    """
    calls, assigns, strings = [], [], []
    for n in walk(code):
        if isinstance(n, Call) and isinstance(n.func, Name):
            calls.append((n.func.name, [const_value(a) for a in n.args], n.line))
        elif isinstance(n, Assign):
            name = target_name(n.target)
            if name:
                assigns.append((name, n.op, const_value(n.value), n.line))
        elif isinstance(n, VarDecl):
            for name, value in n.items:
                if value is not None:
                    assigns.append((name if n.kind != "globalvar" else f"global.{name}", "=", const_value(value),
                                    n.line))
        elif isinstance(n, Unary) and n.op in ("++pre", "--pre", "++post", "--post"):
            name = target_name(n.expr)
            if name:
                assigns.append((name, "+=" if n.op.startswith("++") else "-=", 1, n.line))
        elif isinstance(n, Const) and n.kind == "string":
            strings.append((n.value, n.line))
    return {"calls": calls, "assigns": assigns, "strings": strings}


# ====================================================================== impresión (para el bytecode)
PREC = {**BINARY, "&&": 3, "||": 2, "^^": 4, "==": 6, "!=": 6, "mod": 13}


def fmt_expr(e: Node | None, parent: int = 0) -> str:
    if e is None:
        return ""
    if isinstance(e, Const):
        if e.kind == "string":
            return '"' + e.value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'
        if e.kind == "bool":
            return "true" if e.value else "false"
        if e.kind == "undefined":
            return "undefined"
        if e.kind == "asset":
            return str(e.value)
        v = e.value
        if isinstance(v, float) and v.is_integer() and abs(v) < 1e15:
            return str(int(v))
        return repr(v) if isinstance(v, float) else str(v)
    if isinstance(e, Name):
        return e.name
    if isinstance(e, Field):
        return f"{fmt_expr(e.obj, 20)}.{e.name}"
    if isinstance(e, Index):
        acc = e.accessor
        return f"{fmt_expr(e.obj, 20)}[{acc}{' ' if acc else ''}{', '.join(fmt_expr(i) for i in e.index)}]"
    if isinstance(e, Call):
        return f"{fmt_expr(e.func, 20)}({', '.join(fmt_expr(a) for a in e.args)})"
    if isinstance(e, New):
        return f"new {fmt_expr(e.func, 20)}({', '.join(fmt_expr(a) for a in e.args)})"
    if isinstance(e, Unary):
        if e.op.endswith("post"):
            return f"{fmt_expr(e.expr, 20)}{e.op[:2]}"
        op = e.op[:2] if e.op.endswith("pre") else e.op
        return f"{op}{fmt_expr(e.expr, 15)}"
    if isinstance(e, Binary):
        p = PREC.get(e.op, 5)
        s = f"{fmt_expr(e.left, p)} {e.op} {fmt_expr(e.right, p + 1)}"
        return f"({s})" if p < parent else s
    if isinstance(e, Ternary):
        s = f"{fmt_expr(e.cond, 1)} ? {fmt_expr(e.then)} : {fmt_expr(e.other)}"
        return f"({s})" if parent else s
    if isinstance(e, ArrayLit):
        return "[" + ", ".join(fmt_expr(i) for i in e.items) + "]"
    if isinstance(e, StructLit):
        return "{" + ", ".join(f"{k}: {fmt_expr(v)}" for k, v in e.items) + "}"
    if isinstance(e, Template):
        return '$"' + "".join(p if isinstance(p, str) else "{" + fmt_expr(p) + "}" for p in e.parts) + '"'
    if isinstance(e, Function):
        return "\n".join(fmt_stmt(e))
    if isinstance(e, Unknown):
        return f"/* {e.text} */"
    return f"/* {type(e).__name__} */"


def format_code(code: Node) -> str:
    """Un bloque de código como texto GML (se usa para mostrar lo que se reconstruye del bytecode)."""
    return "\n".join(_body(code, 0))


_MARKS: list | None = None
_MARK_RE = re.compile("\x01(\\d+)\x02")


def _mark(s: Node) -> str:
    if _MARKS is None:
        return ""
    _MARKS.append(s)
    return f"\x01{len(_MARKS) - 1}\x02"


def format_numbered(code: Node) -> str:
    """Como `format_code`, y además pone en cada sentencia (`.line`) la línea donde quedó en el texto."""
    global _MARKS
    _MARKS = []
    try:
        lines = _body(code, 0)
        marks = _MARKS
    finally:
        _MARKS = None
    out = []
    for i, ln in enumerate(lines, 1):
        for mt in _MARK_RE.finditer(ln):
            marks[int(mt.group(1))].line = i
        out.append(_MARK_RE.sub("", ln))
    return "\n".join(out)


def _body(s: Node, indent: int) -> list[str]:
    if isinstance(s, Block):
        out = []
        for x in s.body:
            out += fmt_stmt(x, indent)
        return out
    return fmt_stmt(s, indent)


def fmt_stmt(s: Node, indent: int = 0) -> list[str]:
    lines = _fmt_stmt(s, indent)
    if _MARKS is not None and lines:
        lines[0] = _mark(s) + lines[0]
    return lines


def _fmt_stmt(s: Node, indent: int = 0) -> list[str]:
    pad = "    " * indent
    if isinstance(s, Block):
        return [f"{pad}{{"] + _body(s, indent + 1) + [f"{pad}}}"]
    if isinstance(s, (Enum,)):
        items = ", ".join(n + (f" = {fmt_expr(v)}" if v is not None else "") for n, v in s.members)
        return [f"{pad}enum {s.name} {{ {items} }}"]
    if isinstance(s, Macro):
        return [f"{pad}#macro {s.config + ':' if s.config else ''}{s.name} {s.text}"]
    if isinstance(s, Try):
        out = [f"{pad}try {{"] + _body(s.body, indent + 1)
        if s.catch is not None:
            out += [f"{pad}}} catch ({s.var}) {{"] + _body(s.catch, indent + 1)
        if s.final is not None:
            out += [f"{pad}}} finally {{"] + _body(s.final, indent + 1)
        return out + [f"{pad}}}"]
    if isinstance(s, Assign):
        return [f"{pad}{fmt_expr(s.target)} {s.op} {fmt_expr(s.value)};"]
    if isinstance(s, ExprStmt):
        return [f"{pad}{fmt_expr(s.expr)};"]
    if isinstance(s, VarDecl):
        items = ", ".join(n + (f" = {fmt_expr(v)}" if v is not None else "") for n, v in s.items)
        return [f"{pad}{s.kind} {items};"]
    if isinstance(s, Jump):
        return [f"{pad}{s.kind}{' ' + fmt_expr(s.value) if s.value is not None else ''};"]
    if isinstance(s, If):
        out = [f"{pad}if ({fmt_expr(s.cond)}) {{"] + _body(s.then, indent + 1)
        other = s.other
        while other is not None:
            if isinstance(other, Block) and len(other.body) == 1 and isinstance(other.body[0], If):
                other = other.body[0]
            if isinstance(other, If):  # else if
                out += [f"{_mark(other)}{pad}}} else if ({fmt_expr(other.cond)}) {{"] + _body(other.then, indent + 1)
                other = other.other
                continue
            out += [f"{pad}}} else {{"] + _body(other, indent + 1)
            break
        return out + [f"{pad}}}"]
    if isinstance(s, Loop):
        if s.kind == "do":
            return [f"{pad}do {{"] + _body(s.body, indent + 1) + [f"{pad}}} until ({fmt_expr(s.cond)});"]
        if s.kind == "for":
            init = fmt_stmt(s.init)[0].strip().rstrip(";") if s.init else ""
            step = fmt_stmt(s.step)[0].strip().rstrip(";") if s.step else ""
            head = f"for ({init}; {fmt_expr(s.cond)}; {step})"
        else:
            head = f"{s.kind} ({fmt_expr(s.cond)})"
        return [f"{pad}{head} {{"] + _body(s.body, indent + 1) + [f"{pad}}}"]
    if isinstance(s, Switch):
        out = [f"{pad}switch ({fmt_expr(s.expr)}) {{"]
        for value, body in s.cases:
            out.append(f"{pad}    {'default' if value is None else 'case ' + fmt_expr(value)}:")
            for x in body:
                out += fmt_stmt(x, indent + 2)
        return out + [f"{pad}}}"]
    if isinstance(s, Function):
        params = ", ".join(p + (f" = {fmt_expr(d)}" if d is not None else "") for p, d in s.params)
        parent = f" : {fmt_expr(s.parent)}" if s.parent is not None else ""
        head = f"function {s.name or ''}({params}){parent}" + (" constructor" if s.constructor else "")
        return [f"{pad}{head} {{"] + _body(s.body, indent + 1) + [f"{pad}}}"]
    if isinstance(s, Unknown):
        return [f"{pad}// {s.text}"]
    return [f"{pad}{fmt_expr(s)};"]
