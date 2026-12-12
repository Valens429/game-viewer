"""Lo que comparten el servidor local y la versión del navegador."""

from __future__ import annotations

def meta_of(aid: str, ir: dict) -> dict:
    g, s = ir["game"], ir["stats"]
    return {
        "id": aid, "name": g["name"], "version": g.get("version"), "origin": g.get("origin"),
        "analyzed_at": g.get("analyzed_at"), "words": s["words"], "labels": s["labels"],
        "menus": s["menus"], "endings": s["endings"],
        "errors": sum(1 for w in ir["warnings"] if w["level"] == "error"),
        "source_path": g.get("source_path"),
    }


MEDIA_TYPES = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
    ".avif": "image/avif", ".gif": "image/gif", ".bmp": "image/bmp", ".svg": "image/svg+xml",
    ".ogg": "audio/ogg", ".opus": "audio/ogg", ".mp3": "audio/mpeg", ".wav": "audio/wav",
    ".flac": "audio/flac", ".m4a": "audio/mp4", ".webm": "video/webm", ".mp4": "video/mp4",
    ".ogv": "video/ogg", ".ttf": "font/ttf", ".otf": "font/otf",
}
