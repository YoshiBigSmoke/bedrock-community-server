"""Publica las zonas protegidas en el scoreboard "zc_zonas" para que los addons parchados
(Orbital Arsenal) las respeten.

Por qué un scoreboard: el plugin es Python (Endstone) y el addon es JavaScript (Script API
de Minecraft). No comparten memoria ni archivos, pero los dos pueden leer los scoreboards del
mundo. Cada zona es un "jugador falso" con nombre "x0,y0,z0,x1,y1,z1" (esquinas inclusivas).

Con COMANDOS vanilla (/scoreboard), no con la API de scoreboard de Endstone: esa API dejaba
referencias colgadas al borrar el objetivo (issue #539 de Endstone) y el server tronaba unos
ticks después, cuando alguien entraba o salía (28-oct). Es la misma regla que el marcador de Pines.
"""

OBJETIVO = "zc_zonas"


def publicar(plugin, cajas) -> None:
    def cmd(texto: str) -> None:
        plugin.server.dispatch_command(plugin.server.command_sender, texto)

    # NO se borra el objetivo para "empezar limpio": borrar un objetivo deja referencias colgadas
    # (issue #539) y el server truena cuando alguien entra o sale (28-oct). Solo se crea si no existe
    # (si ya existe, el comando solo da un error inofensivo). Una zona que se quite de la config se
    # queda publicada: solo protege de más, no hace daño.
    cmd(f"scoreboard objectives add {OBJETIVO} dummy {OBJETIVO}")
    for c in cajas:
        nombre = ",".join(str(int(v)) for v in (c.x0, c.y0, c.z0, c.x1, c.y1, c.z1))
        cmd(f'scoreboard players set "{nombre}" {OBJETIVO} 1')
    plugin.logger.info(f"Zonas protegidas publicadas para los addons: {len(cajas)}")
