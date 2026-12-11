"""El código GML del juego de ejemplo de GameMaker ("Aventura en el Bosque").

Lo usan los dos generadores: `build_gm_project.py` lo escribe como archivos .gml del proyecto y `build_gm_demo.py`
lo compila a bytecode (con `gm_compile.py`) para el data.win. Así los tests pueden comprobar que el código
reconstruido del bytecode es el mismo que el del proyecto.
"""

SCRIPTS = {
    "scr_dialogo": """\
function scr_dialogo(_quien, _texto) {
    with (obj_control) {
        dialogo[array_length(dialogo)] = _texto;
        hablante[array_length(hablante)] = _quien;
    }
}
""",
}

# (objeto, evento) → código. El nombre del evento es el del archivo .gml (Create_0, Step_0, Draw_64…).
EVENTS = {
    ("obj_control", "Create_0"): """\
global.oro = 0;
global.hablo_con_mara = false;
global.cofre_abierto = false;
dialogo = [];
hablante = [];
linea = 0;
""",
    ("obj_control", "Draw_64"): """\
if (array_length(dialogo) > 0) {
    draw_set_font(fnt_pixel);
    draw_text(16, 400, dialogo[linea]);
    if (keyboard_check_pressed(vk_enter)) {
        linea++;
        if (linea >= array_length(dialogo)) {
            dialogo = [];
            hablante = [];
            linea = 0;
        }
    }
}
""",
    ("obj_jugador", "Create_0"): """\
velocidad = 2;
""",
    ("obj_jugador", "Step_0"): """\
var dx = keyboard_check(vk_right) - keyboard_check(vk_left);
var dy = keyboard_check(vk_down) - keyboard_check(vk_up);
if (dx != 0 || dy != 0) {
    x += dx * velocidad;
    y += dy * velocidad;
    image_speed = 1;
} else {
    image_speed = 0;
}
if (room == rm_pueblo && x > 620) {
    room_goto(rm_bosque);
} else if (room == rm_bosque && global.cofre_abierto) {
    room_goto(rm_final);
}
""",
    ("obj_mara", "Create_0"): """\
nombre = "Mara";
if (!global.hablo_con_mara) {
    scr_dialogo("Mara", "¡Hola, viajero! Soy Mara.");
    scr_dialogo("Mara", "Dicen que en el bosque hay un cofre con oro.");
    global.hablo_con_mara = true;
} else if (global.oro >= 50) {
    scr_dialogo("Mara", "¡Encontraste el cofre! Ahora sí, a casa.");
} else {
    scr_dialogo("Mara", "¡Buen viaje!");
}
""",
    ("obj_cofre", "Collision_obj_jugador"): """\
if (!global.cofre_abierto) {
    if (show_question("¿Abrir el cofre?")) {
        global.cofre_abierto = true;
        global.oro += 50;
        image_index = 1;
        audio_play_sound(snd_cofre, 1, false);
        scr_dialogo("", "Encontraste 50 monedas de oro.");
    } else {
        scr_dialogo("", "Mejor no tocar nada.");
    }
} else {
    scr_dialogo("", "El cofre está vacío.");
}
""",
}


# room → código de creación de la room
ROOMS = {
    "rm_final": """\
scr_dialogo("", "Fin. ¡Gracias por jugar!");
game_end();
""",
}


def compiled_name(key) -> str:
    """Nombre del bloque de código en el data.win."""
    if isinstance(key, tuple):
        return f"gml_Object_{key[0]}_{key[1]}"
    return f"gml_GlobalScript_{key}"
