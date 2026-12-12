<p align="center">
  <img src="docs/cover.png" alt="Game Viewer: Ren'Py, RPG Maker, GameMaker y Clickteam Fusion en una sola app" width="100%">
</p>

# Game Viewer

**Un solo visor para cuatro motores: abrí un juego y mirá cómo está hecho.** Apuntalo a la carpeta de un juego (o a un `.zip`) y
detecta el motor, cambia sus textos y su color — **rosa para Ren'Py, azul para RPG Maker, rojo para GameMaker, ámbar para Clickteam Fusion** — y te muestra
el flujo, cada decisión, los caminos a cada final, cada personaje y línea de diálogo, las variables y los assets.

Todo corre en tu máquina: no se sube nada (salvo los textos, si elegís traducirlos en línea) y **nunca se ejecuta código del juego** (los scripts de Ruby, los plugins y el código
GML se leen y se muestran, nunca se corren).

🇬🇧 [Read in English](README.md) · La interfaz también es bilingüe (selector ES / EN en la esquina).

| Motor | Color | Qué abre |
|---|---|---|
| **Ren'Py** | rosa | scripts `.rpy`, compilados `.rpyc`, archivos `.rpa`, traducciones |
| **RPG Maker** | azul | XP, VX, VX Ace (`.rxdata`/`.rvdata`/`.rvdata2`, archivos empaquetados), MV y MZ (JSON, imágenes y audio cifrados) |
| **GameMaker** | rojo | juegos compilados (`data.win`, bytecode 15+, VM) y proyectos fuente (`.yyp` + `.gml`) |
| **Clickteam Fusion** | ámbar | juegos de Fusion 2.5: el `.exe` (datos `PAME`/`PAMU` al final) o un `.ccn` / `.dat` suelto |

### Capturas

*(Juegos de ejemplo de `samples/`, con gráficos dibujados por código. El color sigue al motor.)*

