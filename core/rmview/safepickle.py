"""Lectura segura de pickles de Ren'Py.

`pickle.load` normal puede ejecutar código arbitrario: un pickle puede pedir
"importá os.system y llamalo con este texto". Acá nunca se importa nada real.

- Solo un puñado de tipos básicos inofensivos (set, OrderedDict...) se
  devuelven tal cual.
- Cualquier otra clase (renpy.ast.Say, os.system, builtins.eval...) se
  reemplaza por una clase vacía que solo guarda sus datos. Llamarla no hace
  nada: así se puede leer el AST de un .rpyc sin ejecutar nada del juego.
"""

from __future__ import annotations

import collections
import io
import pickle


def _safe_encode(obj, encoding="latin1", errors="strict"):
    # Python 3 serializa `bytes` con protocolo 2 como _codecs.encode(str, "latin1").
    if isinstance(obj, str):
        return obj.encode(encoding if isinstance(encoding, str) else "latin1", "strict")
    if isinstance(obj, (bytes, bytearray)):
        return bytes(obj)
    raise pickle.UnpicklingError("_codecs.encode con un tipo inesperado")


class Stub:
    """Objeto sin comportamiento que guarda el estado de una clase desconocida."""

    _full = "?"

    def __new__(cls, *args, **kwargs):
        obj = object.__new__(cls)
        object.__setattr__(obj, "_args", args)
        return obj

    def __init__(self, *args, **kwargs):
        pass

    def __setstate__(self, state):
        _apply_state(self, state)

    def __repr__(self):
        return f"<{self._full}>"


def _apply_state(obj, state) -> None:
    if isinstance(state, dict):
        for k, v in state.items():
            if isinstance(k, bytes):
                k = k.decode("utf-8", "replace")
            if isinstance(k, str):
                try:
                    object.__setattr__(obj, k, v)
                except (AttributeError, TypeError):
                    pass
        return
    if isinstance(state, tuple):
        for part in state:
            if isinstance(part, dict):
                _apply_state(obj, part)
    try:
        object.__setattr__(obj, "_state", state)
    except (AttributeError, TypeError):
        pass


class StubList(list):
    _full = "?"

    def __init__(self, *args, **kwargs):
        if args and _iterable(args[0]):
            list.__init__(self, args[0])

    def __setstate__(self, state):
        _apply_state(self, state)


class StubDict(dict):
    _full = "?"

    def __init__(self, *args, **kwargs):
        if args and isinstance(args[0], dict):
            dict.__init__(self, args[0])

    def __setstate__(self, state):
        _apply_state(self, state)


class StubSet(set):
    _full = "?"

    def __init__(self, *args, **kwargs):
        if args and _iterable(args[0]):
            set.__init__(self, args[0])

    def __setstate__(self, state):
        if isinstance(state, (set, frozenset, list, tuple)) and not isinstance(state, tuple):
            self.update(state)
        else:
            _apply_state(self, state)


class StubStr(str):
    """Para renpy.ast.PyExpr, que es un str con archivo y línea."""

    _full = "?"

    def __new__(cls, s="", *args, **kwargs):
        if isinstance(s, bytes):
            s = s.decode("utf-8", "replace")
        obj = str.__new__(cls, s if isinstance(s, str) else str(s))
        return obj

    def __setstate__(self, state):
        _apply_state(self, state)


def _iterable(x) -> bool:
    return isinstance(x, (list, tuple, set, frozenset, dict))


_STUBS: dict[str, type] = {}


def _stub_class(module: str, name: str) -> type:
    full = f"{module}.{name}"
    cls = _STUBS.get(full)
    if cls is not None:
        return cls
    if name == "PyExpr":
        base: type = StubStr
    elif name.endswith("List"):
        base = StubList
    elif name.endswith("Dict"):
        base = StubDict
    elif name.endswith("Set"):
        base = StubSet
    else:
        base = Stub
    safe_name = name if name.isidentifier() else "Unknown"
    cls = type(safe_name, (base,), {"_full": full, "__module__": "rmview.stubs"})
    _STUBS[full] = cls
    return cls


def _reconstructor(cls, base, state=None):
    # copyreg._reconstructor: solo para nuestras clases falsas.
    if not isinstance(cls, type) or not issubclass(cls, (Stub, StubList, StubDict, StubSet, StubStr)):
        raise pickle.UnpicklingError("Reconstrucción de una clase no permitida")
    if base is object or base is None:
        return cls.__new__(cls)
    return cls(state) if state is not None else cls()


def _no_size(kind: type):
    """`bytes(10**10)` reservaría gigas: desde un pickle solo se aceptan bytes armados a partir de datos."""

    def make(*args):
        if args and isinstance(args[0], int):
            raise pickle.UnpicklingError(f"{kind.__name__} con un tamaño en lugar de datos")
        return kind(*args)

    return make


_BASIC = {
    ("builtins", "set"): set,
    ("builtins", "frozenset"): frozenset,
    ("builtins", "list"): list,
    ("builtins", "dict"): dict,
    ("builtins", "tuple"): tuple,
    ("builtins", "str"): str,
    ("builtins", "bytes"): _no_size(bytes),
    ("builtins", "bytearray"): _no_size(bytearray),
    ("builtins", "int"): int,
    ("builtins", "float"): float,
    ("builtins", "bool"): bool,
    ("builtins", "complex"): complex,
    ("builtins", "object"): object,
    ("collections", "OrderedDict"): collections.OrderedDict,
    ("_codecs", "encode"): _safe_encode,
}


_PY2_MODULES = {"__builtin__": "builtins", "copy_reg": "copyreg", "exceptions": "builtins"}


def _norm(module: str) -> str:
    # Pickles de Python 2 (Ren'Py 6 y 7) usan nombres de módulo viejos.
    return _PY2_MODULES.get(module, module)


class _AstUnpickler(pickle.Unpickler):
    """Para .rpyc: tipos básicos + clases falsas para todo lo demás."""

    def find_class(self, module, name):
        module = _norm(module)
        key = (module, name)
        if key in _BASIC:
            return _BASIC[key]
        if key == ("copyreg", "_reconstructor"):
            return _reconstructor
        if key == ("collections", "defaultdict"):
            return _stub_class("collections", "defaultdict_Dict")
        return _stub_class(module, name)

    def persistent_load(self, pid):
        return None


class _StrictUnpickler(pickle.Unpickler):
    """Para índices de .rpa: solo datos (dict, list, tuple, str, bytes, int)."""

    def find_class(self, module, name):
        key = (_norm(module), name)
        if key in _BASIC and key != ("builtins", "object"):
            return _BASIC[key]
        raise pickle.UnpicklingError(f"Clase no permitida en el índice: {module}.{name}")


def loads_ast(data: bytes):
    return _AstUnpickler(io.BytesIO(data), encoding="utf-8", errors="surrogateescape").load()


def loads_data(data: bytes):
    return _StrictUnpickler(io.BytesIO(data), encoding="utf-8", errors="surrogateescape").load()


def type_name(obj) -> str:
    """Nombre de la clase original de Ren'Py (p. ej. 'Say')."""
    full = getattr(type(obj), "_full", None)
    if full:
        return full.rsplit(".", 1)[-1]
    return type(obj).__name__


def full_name(obj) -> str:
    return getattr(type(obj), "_full", type(obj).__name__)
