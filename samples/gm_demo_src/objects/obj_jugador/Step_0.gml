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
