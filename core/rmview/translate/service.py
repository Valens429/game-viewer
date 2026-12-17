"""Las operaciones de traducción, sin servidor web: las usan la app de escritorio (`api.py`) y la web (`web.py`)."""

from __future__ import annotations

import csv
import hashlib
import json
import threading
from pathlib import Path
from typing import Callable, ContextManager

from ..loader import GameSource
from . import Catalog, Unsupported, extract, fonts, keys, preview
from .csvio import from_csv, to_csv
from .jobs import Job
from .llm import OpenAICompatible, check_url
from .patch import build_patch, game_fonts, resizable
from .protect import problems
from .providers import Provider, ProviderError
from .store import Store

LANGS = ("es", "en", "pt", "fr", "it", "de", "ja", "ko", "zh", "ru")

IDLE = {"running": False, "done": 0, "total": 0, "error": None, "cancelled": False, "waiting": 0, "skipped": 0}


class ServiceError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class Service:
    """`data`: dónde guardar. `open_source(aid)`: el juego abierto. `game_key(aid)`: qué juego es (no cambia entre
    sesiones). `launch(aid, job)`: cómo se ejecuta una traducción automática."""

    def __init__(self, data: Callable[[], Path], open_source: Callable[[str], ContextManager[GameSource]],
                 game_key: Callable[[str], str], providers: dict[str, type[Provider]],
                 launch: Callable[[str, Job], None]):
        self.data, self.open_source, self.game_key = data, open_source, game_key
        self.providers, self.launch = providers, launch
        self.cache: dict[str, Catalog] = {}  # los textos de los últimos 3 juegos
        self.jobs: dict[str, Job] = {}  # el último de cada juego
        self.lock = threading.Lock()

    def forget(self, aid: str) -> None:
        with self.lock:
            self.cache.pop(aid, None)

    # ------------------------------------------------------------- textos

    def _catalog(self, aid: str, lang: str = "es") -> tuple[Catalog, Store]:
        if lang not in LANGS:
            raise ServiceError(400, "Idioma no admitido")
        key = self.game_key(aid)
        if aid not in self.cache:
            try:
                with self.open_source(aid) as src:
                    cat = extract(src)
            except (Unsupported, ValueError) as exc:
                raise ServiceError(400, str(exc))
            self.cache[aid] = cat
            while len(self.cache) > 3:
                self.cache.pop(next(iter(self.cache)))
        cat = self.cache[aid]
        return cat, Store(self.data() / "translations", cat.engine, key, lang)

    @staticmethod
    def _view(row: dict, target: str, engine: str) -> dict:
        found = problems(row["source"], target, engine) if target else []
        status = "problema" if found else "traducida" if target else "pendiente"
        return dict(row, target=target, status=status, problems=found)

    def get(self, aid: str, lang: str) -> dict:
        with self.lock:
            cat, store = self._catalog(aid, lang)
            saved = store.load()
        return {"engine": cat.engine, "warnings": cat.warnings,
                "entries": [self._view(r, saved.get(r["id"], ""), cat.engine) for r in cat.rows()]}

    def put(self, aid: str, uid: str, target: str, lang: str) -> dict:
        with self.lock:
            cat, store = self._catalog(aid, lang)
            unit = cat.units.get(uid)
            if unit is None:
                raise ServiceError(404, "Texto no encontrado")
            saved = store.load()
            if target.strip():
                saved[uid] = target
            else:
                saved.pop(uid, None)
            store.save(saved)
        return self._view(vars(unit), saved.get(uid, ""), cat.engine)

    def export_csv(self, aid: str, lang: str) -> bytes:
        with self.lock:
            cat, store = self._catalog(aid, lang)
            return to_csv(cat.rows(), store.load())

    def import_csv(self, aid: str, data: bytes, lang: str) -> dict:
        try:
            incoming = from_csv(data)
        except (ValueError, csv.Error) as exc:
            raise ServiceError(400, f"No se pudo leer el CSV: {exc}")
        with self.lock:
            cat, store = self._catalog(aid, lang)
            known = {uid: t for uid, t in incoming.items() if uid in cat.units}
            saved = store.load()
            saved.update(known)
            store.save(saved)
        bad = sum(1 for uid, t in known.items() if problems(cat.units[uid].source, t, cat.engine))
        return {"imported": len(known), "unknown": len(incoming) - len(known), "problems": bad}

    def patch(self, aid: str, lang: str) -> bytes:
        with self.lock:
            cat, store = self._catalog(aid, lang)
            font, scale = store.font(), store.font_scale()
            table = {uid: t for uid, t in store.load().items()
                     if uid in cat.units and not problems(cat.units[uid].source, t, cat.engine)}
        if not table:
            raise ServiceError(400, "Todavía no hay textos traducidos sin problemas")
        chosen = None
        if font and font["id"] == "dejavu":
            chosen = ("DejaVuSans.ttf", None)
        elif font:
            try:
                raw = Path(font["path"]).read_bytes()
            except OSError:
                raise ServiceError(400, "La letra elegida ya no está: elegí otra")
            chosen = (f"gameviewer_font.{'otf' if raw[:4] == b'OTTO' else 'ttf'}", raw)
        try:
            with self.open_source(aid) as src:
                return build_patch(src, cat, table, chosen, scale)
        except (Unsupported, ValueError) as exc:
            raise ServiceError(400, str(exc))

    # ------------------------------------------------------------- glosario

    def get_glossary(self, aid: str, lang: str) -> dict:
        with self.lock:
            return {"terms": self._catalog(aid, lang)[1].glossary()}

    def put_glossary(self, aid: str, terms: dict[str, str], lang: str) -> dict:
        terms = {a.strip(): b.strip() for a, b in terms.items() if a.strip() and b.strip()}
        if len(terms) > 500 or any(len(a) > 100 or len(b) > 100 for a, b in terms.items()):
            raise ServiceError(400, "El glosario es demasiado grande")
        with self.lock:
            self._catalog(aid, lang)[1].save_glossary(terms)
        return {"terms": terms}

    # ------------------------------------------------------------- letra del parche

    def get_font(self, aid: str, lang: str) -> dict:
        with self.lock:
            cat, store = self._catalog(aid, lang)
            saved = store.load()
            wanted = fonts.SAMPLES.get(lang, "") + "".join(saved.values())
            sample = preview.sample([(cat.units[u].source, t) for u, t in saved.items() if u in cat.units])
            selected, scale = store.font(), store.font_scale()
        game = []
        with self.open_source(aid) as src:
            can_resize = resizable(src, cat.engine)
            view = preview.view(src, cat.engine)[0]
            for rel in game_fonts(src):
                try:
                    chars = fonts.read(src.read_bytes(rel))[1]
                except ValueError:
                    continue
                game.append({"file": rel, "missing": fonts.missing(chars, wanted)})
        if selected:
            gaps: list[str] = []
            if selected["id"] != "dejavu":
                try:
                    gaps = fonts.missing(fonts.read(Path(selected["path"]).read_bytes())[1], wanted)
                except (OSError, ValueError):
                    selected = None  # el archivo ya no está
            if selected:
                selected = {"id": selected["id"], "name": selected["name"], "missing": gaps}
        return {"selected": selected, "scale": scale, "resizable": can_resize, "view": view, "sample": sample, "game": game, "builtin": cat.engine == "renpy",
                "system": [{"id": f"system:{k}", "name": name} for k, (name, _) in fonts.system_fonts().items()]}

    def preview_font(self, aid: str, lang: str) -> bytes:
        """La letra con la que se va a ver el texto: la elegida o, si no, la del juego."""
        with self.lock:
            cat, store = self._catalog(aid, lang)
            selected = store.font()
        try:
            if selected and selected.get("path"):
                return Path(selected["path"]).read_bytes()
            if not selected:
                with self.open_source(aid) as src:
                    rel = preview.view(src, cat.engine)[1]
                    if rel:
                        return src.read_bytes(rel)
        except (OSError, KeyError):
            pass
        raise ServiceError(404, "No hay una letra para la vista previa")

    def set_font_scale(self, aid: str, scale: float, lang: str) -> dict:
        if not 0.8 <= scale <= 2:
            raise ServiceError(400, "Ese tamaño de letra no es válido")
        with self.lock:
            self._catalog(aid, lang)[1].save_font_scale(scale)
        return self.get_font(aid, lang)

    def choose_font(self, aid: str, font_id: str, lang: str) -> dict:
        with self.lock:
            cat, store = self._catalog(aid, lang)
            font = None
            if font_id == "dejavu" and cat.engine == "renpy":
                font = {"id": "dejavu", "name": "DejaVu Sans", "path": None}
            elif font_id.startswith("system:"):
                found = fonts.system_fonts().get(font_id.removeprefix("system:"))
                if not found:
                    raise ServiceError(404, "Esa letra no está instalada")
                font = {"id": font_id, "name": found[0], "path": str(found[1])}
            elif font_id:
                raise ServiceError(400, "Esa letra no está instalada")
            store.save_font(font)
        return self.get_font(aid, lang)

    def upload_font(self, aid: str, data: bytes, filename: str, lang: str) -> dict:
        if len(data) > 30_000_000:
            raise ServiceError(400, "La letra pesa demasiado")
        try:
            name = fonts.read(data)[0]
        except ValueError:
            raise ServiceError(400, "Ese archivo no es una letra .ttf u .otf")
        with self.lock:
            store = self._catalog(aid, lang)[1]
            folder = store.path.parent / "fonts"
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / f"{hashlib.sha1(data).hexdigest()[:16]}.{'otf' if data[:4] == b'OTTO' else 'ttf'}"
            target.write_bytes(data)
            store.save_font({"id": "file", "name": name or Path(filename or "letra").stem, "path": str(target)})
        return self.get_font(aid, lang)

    # ------------------------------------------------------------- claves

    def _keys_file(self) -> Path:
        return self.data() / "keys.json"

    @staticmethod
    def _takes_key(cls) -> bool:
        return cls.needs_key or cls.id == OpenAICompatible.id  # ahí es opcional

    def _credentials(self, cls) -> tuple[str | None, str | None]:
        """(clave, dirección) guardadas."""
        value = keys.get_key(self._keys_file(), cls.id) if self._takes_key(cls) else None
        if value and cls.id == OpenAICompatible.id:
            data = json.loads(value)
            return data["key"], data["url"]
        return value, None

    def translators(self) -> list[dict]:
        out = []
        for p in self.providers.values():
            key, url = self._credentials(p)
            out.append({"id": p.id, "name": p.name, "needs_key": p.needs_key, "takes_key": self._takes_key(p),
                        "key": keys.masked(key), "llm": p.llm, "models": list(p.models),
                        "url": url or getattr(p, "default_url", None)})
        return out

    def _with_key(self, provider: str) -> None:
        if provider not in self.providers or not self._takes_key(self.providers[provider]):
            raise ServiceError(404, "Servicio no encontrado")

    def put_key(self, provider: str, key: str, url: str | None) -> dict:
        self._with_key(provider)
        key = key.strip()
        if not key or not key.isascii() or any(c.isspace() for c in key):
            raise ServiceError(400, "Eso no parece una clave de API")
        stored = key
        if provider == OpenAICompatible.id:
            try:
                url = check_url(url or OpenAICompatible.default_url)
            except ProviderError as exc:
                raise ServiceError(400, str(exc))
            stored = json.dumps({"key": key, "url": url})
        with self.lock:
            keys.set_key(self._keys_file(), provider, stored)
        return {"key": keys.masked(key)}

    def delete_key(self, provider: str) -> dict:
        self._with_key(provider)
        with self.lock:
            keys.delete_key(self._keys_file(), provider)
        return {"ok": True}

    # ------------------------------------------------------------- traducción automática

    def start(self, aid: str, provider_id: str, source: str = "auto", lang: str = "es", names: bool = False,
              model: str | None = None, url: str | None = None) -> dict:
        cls = self.providers.get(provider_id)
        if cls is None:
            raise ServiceError(404, "Servicio no encontrado")
        if source != "auto" and source not in LANGS:
            raise ServiceError(400, "Idioma no admitido")
        key, saved_url = self._credentials(cls)
        if cls.needs_key and not key:
            raise ServiceError(400, "Primero guardá tu clave de ese servicio")
        model = (model or "").strip() or cls.default_model
        if cls.id == OpenAICompatible.id:
            if not model:
                raise ServiceError(400, "Escribí el nombre del modelo")
            try:
                asked = check_url(url or saved_url or cls.default_url)
            except ProviderError as exc:
                raise ServiceError(400, str(exc))
            if asked != saved_url:
                key = None  # la clave guardada es de otra dirección
            url = asked
        with self.lock:
            if aid in self.jobs and self.jobs[aid].running:
                raise ServiceError(409, "Ya hay una traducción en marcha para este juego")
            cat, store = self._catalog(aid, lang)
            saved = store.load()
            glossary = store.glossary()
            units = [u for u in cat.units.values()
                     if u.id not in saved and (names or u.kind != "nombre" or u.source in glossary)]

            def save(new: dict[str, str]) -> None:
                with self.lock:
                    current = store.load()
                    for uid, text in new.items():
                        current.setdefault(uid, text)  # no pisa lo que se escribió a mano mientras tanto
                    store.save(current)

            provider = cls(key, glossary=glossary, model=model, url=url)
            job = self.jobs[aid] = Job(provider, units, cat.engine, source, lang, save,
                                       all_units=list(cat.units.values()), saved=saved)
        self.launch(aid, job)
        return job.state()

    def state(self, aid: str) -> dict:
        return self.jobs[aid].state() if aid in self.jobs else IDLE

    def cancel(self, aid: str) -> dict:
        if aid not in self.jobs:
            return IDLE
        self.jobs[aid].cancelled.set()
        return self.jobs[aid].state()
