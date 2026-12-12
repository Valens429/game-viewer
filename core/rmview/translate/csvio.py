"""Exportar e importar CSV para traducir fuera del visor."""

from __future__ import annotations

import csv
import io

COLUMNS = ["id", "kind", "speaker", "file", "source", "translation"]
_FORMULA = ("=", "+", "-", "@")


def _guard(value: str) -> str:
    """Excel ejecutaría como fórmula un texto del juego que empiece así."""
    return "'" + value if value.startswith(_FORMULA) else value


def _unguard(value: str) -> str:
    return value[1:] if value.startswith("'") and value[1:].startswith(_FORMULA) else value


def to_csv(rows: list[dict], translations: dict[str, str]) -> bytes:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(COLUMNS)
    for r in rows:
        w.writerow([r["id"], r["kind"], _guard(r["speaker"] or ""), r["file"], _guard(r["source"]),
                    _guard(translations.get(r["id"], ""))])
    return out.getvalue().encode("utf-8-sig")  # con BOM: Excel reconoce los acentos


def from_csv(data: bytes) -> dict[str, str]:
    """id → traducción. Las filas sin traducción se ignoran (no borran lo que había)."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", "replace")  # Excel en español guarda así el "CSV" común
    header = text.split("\n", 1)[0]
    delimiter = max(",;\t", key=header.count)
    csv.field_size_limit(10_000_000)
    reader = csv.DictReader(io.StringIO(text, newline=""), delimiter=delimiter)
    if not reader.fieldnames or not {"id", "translation"} <= set(reader.fieldnames):
        raise ValueError("El CSV tiene que tener las columnas «id» y «translation»")
    out = {}
    for row in reader:
        uid, value = (row.get("id") or "").strip(), row.get("translation") or ""
        if uid and value.strip():
            out[uid] = _unguard(value).replace("\r\n", "\n")
    return out
