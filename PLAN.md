# Ren'Py Viewer — Plan

Analizador de novelas visuales hechas en Ren'Py. Le das la carpeta del juego (o un .zip) y te muestra:
eventos (escenas/labels), decisiones, mapa de flujo, personajes, todo el texto, variables, finales y estadísticas.

---

## 1. Lo que hay que saber de un juego Ren'Py

Dentro de la carpeta `game/` de una novela visual distribuida puede aparecer:

| Archivo | Qué es | Cómo se lee |
|---|---|---|
| `.rpy` | Script fuente (texto) | Parser propio (con sangría, parecido a Python) |
| `.rpyc` | Script compilado: AST de Ren'Py serializado con pickle y comprimido con zlib | Decompilar (usando la librería **unrpyc**) a `.rpy` |
| `.rpa` | Archivo empaquetado (RPA-2.0/3.0) con scripts, imágenes y audio | Leer el índice (pickle + zlib, offsets ofuscados con XOR) y extraer |
| `tl/<idioma>/` | Traducciones | Opcional, fase avanzada |

La mayoría de los juegos comerciales **solo traen `.rpa`/`.rpyc`**, así que sin la fase 4 el analizador solo serviría con juegos que incluyen el código fuente.

**Seguridad:** `.rpyc` y `.rpa` usan *pickle*. Cargar con `pickle.load` normal un pickle de un archivo ajeno puede ejecutar código arbitrario.
Hay que usar siempre un unpickler restringido con clases falsas (stubs), que es lo que hace unrpyc. Nunca se ejecuta código del juego.

---

## 2. Arquitectura propuesta

```
┌────────────────────┐    ┌──────────────────────────┐    ┌──────────────────┐
│  Entrada            │    │  Núcleo (Python)          │    │  Visor (web)      │
│  carpeta / .zip     │──▶│  1. Extraer .rpa          │──▶│  React + Vite     │
│  .rpa / .rpyc / .rpy│    │  2. .rpyc → .rpy (unrpyc) │    │  Dashboard, mapa, │
└────────────────────┘    │  3. Parser .rpy → AST     │    │  personajes,      │
                          │  4. Análisis → JSON (IR)  │    │  guion, decisiones│
                          └──────────────────────────┘    └──────────────────┘
                                 │  CLI + API FastAPI (local)
```

