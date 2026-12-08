import io
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from rpyview.analyze import analyze_path
from rpyview.server import create_app

DEMO = Path(__file__).resolve().parents[2] / "samples" / "demo"


def demo():
    return analyze_path(DEMO)


def edges(ir, source):
    return {(e["target"], e["type"]) for e in ir["graph"]["edges"] if e["source"] == source}


def test_metadata_and_stats():
    ir = demo()
    assert ir["game"]["name"] == "Demo: Una tarde distinta"
    assert ir["game"]["version"] == "1.0"
    assert ir["stats"]["labels"] == 13
    assert ir["stats"]["menus"] == 3
    assert ir["stats"]["choices"] == 7


def test_endings():
    ir = demo()
    ends = {e["label"] for e in ir["endings"]}
    assert ends == {"final_mara", "final_leo", "final_amigos", "final_solitario", "sotano"}
    # las subrutinas que hacen return no son finales
    assert "ayudar_con_sensor" not in ends and "pensar_en_casa" not in ends


def test_flow_edges():
    ir = demo()
    labels = {lab["name"]: lab for lab in ir["labels"]}
    assert labels["escena_borrada"]["flags"]["unreachable"]
    assert labels["ayudar_con_sensor"]["flags"]["subroutine"]
    assert ("ayudar_con_sensor", "call") in edges(ir, "laboratorio")
    assert ("final_leo", "jump") in edges(ir, "laboratorio")  # renpy.jump("final_leo")
    assert ("sotano", "screen") in edges(ir, "final_misterio")  # Jump() en la pantalla
    assert any(t.startswith("dyn:") for t, _ in edges(ir, "laboratorio"))


def test_choices_effects_and_targets():
    ir = demo()
    first = next(mn for mn in ir["menus"] if mn["name"] == "eleccion_tarde")
    c0 = first["choices"][0]
    assert c0["text"] == "Ir al parque con Mara"
    assert c0["effects"] == ["afecto_mara += 2"]
    assert [t["target"] for t in c0["targets"]] == ["parque"]
    assert first["choices"][2]["condition"] == "not llave_encontrada"
    helado = next(mn for mn in ir["menus"] if mn["label"] == "parque")
    assert all(t["type"] == "continue" for c in helado["choices"] for t in c["targets"])


def test_characters_and_variables():
    ir = demo()
    chars = {c["id"]: c for c in ir["characters"]}
    assert chars["m"]["name"] == "Mara" and chars["m"]["color"] == "#e07a9a"
    assert chars["profesora"]["defined"]  # definida dentro de init python
    assert chars["lit:Bedel"]["literal"]
    assert chars["l"]["lines"] == 6  # incluye el `extend`
    vars_ = {v["name"]: v for v in ir["variables"]}
    assert vars_["afecto_mara"]["kind"] == "default"
    assert len(vars_["afecto_mara"]["writes"]) == 2
    assert vars_["AFECTO_MINIMO"]["kind"] == "define"
    assert "persistent.final_mara" in vars_
    assert "flash" not in vars_  # una transición no es una variable


def test_zip_input(tmp_path):
    zpath = tmp_path / "juego.zip"
    with zipfile.ZipFile(zpath, "w") as z:
        for f in (DEMO / "game").iterdir():
            z.write(f, f"MiJuego-1.0-pc/game/{f.name}")
    ir = analyze_path(zpath)
    assert ir["stats"]["labels"] == 13


def test_compiled_only_warning(tmp_path):
    game = tmp_path / "game"
    game.mkdir()
    (game / "script.rpyc").write_bytes(b"RENPY RPC2")
    ir = analyze_path(tmp_path)
    assert any(w["level"] == "error" and ".rpyc" in w["message"] for w in ir["warnings"])


def test_api(tmp_path, monkeypatch):
    monkeypatch.setenv("RPYVIEW_DATA", str(tmp_path))
    client = TestClient(create_app(), base_url="http://127.0.0.1")
    r = client.post("/api/analyze/path", json={"path": str(DEMO)})
    assert r.status_code == 200, r.text
    aid = r.json()["id"]
    assert client.get(f"/api/analyses/{aid}").json()["stats"]["menus"] == 3
    assert client.get("/api/analyses").json()[0]["id"] == aid

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.write(DEMO / "game" / "script.rpy", "game/script.rpy")
    r = client.post("/api/analyze/upload", files={"file": ("j.zip", buf.getvalue(), "application/zip")})
    assert r.status_code == 200, r.text

    assert client.get("/api/analyses/../../etc").status_code == 404
    other = TestClient(create_app(), base_url="http://evil.example")
    assert other.get("/api/health").status_code == 403
