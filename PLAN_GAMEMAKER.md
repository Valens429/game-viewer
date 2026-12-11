# Plan: de RPG Maker Viewer a GameMaker Viewer

## 1. Punto de partida (cómo funciona hoy)

El visor tiene tres capas, y solo la primera es específica de cada motor:

```
loader.py ──► traductor por motor ──► analyze.py / simulate.py ──► JSON (IR) ──► web/ (React)
              rmdata.py  (RPG Maker)    grafo, decisiones, variables,          Mundo, Mapa, Jugar,
              parser.py  (Ren'Py)       finales, rutas                          Guion, Variables…
```

- `rmdata.py` convierte mapas/eventos de RPG Maker al **mismo modelo de sentencias que un guion de Ren'Py**
  (`model.py`: `Label`, `Say`, `Menu`, `Jump`, `If`, `Python`…). Gracias a eso el analizador y el simulador no
  saben nada de RPG Maker.
- La interfaz ramifica por `data.game.engine` en pocos lugares (`App.tsx`, `Overview`, `Characters`, `Variables`,
  `Player`, `rmmap.tsx`).

**Conclusión:** no hay que "reescribir" el visor. Hay que agregar un **tercer motor**: un lector de GameMaker y un
traductor `gmdata.py` que produzca ese mismo modelo, más un renderizador de rooms en la web.

## 2. Por qué GameMaker es más difícil

| | RPG Maker | GameMaker |
|---|---|---|
| Lógica | Comandos de evento estructurados (*Mostrar texto*, *Mostrar opciones*, interruptores) | Código GML libre |
| Diálogos | Comando dedicado | Cada juego inventa su sistema (arrays, scripts, JSON, CSV…) |
| Juego publicado | Datos legibles (JSON / Marshal) | `data.win`: binario con chunks; el código es **bytecode** (VM) o **no existe** (YYC, compilado a nativo) |
| Formato | Estable por versión | Cambia casi en cada versión del runtime (2.3, 2022.x, 2023.x, 2024.x, GMRT) |

Consecuencias:
- Assets, rooms, objetos y strings se pueden leer **siempre** (también en YYC).
- El código solo se puede leer en juegos VM (bytecode) o en proyectos fuente (`.yyp`).
- *Decisiones*, *Rutas* y *Personajes* dependen de **detectar el sistema de diálogo** del juego por heurística.

## 3. Qué entradas soportar

| Entrada | Qué hay | Dificultad | Prioridad |
|---|---|---|---|
| Proyecto fuente GMS2/GameMaker (`.yyp` + `.yy` + `.gml`) | Todo, legible | Baja/media (`.yy` es JSON "tolerante"; desde 2024 cambian las claves) | Alta (sirve de verdad de referencia para tests) |
| Juego compilado VM (`data.win`, `game.unx`, `game.ios`, `game.droid`) | Assets + bytecode | Alta | **Objetivo principal** |
| Juego compilado YYC (`.exe` + `data.win` sin código) | Solo assets/rooms/strings | Media | Alta (es solo un subconjunto del anterior) |
| GM:Studio 1.4 (`.gmx`, XML) | Todo, legible | Media | Baja |
| GM8 / GM8.1 (`.gmk`, `.gm81`, exe empaquetado) | Todo, cifrado | Alta | Fuera de alcance por ahora |
| Nuevo runtime GMRT | Formato distinto | Desconocida | Vigilar |

> GameMaker está instalado en esta PC: se pueden armar juegos de prueba propios, exportarlos como VM y como YYC,
> y comparar lo que lee el visor del `data.win` con el proyecto fuente.

## 4. Cómo se traduce GameMaker al modelo del visor

