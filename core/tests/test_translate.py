"""Traducción: extracción de textos, códigos protegidos, CSV y API."""

import io
import json
import shutil
import sys
import textwrap
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs

import pytest
from fastapi.testclient import TestClient

from rmview.loader import open_game
from rmview.server import create_app
from rmview.translate import Unit, Unsupported, extract, fonts, jobs, keys, llm, patch, providers
from rmview.translate.csvio import from_csv, to_csv
from rmview.translate.extract_rpgmaker import _commands
from rmview.translate.patch import build_patch
from rmview.translate.jobs import Job, prepare, rebuild
from rmview.translate.protect import problems
from rmview.translate.providers import PROVIDERS, GoogleFree, Provider, ProviderError, RateLimited, Refused

SAMPLES = Path(__file__).resolve().parents[2] / "samples"


def _catalog(path):
    src = open_game(path)
    try:
        return extract(src)
    finally:
        src.close()


def _sources(cat):
    return {u.source: u for u in cat.units.values()}


def test_renpy_textos(tmp_path):
    game = tmp_path / "game"
    game.mkdir()
    (game / "script.rpy").write_text('''
define m = Character("Mara", color="#fff")
define n = Character(_("Nico"))
screen hud():
    textbutton "Guardar" action ShowMenu("save")
    text _("Vida: [hp]")
    text "[hp]"
label start:
    m "Hola, [name]."
    "Extra" "Chau."
    menu:
        "¿Qué hacés?"
        "Irme" if True:
            m "Hola, [name]."
''', encoding="utf-8")
    (game / "tl" / "en").mkdir(parents=True)
    (game / "tl" / "en" / "x.rpy").write_text('label x:\n    "no debe salir"\n', encoding="utf-8")
    found = _sources(_catalog(tmp_path))
    assert set(found) == {"Mara", "Nico", "Guardar", "Vida: [hp]", "Hola, [name].", "Extra", "Chau.",
                          "¿Qué hacés?", "Irme"}
    assert found["Hola, [name]."].count == 2 and found["Hola, [name]."].speaker == "m"
    assert found["Irme"].kind == "opcion"


def test_renpy_compilado_de_ejemplo():
    assert _catalog(SAMPLES / "demo").units


def test_rpgmaker_textos():
    cat = _catalog(SAMPLES / "rm_demo")
    kinds = {u.kind for u in cat.units.values()}
    assert {"dialogo", "opcion", "nombre"} <= kinds
    assert not cat.warnings


def test_rpgmaker_xp_no_admitido():
    with pytest.raises(Unsupported):
        _catalog(SAMPLES / "xp_demo")


@pytest.mark.parametrize("engine,source,target,ok", [
    ("renpy", "{b}Hola{/b} [name]", "{b}Hi{/b} [name]", True),
    ("renpy", "Hola [name]", "Hi [nombre]", False),
    ("renpy", "50% de [[algo]", "50% of [[something]", True),
    ("rpgmaker", "\\C[2]Oro\\C[0]: \\G\\.", "\\C[2]Gold\\C[0]: \\G\\.", True),
    ("rpgmaker", "%1 usa %2", "%1 uses", False),
])
def test_codigos(engine, source, target, ok):
    assert (not problems(source, target, engine)) is ok


def test_csv_ida_y_vuelta():
    rows = [{"id": "a", "kind": "dialogo", "speaker": None, "file": "x", "source": "-Hola,\n\"vos\"", "count": 1},
            {"id": "b", "kind": "dialogo", "speaker": None, "file": "x", "source": "=1+1", "count": 1}]
    data = to_csv(rows, {"a": "-Hi,\n\"you\""})
    assert b"'=1+1" in data
    assert from_csv(data) == {"a": "-Hi,\n\"you\""}
    assert from_csv("id;translation\na;Canción\n".encode("cp1252")) == {"a": "Canción"}
    with pytest.raises(ValueError):
        from_csv(b"x,y\n1,2\n")


