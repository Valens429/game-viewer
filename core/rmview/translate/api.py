"""Rutas `/api/analyses/{id}/translation…` del servidor local."""

from __future__ import annotations

import csv
import hashlib
import json
import threading
from pathlib import Path
from typing import Callable

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel

from ..loader import open_game
from . import fonts, keys
from . import Catalog, Unsupported, extract
from .csvio import from_csv, to_csv
from .jobs import Job
from .llm import Claude, OpenAICompatible, check_url
from .patch import build_patch, game_fonts
from .protect import problems
from .providers import PROVIDERS, ProviderError
from .store import Store


LANGS = ("es", "en", "pt", "fr", "it", "de", "ja", "ko", "zh", "ru")


class Translation(BaseModel):
    target: str


PROVIDERS.update({p.id: p for p in (Claude, OpenAICompatible)})


class Key(BaseModel):
    key: str
    url: str | None = None  # API compatible con OpenAI: la clave solo se manda a la dirección con la que se guardó


class Glossary(BaseModel):
    terms: dict[str, str]


class FontChoice(BaseModel):
    id: str  # "" = la del juego, "dejavu" o "system:archivo.ttf"


class AutoRequest(BaseModel):
    provider: str
    source: str = "auto"
    lang: str = "es"
    names: bool = False  # los nombres propios no se traducen salvo que se pida
    model: str | None = None
    url: str | None = None