| Concepto del visor | En RPG Maker | En GameMaker |
|---|---|---|
| Inicio (`start`) | Mapa inicial | Primer room del *room order* (GEN8) |
| Mapa / "Mundo" | Map00X | **Room**: capas de tiles, fondos, instancias con su sprite |
| Transferencia | *Transferir jugador* | `room_goto(rm_x)`, `room_goto_next()`, `room_goto_previous()`, `room_restart()` |
| Página de evento (label) | `map001_ev2_p1` | **Evento de objeto**: `obj_npc_Create`, `obj_npc_Step`, `obj_npc_Alarm0`, `obj_npc_Collision_obj_player`… + creation code del room/instancia |
| Evento común | `call common001` | **Script / función** (`scr_*`, funciones de GML 2.3) |
| Interruptores / variables | `$game_switches` | `global.*`, variables de instancia de objetos persistentes, `ini_*`/`ds_map` de guardado (heurístico) |
| Mostrar texto (`Say`) | Comando 101/401 | Strings pasados a la **función de diálogo detectada** (ver §6) y `show_message`, `draw_text` con literal |
| Mostrar opciones (`Menu`) | Comando 102 | Heurística: arrays de opciones + `switch`/`if` sobre la elección; `show_question` |
| Fin del juego | Game Over / título | `game_end()`, `game_restart()`, room llamado "ending/credits/gameover" |

Nada de esto ejecuta código del juego: se mantiene la promesa del README.

## 5. Fases

### Fase 0 — Preparación (1–2 días)
- Decidir alcance: **¿visor multimotor (RPG Maker + Ren'Py + GameMaker) o solo GameMaker?** (recomendado: multimotor,
  cuesta casi nada mantener lo existente).
- Juntar un corpus de prueba: 2–3 proyectos propios hechos en GameMaker (un juego de diálogos con decisiones, uno de
  plataformas con varias rooms), exportados como VM **y** YYC, de versiones distintas del IDE; más algún juego libre con
  licencia que lo permita.
- `samples/build_gm_demo.py`: genera un proyecto `.yyp` de ejemplo por código (como los demos de RPG Maker), para tests.
- Renombrar paquete/ejecutable (`gmview`, `GameMakerViewer.exe`), `README`, `docs/`. Hacerlo al final si es multimotor.

### Fase 1 — Lector de `data.win`: contenedor y assets (sin código) (1–2 semanas) — ✅ hecha
> Estado: `core/rmview/gmwin.py` + integración en `loader.py`, `analyze.py`, `server.py` y la web (Resumen y
> Assets para GameMaker). Probado con juegos compilados con GameMaker 2023.2+ y 2024.14 (VM), con texturas
> QOI+BZip2, texturas externas `.yytex` y audio embebido/externo. Demo sintético: `samples/build_gm_demo.py`.
> Pendiente para más adelante: las texturas grandes (2048×2048) tardan 1–2 s en decodificarse la primera vez
> (Python puro); conviene un caché en disco o decodificarlas en el navegador.

Nuevo módulo `core/rmview/gmwin.py`, escrito **desde la documentación del formato, sin copiar código de
UndertaleModTool** (es GPL-3; este proyecto es MIT).
- Contenedor `FORM` con chunks: `GEN8` (nombre, versión de bytecode, versión del IDE, room order), `STRG` (strings),
  `TXTR` (texturas PNG; en 2022.x+ también QOI/BZip2), `TPAG` (recortes de textura), `SPRT`, `BGND`, `FONT`, `SOND` +
  `AUDO` + `audiogroupN.dat`, `ROOM`, `OBJT`, `SCPT`, `PATH`, `TMLN`, `LANG`, `EXTN`.
- **Detección de versión** por tamaños/campos de los chunks (el punto más frágil: cada versión agrega campos).
- Detección YYC (chunk `CODE` vacío/ausente) → aviso "este juego no trae código; se muestran solo assets y rooms".
- `loader.py`: reconocer carpetas con `data.win` / `game.unx` / `game.ios` / `game.droid` y `.zip`; exponer sprites
  como PNG recortados en memoria (como hoy con los cifrados de MV).
- Tests: un `data.win` mínimo escrito por nuestro propio writer + los del corpus.

**Entregable visible:** pestaña *Assets* con sprites (animados), fondos, tilesets, sonidos y fuentes; *Resumen* con
versión, cantidad de rooms/objetos/sprites.

### Fase 2 — Rooms y "Mundo" (1 semana) — ✅ hecha
- Parsear rooms: tamaño, vistas, capas (2.x: tiles, assets, backgrounds, instances; 1.x: tiles sueltos), instancias
  con posición, escala, rotación, color, creation code.