def test_api(tmp_path, monkeypatch):
    monkeypatch.setenv("RMVIEW_DATA", str(tmp_path))
    client = TestClient(create_app(), base_url="http://127.0.0.1")
    body = {"path": str(SAMPLES / "rm_demo")}
    aid = client.post("/api/analyze/path", json=body).json()["id"]
    base = f"/api/analyses/{aid}/translation"
    entry = client.get(base).json()["entries"][0]
    assert entry["status"] == "pendiente"
    assert client.put(f"{base}/{entry['id']}", json={"target": "Hi"}).json()["target"] == "Hi"
    assert "Hi" in client.get(base + ".csv").content.decode("utf-8-sig")
    csv = f"id,translation\n{entry['id']},Hello\nnope,x\n".encode()
    assert client.post(base + "/import", files={"file": ("t.csv", csv)}).json() == {
        "imported": 1, "unknown": 1, "problems": 0}
    # volver a analizar el mismo juego conserva lo traducido
    again = client.post("/api/analyze/path", json=body).json()["id"]
    assert client.get(f"/api/analyses/{again}/translation").json()["entries"][0]["target"] == "Hello"
    # una página de otro sitio no puede escribir
    r = client.put(f"{base}/{entry['id']}", json={"target": "x"}, headers={"origin": "https://otro.example"})
    assert r.status_code == 403


# ------------------------------------------------------------------ fase 2: traductores

@pytest.mark.parametrize("cls", list(PROVIDERS.values()))
@pytest.mark.parametrize("engine,text", [
    ("renpy", "{b}Hola{/b} [name] & <vos>\nchau %(x)s"),
    ("rpgmaker", "\\C[2]Oro\\C[0] & <plata>: %1\\.\\!"),
])
def test_codigos_van_y_vuelven(cls, engine, text):
    """Sin red: el servicio "traduce" devolviendo lo que recibió."""

    class Echo(cls):
        def send(self, texts, source, target):
            assert all("[name]" not in t and "\\C" not in t for t in texts)  # los códigos van escondidos
            return texts

    assert Echo().translate([text], engine, "auto", "en") == [text]


def test_rpgmaker_vuelve_a_cortar_las_lineas():
    parts, width = prepare("Mara:\nuna línea larga que sigue\ny sigue acá", "rpgmaker", "dialogo")
    assert parts == ["Mara:", "una línea larga que sigue y sigue acá"]
    out = rebuild(["Mara:", "palabra " * 12], width)
    assert out.startswith("Mara:\n") and all(len(line) <= width for line in out.split("\n"))


def test_claves_cifradas(tmp_path):
    path = tmp_path / "keys.json"
    keys.set_key(path, "deepl", "secreto-1234567890:fx")
    assert keys.get_key(path, "deepl") == "secreto-1234567890:fx"
    if sys.platform == "win32":
        assert "secreto" not in path.read_text()
    assert keys.masked("secreto-1234567890:fx") == "••••0:fx"
    keys.delete_key(path, "deepl")
    assert keys.get_key(path, "deepl") is None


def test_api_traduccion_automatica(tmp_path, monkeypatch):
    class Fake(Provider):
        id, name, needs_key, max_texts = "fake", "Falso", True, 4

        def send(self, texts, source, target):
            return [f"{target}:{t}" for t in texts]

    monkeypatch.setenv("RMVIEW_DATA", str(tmp_path / "analyses-root"))
    monkeypatch.setitem(PROVIDERS, "fake", Fake)
    client = TestClient(create_app(), base_url="http://127.0.0.1")
    aid = client.post("/api/analyze/path", json={"path": str(SAMPLES / "rm_demo")}).json()["id"]
    base = f"/api/analyses/{aid}/translation"
    assert client.post(base + "/auto", json={"provider": "fake", "lang": "en"}).status_code == 400  # sin clave
    client.put("/api/translators/fake/key", json={"key": "clave-muy-secreta"})
    listed = client.get("/api/translators").text
    assert "reta" in listed and "clave-muy-secreta" not in listed

    first = client.get(base, params={"lang": "en"}).json()["entries"][0]
    client.put(f"{base}/{first['id']}", params={"lang": "en"}, json={"target": "a mano"})
    total = client.post(base + "/auto", json={"provider": "fake", "lang": "en"}).json()["total"]
    for _ in range(100):
        state = client.get(base + "/auto").json()
        if not state["running"]:
            break
        time.sleep(0.05)
    assert state["error"] is None and state["done"] == total
    entries = client.get(base, params={"lang": "en"}).json()["entries"]
    assert entries[0]["target"] == "a mano"
    assert all(e["target"] == "" for e in entries if e["kind"] == "nombre")
    assert all(e["target"] for e in entries if e["kind"] != "nombre")
    assert not any(e["problems"] for e in entries)
    r = client.get(base + ".zip", params={"lang": "en"})
    assert r.status_code == 200
    with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
        assert "LEEME.txt" in zf.namelist() and "data/Map001.json" in zf.namelist()
    assert client.get(base + ".zip", params={"lang": "fr"}).status_code == 400  # nada traducido
    # otro idioma, otra memoria
    assert all(e["target"] == "" for e in client.get(base, params={"lang": "es"}).json()["entries"])


