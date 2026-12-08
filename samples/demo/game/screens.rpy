# Pantalla de mapa con zonas clicables.

screen mapa_escuela():
    imagemap:
        ground "images/mapa.png"
        hotspot (10, 10, 100, 100) action Jump("sotano")
        hotspot (200, 10, 100, 100) action Return()

label sotano:
    "El sótano está oscuro y huele a humedad."
    "{b}FINAL: Misterio{/b}"
    return
