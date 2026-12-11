function scr_dialogo(_quien, _texto) {
    with (obj_control) {
        dialogo[array_length(dialogo)] = _texto;
        hablante[array_length(hablante)] = _quien;
    }
}
