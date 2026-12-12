# Plan: agregar Clickteam Fusion al Game Viewer

Cuarto motor, con el mismo molde que GameMaker: lector binario (`cfwin.py`) -> traductor al modelo comun
(`cfdata.py`) -> `analyze.py` -> web. No se ejecuta codigo del juego.

## Entradas
| Entrada | Prioridad |
|---|---|
| `.exe` de Fusion 2.5 (datos al final, firma `PAME` ANSI / `PAMU` Unicode) | Principal |
| `.ccn` / `.dat` suelto (export, instalador) | Alta |
| Export HTML5, `.mfa`, `.apk` | Media/Baja |

## Traduccion al modelo del visor
| Visor | Fusion |
|---|---|
| Mapa / Mundo | Frame (capas, objetos colocados) |
| Jump | Accion Jump to frame / Next / Previous |
| Label | Grupo de eventos, por frame |
| Variables | Global Values / Strings, Alterable Values, Flags |
| Say | Textos de objetos de texto y accion Set text |
| Menu | Heuristica: clics sobre varios textos de una pantalla |
| Final | End application o frame "ending"/"credits" |

## Fases
1. Lector del contenedor (`cfwin.py`): firma, chunks, zlib, cifrado; cabecera, frames, bancos. Loader + Resumen + Assets.  **HECHA**
   - Verificado con 9 juegos reales (builds 285 a 295, `.exe` y `.dat`): frames, tamaños, cantidad de objetos e imagenes.
   - Cifrado: RC4 estandar, clave = nombre de la app + nombre del `.mfa` (se prueban variantes y se valida con zlib).
   - Imagenes: BGR 24 bits y BGRA 32 bits (zlib o LZ4), banco con las dos disposiciones. Faltan RLE y los modos 6/7.
   - Pendiente: nombres con caracteres raros (un juego de prueba no deduce la clave), sonidos, musicas, fuentes.
2. Frames y Mundo (`CfWorld.tsx`, endpoint `cfframe`).  **HECHA**
   - Objetos: cabeceras (0x2253), nombres (0x2254) y un registro zlib por objeto (0x2256); imagenes con handle de 0 (build >= 284).
   - Se dibujan activos (imagen del primer cuadro), fondos, textos y marcadores para extensiones/contadores. Faltan fuentes y tamanos de letra reales, animaciones y capas ocultas.
3. Eventos: condiciones/acciones -> modelo (`cfdata.py`), Mapa, Variables, Guion, Rutas.  **HECHA** (sin la pestana Codigo)
   - Los eventos estan en el chunk 0x333D de cada frame (0x333C es la transicion). `cfevents.py` los lee: grupos, condiciones, acciones y parametros.
   - Cada frame es una label `frame_N`; el orden de juego sale del chunk 0x222B. Saltos (ir al frame, siguiente, anterior), fin del juego, contadores (7/80-82), textos de objetos de texto y clics en zonas (menu) se traducen; el resto sale como "condicion tipo/numero" con un aviso.
   - Pendiente: nombres legibles para mas condiciones/acciones (hay tablas en los idiomas de Fusion, `Languages/*/Modules/mmf2u.txt`, que no se pueden incluir), valores globales/cadenas, extensiones de terceros.
4. Interfaz: color (ambar), textos ES/EN, README, build.
5. Pruebas: demo sintetico (`samples/build_cf_demo.py`), tests, y juegos reales de Fusion 2.5 instalados en esta PC.

## Riesgos
- Licencia: se escribe desde el formato, sin copiar decompiladores (algunos son GPL; el proyecto es MIT).
- Versiones (2.0, 2.5, 2.5+) cambian campos: leer cada chunk por separado y avisar, como en `gmwin.py`.
- Juegos protegidos / extensiones de terceros: aviso, objeto "desconocido".