- Web: `gmroom.tsx` (análogo a `rmmap.tsx`) que dibuja la room en canvas con el primer frame del sprite de cada
  instancia y su origen; clic en instancia → su objeto y eventos.
- Grafo del *Mundo*: aristas por `room_goto*` (llega en la Fase 4; hasta entonces, el room order como cadena).
- Hecho: `gmwin.parse_room` (capas de fondo, tiles —comprimidos de 2024.2+ y sin comprimir—, assets, instancias;
  vistas) + `GET /api/analyses/{id}/gmroom?name=` + pestaña Mundo (`GmWorld.tsx`): lista de rooms, canvas por capas,
  capas activables, objetos invisibles, vistas, zoom y clic en una instancia. Probado con 4 juegos reales (más de 460 rooms,
  0 errores); los tiles coinciden exactamente con los `.yy` del proyecto fuente.
- Arreglado de paso: el QOI de GameMaker guarda las diferencias en complemento a dos (no con sesgo); antes se
  notaba como franjas en texturas grandes. Comprobado contra la caché del compilador y los PNG fuente.
- Pendiente: las capas 1.x (`_legacy_layers`) no se probaron con un juego de GMS1; las capas de efectos se ignoran.

### Fase 3 — Proyectos fuente `.yyp` (1 semana) — ✅ hecha
- Parser JSON tolerante (comas finales; formato 2.3 y formato 2024 con claves `%Name`/`$GMObject`).
- Leer rooms, objetos (+ eventos `.gml`), scripts, sprites (frames PNG), tilesets, sonidos, *Included Files*.
- Produce **la misma estructura intermedia** que `gmwin.py`, para que todo lo de arriba no distinga la fuente.
- Sirve como verdad de referencia: el mismo juego leído como `.yyp` y como `data.win` debe dar lo mismo.
- Hecho: `gmproj.py` (`GameMakerProject`, misma interfaz que `GameMakerData`: `summary()`, `room()`, archivos
  virtuales) para el formato 2.3 y el de 2024 (`%Name`, `$GMRoom`). Se abre una carpeta con `.yyp`, el `.yyp` mismo o
  un `.zip`. Los tiles de proyecto usan la imagen original (offset y separación del tileset): la web dibuja con
  `origin`/`step`, que ahora también trae el data.win. Los objetos traen la lista de eventos y el padre.
- Comprobado: Practica y RETORNEDTALE dan exactamente lo mismo como proyecto y como `data.win` compilado (resumen,
  sprites, objetos, todas las rooms y los tiles píxel a píxel); Zerex Adventure y BLANK GAME se leen sin avisos.
  `samples/build_gm_project.py` genera `samples/gm_demo_src/`, el mismo juego que `gm_demo`, y los tests comparan los dos.
- Pendiente: rooms que heredan de otra (`parentRoom`) se muestran sin lo heredado (queda un aviso); las capas de
  efectos y las secuencias no se dibujan; el formato 2.3 no se probó con un proyecto real (todos son de 2024).

### Fase 4 — Código GML (la parte grande, 3–5 semanas) — ✅ hecha
Dos frentes que terminan en el **mismo AST de GML** (`gml.py`):
1. **Fuente** (`.gml`): lexer + parser de GML (sintaxis tipo C/JS: `var`, `if/else`, `switch`, `with`, `repeat`,
   funciones y structs de 2.3, `#macro`, `enum`). Reaprovechar ideas de `lexer.py`/`pyexpr.py`.
2. **Bytecode** (`CODE`/`VARI`/`FUNC` de juegos VM): **decompilador parcial** por simulación de pila.
   - Etapa A (rápida, ya muy útil): recuperar *llamadas con sus argumentos constantes* (`room_goto(rm_bosque)`,
     `scr_dialogo("Hola")`), asignaciones a `global.*` e `instance_create*`.
   - Etapa B: reconstruir `if/else`, `switch` y bucles a partir de los saltos (bloques básicos + estructuración).
   - Soportar las variantes de bytecode 13–17 y las instrucciones nuevas de 2.3+.