- **Núcleo en Python**: reutiliza unrpyc (Ren'Py 6, 7 y 8) y es el lenguaje natural del ecosistema Ren'Py.
- **Un solo camino de parseo**: todo termina como `.rpy`, después un único parser lo convierte a AST. Hay una sola lógica que mantener.
- **IR en JSON** (representación intermedia): el núcleo produce `analysis.json` y el visor solo lee ese JSON. Además se puede exportar o usar desde la CLI.
- **Visor web local**: `rpyview serve` abre el navegador en `localhost`. Nada sale de tu PC.

### Stack
- Backend: Python 3.12, FastAPI, `unrpyc` (vendorizado), `pytest`.
- Frontend: React + TypeScript + Vite, **Cytoscape.js** o **React Flow + ELK** para el mapa, TanStack Table/Virtual para listas grandes, Tailwind.
- Empaquetado (al final): ejecutable con PyInstaller, o app de escritorio con Tauri.

---

## 3. Modelo de datos (IR)

```jsonc
{
  "game": { "name", "version", "renpy_version", "files": [...] },
  "characters": [{ "id": "e", "name": "Eileen", "color": "#c8ffc8",
                   "image_tag": "eileen", "line_count": 312, "word_count": 4100,
                   "first_label": "start", "labels": [...] }],
  "labels": [{ "name": "start", "file": "script.rpy", "line": 12,
               "kind": "scene|menu_hub|ending|call_target|screen",
               "dialogue_count": 40, "words": 900 }],
  "edges": [{ "from": "start", "to": "park", "type": "jump|call|fallthrough|choice|return",
              "condition": "love >= 3", "choice_id": "m1.c2" }],
  "menus": [{ "id": "m1", "label": "start", "line": 55, "prompt": "¿Qué hago?",
              "choices": [{ "id": "m1.c1", "text": "Ir al parque",
                            "condition": null, "effects": ["love += 1"], "target": "park" }] }],
  "variables": [{ "name": "love", "default": 0, "kind": "default|define|persistent",
                  "writes": [{ "label", "line", "expr" }], "reads": [{ "label", "line", "expr" }] }],
  "dialogue": [{ "label", "line", "who": "e", "text": "...", "kind": "say|narration|nvl|menu" }],
  "assets": { "images": [...], "music": [...], "sounds": [...], "backgrounds": [...] },
  "endings": [{ "label": "good_end", "reason": "nombre|return sin salida|renpy.full_restart" }],
  "stats": { "total_words", "total_lines", "choices", "labels", "est_playtime_min" }
}
```

---

## 4. Funcionalidades del visor

1. **Dashboard**: palabras, líneas, tiempo estimado de lectura (~200 ppm), cantidad de decisiones, finales, personajes y archivos.
2. **Mapa (grafo de flujo)**: nodos = labels, aristas = jump/call/elecciones.
   - Agrupado por archivo/capítulo, colapsable. Los finales y las decisiones se resaltan.
   - Al hacer clic en un nodo se abre su guion. Búsqueda y filtros (solo decisiones, solo un personaje).
   - Layout jerárquico (ELK/dagre). Para juegos con miles de labels, vista agrupada por capítulo.
3. **Decisiones**: lista de todos los menús, con opciones, condiciones, efectos sobre variables y destino.
4. **Personajes**: ficha por personaje (nombre, color, sprites, cuántas líneas tiene, en qué escenas aparece) y gráfico de participación.
5. **Guion / Texto**: lector de todo el texto como un libro, filtrable por personaje o label, con búsqueda de texto completo.
6. **Variables**: puntos de afecto, flags, dónde se modifican y dónde se leen. Ayuda a entender qué hace falta para cada ruta.
7. **Finales y rutas**: lista de finales, con el camino de decisiones para llegar a cada uno (fase avanzada).
8. **Assets**: imágenes, música y sonidos referenciados. Opcional: previsualizarlos desde el `.rpa`.
9. **Exportar**: JSON, Markdown o HTML estático del análisis.

---

## 5. Fases

### Fase 0 — Base (corta)
- Repo git, estructura `core/` (Python), `web/` (React), `tests/`.
- Juegos de prueba: **The Question** y el **Tutorial** que vienen con el SDK de Ren'Py (código abierto y con `.rpy`), más mini-scripts propios para casos raros.

### Fase 1 — Parser `.rpy`
- Lexer con sangría (bloques), strings con escapes y `{tags}`, comentarios y continuación de líneas.
- Sentencias: `label`, `menu` (con `if` por opción y `set`), `jump`, `jump expression`, `call`, `return`, `if/elif/else`, `while`,
  say (`e "texto"`, narración, `"Nombre" "texto"`, atributos de imagen), `define`/`default`, `$` y `python:` (solo se guarda el código, no se ejecuta),
  `scene/show/hide/with`, `play/stop/queue`, `image`, `init`, `screen` (solo se registra), `nvl`.
- CLI: `rpyview parse juego/ -o ast.json`.
- Tests con snapshots sobre The Question.

### Fase 2 — Análisis
- Construir el grafo (fallthrough entre labels, jumps, calls con retorno, elecciones).
- Detectar personajes (`Character(...)`, `DynamicCharacter`, nombres directos), contar líneas y palabras.
- Variables: lecturas y escrituras, analizando expresiones con el módulo `ast` de Python, sin ejecutarlas.
- Detectar finales (labels sin salida, `return` al nivel principal, `renpy.full_restart`, nombres con *end/ending/final*).
- Estadísticas y `analysis.json`.

### Fase 3 — Visor web (MVP usable)
- FastAPI: `POST /analyze` (subir .zip o ruta local) y `GET /analysis/{id}`.
- Pantallas: Dashboard, Mapa, Decisiones, Personajes, Guion. Después Variables y Assets.
- **Al terminar esta fase ya funciona con juegos que traen `.rpy`.**

### Fase 4 — Juegos compilados
- Extractor `.rpa` (RPA-2.0, RPA-3.0, y variantes con claves/headers modificados).
- `.rpyc` → `.rpy` con unrpyc (Ren'Py 6/7 con pickles de Python 2, y Ren'Py 8 con Python 3), siempre con unpickler seguro.
- Manejo de errores: si un archivo no se puede decompilar, se informa y se sigue con el resto.
- **Con esto funciona con la mayoría de las novelas publicadas.**

### Fase 5 — Avanzado
- Simulación de rutas: recorrer el grafo siguiendo los valores de las variables para responder "¿qué decisiones llevan al final X?" (búsqueda acotada, porque la explosión de caminos es real).
- Detección de capítulos/rutas por personaje.
- Traducciones (`tl/`), screens personalizadas, mapas de imágenes clicables (`imagemap`).
- Previsualizar assets y exportar a HTML/PDF.

### Fase 6 — Empaquetado
- Ejecutable único (PyInstaller) o app de escritorio (Tauri) que se abre con doble clic.

---

## 6. Riesgos y cómo los manejamos

| Riesgo | Mitigación |
|---|---|
| Juegos con mucho código Python dinámico (`renpy.jump(var)`, `jump expression`) | Se marcan como "aristas dinámicas". Si la expresión es un string literal se resuelve; si no, queda señalada |
| Juegos enormes (100k+ líneas, miles de labels) | IR por streaming, listas virtualizadas, mapa agrupado por capítulos |
| `.rpa`/`.rpyc` ofuscados a propósito | Soportar las variantes conocidas; si no se puede, mensaje claro |
| Pickle inseguro | Unpickler restringido siempre, con tests de que nunca importa módulos reales |
| Cambios de sintaxis entre versiones de Ren'Py | Tests con juegos de distintas versiones (6.x, 7.x, 8.x) |
| Derechos de autor | Herramienta de análisis local para juegos que tengas. No redistribuye contenido |

---

## 7. Decisiones abiertas

1. **Plataforma**: app web local con núcleo Python (recomendado) / todo en el navegador (sin instalar nada, pero hay que reescribir unrpyc en JS) / app de escritorio desde el principio.
2. **Prioridad de entrada**: empezar por `.rpy` y después compilados (recomendado), o atacar compilados primero si tus juegos objetivo solo traen `.rpa`.
3. **Idioma de la interfaz**: español, inglés o ambos.
4. **¿Tenés juegos concretos que quieras analizar?** Sirven como casos de prueba reales.
