# Personajes, variables e imágenes.

define m = Character("Mara", color="#e07a9a", image="mara")
define l = Character("Leo", color="#6fb3e0")
define s = Character(_("Sofía"), color="#9be07a", image="sofia")
define n = Character(None, kind=nvl)
define yo = Character("[nombre_jugador]", color="#cccccc")
define flash = Fade(0.1, 0.0, 0.5, color="#fff")
define AFECTO_MINIMO = 3

default afecto_mara = 0
default afecto_leo = 0
default llave_encontrada = False
default nombre_jugador = "Alex"

image bg aula = "images/bg aula.png"
image bg parque = "images/bg parque.png"
image mara feliz = "images/mara feliz.png"
image leo:
    "images/leo.png"
    zoom 0.9

init python:
    def saludo(nombre):
        return "Hola, " + nombre
    profesora = Character("Profesora Ruiz", color="#d9b36c")
