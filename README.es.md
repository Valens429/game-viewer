<p align="center">
  <img src="docs/cover.png" alt="RPG Maker Viewer: analizá y jugá cualquier juego de RPG Maker" width="100%">
</p>

# RPG Maker Viewer

**Mirá por dentro cualquier juego de RPG Maker y jugá sus eventos.** Le das la carpeta del juego (o un `.zip`) y te muestra
el resumen, el mundo con cada mapa dibujado y conectado por sus transferencias, el mapa de flujo de todos los eventos, cada
decisión con sus condiciones y efectos, la simulación de rutas hasta cada final, todos los personajes y diálogos, los
interruptores y variables, y un reproductor que dibuja el mapa con sus tiles, los sprites de los eventos y los rostros.

Funciona con **RPG Maker XP, VX, VX Ace, MV y MZ**. Todo corre en tu PC: no se sube nada y **nunca se ejecuta código del
juego** (los scripts de Ruby y los plugins se listan, no se corren).

🌐 [rmv.valens429.site](https://rmv.valens429.site) · 🇬🇧 [Read in English](README.md) · La interfaz también es bilingüe (selector ES / EN en la esquina).

![Mundo](docs/img/02-world.png)

## Qué hace

| | |
|---|---|
| **Resumen** | Palabras, tiempo de lectura, mensajes, decisiones, finales, mapas, páginas de eventos, quién habla más y los eventos con más texto. |
| **Mundo** | Cada mapa dibujado con su tileset y conectado por sus transferencias (también las que van por variable). Hacé clic en uno para verlo entero, jugar desde ahí o ir a sus eventos. Se puede filtrar a los mapas a los que se llega desde el inicio. |
| **Mapa** | Grafo interactivo de cada página de evento, evento común y batalla, con decisiones y finales marcados. |
| **Decisiones** | Cada *Mostrar opciones* con la condición de cada opción, sus efectos sobre interruptores y variables, a dónde lleva y qué finales alcanza. |
| **Rutas** | Simula el juego para encontrar el camino más corto a cada final (Game Over, volver al título…) y qué hay que hacer. |
| **Jugar** | Corre cualquier evento en el navegador sobre su mapa: tiles, autotiles, sprites de los eventos (la página que corresponde a los interruptores del momento), rostros, imágenes y música. A propósito no se camina: elegís el evento y leés. |
| **Notificaciones** | Mientras jugás, un aviso muestra los interruptores y variables que cambian (`+1 → 2`, `OFF → ON`). Se pueden silenciar. |
| **Personajes** | Los actores y los nombres que aparecen en los mensajes, con su rostro, cantidad de líneas, eventos donde hablan y todo lo que dicen. |
| **Guion** | Cada página de cada evento como un guion, con buscador y títulos con el nombre del mapa y del evento. |
| **Variables** | Interruptores, variables, interruptores locales, ítems, armas, armaduras y oro, con sus nombres de la base de datos: dónde cambia y dónde se lee cada uno. |
| **Assets** | Galería de imágenes y audio usados (los archivos cifrados de MV/MZ se descifran en memoria). |
| **Avisos** | Lo que el analizador no pudo seguir del todo: llamadas a scripts, comandos de plugin, eventos paralelos, mapas inalcanzables… |
| **Exportar** | Guion en Markdown o HTML imprimible (PDF), análisis completo en JSON. |

Lee los datos sueltos y los empaquetados —`Game.rgssad` (XP), `.rgss2a` (VX), `.rgss3a` (VX Ace)— en memoria, y las
imágenes y el audio cifrados de MV/MZ (`.rpgmvp`, `.png_`, `.rpgmvo`, `.ogg_`…). No se extrae nada al disco.

### Capturas

*(Todas las capturas usan el juego de ejemplo de `samples/`, con gráficos dibujados por código.)*

| | |
|---|---|
| ![Jugar](docs/img/03-play.png) | ![Rutas](docs/img/04-routes.png) |
| **Jugar** — el mapa, los sprites de los eventos y el rostro de quien habla | **Rutas** — el camino más corto a cada final |
| ![Decisiones](docs/img/05-choices.png) | ![Personajes](docs/img/06-characters.png) |
| **Decisiones** — condiciones, efectos y finales alcanzables | **Personajes** — líneas y rostro de cada uno |

## Instalar y usar

**Lo más fácil:** bajá `RPGMakerViewer.exe` de la página de [Releases](https://github.com/Valens429/rpgmaker-viewer/releases) y hacele doble clic. Se abre el visor en el navegador; pegá la ruta de la carpeta del juego (la del `Game.exe`) o arrastrá un `.zip`. Para salir, cerrá la ventana de la consola.

Los análisis guardados quedan en `%LOCALAPPDATA%\rmview\analyses` (se puede cambiar con la variable de entorno `RMVIEW_DATA`).

### Línea de comandos (opcional)

```powershell
RPGMakerViewer.exe analyze "C:\Juegos\MiRPG" -o analisis.json
RPGMakerViewer.exe serve --port 9000 --no-browser
```

### Desde el código

Necesita Python 3.10+ y Node.js (solo para compilar la interfaz).

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e "core[dev]"
cd web; npm install; npm run build; cd ..
.\.venv\Scripts\rmview           # abre el visor
.\build_exe.ps1                  # genera dist\RPGMakerViewer.exe
```

## Desarrollo

| Qué | Comando |
|---|---|
| API (Python) | `.\.venv\Scripts\rmview serve --no-browser` |
| Interfaz con recarga | `cd web; npm run dev` → `http://localhost:5173` (redirige `/api` al puerto 8777) |
| Tests | `cd core; ..\.venv\Scripts\python -m pytest` |
| Juegos de ejemplo | `python samples\build_rm_demo.py` (MZ) y `python samples\build_xp_demo.py` (XP, suelto y empaquetado) |

El motor de análisis es el mismo del proyecto hermano [Ren'Py Viewer](https://github.com/Valens429/renpy-viewer), y también
sigue abriendo juegos de Ren'Py.

### Lo que todavía no hace

- Los comandos de evento se siguen sin simular el movimiento: no hay caminar, ni disparadores por contacto o región, ni
  tiempos; en su lugar, el reproductor te deja elegir qué evento correr.
- Lo que decidan los scripts de Ruby (XP/VX/VX Ace) o los plugins (MV/MZ) no se puede seguir sin ejecutarlos; el analizador
  marca esos lugares en Avisos.
- Los eventos comunes paralelos o automáticos se analizan como si corrieran una vez, cuando se enciende su interruptor.

## Licencia

[MIT](LICENSE). No está afiliado a los creadores de RPG Maker. Los tiles, personajes y rostros del juego de ejemplo los dibuja
`samples/pixelart.py` y tienen la misma licencia.