# ------------------------------------------------------------------ fase 3: parche

def _patch(game, translate):
    """Traduce con `translate(texto)`, arma el parche y devuelve sus archivos."""
    cat = _catalog(game)
    table = {u.id: translate(u.source) for u in cat.units.values()}
    src = open_game(game)
    try:
        data = build_patch(src, cat, table)
    finally:
        src.close()
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return {n: zf.read(n) for n in zf.namelist()}


def _flat_text(cat):
    return " ".join(" ".join(u.source.split()) for u in cat.units.values())


def test_parche_rpgmaker(tmp_path):
    game = tmp_path / "juego"
    shutil.copytree(SAMPLES / "rm_demo", game)
    before = {p: p.read_bytes() for p in game.rglob("*") if p.is_file()}
    with pytest.raises(ValueError):  # la "traducción" idéntica no cambia nada
        _patch(game, lambda s: s)
    original = _catalog(game)
    files = _patch(game, lambda s: "Zz " + s)
    assert {p: p.read_bytes() for p in game.rglob("*") if p.is_file()} == before  # el juego no se toca

    changed = [n for n in files if not n.startswith(("originales/", "LEEME"))]
    assert changed and all(files["originales/" + n] == (game / n).read_bytes() for n in changed)
    for name in changed:  # aplicar el parche sobre la copia
        (game / name).write_bytes(files[name])
    after = _flat_text(_catalog(game))
    for unit in original.units.values():
        if unit.kind != "dialogo":  # el diálogo se vuelve a cortar en líneas
            assert "Zz " + unit.source in after
    assert after.count("Zz ") >= len(original.units)


def test_parche_rpgmaker_agrega_cuadros():
    cmds = [{"code": 101, "indent": 0, "parameters": ["", 0, 0, 2]},
            {"code": 401, "indent": 0, "parameters": ["corto"]},
            {"code": 0, "indent": 0, "parameters": []}]
    _commands(cmds, "x", lambda value, kind, rel, speaker=None: "palabra " * 50)
    assert [c["code"] for c in cmds].count(101) > 1 and cmds[-1]["code"] == 0
    boxes = "".join("B" if c["code"] == 101 else "l" for c in cmds[:-1]).split("B")[1:]
    assert all(1 <= len(b) <= 4 for b in boxes)


def test_parche_rpgmaker_opciones():
    cmds = [{"code": 102, "indent": 0, "parameters": [["Sí", "No"], 1]},
            {"code": 402, "indent": 0, "parameters": [0, "Sí"]},
            {"code": 402, "indent": 0, "parameters": [1, "No"]}]
    _commands(cmds, "x", lambda value, kind, rel, speaker=None: value.upper())
    assert cmds[0]["parameters"][0] == ["SÍ", "NO"] and cmds[2]["parameters"][1] == "NO"


def test_parche_renpy(tmp_path):
    game = tmp_path / "game"
    game.mkdir()
    (game / "script.rpy").write_text('label start:\n    "Hola \\"vos\\"\\n[name] 😀"\n', encoding="utf-8")
    files = _patch(tmp_path, lambda s: "Hi " + s)
    code = files["game/zz_gameviewer_translation.rpy"].decode("utf-8")

    # se ejecuta NUESTRO script (no el del juego) con un `config` falso
    class Config:
        say_menu_text_filter = None
        replace_text = staticmethod(str.upper)

    body = textwrap.dedent(code.split("init 999 python:\n", 1)[1])
    scope = {"config": Config}
    exec(body, scope)
    source = 'Hola "vos"\n[name] 😀'
    assert Config.say_menu_text_filter(source) == "Hi " + source
    assert Config.say_menu_text_filter("otra") == "otra"
    assert Config.replace_text("otra") == "OTRA"  # respeta el filtro que ya tenía el juego


# ------------------------------------------------------------------ fase 4: LLM y glosario

def test_glosario_en_traductores_clasicos():
    class Echo(GoogleFree):
        def send(self, texts, source, target):
            assert texts == ["[#0] y Maravilla [#1]"]  # el término viaja escondido
            return texts

    out = Echo(glossary={"Mara": "Marah"}).translate(["Mara y Maravilla [name]"], "renpy", "es", "en")
    assert out == ["Marah y Maravilla [name]"]  # solo la palabra entera