- Lo que no se entienda se marca en *Avisos* con el objeto/evento y el offset, nunca se inventa.
- Hecho: `gml.py` (lexer + parser con recuperación de errores, sintaxis vieja y de 2.3+, impresor y `facts()`:
  llamadas, asignaciones y textos) y `gmcode.py` (lector de CODE/VARI/FUNC/STRG del bytecode 15+, desensamblador y
  decompilador: simulación de pila + estructuración en if/else, `&&`/`||`, `?:`, while/for/do/repeat, switch, with,
  try/catch, funciones, métodos y structs). Pestaña **Código** (`GmCode.tsx`) con lista por objeto/script/room,
  búsqueda y resaltado; los eventos de la tabla de objetos y de las instancias del Mundo enlazan a su código.
  Los proyectos muestran el `.gml` tal cual (con los errores de sintaxis como avisos).
- Comprobado: el parser lee 434 `.gml` de proyectos reales (1 solo error, en un archivo plantilla que no es GML) y
  `parse → imprimir → parse` da lo mismo en todos. El decompilador abre 2 juegos comerciales (~20 000 bloques, 0
  fallos, ~10 s cada uno) y deja sin estructurar ~0,3 % de los saltos (quedan como comentario `/* salta a … */`).
  Practica y RETORNEDTALE: el código reconstruido trae las mismas llamadas, asignaciones y textos que el fuente.
  `samples/gm_compile.py` (un compilador mínimo de prueba) pone en `gm_demo` el código de `gm_demo_code.py`, y los
  tests comprueban que se reconstruye igual que el `.gml` del proyecto.
- Pendiente: bytecode anterior a 15 (GMS1 viejo) no se lee (se avisa); los nombres de los parámetros se pierden al
  compilar (salen `argument0`…) y las constantes también (`vk_enter` → 13, `ord("W")` → 87); la numeración de
  `pushref` se elige por uso entre la de 2023 y la de 2024. Los `facts()` todavía no se usan: es la Fase 5.

### Fase 5 — Traductor `gmdata.py` → modelo del visor (2 semanas) — ✅ hecha
- Rooms → labels `map`, eventos de objeto y scripts → labels, `room_goto` → `Jump`, `global.x = …` → `Python`,
  `game_end/restart` → fin de juego, `if` → `If`.
- **Detección del sistema de diálogo** (ver §6) → `Say` con hablante y, si se puede, rostro (sprite pasado como
  argumento, p. ej. `spr_face_mara`).
- Con eso salen "gratis" del analizador actual: grafo de flujo, variables (dónde se escriben y leen), guion,
  personajes y, cuando se detecten menús, decisiones y rutas.
- Hecho: `gmdata.py`. Cada room es un "mapa" (entra: Create de sus instancias, códigos de creación, Room Start; después
  el jugador "elige" un evento: paso, colisión, alarma…); cada evento y cada función de script es una label;
  `room_goto` → salto, `instance_create*` / `event_user` / `event_inherited` / función del juego → llamada,
  `game_end` → final, `show_question` → decisión Sí/No. Solo se siguen las variables `global.*` y las de objetos
  persistentes. Sistema de diálogo: la función del juego (o el arreglo) que más textos recibe; el hablante sale de un
  argumento, de un prefijo "Nombre: " o de un arreglo paralelo (retrato `prt[i]`, `talker[i]`).
  `pyexpr` entiende `global.x` y `game_end()`; las líneas de cada sentencia son las del texto de la pestaña Código.
- Comprobado: la demo da lo mismo desde `data.win` y desde el proyecto (personajes, variables, ruta al final). Undertale
  Yellow: 14 418 líneas, 15 finales, personajes reales (Martlet, Ceroba, Flowey…) y 954 variables, en ~35 s (12 s son
  el tope de la simulación). Practica / RETORNEDTALE no tienen sistema de diálogo: solo flujo entre rooms.
- Pendiente: textos que vienen de archivos de localización (underswap); un hablante que se calcula al jugar queda como
  Narrador; `room_goto_next` solo se resuelve si el objeto está en una sola room; las rooms son las únicas "pantallas"
  (no hay pestaña Jugar); los menús propios (no `show_question`) no se detectan todavía.

