"""Claves de API del usuario: cifradas con DPAPI de Windows (solo las puede leer este usuario en esta PC).

Nunca salen en respuestas, análisis, exportaciones ni mensajes de error. Fuera de Windows solo quedan en memoria.
"""

from __future__ import annotations

import base64
import ctypes
import json
import os
import sys
from pathlib import Path

_memory: dict[str, str] = {}


class _Blob(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.POINTER(ctypes.c_char))]


def _dpapi(function: str, data: bytes) -> bytes:
    buf = ctypes.create_string_buffer(data, len(data))
    source = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out = _Blob()
    fn = getattr(ctypes.windll.crypt32, function)
    if not fn(ctypes.byref(source), None, None, None, None, 0, ctypes.byref(out)):
        raise OSError("Windows no pudo cifrar o descifrar la clave")
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        ctypes.windll.kernel32.LocalFree(out.data)


def _read(path: Path) -> dict[str, str]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write(path: Path, data: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    os.replace(tmp, path)


def set_key(path: Path, provider: str, key: str) -> None:
    if sys.platform != "win32":
        _memory[provider] = key
        return
    data = _read(path)
    data[provider] = base64.b64encode(_dpapi("CryptProtectData", key.encode("utf-8"))).decode("ascii")
    _write(path, data)


def get_key(path: Path, provider: str) -> str | None:
    if sys.platform != "win32":
        return _memory.get(provider)
    value = _read(path).get(provider)
    if not value:
        return None
    try:
        return _dpapi("CryptUnprotectData", base64.b64decode(value)).decode("utf-8")
    except (OSError, ValueError):
        return None


def delete_key(path: Path, provider: str) -> None:
    _memory.pop(provider, None)
    data = _read(path)
    if data.pop(provider, None) is not None:
        _write(path, data)


def masked(key: str | None) -> str | None:
    if not key:
        return None
    return "••••" + (key[-4:] if len(key) >= 12 else "")
