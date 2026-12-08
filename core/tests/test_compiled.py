import builtins
import os
import pickle
import zlib
from pathlib import Path

import pytest

from fake_renpy import build_rpa, build_rpyc
from rpyview.analyze import analyze_path
from rpyview.parser import parse_source
from rpyview.rpa import RpaError, read_index
from rpyview.rpyc import RpycError, read_rpyc
from rpyview.safepickle import loads_ast, loads_data

DEMO = Path(__file__).resolve().parents[2] / "samples" / "demo" / "game"


def compiled_demo(tmp_path: Path, archive: bool = True) -> Path:
    """Arma una versión compilada del juego de prueba (sin ningún .rpy)."""
    game = tmp_path / "Compilado" / "game"
    game.mkdir(parents=True)
    files = {}
    for i, f in enumerate(sorted(DEMO.glob("*.rpy"))):
        stmts, _ = parse_source(f.read_text(encoding="utf-8"), f.name)
        files[f.stem + ".rpyc"] = build_rpyc(stmts, f.name, protocol=2 if i % 2 else 5)
    files["images/bg aula.png"] = b"\x89PNG fake"
    files["audio/tema_aula.ogg"] = b"OggS fake"
    if archive:
        (game / "archive.rpa").write_bytes(build_rpa(files))
    else:
        for name, data in files.items():
            (game / name).parent.mkdir(parents=True, exist_ok=True)
            (game / name).write_bytes(data)
    return game.parent


def summary(ir):
    return {
        "labels": sorted(lab["name"] for lab in ir["labels"]),
        "endings": sorted(e["label"] for e in ir["endings"]),
        "menus": sorted(repr((mn["name"], mn["caption"]["text"] if mn["caption"] else None,
                              [(c["text"], c["condition"], c["effects"]) for c in mn["choices"]]))
                        for mn in ir["menus"]),
        "chars": sorted((c["id"], c["name"], c["lines"]) for c in ir["characters"]),
        "vars": sorted((v["name"], v["kind"], len(v["writes"]), len(v["reads"])) for v in ir["variables"]),
        "edges": sorted((e["source"].split(":")[0], e["target"].split(":")[0], e["type"]) for e in ir["graph"]["edges"]),
        "words": ir["stats"]["words"],
        "audio": sorted(a["file"] for a in ir["assets"]["audio_used"]),
    }


@pytest.mark.parametrize("archive", [True, False])
def test_compiled_matches_source(tmp_path, archive):
    src = analyze_path(DEMO.parent)
    comp = analyze_path(compiled_demo(tmp_path, archive))
    assert comp["stats"]["files_compiled"] == 4
    assert comp["stats"]["files_failed"] == 0
    assert comp["game"]["name"] == "Demo: Una tarde distinta"
    a, b = summary(src), summary(comp)
    for key in a:
        assert a[key] == b[key], key


def test_archive_contents_are_listed(tmp_path):
    ir = analyze_path(compiled_demo(tmp_path))
    assert ir["archives"][0]["version"] == "RPA-3.0"
    assert "images/bg aula.png" in ir["assets"]["files"]["image"]
    assert all(f["archive"] == "archive.rpa" for f in ir["files"])


def test_rpa_index_roundtrip(tmp_path):
    p = tmp_path / "x.rpa"
    p.write_bytes(build_rpa({"a.txt": b"hola", "dir/b.bin": b"\x00\x01"}))
    with open(p, "rb") as fh:
        version, index = read_index(fh)
    assert version == "RPA-3.0" and set(index) == {"a.txt", "dir/b.bin"}
    assert index["a.txt"].length == 4


def test_bad_files_do_not_stop_analysis(tmp_path):
    game = tmp_path / "game"
    game.mkdir()
    (game / "roto.rpyc").write_bytes(b"RENPY RPC2" + b"\x01\x00\x00\x00" * 3 + b"\x00" * 12 + b"basura")
    (game / "raro.rpa").write_bytes(b"ZIX-12 1234\nxxxx")
    (game / "ok.rpy").write_text('label start:\n    "Hola"\n    return\n', encoding="utf-8")
    ir = analyze_path(tmp_path)
    assert ir["stats"]["labels"] == 1
    assert ir["stats"]["files_failed"] == 1
    msgs = " ".join(w["message"] for w in ir["warnings"])
    assert "raro.rpa" in msgs and "compilado" in msgs
    with pytest.raises(RpycError):
        read_rpyc(b"no es un rpyc", "x.rpyc")
    with open(game / "raro.rpa", "rb") as fh, pytest.raises(RpaError):
        read_index(fh)


class _Evil:
    def __reduce__(self):
        return (exec, ("import builtins; builtins._RPYVIEW_PWNED = True",))


class _EvilSystem:
    def __reduce__(self):
        return (os.system, ("echo pwned > _rpyview_pwned.txt",))


def test_malicious_pickles_never_run(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for evil in (_Evil(), _EvilSystem()):
        for proto in (2, 5):
            data = pickle.dumps(evil, proto)
            loads_ast(data)  # devuelve un objeto falso, sin ejecutar nada
            with pytest.raises(pickle.UnpicklingError):
                loads_data(data)
    assert not hasattr(builtins, "_RPYVIEW_PWNED")
    assert not (tmp_path / "_rpyview_pwned.txt").exists()

    # Un .rpyc malicioso tampoco ejecuta nada: falla o se lee como datos.
    payload = zlib.compress(pickle.dumps(({}, [_Evil()]), 2))
    try:
        read_rpyc(payload, "malo.rpyc")
    except RpycError:
        pass
    assert not hasattr(builtins, "_RPYVIEW_PWNED")
