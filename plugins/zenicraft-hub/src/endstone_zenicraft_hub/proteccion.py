"""Protección del hub: todo lo que pase DENTRO de la caja se cancela.

Idea central: casi todos los eventos de Endstone son "cancelables". Si el handler hace
`event.is_cancelled = True`, el server se comporta como si eso nunca hubiera pasado.
Proteger una zona = escuchar cada forma de modificarla y decir que no.
"""

import time

from endstone import Player
from endstone.actor import Mob
from endstone.event import (
    ActorDamageEvent,
    ActorExplodeEvent,
    ActorSpawnEvent,
    BlockBreakEvent,
    BlockExplodeEvent,
    BlockFromToEvent,
    BlockPistonExtendEvent,
    BlockPistonRetractEvent,
    BlockPlaceEvent,
    EventPriority,
    LeavesDecayEvent,
    PlayerCommandEvent,
    PlayerInteractActorEvent,
    PlayerInteractEvent,
    event_handler,
)

# Mobs que no queremos en el spawn (los pacíficos sí pueden estar)
HOSTILES = {
    "minecraft:zombie", "minecraft:husk", "minecraft:drowned", "minecraft:zombie_villager",
    "minecraft:skeleton", "minecraft:stray", "minecraft:bogged", "minecraft:creeper",
    "minecraft:spider", "minecraft:cave_spider", "minecraft:enderman", "minecraft:witch",
    "minecraft:slime", "minecraft:phantom", "minecraft:pillager", "minecraft:vindicator",
    "minecraft:evocation_illager", "minecraft:ravager", "minecraft:silverfish", "minecraft:breeze",
}

# Prefijos (namespace) de addons cuyos mobs son casi todos hostiles/bosses
NAMESPACES_HOSTILES = {"zom", "dungeons", "bomd"}

AVISO = "§c§lEl spawn está protegido"


def es_hostil(tipo: str) -> bool:
    return tipo in HOSTILES or tipo.split(":")[0] in NAMESPACES_HOSTILES


def es_estante_vanilla(tipo: str | None) -> bool:
    """Los estantes de Minecraft ('minecraft:oak_shelf', 'minecraft:spruce_shelf'...). Los muebles de los addons
    (p. ej. 'ff:wooden_oak_shelf' de Fabulous Furniture) no intercambian items y no tienen el bug."""
    return bool(tipo) and tipo.startswith("minecraft:") and tipo.endswith("_shelf")


