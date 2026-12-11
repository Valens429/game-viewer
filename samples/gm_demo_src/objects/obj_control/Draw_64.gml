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
