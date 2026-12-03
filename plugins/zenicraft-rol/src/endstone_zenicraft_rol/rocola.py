"""La rocola: agáchate y toca un tocadiscos con la mano vacía → eliges canción → la oyen los cercanos.

Las canciones son sonidos de NUESTRO resource pack (packs/zenicraft_rp, lo arma scripts/rocola.py
desde config/rocola.toml). Bedrock no deja que un disco toque una canción propia sin Beta APIs
(el componente minecraft:record solo acepta los sonidos de los discos vanilla), así que no usamos
discos: el plugin le manda el sonido a cada jugador cercano con play_sound, desde el tocadiscos.

Por qué agachado: tocar un tocadiscos con la mano vacía normal saca el disco que tenga. Así los
discos vanilla siguen funcionando igual.

Límites: quien llega a media canción no la oye (un sonido no se puede "adelantar"), y para agregar
canciones hay que reiniciar (los cels bajan el pack al entrar).
"""

import math
import time

from endstone import Player
from endstone.event import PlayerInteractEvent, event_handler
from endstone.form import ActionForm, Button
from endstone.level import Location

TOCADISCOS = "minecraft:jukebox"


def sonido(cancion: dict) -> str:
    return f"zenicraft.rocola.{cancion['id']}"


class Rocola:
    def __init__(self, plugin, canciones: list[dict], ajustes: dict):
        self.plugin = plugin
        self.canciones = canciones
        self.precio = int(ajustes["precio"])
        self.rango = float(ajustes["rango"])
        # (dimensión, x, y, z) del tocadiscos → la última canción que se puso ahí y quién
        self.sonando: dict[tuple, dict] = {}
        self._ultimo_toque: dict[str, float] = {}

    @event_handler
    def al_tocar(self, event: PlayerInteractEvent):
        if event.action != PlayerInteractEvent.Action.RIGHT_CLICK_BLOCK or not event.has_block:
            return
        bloque = event.block
        if bloque.type != TOCADISCOS:
            return
        jugador = event.player
        item = event.item
        if not jugador.is_sneaking or (item is not None and item.type.id != "minecraft:air"):
            return  # normal (sacar/meter discos): eso lo hace el tocadiscos vanilla
        event.is_cancelled = True
        # En el cel, un toque puede mandar varios eventos seguidos: un menú por segundo
        ahora = time.monotonic()
        if ahora - self._ultimo_toque.get(jugador.name, 0) < 1:
            return
        self._ultimo_toque[jugador.name] = ahora
        # Sacamos los datos del bloque YA: los formularios contestan después y `event.*` ya no vale
        dim = bloque.dimension
        lugar = (dim.type.name, bloque.x, bloque.y, bloque.z)
        centro = Location(dim, bloque.x + 0.5, bloque.y + 0.5, bloque.z + 0.5)
        self.abrir(jugador, lugar, centro)

    # ---------- el menú ----------

    def abrir(self, jugador: Player, lugar: tuple, centro: Location) -> None:
        if not self.canciones:
            jugador.send_message("§7La rocola todavía no tiene canciones. Pídeselas al admin.")
            return
        texto = (f"§7Cada canción cuesta §6{self.precio} Pines§7. La oyen todos los que estén a "
                 f"~{int(self.rango)} bloques cuando empieza.")
        ultima = self.sonando.get(lugar)
        if ultima:
            texto += f"\n\n§7La última que pusieron aquí: §d{ultima['titulo']}§7 ({ultima['quien']})"
        # `c=c`: congela la canción de CADA botón (sin eso todos tocarían la última de la lista)
        botones = [Button(f"§l{c['titulo']}\n§r§8la pidió {c['quien']}",
                          on_click=lambda j, c=c: self.tocar(j, lugar, centro, c))
                   for c in self.canciones]
        if ultima:
            botones.append(Button("§c§lParar la música\n§r§8gratis",
                                  on_click=lambda j: self.parar(j, lugar, centro)))
        jugador.send_form(ActionForm(title="§6§lRocola", content=texto, buttons=botones))

    # ---------- tocar / parar ----------

    def tocar(self, jugador: Player, lugar: tuple, centro: Location, cancion: dict) -> None:
        eco = self.plugin.eco()
        if eco is None:
            jugador.send_message("§cLa rocola no está disponible ahorita.")
            return
        if not eco.cobrar(jugador, self.precio, f"rocola: {cancion['titulo']}"):
            jugador.send_message(f"§cPoner una canción cuesta {self.precio} Pines y tienes {eco.saldo(jugador)}.")
            return
        self._callar(lugar)  # una canción a la vez por tocadiscos
        self.sonando[lugar] = {"id": cancion["id"], "titulo": cancion["titulo"], "quien": jugador.name}
        cercanos = self._cercanos(centro)
        for j in cercanos:
            j.play_sound(centro, sonido(cancion), 1.0, 1.0)
            j.send_message(f"§6§lRocola:§r §f{jugador.name}§7 puso §d{cancion['titulo']}")
        self.plugin.logger.info(f"Rocola: {jugador.name} puso '{cancion['id']}' en {lugar} "
                                f"({len(cercanos)} la oyen)")

    def parar(self, jugador: Player, lugar: tuple, centro: Location) -> None:
        if lugar not in self.sonando:
            jugador.send_message("§7Aquí no está sonando nada.")
            return
        self._callar(lugar)
        for j in self._cercanos(centro):
            j.send_message(f"§6§lRocola:§r §f{jugador.name}§7 paró la música")

    def _callar(self, lugar: tuple) -> None:
        """Calla la canción de ese tocadiscos para TODOS (aunque ya se hayan alejado)."""
        ultima = self.sonando.pop(lugar, None)
        if ultima is None:
            return
        for j in self.plugin.server.online_players:
            j.stop_sound(sonido(ultima))

    def _cercanos(self, centro: Location) -> list[Player]:
        cerca = []
        for j in self.plugin.server.online_players:
            loc = j.location
            if loc.dimension.type == centro.dimension.type and \
                    math.dist((loc.x, loc.y, loc.z), (centro.x, centro.y, centro.z)) <= self.rango:
                cerca.append(j)
        return cerca
