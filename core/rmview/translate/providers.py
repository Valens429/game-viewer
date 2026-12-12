"""Servicios de traducción. Cada uno recibe textos con códigos y los devuelve traducidos con los mismos códigos.

Agregar otro = una subclase de `Provider` en `PROVIDERS`. Solo biblioteca estándar.
"""

from __future__ import annotations

import html
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from .protect import CODES

TIMEOUT = 60


class ProviderError(Exception):
    pass


class Refused(ProviderError):
    """El modelo no quiso o no pudo con este lote; puede que con menos textos sí."""


class RateLimited(ProviderError):
    """"Demasiados pedidos": no es un error definitivo, el trabajo espera y vuelve a intentar."""

    def __init__(self, retry_after: int = 0):
        super().__init__("El servicio pide esperar: demasiados pedidos seguidos. Probá más tarde")
        self.retry_after = retry_after


def _open(url: str, data: bytes, headers: dict[str, str], timeout: int) -> object:
    with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers), timeout=timeout) as r:
        return json.load(r)


def request(url: str, data: bytes, headers: dict[str, str], timeout: int = TIMEOUT) -> object:
    """POST que devuelve JSON. Los errores nunca incluyen la clave ni el cuerpo de la respuesta."""
    for attempt in range(4):
        try:
            return _open(url, data, headers, timeout)
        except urllib.error.HTTPError as exc:
            if exc.code == 429:  # insistir enseguida empeora el bloqueo: la espera la maneja el trabajo
                after = str(exc.headers.get("Retry-After") if exc.headers else "")
                raise RateLimited(int(after) if after.isdigit() else 0)
            if exc.code in (500, 502, 503) and attempt < 3:
                time.sleep(2 ** attempt * 2)
                continue
            if exc.code in (401, 403):
                raise ProviderError("El servicio rechazó la clave (no es válida o no tiene permiso)")
            if exc.code == 456:
                raise ProviderError("Se agotó la cuota de caracteres del servicio")
            raise ProviderError(f"El servicio respondió con el error {exc.code}")
        except TimeoutError:
            # repetir un pedido que ya tardó demasiado solo vuelve a hacer esperar (y a cargar al modelo local)
            raise ProviderError("El servicio tardó demasiado en responder")
        except (urllib.error.URLError, OSError):
            if attempt < 3:
                time.sleep(2 ** attempt)
                continue
            raise ProviderError("No se pudo conectar con el servicio (revisá la conexión)")
        except ValueError:
            raise ProviderError("El servicio respondió algo que no se entiende")


class Provider:
    id = ""
    name = ""
    needs_key = True
    max_texts = 1
    max_chars = 4000
    llm = False
    pause = 0.0  # segundos entre pedidos
    default_model: str | None = None
    models: tuple[str, ...] = ()

    def __init__(self, key: str | None = None, glossary: dict[str, str] | None = None, model: str | None = None,
                 url: str | None = None):
        self.key, self.model, self.url = key, model, url
        self.glossary = glossary or {}

    def translate_items(self, items: list[dict], engine: str, source: str, target: str,
                        previous: list[tuple[str, str]]) -> list[str | None]:
        """Los traductores automáticos clásicos no usan quién habla ni las líneas anteriores."""
        return self.translate([i["text"] for i in items], engine, source, target)

    # --- cómo se esconden los códigos para que el servicio no los toque ---
    def encode_text(self, text: str) -> str:
        return text

    def encode_code(self, number: int) -> str:
        return f"[#{number}]"

    def decode(self, text: str, codes: list[str]) -> str:
        def back(match: re.Match) -> str:
            number = int(match.group(1))
            return codes[number] if number < len(codes) else match.group(0)

        return re.sub(r"[\[［]\s*[#＃]\s*(\d+)\s*[\]］]", back, text)

    def mask(self, text: str, engine: str) -> tuple[str, list[str]]:
        # los saltos de línea que llegan hasta acá son parte del formato: viajan como un código más. Los términos del
        # glosario también se esconden, y al volver se ponen ya traducidos.
        terms = [_term(t) for t in sorted(self.glossary, key=len, reverse=True)]
        pattern = re.compile("|".join([CODES[engine].pattern, r"\n", *terms]))
        out, codes, last = [], [], 0
        for match in pattern.finditer(text):
            out.append(self.encode_text(text[last:match.start()]))
            out.append(self.encode_code(len(codes)))
            codes.append(self.glossary.get(match.group(0), match.group(0)))
            last = match.end()
        out.append(self.encode_text(text[last:]))
        return "".join(out), codes

    def send(self, texts: list[str], source: str, target: str) -> list[str]:
        raise NotImplementedError

    def translate(self, texts: list[str], engine: str, source: str, target: str) -> list[str]:
        masked = [self.mask(t, engine) for t in texts]
        answers = self.send([m for m, _ in masked], source, target)
        if len(answers) != len(texts):
            raise ProviderError("El servicio devolvió menos textos de los pedidos")
        return [self.decode(a, codes) for a, (_, codes) in zip(answers, masked)]


