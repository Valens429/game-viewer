# Guion principal del juego de prueba.

label start:
    scene bg aula with fade
    play music "audio/tema_aula.ogg" fadein 1.0
    "Es el último día de clases antes de las vacaciones."
    $ nombre_jugador = renpy.input("¿Cómo te llamás?", default="Alex").strip() or "Alex"
    show mara feliz at left
    m "¡[nombre_jugador]! ¿Venís al parque después de clase?"
    show leo at right
    l "O podés ayudarme con el proyecto de ciencias..."
    extend " si no te molesta, claro."
    profesora "Recuerden entregar los trabajos, ¿eh?"
    "Bedel" "¡La escuela cierra a las seis!"
    yo "Mmm... ¿qué hago?"

    menu eleccion_tarde:
        "¿Qué hacés esta tarde?"
        "Ir al parque con Mara":
            $ afecto_mara += 2
            m "¡Genial! Te espero en la entrada."
            jump parque
        "Ayudar a Leo con el proyecto":
            $ afecto_leo += 2
            jump laboratorio
        "Volver a casa" if not llave_encontrada:
            "Decidís que hoy no es día para nada."
            call pensar_en_casa
            jump final_solitario

label parque:
    scene bg parque with dissolve
    m "Siempre me gustó este lugar.
       Sobre todo cuando atardece."
    menu:
        m "¿Querés un helado?"
        "Sí, de chocolate":
            $ afecto_mara += 1
            m "¡Mi favorito también!"
        "No, gracias":
            m "Bueno... más para mí."
    if afecto_mara >= AFECTO_MINIMO:
        jump .confesion
    else:
        jump final_amigos

label .confesion:
    m "Hay algo que te quería decir hace tiempo..."
    $ persistent.final_mara = True
    jump final_mara

label laboratorio:
    scene bg laboratorio
    play sound "audio/beep.wav"
    l "Bien, primero hay que calibrar el sensor."
    call ayudar_con_sensor from _call_sensor
    if afecto_leo >= AFECTO_MINIMO:
        "Leo sonríe, aliviado."
        $ renpy.jump("final_leo")
    elif llave_encontrada:
        jump final_misterio
    else:
        $ destino = "final_amigos"
        jump expression destino

label ayudar_con_sensor:
    menu:
        "Ajustar el cable rojo":
            $ afecto_leo += 1
            l "¡Funciona!"
        "Ajustar el cable azul":
            l "Eh... eso no era."
            $ llave_encontrada = True
            "Debajo del sensor encontrás una pequeña llave."
    return

label pensar_en_casa:
    n "Camino a casa pensás en todo lo que podría haber pasado."
    n "Mañana será otro día."
    return

label final_mara:
    scene bg atardecer
    m "Gracias por quedarte conmigo."
    "{b}FINAL: Mara{/b}"
    return

label final_leo:
    l "No podría haberlo hecho sin vos."
    "{b}FINAL: Leo{/b}"
    return

label final_amigos:
    "Fue una tarde tranquila entre amigos."
    "{b}FINAL: Amigos{/b}"
    return

label final_solitario:
    "La tarde pasa lenta y silenciosa."
    $ renpy.full_restart()

label final_misterio:
    "La llave abre una puerta que nunca habías visto..."
    call screen mapa_escuela
    jump final_amigos

label escena_borrada:
    "Esta escena nunca se usa."
    jump start