### Fase 6 — Interfaz (1–2 semanas) — ✅ hecha (salvo "Jugar")
| Pestaña | Para GameMaker |
|---|---|
| Resumen, Assets, Avisos, Exportar | Igual |
| Mundo | Rooms dibujadas + transiciones |
| Mapa (flujo) | Objetos/eventos/scripts y sus saltos de room |
| Guion | **Visor de código GML** con resaltado (fuente o decompilado) + los diálogos detectados |
| Variables | `global.*` y variables de objetos persistentes |
| Personajes / Decisiones / Rutas | Solo si se detectó sistema de diálogo; si no, se ocultan con una explicación |
| Jugar | **Inspector de room**: se recorre la room, se elige una instancia y se leen sus eventos y diálogos. No se ejecuta GML (igual que hoy no se camina) |
- Nuevo panel "Sistema de diálogo": muestra la función candidata y deja elegir otra a mano.
- Textos ES/EN en `en.ts` / `i18n.ts`.
- Hecho: pestañas Mapa, Decisiones, Rutas, Personajes, Guion, Variables y Código activas para GameMaker; panel
  "Sistema de diálogo" en el Resumen (lo elegido y los otros candidatos, con los argumentos del texto y del hablante);
  los `archivo:línea` del Guion y de Decisiones abren el bloque en Código (`SrcRef`); textos y avisos nuevos en EN.
- Pendiente: elegir a mano otra función de diálogo (hoy solo se muestra); la pestaña **Jugar** (inspector de room) no se
  hizo; el enlace al código no salta a la línea.

### Fase 7 — Cierre — en curso
- Probar con el corpus y con juegos reales (VM y YYC, varias versiones).
- `build_exe.ps1`, README ES/EN, capturas, web de `docs/`, release.
- Hecho: app única "Game Viewer" (tema por motor, README ES/EN, `docs/index.html`, `GameViewer.exe` compilado y probado con la demo).
- Pendiente: capturas nuevas, release y repo/URLs definitivos de `docs/` (aún apuntan a rpgmaker-viewer), probar más juegos YYC/otras versiones, resumen de consola que aún dice "Scripts: N .rpy".

**Total estimado:** 2,5–4 meses de trabajo a ritmo parcial. Las fases 1–3 ya dan un producto usable
("explorador de assets y rooms"); las 4–5 lo convierten en un analizador de verdad.

## 6. Detección del sistema de diálogo (la clave para Personajes/Decisiones/Rutas)
1. Contar, para cada función/script, cuántas llamadas reciben **string literales con espacios** (texto humano).
   La de más llamadas es candidata a "función de diálogo".
2. Patrones comunes: `msg[i] = "..."`, arrays de structs `{ name: "...", text: "..." }`, `ds_list_add(dlg, "...")`,
   textos en *Included Files* (JSON, CSV, `.ini`, `.txt` de localización) con claves referenciadas desde el código.
3. Hablante: primer argumento string corto, prefijo `"Nombre: "`, o sprite de rostro pasado como argumento.
4. Opciones: arrays de 2–4 strings cortos seguidos de un `switch`/`if` sobre la variable de elección.
5. El usuario puede corregir la detección desde la interfaz; la elección se guarda con el análisis.

## 7. Riesgos

| Riesgo | Mitigación |
|---|---|
| El formato de `data.win` cambia por versión | Detección por campos, tests por versión, fallar "suave" por chunk (si un chunk no se entiende, el resto se muestra) |
| Juegos YYC no tienen código | Mostrar assets/rooms/strings y explicarlo en Avisos |
| Diálogos con sistemas propios | Heurísticas + selección manual (§6) |
| Licencias: UndertaleModTool es GPL-3 | Implementar desde la especificación, no copiar código |
| GMRT (runtime nuevo) | Detectarlo y avisar "no soportado todavía" |
| Juegos grandes (miles de rooms/sprites) | Cargar texturas bajo demanda (ya existe `_AssetCache`) |

## 8. Decisiones pendientes
1. ¿Multimotor o solo GameMaker? (recomendado: multimotor)
2. ¿Primero juegos compilados (`data.win`) o proyectos (`.yyp`)? (recomendado: Fase 1 con `data.win` sin código
   para tener algo visible rápido, y `.yyp` en paralelo como referencia)
3. ¿Qué juegos concretos se quieren abrir? Saber la versión de GameMaker y si son VM o YYC fija las prioridades.
