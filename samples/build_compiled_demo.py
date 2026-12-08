"""Genera samples/demo_compiled: el juego de prueba empaquetado como lo publica
Ren'Py (solo un archive.rpa con los .rpyc adentro, sin ningún .rpy).

Uso:  .venv\\Scripts\\python samples\\build_compiled_demo.py
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "core" / "tests"))

from fake_renpy import build_rpa, build_rpyc  # noqa: E402
from rpyview.parser import parse_source  # noqa: E402

files = {}
for f in sorted((ROOT / "demo" / "game").glob("*.rpy")):
    stmts, _ = parse_source(f.read_text(encoding="utf-8"), f.name)
    files[f.stem + ".rpyc"] = build_rpyc(stmts, f.name)

out = ROOT / "demo_compiled" / "game"
out.mkdir(parents=True, exist_ok=True)
(out / "archive.rpa").write_bytes(build_rpa(files))
print(f"Listo: {out / 'archive.rpa'}")
