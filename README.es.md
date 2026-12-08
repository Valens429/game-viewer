<p align="center">
  <img src="docs/cover.png" alt="Ren'Py Viewer: analizá y jugá cualquier novela visual de Ren'Py" width="100%">
</p>

# Ren'Py Viewer

**Analizá y jugá cualquier novela visual de Ren'Py a partir de sus scripts.** Le das la carpeta del juego (o un `.zip`) y te
muestra el resumen, el mapa de flujo, cada decisión con sus condiciones y efectos, la simulación de rutas hasta cada final,
todos los personajes y diálogos, las variables y los assets, y un reproductor que corre el guion con las imágenes del juego.

Todo corre en tu PC: no se sube nada y **nunca se ejecuta código del juego**.

🇬🇧 [Read in English](README.md) · La interfaz también es bilingüe (selector ES / EN en la esquina).

![Resumen](docs/img/01-overview.png)

## Qué hace

| | |
|---|---|
| **Resumen** | Palabras, tiempo de lectura, líneas de diálogo, decisiones, finales, quién habla más, escenas más largas, cobertura de traducciones. |
| **Mapa** | Grafo interactivo de labels, saltos, calls y menús, con vista por archivo para juegos grandes. |
| **Decisiones** | Cada menú con la condición de cada opción, sus efectos sobre variables, a dónde lleva y qué finales alcanza. |
| **Rutas** | Simula el guion para encontrar el camino más corto a cada final y qué hay que elegir, o qué finales no se alcanzan nunca. |
| **Jugar** | Corre el guion en el navegador desde cualquier label, con fondos, personajes (incluso armados por capas), música, decisiones y panel de variables. Si empezás a mitad de capítulo, arma la pantalla con lo que dejaron las labels anteriores. |
| **Notificaciones** | Mientras jugás, un aviso muestra las variables que cambian (`+1 → 2`, `False → True`). Se pueden silenciar. |
| **Personajes** | Quién tiene líneas, palabras, escenas donde habla y todo lo que dice. |
| **Guion** | Todo el texto, con buscador, código y efectos opcionales y vistas previas de imágenes y audio. |
| **Variables** | Dónde se modifica y dónde se consulta cada una. |
| **Assets** | Galería de imágenes usadas, audio y personajes armados con piezas. |
| **Avisos** | Lo que el analizador no pudo seguir del todo (saltos dinámicos, labels que faltan, escenas inalcanzables…). |
| **Exportar** | Guion en Markdown o HTML imprimible (PDF), análisis completo en JSON. |

Lee scripts `.rpy`, compilados `.rpyc` y archivos empaquetados `.rpa` (se leen en memoria, sin extraer nada al disco).

### Capturas

*(Con Purrfect Apawcalypse: Purrgatory Furever. El arte del juego es de sus creadores y se muestra solo para ilustrar la herramienta.)*

| | |
|---|---|
| ![Jugar](docs/img/05-play.png) | ![Notificaciones](docs/img/06-play-notifications.png) |
| **Jugar** — el guion corriendo con las imágenes del juego | **Notificaciones** — variables que cambian mientras jugás |
| ![Mapa](docs/img/02-map.png) | ![Rutas](docs/img/04-routes.png) |
| **Mapa** — flujo entre archivos (clic para abrir el mapa de uno) | **Rutas** — camino más corto a cada final |
| ![Decisiones](docs/img/03-choices.png) | ![Personajes](docs/img/07-characters.png) |
| **Decisiones** — condiciones, efectos y finales alcanzables | **Personajes** — líneas y escenas de cada uno |
| ![Guion](docs/img/08-script.png) | ![Assets](docs/img/09-assets.png) |
| **Guion** — con buscador y condiciones a la vista | **Assets** — galería y personajes armados |

## Instalar

Necesita Python 3.10+ y Node.js (solo para compilar la interfaz).

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e "core[dev]"
cd web; npm install; npm run build; cd ..
```

`npm run build` deja la interfaz compilada en `core/rpyview/web_dist`, que es lo que sirve el servidor.

## Usar

```powershell
.\.venv\Scripts\rpyview serve
```

Abre `http://127.0.0.1:8777`. Pegá la ruta de la carpeta del juego o arrastrá un `.zip`.

Sin interfaz:

```powershell
.\.venv\Scripts\rpyview analyze "C:\Juegos\MiNovela" -o analisis.json
```

Los análisis guardados están en `%LOCALAPPDATA%\rpyview\analyses` (se cambia con la variable `RPYVIEW_DATA`).

## Desarrollo

| Qué | Comando |
|---|---|
| API (Python) | `.\.venv\Scripts\rpyview serve --no-browser` |
| Interfaz con recarga en caliente | `cd web; npm run dev` → `http://localhost:5173` (redirige `/api` al puerto 8777) |
| Tests | `cd core; ..\.venv\Scripts\python -m pytest` |

Estructura y decisiones de diseño: [docs/NOTAS.es.md](docs/NOTAS.es.md). Plan original: [PLAN.md](PLAN.md).

### Qué falta

- Las animaciones (ATL) muestran solo el primer cuadro y el reproductor ignora `zorder`.
- Los juegos que avanzan con pantallas propias o código a medida (point-and-click, historia leída de archivos externos) no se
  pueden seguir del todo sin ejecutarlos; el analizador lo avisa.

## Licencia

[MIT](LICENSE). Las capturas muestran un juego de terceros cuyo arte no está cubierto por esta licencia.
