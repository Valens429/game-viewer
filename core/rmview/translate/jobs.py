"""Traducción automática en segundo plano, por lotes. Se puede cancelar y lo ya traducido queda guardado."""

from __future__ import annotations

import textwrap
import threading
from typing import Callable, Iterator

from .providers import Provider, ProviderError, RateLimited, Refused

CONTEXT = 6  # líneas anteriores que ve un LLM
WAITS = (30, 60, 120, 300)  # segundos de espera ante "demasiados pedidos"; después se rinde
GIVE_UP = 8  # textos sueltos fallidos sin ninguno bueno: el problema es el modelo, no los textos


def prepare(source: str, engine: str, kind: str) -> tuple[list[str], int]:
    """RPG Maker corta los mensajes en líneas a mano: se mandan enteros (mejor traducción) y después se vuelven a
    cortar al mismo ancho. Devuelve (partes a traducir, ancho; 0 = no cortar)."""
    if engine != "rpgmaker" or kind != "dialogo" or "\n" not in source:
        return [source], 0
    lines = source.split("\n")
    width = max(40, max(map(len, lines)))
    if lines[0].rstrip().endswith((":", ">", "】")):  # primera línea = nombre de quien habla
        return [lines[0], " ".join(lines[1:])], width
    return [" ".join(lines)], width


def rebuild(parts: list[str], width: int) -> str:
    if not width:
        return parts[0]
    return "\n".join(textwrap.fill(p, width, break_long_words=False, break_on_hyphens=False) for p in parts)


def batches(rows: list, provider: Provider):
    """`rows`: (unidad, partes, ancho). Un lote no mezcla archivos si el proveedor usa el contexto."""
    batch, texts, chars = [], 0, 0
    for row in rows:
        unit, parts, _ = row
        size = sum(map(len, parts))
        scene_change = provider.llm and batch and batch[-1][0].file != unit.file
        if batch and (scene_change or texts + len(parts) > provider.max_texts or chars + size > provider.max_chars):
            yield batch
            batch, texts, chars = [], 0, 0
        batch.append(row)
        texts += len(parts)
        chars += size
    if batch:
        yield batch


class Job:
    def __init__(self, provider: Provider, units: list, engine: str, source: str, target: str,
                 save: Callable[[dict[str, str]], None], all_units: list | None = None,
                 saved: dict[str, str] | None = None):
        self.provider, self.units, self.engine = provider, units, engine
        self.source, self.target, self.save = source, target, save
        self.order = all_units or units  # para buscar lo que se dijo antes
        self.known = dict(saved or {})
        self.done = 0
        self.skipped = 0  # quedaron pendientes porque el modelo no los tradujo
        self.waiting = 0  # segundos de la espera en curso
        self.pause = provider.pause
        self.error: str | None = None
        self.running = True
        self.cancelled = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def state(self) -> dict:
        return {"running": self.running, "done": self.done, "total": len(self.units), "error": self.error,
                "cancelled": self.cancelled.is_set(), "waiting": self.waiting, "skipped": self.skipped}

    def _previous(self, first) -> list[tuple[str, str]]:
        index = next(i for i, u in enumerate(self.order) if u.id == first.id)
        before = self.order[max(0, index - CONTEXT):index]
        return [(u.source, self.known.get(u.id, "")) for u in before if u.file == first.file]

    def _translate(self, items: list[dict], previous: list) -> list | None:
        """Un lote, esperando lo que haga falta si el servicio pide calma. None = se canceló."""
        for wait in (*WAITS, None):
            try:
                return self.provider.translate_items(items, self.engine, self.source, self.target, previous)
            except RateLimited as exc:
                if wait is None:
                    raise ProviderError("El servicio sigue pidiendo esperar. Lo traducido quedó guardado: probá en "
                                        "unas horas o usá otro servicio")
                self.pause = min(max(self.pause * 2, 1.0), 10.0) if self.pause else 0.0
                self.waiting = max(wait, min(exc.retry_after, 600))
                yield self.waiting
                self.waiting = 0
                if self.cancelled.is_set():
                    return None

    def _run(self) -> None:
        for delay in self.steps():
            self.cancelled.wait(delay)

    def steps(self) -> Iterator[float]:
        """Traduce lote a lote; entre uno y otro devuelve cuántos segundos hay que esperar."""
        try:
            # nombres fijados en el glosario: no hace falta preguntarle a nadie
            fixed = {u.id: self.provider.glossary[u.source] for u in self.units if u.source in self.provider.glossary}
            if fixed:
                self.save(fixed)
                self.known.update(fixed)
                self.done += len(fixed)
            rows = [(u, *prepare(u.source, self.engine, u.kind)) for u in self.units if u.id not in fixed]
            pending = list(batches(rows, self.provider))
            first, translated_any, failed = True, False, 0
            while pending:
                batch = pending.pop(0)
                yield 0 if first else self.pause
                if self.cancelled.is_set():
                    break
                first = False
                items = [{"text": p, "kind": u.kind, "speaker": u.speaker} for u, parts, _ in batch for p in parts]
                previous = self._previous(batch[0][0]) if self.provider.llm else []
                try:
                    translated = yield from self._translate(items, previous)
                except Refused as exc:
                    if len(batch) > 1:  # se parte para aislar los textos problemáticos
                        half = len(batch) // 2
                        pending[:0] = [batch[:half], batch[half:]]
                        continue
                    failed += 1
                    if failed >= GIVE_UP and not translated_any:
                        raise ProviderError(str(exc))
                    self.skipped += 1
                    self.done += 1
                    continue
                if translated is None:
                    break
                answers, new = iter(translated), {}
                for unit, parts, width in batch:
                    got = [next(answers) for _ in parts]
                    if all(got):  # lo que el modelo se salteó queda pendiente
                        new[unit.id] = rebuild(got, width)
                translated_any = translated_any or bool(new)
                self.save(new)
                self.known.update(new)
                self.done += len(batch)
                self.skipped += len(batch) - len(new)
        except ProviderError as exc:
            self.error = str(exc)
        except Exception:  # noqa: BLE001 - sin detalles: podrían incluir la clave
            self.error = "La traducción se cortó por un error inesperado"
        finally:
            self.running = False