| | |
|---|---|
| ![Ren'Py · Mapa](docs/shots/renpy-mapa.webp) | ![RPG Maker · Mundo](docs/shots/rpgmaker-mundo.webp) |
| **Ren'Py · Mapa** | **RPG Maker · Mundo** |
| ![GameMaker · Mundo](docs/shots/gamemaker-mundo.webp) | ![GameMaker · Código reconstruido del bytecode](docs/shots/gamemaker-codigo.webp) |
| **GameMaker · Mundo** | **GameMaker · Código reconstruido del bytecode** |
| ![Ren'Py · Decisiones](docs/shots/renpy-decisiones.webp) | ![RPG Maker · Rutas](docs/shots/rpgmaker-rutas.webp) |
| **Ren'Py · Decisiones** | **RPG Maker · Rutas** |
| ![Clickteam Fusion · Resumen](docs/shots/clickteam-resumen.webp) | |
| **Clickteam Fusion · Resumen** | |

## Qué te muestra

Las pestañas se adaptan al motor; la mayoría son comunes.

| | |
|---|---|
| **Resumen** | Palabras, tiempo de lectura, decisiones, finales, personajes, mapas o rooms. En GameMaker, además, el sistema de diálogo detectado; en Clickteam, los frames y la versión del runtime. |
| **Mundo** | RPG Maker: cada mapa dibujado y enlazado por sus transferencias. GameMaker: cada room dibujada (tiles, fondos, instancias, vistas) con los eventos de cada instancia. Clickteam: cada frame dibujado con sus objetos (activos, fondos, textos, contadores). |
| **Eventos** | Solo Clickteam: los grupos de eventos de cada frame (condiciones y acciones), plegables y anidados. |
| **Mapa** | Grafo de flujo interactivo: labels, eventos, scripts, cambios de room, decisiones y finales. |
| **Decisiones / Rutas** | Cada decisión con sus condiciones y efectos, y una simulación que halla el camino más corto a cada final. |
| **Personajes / Guion** | Quién habla y cada línea; el guion como texto legible y con buscador. |
| **Variables** | Dónde cambia y dónde se lee cada interruptor, variable o `global.*`. |
| **Código** | GameMaker: el GML de cada evento de objeto, script y room — el `.gml` tal cual en un proyecto, o **reconstruido del bytecode** en un juego compilado (lo que no se puede reconstruir queda marcado, nunca se inventa). |
| **Jugar** | RPG Maker: corre cualquier evento en el navegador sobre su mapa. |
| **Assets** | Imágenes, sprites, audio, fuentes. Los archivos cifrados de RPG Maker se descifran en memoria. |
| **Avisos** | Lo que el analizador no pudo seguir del todo. |
| **Exportar** | Guion en Markdown o HTML/PDF imprimible, y el análisis completo en JSON. |

### Cómo se lee cada motor

- **Ren'Py:** parsea los scripts (o el AST de los compilados) en labels, menús, saltos, condiciones y diálogo.
- **RPG Maker:** convierte los comandos de evento (mensajes, opciones, bifurcaciones, transferencias, batallas) al mismo modelo.
- **GameMaker:** lee el `data.win` (assets, rooms, objetos, textos, código) o un proyecto `.yyp`, parsea o decompila el GML y lo
  traduce al mismo modelo: las rooms son mapas, los eventos de objeto y los scripts son labels, `room_goto` es un salto y el
  sistema de diálogo se detecta viendo qué función o arreglo recibe más textos. Los juegos compilados con YYC no traen código:
  solo se pueden ver sus assets y rooms.
- **Clickteam Fusion:** lee el contenedor del juego (el `.exe` o un `.ccn`, con su cifrado RC4 y bancos zlib/LZ4), dibuja cada frame y
  traduce sus eventos al mismo modelo: cada frame es una label, «ir al frame» / siguiente / anterior son saltos, «terminar la
  aplicación» es un final, los contadores son variables, los textos son diálogo y los clics sobre varias zonas de una pantalla se
  leen como un menú. Las condiciones y acciones que no sabe nombrar salen como «condición tipo/número», con un aviso.

## Traducir (Ren'Py y RPG Maker MV/MZ)

El selector **Revisar / Traducir** lista cada texto del juego para traducirlo a mano, por CSV o con Google Translate
(gratis, no oficial), Google Cloud o DeepL (con tu clave, guardada cifrada en tu PC). También con un LLM: Claude, una API compatible
con OpenAI o un modelo local (Ollama), que ven quién habla y las líneas anteriores. Un **glosario** fija nombres y términos. Al armar el parche podés **elegir la letra** (útil si la del juego no tiene tildes). Los códigos como `[name]` o `\C[2]`
se protegen y el juego original no se modifica. **Traducir en línea envía los textos al servicio que elijas**; antes de
enviar se muestra cuántos son. **Parche para jugar** descarga un `.zip` con la traducción para descomprimir
sobre una copia del juego (trae un `LEEME.txt` con los pasos).

También está en la versión web, con algunas diferencias: solo Google Translate, Google Cloud y APIs compatibles con
OpenAI (un modelo local tiene que aceptar pedidos del sitio, en Ollama con `OLLAMA_ORIGINS`), las claves duran
mientras la pestaña esté abierta y las traducciones quedan guardadas en ese navegador (exportá el CSV para tener copia).

## Instalar y usar

**Lo más fácil:** bajá `GameViewer.exe` de la página de Releases y hacele doble clic. Se abre el visor en el navegador; pegá la
ruta de la carpeta de un juego (o de un proyecto de GameMaker) o arrastrá un `.zip` a la página. Cerrá la ventana de consola
para salir.

Los análisis guardados quedan en `%LOCALAPPDATA%\rmview\analyses` (se cambia con la variable de entorno `RMVIEW_DATA`).

```powershell
GameViewer.exe analyze "C:\Juegos\MiJuego" -o analisis.json
GameViewer.exe serve --port 9000 --no-browser
```

### Desde el código

Hace falta Python 3.10+ y Node.js (solo para compilar la interfaz).

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e "core[dev]"
cd web; npm install; npm run build; cd ..
.\.venv\Scripts\rmview           # abre el visor
.\build_exe.ps1                  # genera dist\GameViewer.exe
```

## Desarrollo

| Qué | Comando |
|---|---|
| API (Python) | `.\.venv\Scripts\rmview serve --no-browser` |
| Interfaz con recarga | `cd web; npm run dev` → `http://localhost:5173` (redirige `/api` al servidor) |
| Tests | `cd core; ..\.venv\Scripts\python -m pytest` |
| Juegos de ejemplo | `python samples\build_gm_demo.py` y `python samples\build_gm_project.py` (GameMaker), `build_rm_demo.py`, `build_xp_demo.py`, `build_vx_demo.py` (RPG Maker), `build_compiled_demo.py` (Ren'Py), `build_cf_demo.py` (Clickteam Fusion) |

La estructura de carpetas está explicada en [README.md](README.md#development). El plan y lo que falta de GameMaker están en
[PLAN_GAMEMAKER.md](PLAN_GAMEMAKER.md); los de Clickteam, en [PLAN_CLICKTEAM.md](PLAN_CLICKTEAM.md).

### Límites conocidos

- Los comandos de evento y el código GML se siguen de forma estática: no se simulan el movimiento, los tiempos ni lo que se calcula al jugar.
- RPG Maker: los scripts de Ruby y los plugins no se pueden seguir sin ejecutarlos; quedan listados en Avisos.
- GameMaker: al compilar se pierden los nombres de los parámetros y las constantes (`argument0`, `vk_enter` sale como 13); las historias
  que se leen de archivos de localización aparte no se siguen; todavía no hay pestaña Jugar.
- Clickteam Fusion: solo se probaron versiones de Fusion 2.5; todavía no se muestran sonidos, músicas ni fuentes, y las extensiones de
  terceros y los juegos protegidos salen como «objeto desconocido» con un aviso. Los juegos no se pueden jugar en el visor (los eventos se leen como datos).

## Licencia

[MIT](LICENSE). Sin relación con los creadores de Ren'Py, RPG Maker, GameMaker ni Clickteam Fusion. Los gráficos de los juegos de ejemplo los dibuja
`samples/pixelart.py` y tienen la misma licencia.