def register(app: FastAPI, data_dir: Callable[[], Path], check_id: Callable[[str], Path]) -> None:
    cache: dict[str, tuple[Catalog, str]] = {}  # los últimos 3 juegos: textos y ruta
    jobs: dict[str, Job] = {}  # el último de cada juego
    lock = threading.Lock()

    def keys_file() -> Path:
        return data_dir().parent / "keys.json"

    def check_lang(lang: str) -> str:
        if lang not in LANGS:
            raise HTTPException(400, "Idioma no admitido")
        return lang

    def open_catalog(aid: str, lang: str = "es") -> tuple[Catalog, Store]:
        check_lang(lang)
        ir = check_id(aid)
        if aid not in cache:
            meta = json.loads((ir.parent / f"{aid}.meta.json").read_text(encoding="utf-8"))
            path = meta.get("source_path")
            if not path:
                raise HTTPException(400, "Para traducir, abrí el juego por la ruta de su carpeta")
            try:
                src = open_game(path)
                try:
                    cat = extract(src)
                finally:
                    src.close()
            except FileNotFoundError:
                raise HTTPException(404, f"El juego ya no está en {path}")
            except (Unsupported, ValueError) as exc:
                raise HTTPException(400, str(exc))
            cache[aid] = (cat, path)
            while len(cache) > 3:
                cache.pop(next(iter(cache)))
        cat, path = cache[aid]
        return cat, Store(data_dir().parent / "translations", cat.engine, path, lang)

    def view(row: dict, target: str, engine: str) -> dict:
        found = problems(row["source"], target, engine) if target else []
        status = "problema" if found else "traducida" if target else "pendiente"
        return dict(row, target=target, status=status, problems=found)

    @app.get("/api/analyses/{aid}/translation")
    def get_translation(aid: str, lang: str = "es"):
        with lock:
            cat, store = open_catalog(aid, lang)
            saved = store.load()
        return {
            "engine": cat.engine,
            "warnings": cat.warnings,
            "entries": [view(r, saved.get(r["id"], ""), cat.engine) for r in cat.rows()],
        }

    # ------------------------------------------------------------- glosario

    @app.get("/api/analyses/{aid}/translation/glossary")
    def get_glossary(aid: str, lang: str = "es"):
        with lock:
            return {"terms": open_catalog(aid, lang)[1].glossary()}

    @app.put("/api/analyses/{aid}/translation/glossary")
    def put_glossary(aid: str, body: Glossary, lang: str = "es"):
        terms = {a.strip(): b.strip() for a, b in body.terms.items() if a.strip() and b.strip()}
        if len(terms) > 500 or any(len(a) > 100 or len(b) > 100 for a, b in terms.items()):
            raise HTTPException(400, "El glosario es demasiado grande")
        with lock:
            open_catalog(aid, lang)[1].save_glossary(terms)
        return {"terms": terms}

    # ------------------------------------------------------------- letra del parche

    def font_state(aid: str, lang: str) -> dict:
        with lock:
            cat, store = open_catalog(aid, lang)
            path = cache[aid][1]
            wanted = fonts.SAMPLES.get(lang, "") + "".join(store.load().values())
            selected = store.font()
        game = []
        try:
            src = open_game(path)
            try:
                for rel in game_fonts(src):
                    try:
                        chars = fonts.read(src.read_bytes(rel))[1]
                    except ValueError:
                        continue
                    game.append({"file": rel, "missing": fonts.missing(chars, wanted)})
            finally:
                src.close()
        except FileNotFoundError:
            raise HTTPException(404, f"El juego ya no está en {path}")
        if selected:
            gaps: list[str] = []
            if selected["id"] != "dejavu":
                try:
                    gaps = fonts.missing(fonts.read(Path(selected["path"]).read_bytes())[1], wanted)
                except (OSError, ValueError):
                    selected = None  # el archivo ya no está
            if selected:
                selected = {"id": selected["id"], "name": selected["name"], "missing": gaps}
        return {"selected": selected, "game": game, "builtin": cat.engine == "renpy",
                "system": [{"id": f"system:{k}", "name": name} for k, (name, _) in fonts.system_fonts().items()]}

    @app.get("/api/analyses/{aid}/translation/font")
    def get_font(aid: str, lang: str = "es"):
        return font_state(aid, lang)

    @app.put("/api/analyses/{aid}/translation/font")
    def choose_font(aid: str, body: FontChoice, lang: str = "es"):
        with lock:
            cat, store = open_catalog(aid, lang)
            font = None
            if body.id == "dejavu" and cat.engine == "renpy":
                font = {"id": "dejavu", "name": "DejaVu Sans", "path": None}
            elif body.id.startswith("system:"):
                found = fonts.system_fonts().get(body.id.removeprefix("system:"))
                if not found:
                    raise HTTPException(404, "Esa letra no está instalada")
                font = {"id": body.id, "name": found[0], "path": str(found[1])}
            elif body.id:
                raise HTTPException(400, "Esa letra no está instalada")
            store.save_font(font)
        return font_state(aid, lang)

    @app.post("/api/analyses/{aid}/translation/font")
    def upload_font(aid: str, file: UploadFile = File(...), lang: str = "es"):
        data = file.file.read(30_000_001)
        if len(data) > 30_000_000:
            raise HTTPException(400, "La letra pesa demasiado")
        try:
            name = fonts.read(data)[0]
        except ValueError:
            raise HTTPException(400, "Ese archivo no es una letra .ttf u .otf")
        with lock:
            store = open_catalog(aid, lang)[1]
            folder = store.path.parent / "fonts"
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / f"{hashlib.sha1(data).hexdigest()[:16]}.{'otf' if data[:4] == b'OTTO' else 'ttf'}"
            target.write_bytes(data)
            store.save_font({"id": "file", "name": name or Path(file.filename or "letra").stem, "path": str(target)})
        return font_state(aid, lang)

    @app.put("/api/analyses/{aid}/translation/{uid}")
    def put_translation(aid: str, uid: str, body: Translation, lang: str = "es"):
        with lock:
            cat, store = open_catalog(aid, lang)
            unit = cat.units.get(uid)
            if unit is None:
                raise HTTPException(404, "Texto no encontrado")
            saved = store.load()
            if body.target.strip():
                saved[uid] = body.target
            else:
                saved.pop(uid, None)
            store.save(saved)
        return view(vars(unit), saved.get(uid, ""), cat.engine)

    @app.get("/api/analyses/{aid}/translation.csv")
    def export_csv(aid: str, lang: str = "es"):
        with lock:
            cat, store = open_catalog(aid, lang)
            data = to_csv(cat.rows(), store.load())
        return Response(data, media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="traduccion-{aid}.csv"'})

    @app.get("/api/analyses/{aid}/translation.zip")
    def export_patch(aid: str, lang: str = "es"):
        with lock:
            cat, store = open_catalog(aid, lang)
            path = cache[aid][1]
            font = store.font()
            table = {uid: t for uid, t in store.load().items()
                     if uid in cat.units and not problems(cat.units[uid].source, t, cat.engine)}
        if not table:
            raise HTTPException(400, "Todavía no hay textos traducidos sin problemas")
        chosen = None
        if font and font["id"] == "dejavu":
            chosen = ("DejaVuSans.ttf", None)
        elif font:
            try:
                raw = Path(font["path"]).read_bytes()
            except OSError:
                raise HTTPException(400, "La letra elegida ya no está: elegí otra")
            chosen = (f"gameviewer_font.{'otf' if raw[:4] == b'OTTO' else 'ttf'}", raw)
        try:
            src = open_game(path)
            try:
                data = build_patch(src, cat, table, chosen)
            finally:
                src.close()
        except FileNotFoundError:
            raise HTTPException(404, f"El juego ya no está en {path}")
        except (Unsupported, ValueError) as exc:
            raise HTTPException(400, str(exc))
        return Response(data, media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="traduccion-{lang}.zip"'})

    @app.post("/api/analyses/{aid}/translation/import")
    def import_csv(aid: str, file: UploadFile = File(...), lang: str = "es"):
        try:
            incoming = from_csv(file.file.read())
        except (ValueError, csv.Error) as exc:
            raise HTTPException(400, f"No se pudo leer el CSV: {exc}")
        with lock:
            cat, store = open_catalog(aid, lang)
            known = {uid: t for uid, t in incoming.items() if uid in cat.units}
            saved = store.load()
            saved.update(known)
            store.save(saved)
        bad = sum(1 for uid, t in known.items() if problems(cat.units[uid].source, t, cat.engine))
        return {"imported": len(known), "unknown": len(incoming) - len(known), "problems": bad}

    # ------------------------------------------------------------- claves

    def takes_key(cls) -> bool:
        return cls.needs_key or cls.id == OpenAICompatible.id  # ahí es opcional

    def credentials(cls) -> tuple[str | None, str | None]:
        """(clave, dirección) guardadas."""
        value = keys.get_key(keys_file(), cls.id) if takes_key(cls) else None
        if value and cls.id == OpenAICompatible.id:
            data = json.loads(value)
            return data["key"], data["url"]
        return value, None

    @app.get("/api/translators")
    def translators():
        out = []
        for p in PROVIDERS.values():
            key, url = credentials(p)
            out.append({"id": p.id, "name": p.name, "needs_key": p.needs_key, "takes_key": takes_key(p),
                        "key": keys.masked(key), "llm": p.llm, "models": list(p.models),
                        "url": url or getattr(p, "default_url", None)})
        return out

    def with_key(provider: str) -> None:
        if provider not in PROVIDERS or not takes_key(PROVIDERS[provider]):
            raise HTTPException(404, "Servicio no encontrado")

    @app.put("/api/translators/{provider}/key")
    def put_key(provider: str, body: Key):
        with_key(provider)
        key = body.key.strip()
        if not key or not key.isascii() or any(c.isspace() for c in key):
            raise HTTPException(400, "Eso no parece una clave de API")
        stored = key
        if provider == OpenAICompatible.id:
            try:
                url = check_url(body.url or OpenAICompatible.default_url)
            except ProviderError as exc:
                raise HTTPException(400, str(exc))
            stored = json.dumps({"key": key, "url": url})
        with lock:
            keys.set_key(keys_file(), provider, stored)
        return {"key": keys.masked(key)}

    @app.delete("/api/translators/{provider}/key")
    def remove_key(provider: str):
        with_key(provider)
        with lock:
            keys.delete_key(keys_file(), provider)
        return {"ok": True}

    # ------------------------------------------------------------- traducción automática

    idle = {"running": False, "done": 0, "total": 0, "error": None, "cancelled": False}

    @app.post("/api/analyses/{aid}/translation/auto")
    def start_auto(aid: str, body: AutoRequest):
        cls = PROVIDERS.get(body.provider)
        if cls is None:
            raise HTTPException(404, "Servicio no encontrado")
        if body.source != "auto":
            check_lang(body.source)
        key, url = credentials(cls)
        if cls.needs_key and not key:
            raise HTTPException(400, "Primero guardá tu clave de ese servicio")
        model = (body.model or "").strip() or cls.default_model
        if cls.id == OpenAICompatible.id:
            if not model:
                raise HTTPException(400, "Escribí el nombre del modelo")
            try:
                asked = check_url(body.url or url or cls.default_url)
            except ProviderError as exc:
                raise HTTPException(400, str(exc))
            if asked != url:
                key = None  # la clave guardada es de otra dirección
            url = asked
        with lock:
            if aid in jobs and jobs[aid].running:
                raise HTTPException(409, "Ya hay una traducción en marcha para este juego")
            cat, store = open_catalog(aid, body.lang)
            saved = store.load()
            glossary = store.glossary()
            units = [u for u in cat.units.values()
                     if u.id not in saved and (body.names or u.kind != "nombre" or u.source in glossary)]

            def save(new: dict[str, str]) -> None:
                with lock:
                    current = store.load()
                    for uid, text in new.items():
                        current.setdefault(uid, text)  # no pisa lo que se escribió a mano mientras tanto
                    store.save(current)

            provider = cls(key, glossary=glossary, model=model, url=url)
            job = jobs[aid] = Job(provider, units, cat.engine, body.source, body.lang, save,
                                  all_units=list(cat.units.values()), saved=saved)
            job.thread.start()
        return job.state()

    @app.get("/api/analyses/{aid}/translation/auto")
    def auto_state(aid: str):
        return jobs[aid].state() if aid in jobs else idle

    @app.delete("/api/analyses/{aid}/translation/auto")
    def cancel_auto(aid: str):
        if aid not in jobs:
            return idle
        jobs[aid].cancelled.set()
        return jobs[aid].state()
