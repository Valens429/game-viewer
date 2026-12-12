# Plan: traducción de juegos dentro de Game Viewer

Función nueva del visor, no una app aparte: se abre el juego como siempre y una pestaña **Traducción** permite
traducir sus textos, revisarlos y exportar un parche. El juego original nunca se modifica y nunca se ejecuta su código.

## Qué hace
1. **Extrae** los textos del juego abierto (diálogo, opciones, nombres, descripciones, textos de interfaz).
2. **Traduce** con el método que elija el usuario.
3. **Revisa**: tabla original / traducción, editable, con filtros y estado (pendiente, automática, revisada, con problema).
4. **Exporta** un parche para jugar traducido (carpeta o `.zip` con solo los archivos nuevos o cambiados).

## Métodos de traducción
| Método | Clave | Notas |
|---|---|---|
| Google Translate gratis | No | Endpoint no oficial: puede limitar o dejar de andar sin aviso |
| Google Cloud Translation | Del usuario | Oficial, se cobra por carácter |
| DeepL | Del usuario | Buena calidad, tiene nivel gratuito |
| LLM (Claude o API compatible con OpenAI, incluye Ollama local) | Del usuario / ninguna | Recibe contexto: quién habla, líneas vecinas, glosario |
| Manual (CSV exportar / importar) | No | Para traducir afuera o corregir en bloque |

Todos cumplen la misma interfaz (`translate(lote, origen, destino, glosario)`), así agregar otro es un archivo.
Se usa `urllib` de la biblioteca estándar: sin dependencias nuevas.

## Arquitectura
```
core/rmview/translate/
  units.py       TextUnit: id estable, motor, archivo, ubicación, original, hablante, contexto, traducción, estado
  extract_*.py   un extractor por motor (guarda DÓNDE está cada texto para poder reescribirlo)
  protect.py     oculta códigos antes de traducir y verifica que vuelvan todos
  providers/     un archivo por método
  jobs.py        lotes, reintentos, pausa/reanudar, progreso
  store.py       memoria de traducción por juego
  apply_*.py     un escritor de parche por motor
web/src/pages/Translate.tsx
```

- El análisis actual no alcanza para reescribir: `file`/`line` de `model.py` sirven para mostrar (en RPG Maker son
  sintéticos). Los extractores reutilizan los lectores (`rmdata`, `rpyc`, `gmwin`, `cfwin`) y guardan la ubicación real.
- Las traducciones se guardan por huella del juego (no por id de análisis), así sobreviven a volver a analizarlo.
- Cada texto repetido se traduce una sola vez (menos costo).
- **Códigos protegidos:** Ren'Py `[var]`, `{tags}`; RPG Maker `\V[n]`, `\N[n]`, `\C[n]`, `\.`, `\!`; `%s`, `\n`.
  Si falta alguno en la respuesta, la línea queda "con problema" y no entra al parche.

## Claves API y privacidad
- Se guardan solo en esta PC, cifradas con DPAPI de Windows. Nunca van a los análisis, exportaciones, logs ni al repo.
- La interfaz las muestra enmascaradas y la API nunca las devuelve.
- Hoy el servidor solo valida `Host`. Antes de agregar claves hay que validar también `Origin` en las rutas que
  escriben o gastan, para que otra página abierta en el navegador no pueda usar la clave.
- El README promete "no se sube nada": traducir en línea es opcional y la pantalla avisa que los textos se envían al
  servicio elegido. Antes de empezar muestra cantidad de caracteres y costo estimado. Actualizar el README.

## Parche por motor
| Motor | Cómo | Dificultad | Riesgo |
|---|---|---|---|
| Ren'Py | `game/tl/<idioma>/` para opciones y strings, más un `.rpy` propio con `config.say_menu_text_filter` para el diálogo | Baja | Líneas idénticas comparten traducción |
| RPG Maker MV/MZ | Reescribir `data/*.json` en la carpeta del parche | Baja | Ajustar el ancho de línea (4 líneas por cuadro) |
| RPG Maker XP/VX/Ace | Falta escribir Ruby Marshal y volver a empaquetar el archivo (hay código de cifrado en `rgss.py`) | Media | Verificar qué prioridad tiene el archivo empaquetado sobre los sueltos |
| GameMaker (proyecto) | Cambiar los literales de los `.gml` en una copia | Media | Distinguir texto visible de identificadores |
| GameMaker (compilado) | Agregar cadenas al `data.win` y repuntar punteros | Alta | Fuentes sin á/ñ; YYC sin código |
| Clickteam Fusion | Recomprimir y recifrar chunks | Muy alta | En la primera versión: solo ver y exportar CSV |

## Fases
1. **Textos:** `TextUnit`, extractores de Ren'Py y MV/MZ, protección de códigos, exportar/importar CSV. Sirve sin red.  **HECHA**
   - Selector Revisar / Traducir en el visor; tabla editable; una traducción por texto distinto, guardada por ruta del juego.
   - Solo juegos abiertos por ruta (no `.zip` ni versión web). Sin XP/VX/Ace. En `.rpyc` no salen los textos de pantallas.
   - Ya se valida `Origin` en el servidor. El enmascarado de códigos queda para la fase 2; por ahora solo se verifican.
2. **Traducir:** Google gratis, Google Cloud y DeepL; claves, `Origin`, lotes, memoria, pestaña Traducción.  **HECHA**
   - Google gratis probado de verdad; Google Cloud y DeepL solo sin red (falta probarlos con una clave).
   - Una memoria por juego y por idioma de destino. Los nombres propios no se traducen salvo que se pida.
3. **Jugar traducido:** parche de Ren'Py y MV/MZ; probarlo corriendo los juegos fuera del visor.  **HECHA**
   - Ren'Py: un solo `.rpy` (`config.say_menu_text_filter` y `config.replace_text`), sin `tl/`. Verificado con el SDK 8.5.2.
   - MV/MZ: solo los `data/*.json` cambiados, más los originales. Los mensajes largos abren otro cuadro.
     Falta probarlo en un juego real: el de ejemplo no trae el motor.
   - Los textos de pantallas Ren'Py con `[variables]` pueden quedar sin traducir.
4. **LLM y glosario:** contexto por escena, nombres de personajes fijos.  **HECHA**
   - Claude (SDK oficial `anthropic`, por defecto Opus 5.5, con reintento en otro modelo si declina) y API compatible
     con OpenAI / Ollama. Probados sin red: falta una prueba real con clave o con un modelo local.
   - El glosario por juego e idioma también se aplica a Google y DeepL.
   - La clave de una API compatible con OpenAI solo se manda a la dirección con la que se guardó.
5. **Más motores:** por ahora no. La traducción queda en Ren'Py y RPG Maker (decisión del 2026-12-12).
6. **Versión web:** la pestaña queda oculta hasta entonces (Pyodide no puede llamar igual a las APIs, y DeepL no
   permite llamadas directas desde el navegador).

## Pruebas
- Proveedor falso (sin red ni claves) para todos los tests.
- Con los juegos de `samples/`: aplicar la traducción "identidad" no cambia el contenido; aplicar una falsa y volver a
  analizar muestra los textos nuevos.
- Los códigos protegidos sobreviven a cada proveedor.
