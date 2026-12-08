# Ren'Py Viewer — notas de desarrollo

Analizador de novelas visuales hechas en Ren'Py. Le das la carpeta del juego (o un .zip) y te muestra
el resumen, el mapa de flujo, las decisiones, los personajes, todo el guion, las variables, los assets y los avisos.
Todo corre en tu PC: nada se sube a internet y nunca se ejecuta código del juego.

Plan completo y próximas fases: [PLAN.md](../PLAN.md).

## Usarlo

```powershell
.\.venv\Scripts\rpyview serve
```

Se abre el navegador en `http://127.0.0.1:8777`. Ahí pegás la ruta de la carpeta del juego o arrastrás un .zip.

Desde la terminal, sin interfaz:

```powershell
.\.venv\Scripts\rpyview analyze "C:\Juegos\MiNovela" -o analisis.json
```

## Instalar desde cero

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e "core[dev]"
cd web; npm install; npm run build; cd ..
```

`npm run build` deja el visor compilado dentro de `core/rpyview/web_dist`, que es lo que sirve `rpyview serve`.

## Desarrollo

| Qué | Comando |
|---|---|
| API (Python) | `.\.venv\Scripts\rpyview serve --no-browser` |
| Visor con recarga en caliente | `cd web; npm run dev` → `http://localhost:5173` (redirige `/api` al puerto 8777) |
| Tests | `cd core; ..\.venv\Scripts\python -m pytest` |

### Estructura

```
core/rpyview/
  lexer.py     líneas lógicas, bloques por sangría, tokens
  parser.py    .rpy → modelo de sentencias (model.py)
  pyexpr.py    análisis estático del Python embebido (variables, Character, Jump...)
  analyze.py   grafo de flujo, finales, diálogos, variables, assets → JSON
  loader.py    lectura de carpetas, .zip y .rpa (sin extraer al disco)
  rpa.py       índice y contenido de archivos .rpa
  rpyc.py      AST de .rpyc → mismo modelo que el parser
  safepickle.py  lector de pickles que no ejecuta código
  server.py    API FastAPI + archivos del visor
  cli.py       comandos `analyze` y `serve`
core/tests/    tests con pytest
web/src/       visor en React + TypeScript (mapa con Cytoscape)
samples/demo/  juego de prueba con todos los casos que se analizan
```

Los análisis guardados están en `%LOCALAPPDATA%\rpyview\analyses` (se puede cambiar con la variable `RPYVIEW_DATA`).

## Estado

- ✅ **Español / inglés**: selector ES / EN arriba a la izquierda en el inicio y en la barra lateral (se recuerda en el navegador; por defecto sigue el idioma del navegador). Cambia al instante, también a mitad de una partida en *Jugar*, y alcanza a la interfaz, los avisos del análisis, los motivos de final, las rutas y los archivos exportados (Markdown / HTML). Los textos están en `web/src/en.ts` (la clave es el texto en español) y los mensajes que genera el servidor se traducen con patrones en `web/src/serverMsgs.ts`; para agregar otro idioma hay que sumar un diccionario más. Lo que no cambia: el texto del propio juego.
- ✅ Fases 0–3: parser `.rpy`, análisis completo y visor web.
- ✅ Fase 4: juegos compilados. Lee archivos `.rpa` (RPA-2.0, 3.0 y 3.2) y scripts `.rpyc` (RPYC1 y RPYC2, pickles de
  Python 2 y 3). Si hay `.rpy` y `.rpyc` del mismo script, se usa el `.rpy`.
  Los pickles se leen con un lector restringido (`safepickle.py`) que nunca importa ni ejecuta nada.
  Los tests usan un juego compilado generado imitando el formato de Ren'Py (`samples/build_compiled_demo.py`);
  falta probarlo con juegos reales de distintas versiones.
- ✅ Fase 5:
  - Simulador de rutas (`simulate.py`): recorre el guion probando cada opción, sigue las variables y bifurca cuando
    una condición no se puede evaluar. Muestra qué finales salen de cada decisión, el camino más corto a cada final y
    las opciones que nunca aparecen.
  - Pestaña **Rutas**.
  - Idiomas detectados en `tl/` con su cobertura.
  - Vistas previas de imágenes y audio. Solo funcionan con juegos abiertos por ruta; el servidor sirve únicamente los
    archivos multimedia del juego analizado.
  - Exportar el guion a Markdown o HTML (para imprimir como PDF).
  - Probado con 4 juegos reales (2 con `.rpa` compilados, 2 con `.rpy` de 17–22 mil palabras y ~750 labels).
    El análisis usa como máximo ~300 MB y ~15 s. En juegos de exploración libre la simulación de rutas
    queda parcial (lo avisa) porque hay demasiadas combinaciones de variables.
- ✅ Arreglos después de probar con juegos reales:
  - Finales más fieles. Las labels del motor (`splashscreen`, etc.) y el código muerto ya no cuentan como finales. Si
    varios finales saltan a una misma pantalla de "game over", el final es la label que salta, no la pantalla.
  - Las pantallas que devuelven un valor (`call screen` + `Return("x")`) conectan el mapa y la simulación.
  - Mapas grandes: el acomodo se calcula en segundo plano sin congelar la página. Las subrutinas auxiliares se
    ocultan, y con más de 250 nodos arranca una vista por archivo. Los textos de las flechas reservan su espacio
    para no taparse.
  - Pestaña **Jugar**: corre el guion en el navegador desde cualquier label (o desde el mapa con “▶ Jugar desde acá”)
    con fondos, personajes y música. Al empezar se pueden ajustar las variables. Las condiciones que no se pueden
    calcular, las pantallas propias y los saltos dinámicos se preguntan. Tiene botón para volver atrás, historial y
    edición de variables en vivo. No ejecuta código del juego: entiende expresiones y asignaciones simples
    (`src/pyeval.ts`).