def test_llm_contexto_y_glosario():
    seen = []

    class Fake(llm.LLMProvider):
        id = "x"

        def complete(self, system, user):
            seen.append((system, json.loads(user)))
            lines = json.loads(user)["lines"]
            return "Claro:\n" + json.dumps({"translations": [
                {"id": r["id"], "text": "T " + r["text"]} for r in lines if r["text"] != "salteada"]})

    units = [Unit("a", "uno", "dialogo", "f", "m"), Unit("b", "dos", "dialogo", "f"),
             Unit("c", "salteada", "dialogo", "f"), Unit("d", "Mara", "nombre", "f"),
             Unit("e", "tres", "dialogo", "g")]
    saved = {}
    job = Job(Fake(glossary={"Mara": "Mara"}), units[1:], "renpy", "es", "en", saved.update, all_units=units,
              saved={"a": "one"})
    job.thread.start()
    job.thread.join(10)
    assert job.error is None
    assert saved == {"d": "Mara", "b": "T dos", "e": "T tres"}  # lo que el modelo se saltea queda pendiente
    system, first = seen[0]
    assert "Mara => Mara" in system and "from Spanish into English" in system
    assert first["previous"] == [{"original": "uno", "translation": "one"}]
    assert len(seen) == 2 and seen[1][1]["previous"] == []  # otro archivo, otra escena


def test_llm_respuesta_invalida():
    with pytest.raises(ProviderError):
        llm.parse_answer("no puedo")


def test_direccion_del_modelo():
    assert llm.check_url("http://localhost:11434/v1/") == "http://localhost:11434/v1"
    with pytest.raises(ProviderError):
        llm.check_url("http://ejemplo.com/v1")


def test_claude_arma_el_pedido(monkeypatch):
    """Sin red: se mira qué se le manda al SDK."""
    import anthropic

    sent = {}

    class Stream:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def get_final_message(self):
            text = json.dumps({"translations": [{"id": 1, "text": "Hi [name]"}]})
            return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=text)])

    class Client:
        def __init__(self, **kwargs):
            sent["client"] = kwargs
            self.beta = SimpleNamespace(messages=SimpleNamespace(stream=lambda **kw: sent.update(kw) or Stream()))

    monkeypatch.setattr(anthropic, "Anthropic", Client)
    out = llm.Claude("sk-test").translate_items([{"text": "Hola [name]", "kind": "dialogo", "speaker": None}],
                                                 "renpy", "es", "en", [])
    assert out == ["Hi [name]"] and sent["model"] == "claude-opus-5-5" and sent["client"]["api_key"] == "sk-test"
    assert sent["output_config"]["format"]["type"] == "json_schema" and sent["fallbacks"] == "default"


def test_api_glosario_y_clave_por_direccion(tmp_path, monkeypatch):
    monkeypatch.setenv("RMVIEW_DATA", str(tmp_path / "root"))
    asked = []

    def fake_request(url, data, headers, timeout):
        asked.append((url, headers.get("Authorization")))
        lines = json.loads(json.loads(data)["messages"][1]["content"])["lines"]
        content = json.dumps({"translations": [{"id": r["id"], "text": r["text"]} for r in lines]})
        return {"choices": [{"message": {"content": content}}]}

    monkeypatch.setattr(llm, "request", fake_request)
    client = TestClient(create_app(), base_url="http://127.0.0.1")
    aid = client.post("/api/analyze/path", json={"path": str(SAMPLES / "rm_demo")}).json()["id"]
    base = f"/api/analyses/{aid}/translation"
    assert client.put(base + "/glossary", json={"terms": {"Mara": "Marah", " ": "x"}}).json() == {
        "terms": {"Mara": "Marah"}}
    assert client.get(base + "/glossary").json()["terms"] == {"Mara": "Marah"}
    client.put("/api/translators/openai/key", json={"key": "secreta-123456", "url": "https://api.ejemplo.com/v1"})

    def run(url):
        client.post(base + "/auto", json={"provider": "openai", "model": "m", "url": url, "lang": "fr"})
        for _ in range(100):
            if not client.get(base + "/auto").json()["running"]:
                return
            time.sleep(0.05)

    run("http://localhost:11434/v1")
    assert asked and asked[0] == ("http://localhost:11434/v1/chat/completions", None)  # la clave no viaja a otra parte


