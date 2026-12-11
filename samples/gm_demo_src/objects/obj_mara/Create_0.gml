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