- ✅ Personajes armados por piezas (`sprites.py`): lee `image x = LiveComposite(...)`, `ConditionSwitch` y
  `layeredimage` (de `.rpy`) sin ejecutar nada. En **Assets → Personajes armados** se elige personaje, pose y piezas
  (ojos, boca, cola…) y se ve armado, con todas sus imágenes. El reproductor dibuja esos personajes con las
  variables vigentes y entiende `show_character_at_pos(pos, …, "imagen")`. Las rutas de imágenes se resuelven sin
  distinguir mayúsculas (`images/angel` vs `images/Angel`). En el mapa por archivo, los archivos de sprites se marcan
  con 🧩. `layeredimage` en juegos compilados (`.rpyc`) todavía no.
- ✅ Prueba generalizada con otro juego (Patches' Infurno, point-and-click): el código con `renpy.jump ("x")`
  (espacio antes del paréntesis), `renpy.show_screen()` + `ui.interact()` y acciones propias como
  `Function(f, jump_label="x")` ahora se siguen. Las labels "router" (bucles que saltan a muchos cuartos) ya no
  cuentan como finales: bajó de 46 falsos finales a 12 reales, y de 384 a 76 labels "inalcanzables". La simulación
  de ese tipo de juegos queda marcada como parcial con su razón, en vez de mostrar "completa" sin finales.
- ✅ Probado también con Milk outside a bag of milk (PMKM2): 6 de 6 finales alcanzados con simulación completa,
  y personajes con 61 poses sueltas (`gg_mad_1`…) agrupadas por prefijo. Las rutas de imagen relativas a `images/`
  se resuelven.
- ✅ Tamaño y lugar de las imágenes en **Jugar**: el escenario usa la resolución del juego (`gui.init` /
  `config.screen_width`) y escala todo junto. Las imágenes se dibujan a su tamaño real y se colocan como Ren'Py:
  abajo al centro por defecto, `at left/right/center...`, y los `transform` del juego (ATL: `xalign`, `yalign`,
  `xpos`, `xanchor`, `zoom`, `xzoom`) más `im.Scale`, `Transform(zoom=…)` y `im.Flip`.
  - Revisado con los 5 juegos disponibles (Patches' Infurno, Love at Furst Bite, Purrgatory, PMKM y PMKM2).
    Arreglos: posiciones por nombre que el juego traduce a un transform (`"left"` → `leftpos`), capas
    (`onlayer`, `as`, `at a, b`), colores lisos (`ColorizeMatrix`), imágenes con ATL (se ve el primer cuadro en su
    posición), `WhileSpeaking` (boca cerrada), `show ghost` cuando existe `ghost 1`, rutas de imagen con otras
    mayúsculas, variables que solo usan las imágenes (`bfx`), `default x = otra_variable`, `renpy.variant("pc")`
    y condiciones `a or b` que no evalúan la parte que sobra (como Python).
  - Empezar a mitad de capítulo: si la label elegida no pone su propio `scene`, la pantalla se arma con lo que
    dejaron las labels que llegan a ella (fondo, personajes y sus posiciones, siguiendo subrutinas como
    `call olivesad`). Arriba se indica de qué label salió.
  - Falta: animaciones (se muestra el primer cuadro) y `zorder`.
- **Avisos de variables mientras jugás**: cuando un paso cambia una variable aparece un aviso arriba a la derecha del escenario (`+1 → 2` en verde, `-1` en rojo, `False → True`, `= 0` si no existía). Se van solos a los 4 s o con un click. Se ignoran las variables "decorativas" (escritas 5+ veces y nunca leídas, o escritas 100+ veces, como `ptalk`/`ppos`). Cada aviso tiene "silenciar" (se guarda por juego) y el botón 🔔 Notificaciones los apaga del todo. No avisa de lo que cambiás vos a mano en el panel de variables.
- ✅ Prueba con juegos que no están en esta PC (10 proyectos abiertos bajados de GitHub y borrados después): The
  Question y el Tutorial oficiales, los casos de prueba de Ren'Py, Katawa Shoujo Re-Engineered (488 mil palabras),
  Monika After Story (1763 labels), LearnToCodeRPG, el template de mods de DDLC, NQTR, Bygone Days y un ejemplo de
  minijuegos. Ninguno rompió el análisis; el más pesado usó 99 MB y 13 s. Arreglos generales que salieron:
  `im.Composite`, `Solid`/colores (`image bg = "#0000cc"`), `Text`/`ParameterizedText` (`show texto "hola"`),
  `show expression Solid(...)`, `Fixed`, `Crop`, `AlphaMask`, `ConditionSwitch` con `True` sin comillas, nombres
  automáticos de imágenes (`misha_hips_grin.png` → `misha hips_grin`), rutas con `/` adelante, conteo de palabras en
  chino/japonés/coreano (por carácter) y un aviso cuando el juego guarda la historia fuera de los scripts.
- ⏳ Fase 6 (empaquetado): pendiente. Ver [PLAN.md](../PLAN.md).

Archivos que el juego modifica a propósito (cabeceras `.rpa`/`.rpyc` alteradas) se informan como error y el
análisis sigue con el resto.