# ------------------------------------------------------------------ límite de pedidos

def test_google_gratis_agrupa_textos(monkeypatch):
    sent = []

    def fake(url, data, headers):
        sent.append(data)
        return [["uno", "ja"], ["dos [#0]", "ja"]]

    monkeypatch.setattr(providers, "request", fake)
    assert GoogleFree().translate(["a", "b [name]"], "renpy", "auto", "es") == ["uno", "dos [name]"]
    assert len(sent) == 1
    monkeypatch.setattr(providers, "request", lambda *a: ["solo uno"])
    with pytest.raises(ProviderError):
        GoogleFree().translate(["a", "b"], "renpy", "ja", "es")


def test_espera_ante_demasiados_pedidos(monkeypatch):
    monkeypatch.setattr(jobs, "WAITS", (0, 0))

    class Busy(GoogleFree):
        fails, pause = 2, 0

        def send(self, texts, source, target):
            if self.fails:
                self.fails -= 1
                raise RateLimited()
            return texts

    def run(fails):
        provider, saved = Busy(), {}
        provider.fails = fails
        job = Job(provider, [Unit("a", "uno", "dialogo", "f")], "renpy", "ja", "es", saved.update)
        job.thread.start()
        job.thread.join(10)
        return job, saved

    job, saved = run(2)
    assert job.error is None and saved == {"a": "uno"}
    job, saved = run(3)
    assert "sigue pidiendo esperar" in job.error and saved == {}


# ------------------------------------------------------------------ rechazos y letras

def test_textos_rechazados_se_saltan():
    class Picky(llm.LLMProvider):
        id = "x"

        def complete(self, system, user):
            lines = json.loads(user)["lines"]
            if any(r["text"] == "no" for r in lines):
                raise Refused("El modelo se negó a traducir este bloque de textos")
            return json.dumps({"translations": [{"id": r["id"], "text": r["text"].upper()} for r in lines]})

    def run(texts):
        units = [Unit(str(i), t, "dialogo", "f") for i, t in enumerate(texts)]
        saved = {}
        job = Job(Picky(), units, "renpy", "es", "en", saved.update)
        job.thread.start()
        job.thread.join(10)
        return job, saved

    job, saved = run(["uno", "dos", "no", "tres", "cuatro"])
    assert job.error is None and job.state()["skipped"] == 1 and job.done == 5
    assert saved == {"0": "UNO", "1": "DOS", "3": "TRES", "4": "CUATRO"}
    job, saved = run(["no"] * 30)  # nada sale bien: no vale la pena seguir pidiendo
    assert "se negó" in job.error and saved == {}


FONT = Path("C:/Windows/Fonts/arial.ttf")


@pytest.mark.skipif(not FONT.exists(), reason="necesita una fuente de Windows")
def test_leer_letra():
    name, chars = fonts.read(FONT.read_bytes())
    assert name.startswith("Arial") and fonts.missing(chars, "¿Año? {b}") == []
    assert fonts.missing(chars, "あ") == ["あ"]
    with pytest.raises(ValueError):
        fonts.read(b"no soy una letra")


