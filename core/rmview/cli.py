"""Línea de comandos: `rmview analyze <ruta>` y `rmview serve`."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def _summary(ir: dict) -> str:
    g, s = ir["game"], ir["stats"]
    lines = [
        f"{g['name']}" + (f" v{g['version']}" if g.get("version") else ""),
        f"  Palabras: {s['words']:,}  (~{s['reading_minutes']} min de lectura)",
        f"  Líneas de diálogo: {s['dialogue_lines']:,}",
    ]
    if g.get("engine") == "rpgmaker":
        lines += [
            f"  RPG Maker {g.get('engine_version') or ''}   Mapas: {s.get('maps', 0)}   "
            f"Páginas de eventos: {s.get('events', 0)}   Eventos comunes: {s.get('common_events', 0)}",
            f"  Decisiones: {s['menus']} ({s['choices']} opciones)   Finales: {s['endings']}",
            f"  Personajes: {s['characters']}   Variables: {s['variables']}",
        ]
    else:
        lines += [
            f"  Labels: {s['labels']}   Decisiones: {s['menus']} ({s['choices']} opciones)   Finales: {s['endings']}",
            f"  Personajes: {s['characters']}   Variables: {s['variables']}   "
            f"Scripts: {s['files_rpy']} .rpy + {s['files_compiled']} compilados"
            + (f"   .rpa: {s['archives']}" if s["archives"] else ""),
        ]
    errs = [w for w in ir["warnings"] if w["level"] == "error"]
    for w in errs:
        lines.append(f"  ! {w['message']}")
    others = len(ir["warnings"]) - len(errs)
    if others:
        lines.append(f"  ({others} avisos más; ver el JSON o el visor)")
    return "\n".join(lines)


def cmd_analyze(args: argparse.Namespace) -> int:
    from .analyze import analyze_path

    try:
        ir = analyze_path(args.path)
    except (FileNotFoundError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    if args.output:
        out = Path(args.output)
        out.write_text(json.dumps(ir, ensure_ascii=False, indent=2 if args.pretty else None), encoding="utf-8")
        print(f"Análisis guardado en {out}")
    print(_summary(ir))
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    import threading
    import webbrowser

    import uvicorn

    from .server import create_app

    port = _free_port(args.host, args.port)
    if port != args.port:
        print(f"El puerto {args.port} está ocupado; uso el {port}.")
    url = f"http://{args.host}:{port}"
    if not args.no_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    print(f"RPG Maker Viewer en {url}  (Ctrl+C para salir)")
    uvicorn.run(create_app(), host=args.host, port=port, log_level="warning")
    return 0


def _free_port(host: str, start: int) -> int:
    import socket

    for port in range(start, start + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex((host, port)) != 0:
                return port
    return start


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(prog="rmview", description="Analizador de juegos RPG Maker MV/MZ")
    sub = p.add_subparsers(dest="cmd")

    a = sub.add_parser("analyze", help="Analizar un juego y mostrar un resumen")
    a.add_argument("path", help="Carpeta del juego, su carpeta game/ o un .zip")
    a.add_argument("-o", "--output", help="Guardar el análisis completo en este archivo JSON")
    a.add_argument("--pretty", action="store_true", help="JSON con sangría")
    a.set_defaults(func=cmd_analyze)

    s = sub.add_parser("serve", help="Abrir el visor web")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8777)
    s.add_argument("--no-browser", action="store_true", help="No abrir el navegador")
    s.set_defaults(func=cmd_serve)

    args = p.parse_args(argv)
    if args.cmd is None:  # sin argumentos (doble clic en el .exe): abrir el visor
        args = p.parse_args(["serve"])
    return args.func(args)
