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