@pytest.mark.skipif(not FONT.exists(), reason="necesita una fuente de Windows")
def test_parche_con_letra(tmp_path, monkeypatch):
    monkeypatch.setenv("RMVIEW_DATA", str(tmp_path / "root"))
    client = TestClient(create_app(), base_url="http://127.0.0.1")

    def patch_of(game, font_id):
        aid = client.post("/api/analyze/path", json={"path": str(game)}).json()["id"]
        base = f"/api/analyses/{aid}/translation"
        entry = next(e for e in client.get(base).json()["entries"] if e["kind"] == "dialogo" and "[" not in e["source"]
                     and "\\" not in e["source"] and "{" not in e["source"])
        client.put(f"{base}/{entry['id']}", json={"target": "Año"})
        state = client.put(base + "/font", json={"id": font_id}).json()
        assert state["selected"]["id"] == font_id and state["selected"]["missing"] == []
        return zipfile.ZipFile(io.BytesIO(client.get(base + ".zip").content))

    z = patch_of(SAMPLES / "demo", "system:arial.ttf")
    assert z.read("game/gameviewer_font.ttf") == FONT.read_bytes()
    assert "font_replacement_map" in z.read("game/zz_gameviewer_translation.rpy").decode()

    z = patch_of(SAMPLES / "demo", "dejavu")
    assert not any("font" in n for n in z.namelist())
    assert '"DejaVuSans.ttf", gameviewer_bold' in z.read("game/zz_gameviewer_translation.rpy").decode()

    game = tmp_path / "rm"  # MV: la letra se declara en fonts/gamefont.css
    shutil.copytree(SAMPLES / "rm_demo", game)
    root = game / "www" if (game / "www").is_dir() else game
    system = root / "data" / "System.json"
    data = json.loads(system.read_text(encoding="utf-8-sig"))
    data.pop("advanced", None)
    system.write_text(json.dumps(dict(data, advanced={"mainFontFilename": "m.woff"}), ensure_ascii=False), encoding="utf-8")
    z = patch_of(game, "system:arial.ttf")  # MZ: la letra va en System.json
    prefix = "www/" if root != game else ""
    assert json.loads(z.read(prefix + "data/System.json"))["advanced"]["mainFontFilename"] == "gameviewer_font.ttf"
    system.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    (root / "fonts").mkdir(exist_ok=True)
    (root / "fonts" / "gamefont.css").write_text('@font-face {\n font-family: GameFont;\n src: url("m.ttf");\n}\n')
    z = patch_of(game, "system:arial.ttf")
    prefix = "www/" if root != game else ""
    assert 'src: url("gameviewer_font.ttf")' in z.read(prefix + "fonts/gamefont.css").decode()
    assert z.read(prefix + "fonts/gameviewer_font.ttf") == FONT.read_bytes()


def test_web(tmp_path, monkeypatch):
    """La traducción en el navegador: sin servidor ni hilos, y con las rutas de la carpeta elegida."""
    from rmview.translate.web import WebTranslation

    def fake(url, data, headers, timeout):
        return [f"{t} á" for t in parse_qs(data.decode())["q"]]

    monkeypatch.setattr(providers, "_open", fake)
    src = open_game(SAMPLES / "rm_demo")
    src.prefix, src.in_folder = "rm_demo/", True
    monkeypatch.setattr(patch, "DirSource", type(None))  # como en el navegador: no hay carpeta en disco
    web = WebTranslation({"abc": (src, set())}, str(tmp_path))

    def call(method, path, body=None):
        raw = body if isinstance(body, bytes) else json.dumps(body or {}).encode()
        return web.handle(method, path.split("/"), {"lang": "es"}, raw)[1]

    base = "analyses/abc/translation"
    total = json.loads(call("GET", base))["entries"]
    state = json.loads(call("POST", f"{base}/auto", {"provider": "google_free", "source": "en"}))
    assert state["running"] and state["total"]
    while web.step("abc") >= 0:
        pass
    assert json.loads(call("GET", f"{base}/auto"))["done"] == state["total"]
    assert len(json.loads(call("GET", base))["entries"]) == len(total)
    names = zipfile.ZipFile(io.BytesIO(call("GET", "analyses/abc/translation.zip"))).namelist()
    assert "data/Map001.json" in names and "originales/data/Map001.json" in names
    assert [t["id"] for t in json.loads(call("GET", "translators"))] == ["google_free", "google_cloud", "openai"]


def test_parche_letra_mas_grande():
    for name, engine in (("demo", "renpy"), ("rm_demo", "rpgmaker")):
        src = open_game(SAMPLES / name)
        cat = extract(src)
        unit = next(u for u in cat.units.values() if u.kind != "nombre")
        zf = zipfile.ZipFile(io.BytesIO(build_patch(src, cat, {unit.id: unit.source + " á"}, scale=1.5)))
        if engine == "renpy":
            script = zf.read("game/zz_gameviewer_translation.rpy").decode()
            assert "config.ftfont_scale[gameviewer_font] = 1.5" in script and "DejaVuSans.ttf" in script
        elif patch.resizable(src, engine):
            old = json.loads(src.read_bytes("data/System.json").decode("utf-8-sig"))["advanced"]["fontSize"]
            assert json.loads(zf.read("data/System.json"))["advanced"]["fontSize"] == round(old * 1.5)


def test_vista_previa():
    from rmview.translate import preview

    for name, engine in (("demo", "renpy"), ("rm_demo", "rpgmaker")):
        view, font = preview.view(open_game(SAMPLES / name), engine)
        assert view["width"] > view["line"] > 0 and view["size"] > 0
    assert preview.sample([("a", "{b}hola{/b}"), ("b", "\\C[2]chau y adiós")]) == "chau y adiós"