class Proteccion:
    def __init__(self, plugin):
        self.plugin = plugin
        self._ultimo_aviso: dict[str, float] = {}

    # ---------- helpers ----------

    def _en_hub_bloque(self, bloque) -> bool:
        return self.plugin.en_hub(bloque.dimension, bloque.x, bloque.y, bloque.z)

    def _puede_editar(self, jugador: Player) -> bool:
        """Solo los operadores con /hubeditar activado se saltan la protección."""
        return jugador.name in self.plugin.editores

    def _negar(self, event, jugador: Player | None = None) -> None:
        event.is_cancelled = True
        if jugador is None:
            return
        # Avisar máximo cada 2 s (si no, romper con el dedo pegado spamea la pantalla)
        ahora = time.monotonic()
        if ahora - self._ultimo_aviso.get(jugador.name, 0) > 2:
            self._ultimo_aviso[jugador.name] = ahora
            self.plugin.avisos.barra(jugador, AVISO, "zona")

    # ---------- jugadores modificando bloques ----------

    @event_handler(priority=EventPriority.LOWEST)
    def al_romper(self, event: BlockBreakEvent):
        if self._en_hub_bloque(event.block) and not self._puede_editar(event.player):
            self._negar(event, event.player)

    @event_handler(priority=EventPriority.LOWEST)
    def al_poner(self, event: BlockPlaceEvent):
        if self._en_hub_bloque(event.block) and not self._puede_editar(event.player):
            self._negar(event, event.player)

    @event_handler(priority=EventPriority.LOWEST)
    def al_interactuar(self, event: PlayerInteractEvent):
        # Solo clics SOBRE bloques: encendedor, cubetas, cofres, trampillas, huevos de mob...
        # (los clics al aire, como comer, no tocan el hub y los dejamos pasar)
        if not event.has_block:
            return
        if es_estante_vanilla(event.block.type):
            # Bug de Minecraft (29-oct): un estante con corriente intercambia sus items con tu barra y, si lo
            # rompes justo en ese momento, el item queda en tu barra Y cae del estante (duplicado, un stack
            # entero). Sin poder meterle items el estante es solo decoración: no hay nada que duplicar.
            event.is_cancelled = True
            ahora = time.monotonic()
            if ahora - self._ultimo_aviso.get(event.player.name, 0) > 2:
                self._ultimo_aviso[event.player.name] = ahora
                self.plugin.avisos.barra(event.player, "§eLos estantes son solo de decoración", "zona")
            return
        if self._en_hub_bloque(event.block) and not self._puede_editar(event.player):
            self._negar(event)  # sin aviso: se dispara muchísimo con clics normales

    @event_handler(priority=EventPriority.LOWEST)
    def al_interactuar_entidad(self, event: PlayerInteractActorEvent):
        # Marcos, armor stands, etc. que estén en el hub
        loc = event.actor.location
        if self.plugin.en_hub(loc.dimension, loc.x, loc.y, loc.z) and not self._puede_editar(event.player):
            self._negar(event)

    # ---------- el mundo modificando bloques ----------

    # Explosiones: si alcanzan ALGÚN bloque del hub, se cancelan completas; si no, ni las tocamos.
    # NUNCA asignar `event.block_list = [...]`: en Endstone 0.11 eso tumba el server (SIGSEGV),
    # y como se hacía en CADA explosión del mundo, cualquier creeper podía tirarlo (26-oct).
    # El hub flota en y=175-290: casi ninguna explosión llega; perder esa granularidad no importa.

    def _toca_hub(self, event) -> bool:
        return any(self._en_hub_bloque(b) for b in event.block_list)

    @event_handler(priority=EventPriority.LOWEST)
    def al_explotar_entidad(self, event: ActorExplodeEvent):
        if self._toca_hub(event):
            event.is_cancelled = True

    @event_handler(priority=EventPriority.LOWEST)
    def al_explotar_bloque(self, event: BlockExplodeEvent):
        if self._toca_hub(event):
            event.is_cancelled = True

    @event_handler(priority=EventPriority.LOWEST)
    def al_fluir(self, event: BlockFromToEvent):
        # Agua/lava de AFUERA entrando al hub. El agua propia del pozo ya está quieta.
        if self._en_hub_bloque(event.to_block) and not self._en_hub_bloque(event.block):
            event.is_cancelled = True

    @event_handler(priority=EventPriority.LOWEST)
    def al_extender_piston(self, event: BlockPistonExtendEvent):
        if self._en_hub_bloque(event.block):
            event.is_cancelled = True

    @event_handler(priority=EventPriority.LOWEST)
    def al_retraer_piston(self, event: BlockPistonRetractEvent):
        if self._en_hub_bloque(event.block):
            event.is_cancelled = True

    @event_handler(priority=EventPriority.LOWEST)
    def al_caer_hojas(self, event: LeavesDecayEvent):
        # Los cerezos vienen de Java: en Bedrock podrían deshojarse solos. Aquí no.
        if self._en_hub_bloque(event.block):
            event.is_cancelled = True

    # ---------- seres vivos ----------

    @event_handler(priority=EventPriority.LOWEST)
    def al_aparecer(self, event: ActorSpawnEvent):
        # En el hub no nace NINGÚN mob (ni de vanilla ni de addons). Items y flechas sí.
        actor = event.actor
        if isinstance(actor, Mob) and not isinstance(actor, Player):
            loc = actor.location
            if self.plugin.en_hub(loc.dimension, loc.x, loc.y, loc.z):
                event.is_cancelled = True

    def barrer_hostiles(self) -> None:
        """Cada pocos segundos: saca del hub a los hostiles que entraron (ej. bosses que vuelan).
        Solo hostiles: si alguien llega con su perro, NO se lo borramos."""
        mundo = self.plugin.overworld()
        for actor in mundo.actors:
            if isinstance(actor, Player) or not es_hostil(actor.type):
                continue
            loc = actor.location
            if self.plugin.zona_hub.contiene(loc.x, loc.y, loc.z):
                actor.remove()

    # ---------- comandos de addons que NO deberían ser para todos ----------

    @event_handler(priority=EventPriority.LOWEST)
    def al_usar_comando(self, event: PlayerCommandEvent):
        # Ej. /ws:adminpanel cambia la config de las waystones PARA TODOS y el addon deja que
        # cualquiera lo use. Lo cortamos aquí: solo operadores.
        nombre = event.command.lstrip("/").split(" ")[0].lower()
        if nombre in self.plugin.comandos_solo_ops and not event.player.is_op:
            event.is_cancelled = True
            event.player.send_message("§cEse comando es solo para administradores.")

    @event_handler(priority=EventPriority.LOWEST)
    def al_recibir_dano(self, event: ActorDamageEvent):
        actor = event.actor
        if not isinstance(actor, Player):
            return
        # 1) En el hub nadie se lastima: ni PvP, ni caídas, ni nada
        loc = actor.location
        if self.plugin.en_hub(loc.dimension, loc.x, loc.y, loc.z):
            event.is_cancelled = True
            return
        # 2) Recién vuelto a donde murió: inmune a TODO. Y mientras, él tampoco le pega a otros
        #    jugadores (si no, la inmunidad serviría para vengarse gratis). A los mobs sí.
        inmunes = self.plugin.muerte.inmunes
        atacante = event.damage_source.actor  # quien lo causó (en una flecha: quien disparó)
        if actor.name in inmunes or (isinstance(atacante, Player) and atacante.name in inmunes):
            event.is_cancelled = True
            return
        # 3) Viajando al survival: SOLO se perdona la caída (lava, mobs, etc. siguen doliendo)
        if actor.name in self.plugin.viajando and "fall" in str(event.damage_source.type).lower():
            event.is_cancelled = True
