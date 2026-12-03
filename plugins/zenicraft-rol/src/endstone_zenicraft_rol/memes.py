"""Memes en el survival: sonidos del addon Meme Soundboard en ciertos momentos, para reírse.

Al morir (siempre; si fue por caída o explosión, uno especial), al romper diamantes, al comer algo
asqueroso, al entrar al Nether (a veces) y en las bodas del plugin (para todo el server).
Qué suena y qué tan seguido vive en config.toml [memes]: se ajusta sin tocar código.

Para que no moleste: máximo un meme cada `espera_segundos` por jugador (morir y las bodas no esperan).
El sonido sale desde el jugador y lo oyen los que estén cerca (`distancia`).

Antes de que abra el addon (semana 1) los sonidos no existen en los cels: simplemente no se oyen.
Fabricar algo no se puede detectar (Endstone 0.11 no trae evento de crafteo).

Todo se hace DENTRO del handler, con los datos del evento: nada de guardar el evento ni el jugador
para después (eso tumba el server).
"""

import math
import random
import time

from endstone import Player
from endstone.event import (
    BlockBreakEvent,
    EventPriority,
    PlayerDeathEvent,
    PlayerDimensionChangeEvent,
    PlayerItemConsumeEvent,
    event_handler,
)
from endstone.level import Dimension, Location

DIAMANTES = {"minecraft:diamond_ore", "minecraft:deepslate_diamond_ore"}


class Memes:
    def __init__(self, plugin, ajustes: dict):
        self.plugin = plugin
        self.espera = float(ajustes["espera_segundos"])
        self.distancia = float(ajustes["distancia"])
        self.momentos = {k: v for k, v in ajustes.items() if isinstance(v, dict)}
        self.comidas_asco = set(self.momentos.get("asco", {}).get("comidas", []))
        self._ultimo: dict[str, float] = {}  # xuid → cuándo sonó su último meme

    # ---------- tocar ----------

    def _sonido(self, momento: str) -> str | None:
        """El sonido que toca (o None si esta vez no le tocó por probabilidad)."""
        m = self.momentos.get(momento)
        if not m or not m.get("sonidos") or random.random() >= float(m.get("probabilidad", 0)):
            return None
        return random.choice(m["sonidos"])

    def _toca(self, jugador: Player, momento: str, esperar: bool = True) -> None:
        ahora = time.monotonic()
        if esperar and ahora - self._ultimo.get(jugador.xuid, -self.espera) < self.espera:
            return
        sonido = self._sonido(momento)
        if sonido is None:
            return
        self._ultimo[jugador.xuid] = ahora
        self._alrededor(jugador.location, sonido)

    def _alrededor(self, centro: Location, sonido: str) -> None:
        """Lo oyen los que estén a `distancia` del lugar (incluido el jugador)."""
        for j in self.plugin.server.online_players:
            loc = j.location
            if loc.dimension.type == centro.dimension.type and \
                    math.dist((loc.x, loc.y, loc.z), (centro.x, centro.y, centro.z)) <= self.distancia:
                j.play_sound(centro, sonido, 1.0, 1.0)

    def para_todos(self, momento: str) -> None:
        """Bodas: lo oye TODO el server (cada quien desde donde está)."""
        sonido = self._sonido(momento)
        if sonido is None:
            return
        for j in self.plugin.server.online_players:
            j.play_sound(j.location, sonido, 1.0, 1.0)

    # ---------- momentos ----------

    @event_handler(priority=EventPriority.MONITOR)
    def al_morir(self, event: PlayerDeathEvent):
        jugador = event.player
        tipo = str(event.damage_source.type).lower()
        if "fall" in tipo:
            momento = "morir_caida"
        elif "explosion" in tipo:
            momento = "morir_explosion"
        else:
            momento = "morir"
        self._toca(jugador, momento, esperar=False)

    @event_handler(priority=EventPriority.MONITOR)
    def al_romper(self, event: BlockBreakEvent):
        if event.is_cancelled or event.block.type not in DIAMANTES:
            return
        self._toca(event.player, "diamante")

    @event_handler(priority=EventPriority.MONITOR)
    def al_comer(self, event: PlayerItemConsumeEvent):
        if event.is_cancelled or event.item is None or event.item.type.id not in self.comidas_asco:
            return
        self._toca(event.player, "asco")

    @event_handler(priority=EventPriority.MONITOR)
    def al_cambiar_dimension(self, event: PlayerDimensionChangeEvent):
        if event.to_dimension.type != Dimension.Type.NETHER:
            return
        self._toca(event.player, "nether")
