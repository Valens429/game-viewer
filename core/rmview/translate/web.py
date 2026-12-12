"""La traducción en el navegador (Pyodide): las mismas rutas que `api.py`, sin servidor ni hilos.

Los pedidos a los servicios salen del navegador con XMLHttpRequest, así que solo funcionan los que lo permiten.
Las traducciones se guardan en `/data`, que la página respalda en el almacenamiento del navegador.
"""

from __future__ import annotations

import json
import urllib.error
from contextlib import contextmanager
from pathlib import Path

from . import providers
from .llm import OpenAICompatible
from .providers import GoogleCloud, GoogleFree
from .service import Service, ServiceError

# DeepL rechaza pedidos desde un navegador y Claude usa un paquete que acá no está: solo en la app de escritorio
PROVIDERS = {p.id: p for p in (GoogleFree, GoogleCloud, OpenAICompatible)}


def _open(url: str, data: bytes, headers: dict[str, str], timeout: int) -> object:
    """Reemplazo de `providers._open` (acá no hay sockets). Es sincrónico: corre en un worker."""
    from js import Uint8Array, XMLHttpRequest  # type: ignore[import-not-found]
    from pyodide.ffi import to_js  # type: ignore[import-not-found]

    xhr = XMLHttpRequest.new()
    try:
        xhr.open("POST", url, False)
        for name, value in headers.items():
            if name.lower() != "user-agent":  # el navegador no deja cambiarlo
                xhr.setRequestHeader(name, value)
        xhr.send(Uint8Array.new(to_js(data)))
    except Exception:  # sin conexión, o el servicio no permite pedidos desde un navegador
        raise urllib.error.URLError("red")
    if xhr.status >= 400:
        raise urllib.error.HTTPError(url, xhr.status, "", {"Retry-After": xhr.getResponseHeader("Retry-After")}, None)
    return json.loads(str(xhr.responseText))


class WebTranslation:
    """`games`: id → (juego abierto, archivos que se pueden servir), el mismo diccionario que usa `webapi`."""

    def __init__(self, games: dict, data: str = "/data"):
        self.games = games
        self.steps: dict = {}
        self.service = Service(lambda: Path(data), self._source, self._key, PROVIDERS, self._launch)

    @staticmethod
    def use_browser_requests() -> None:
        providers._open = _open

    @contextmanager
    def _source(self, aid: str):
        if aid not in self.games:
            raise ServiceError(404, "Análisis no encontrado")
        yield self.games[aid][0]  # no se cierra: lo usa el visor

    def _key(self, aid: str) -> str:
        with self._source(aid) as src:
            return f"web:{src.origin}:{src.name}"

    def _launch(self, aid: str, job) -> None:
        self.steps[aid] = job.steps()

    def step(self, aid: str) -> float:
        """Avanza la traducción un paso. Devuelve cuántos segundos esperar antes del próximo, o -1 si terminó."""
        steps = self.steps.get(aid)
        if steps is None:
            return -1
        try:
            return next(steps)
        except StopIteration:
            del self.steps[aid]
            return -1

    def handle(self, method: str, parts: list[str], query: dict, body: bytes = b"", filename: str = ""):
        """`parts`: la ruta sin `api`. Devuelve (tipo de contenido, cuerpo)."""
        s, lang = self.service, query.get("lang", "es")

        def data() -> dict:
            return json.loads(body or b"{}")

        def answer(value):
            return "application/json", json.dumps(value, ensure_ascii=False)

        if parts[0] == "translators":
            if len(parts) == 1:
                return answer(s.translators())
            if method == "DELETE":
                return answer(s.delete_key(parts[1]))
            return answer(s.put_key(parts[1], data().get("key", ""), data().get("url")))

        aid, what, rest = parts[1], parts[2], parts[3:]
        if what == "translation.csv":
            return "text/csv; charset=utf-8", s.export_csv(aid, lang)
        if what == "translation.zip":
            return "application/zip", s.patch(aid, lang)
        if not rest:
            return answer(s.get(aid, lang))
        if rest[0] == "glossary":
            return answer(s.put_glossary(aid, data()["terms"], lang) if method == "PUT" else s.get_glossary(aid, lang))
        if rest[0] == "font":
            if rest[1:] == ["file"]:
                return "font/ttf", s.preview_font(aid, lang)
            if method == "POST":
                return answer(s.upload_font(aid, body, filename, lang))
            if method != "PUT":
                return answer(s.get_font(aid, lang))
            if data().get("scale") is not None:
                return answer(s.set_font_scale(aid, float(data()["scale"]), lang))
            return answer(s.choose_font(aid, data()["id"], lang))
        if rest[0] == "import":
            return answer(s.import_csv(aid, body, lang))
        if rest[0] == "auto":
            if method == "POST":
                b = data()
                return answer(s.start(aid, b["provider"], b.get("source", "auto"), b.get("lang", "es"),
                                      bool(b.get("names")), b.get("model"), b.get("url")))
            if method == "DELETE":
                s.cancel(aid)
                while self.step(aid) >= 0:  # no esperar a que venza una pausa larga
                    pass
            return answer(s.state(aid))
        return answer(s.put(aid, rest[0], data()["target"], lang))