def _term(term: str) -> str:
    """El término como palabra entera (en chino o japonés no hay espacios, así que ahí no se exige)."""

    def edge(char: str) -> bool:
        return char.isalnum() and ord(char) < 0x2E80

    return (r"(?<!\w)" if edge(term[0]) else "") + re.escape(term) + (r"(?!\w)" if edge(term[-1]) else "")


class GoogleFree(Provider):
    """Un endpoint público de Google Translate: sin clave y no oficial. Admite varios textos por pedido, y cuantos
    menos pedidos, más tarda en aparecer el "demasiados pedidos"."""

    id, name, needs_key = "google_free", "Google Translate (gratis, sin clave)", False
    max_texts, max_chars = 40, 1800
    pause = 1.0

    def send(self, texts, source, target):
        query = urllib.parse.urlencode({"client": "gtx", "sl": source, "tl": target})
        data = request(f"https://translate.googleapis.com/translate_a/t?{query}",
                       urllib.parse.urlencode([("q", t) for t in texts]).encode(),
                       {"Content-Type": "application/x-www-form-urlencoded", "User-Agent": "Mozilla/5.0"})
        # con idioma "auto" cada respuesta viene como [traducción, idioma detectado]
        out = [r[0] if isinstance(r, list) and r else r for r in data] if isinstance(data, list) else []
        if len(out) != len(texts) or not all(isinstance(t, str) for t in out):
            raise ProviderError("Google cambió la respuesta del servicio gratuito: usá otro método")
        return out


class GoogleCloud(Provider):
    id, name = "google_cloud", "Google Cloud Translation (con tu clave)"
    max_texts, max_chars = 100, 5000

    def encode_text(self, text):
        return html.escape(text, quote=False)

    def encode_code(self, number):
        return f'<span translate="no">{number}</span>'

    def decode(self, text, codes):
        def back(match: re.Match) -> str:
            number = int(match.group(1))
            # se escapa para que el `unescape` final no cambie un código que ya traía `&`
            return html.escape(codes[number], quote=False) if number < len(codes) else match.group(0)

        return html.unescape(re.sub(r'<span translate="no">\s*(\d+)\s*</span>', back, text))

    def send(self, texts, source, target):
        body = {"q": texts, "target": target, "format": "html"}
        if source != "auto":
            body["source"] = source
        data = request("https://translation.googleapis.com/language/translate/v2", json.dumps(body).encode(),
                       {"Content-Type": "application/json", "X-goog-api-key": self.key or ""})
        try:
            return [t["translatedText"] for t in data["data"]["translations"]]
        except (TypeError, KeyError):
            raise ProviderError("El servicio respondió algo que no se entiende")


class DeepL(Provider):
    id, name = "deepl", "DeepL (con tu clave)"
    max_texts, max_chars = 50, 20000
    TARGETS = {"en": "EN-US", "pt": "PT-BR"}

    def encode_text(self, text):
        return html.escape(text, quote=False)

    def encode_code(self, number):
        return f"<x>{number}</x>"

    def decode(self, text, codes):
        def back(match: re.Match) -> str:
            number = int(match.group(1))
            return html.escape(codes[number], quote=False) if number < len(codes) else match.group(0)

        return html.unescape(re.sub(r"<x>\s*(\d+)\s*</x>", back, text))

    def send(self, texts, source, target):
        host = "api-free.deepl.com" if (self.key or "").endswith(":fx") else "api.deepl.com"
        body = {"text": texts, "target_lang": self.TARGETS.get(target, target.upper()),
                "tag_handling": "xml", "ignore_tags": ["x"]}
        if source != "auto":
            body["source_lang"] = source.upper()
        data = request(f"https://{host}/v2/translate", json.dumps(body).encode(),
                       {"Content-Type": "application/json", "Authorization": f"DeepL-Auth-Key {self.key}"})
        try:
            return [t["text"] for t in data["translations"]]
        except (TypeError, KeyError):
            raise ProviderError("El servicio respondió algo que no se entiende")


PROVIDERS: dict[str, type[Provider]] = {p.id: p for p in (GoogleFree, GoogleCloud, DeepL)}
