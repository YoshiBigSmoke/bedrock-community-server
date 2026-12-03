"""El borde del mundo: un cuadrado alrededor del spawn (0, 0) que no se puede cruzar.

Bedrock NO tiene /worldborder (Java sí), así que lo hacemos nosotros, en dos capas:
1. Caminando: PlayerMoveEvent. Si el paso te deja afuera, se cancela y el server te regresa.
2. Todo lo demás (perlas, caballos, barcos, élitros, portales, waystones...): el plugin revisa
   a todos cada segundo (`revisar`) y a quien esté afuera lo regresa a su último suelo firme.
Además se cancelan los teletransportes y portales que te dejarían afuera.

El tamaño sale de config/temporada.toml (`borde` y `borde_nether` de cada [[semana]]).
El End no tiene borde. Los admins en creativo o espectador tampoco.
"""

import time

from endstone import GameMode, Player
from endstone.event import PlayerMoveEvent, PlayerPortalEvent, PlayerTeleportEvent, event_handler
from endstone.level import Dimension

AVISO_CRUZAR = "§c§lBorde del mundo§r§c: hasta aquí llega ProyectinesCraft"


class Borde:
    def __init__(self, plugin, mundo: int, nether: int, aviso: int):
        self.plugin = plugin
        self.limites = {Dimension.Type.OVERWORLD: mundo, Dimension.Type.NETHER: nether}
        self.aviso = aviso
        self._ultimo_aviso: dict[str, float] = {}

    # ---------- geometría ----------

    def limite(self, dimension) -> int | None:
        """Hasta qué coordenada se puede ir en esa dimensión (None = sin borde, como el End)."""
        return self.limites.get(dimension.type) if dimension is not None else None

    def afuera(self, loc) -> bool:
        lim = self.limite(loc.dimension)
        return lim is not None and (abs(loc.x) > lim or abs(loc.z) > lim)

    def exento(self, jugador: Player) -> bool:
        """Admins en creativo/espectador y quien está en un minijuego (sus arenas están fuera del borde)."""
        if jugador.game_mode in (GameMode.CREATIVE, GameMode.SPECTATOR):
            return True
        mj = self.plugin.server.plugin_manager.get_plugin("zenicraft_minijuegos")
        return mj is not None and mj.en_minijuego(jugador)

    def _avisar(self, jugador: Player, texto: str) -> None:
        # Máximo un aviso cada 3 s: estos eventos llegan muchas veces por segundo
        ahora = time.monotonic()
        if ahora - self._ultimo_aviso.get(jugador.name, 0) > 3:
            self._ultimo_aviso[jugador.name] = ahora
            self.plugin.avisos.barra(jugador, texto, "zona")

    # ---------- capa 1: caminando ----------

    @event_handler
    def al_moverse(self, event: PlayerMoveEvent):
        to = event.to_location
        lim = self.limite(to.dimension)
        if lim is None:
            return
        falta = lim - max(abs(to.x), abs(to.z))  # bloques que le quedan antes del borde
        if falta > self.aviso:
            return  # lo normal: lejos del borde, salimos rápido
        jugador = event.player
        if self.exento(jugador):
            return
        if falta >= 0:
            self._avisar(jugador, f"§eBorde del mundo a {int(falta)} bloques")
        elif not self.afuera(event.from_location):
            # Solo cancelamos el paso que CRUZA. Si ya estaba afuera (p. ej. entró ahí), cancelarle
            # todo lo dejaría congelado: de ese caso se encarga revisar() en el siguiente segundo.
            event.is_cancelled = True
            self._avisar(jugador, AVISO_CRUZAR)

    # ---------- teletransportes y portales que te dejarían afuera ----------
    # Endstone avisa cada tipo de evento por separado (no le manda los teletransportes
    # al handler de PlayerMoveEvent), por eso son dos handlers más.

    def _negar_si_afuera(self, event) -> None:
        jugador = event.player
        if self.afuera(event.to_location) and not self.exento(jugador):
            event.is_cancelled = True
            self._avisar(jugador, "§cEso te mandaría fuera del borde del mundo")

    @event_handler
    def al_teletransportarse(self, event: PlayerTeleportEvent):
        self._negar_si_afuera(event)  # perlas, fruta coral, comandos de addons...

    @event_handler
    def al_cruzar_portal(self, event: PlayerPortalEvent):
        self._negar_si_afuera(event)  # un portal del Nether hecho a más de borde/8 del centro

    # ---------- capa 2: la revisión de cada segundo (la llama el plugin) ----------

    def revisar(self, jugador: Player) -> bool:
        """Si está afuera, lo regresa. Devuelve True si lo tuvo que regresar."""
        if self.exento(jugador) or not self.afuera(jugador.location):
            return False
        volver = self.plugin.suelo_seguro.get(jugador.name)
        if volver is not None and not self.afuera(volver):
            jugador.teleport(volver)
        else:
            # No sabemos dónde estuvo adentro (acaba de entrar al server, por ejemplo): al spawn.
            # guardar=False: no queremos que el pozo lo vuelva a mandar a donde está ahorita.
            self.plugin.ir_spawn(jugador, guardar=False)
        self.plugin.avisos.barra(jugador, AVISO_CRUZAR, "zona")
        return True
