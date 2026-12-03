"""Lucky blocks: romper uno = una "suerte" al azar de config/lucky.toml.

Qué aprender aquí:
- Selección con PESOS (random.choices): cada suerte tiene un `peso`, y la probabilidad de cada una es
  peso / suma de los pesos. Es una ruleta con pedazos de distinto tamaño.
- Datos vs. código: QUÉ sale vive en lucky.toml; aquí solo está CÓMO se hace cada `tipo` (un método
  `_<tipo>` por cada uno). Los datos se VALIDAN al arrancar: un error en el toml sale en el log al
  prender el server, no cuando alguien rompe el bloque.

Regla de la casa: las malas pueden doler pero NUNCA rompen construcciones. La TNT y los creepers que
salen de un lucky block llevan un TAG (zc_lucky_boom_<daño>); cuando van a explotar se CANCELA la
explosión de verdad y se hace una "de mentira" (partículas + sonido + daño a los jugadores cercanos).
Cancelar el evento completo es seguro; asignar event.block_list tumba el server (ver README.md, Lessons learned).
NUNCA se guarda el objeto del actor para consultarlo después: si ya no existe, `is_valid` no devuelve
False, tumba el server (SIGSEGV; pasó el 28-oct con el husk del sumo). Por eso el tag.
"""

import math
import random
import time
import traceback

from endstone import Player
from endstone.event import ActorExplodeEvent, BlockBreakEvent, EventPriority, event_handler
from endstone.form import ActionForm, Button
from endstone.inventory import ItemStack
from endstone.level import Dimension, Location

BLOQUE = "zenicraft:lucky_block"
TIPOS = {"items", "pines", "mobs", "mlg", "efectos", "escapa", "comandos", "nada"}
TABLAS = {"survival", "guerra"}   # guerra = los lucky blocks de la arena de Lucky Block Wars
# Lo que cada tipo necesita sí o sí en su [[suerte]]
REQUERIDOS = {"items": "items", "pines": "cantidad", "mobs": "mob", "efectos": "efectos", "comandos": "comandos"}
AIRE = "minecraft:air"
OIR = 24           # a cuántos bloques se oye y se ve una suerte
RADIO_BOOM = 5.0   # radio de la explosión de mentira
TAG_BOOM = "zc_lucky_boom_"  # + el daño máximo; lo llevan la TNT y los creepers de un lucky block


def cantidad(valor) -> int:
    """`3` → 3 · `[2, 5]` → al azar entre 2 y 5 (los dos incluidos)."""
    if isinstance(valor, list):
        return random.randint(int(valor[0]), int(valor[1]))
    return int(valor)


def validar(suertes: list[dict]) -> list[str]:
    """Revisa lucky.toml. Devuelve la lista de errores (vacía = todo bien)."""
    errores, ids = [], set()
    if not suertes:
        errores.append("no hay ninguna [[suerte]]")
    for s in suertes:
        nombre = s.get("id", "?")
        if nombre in ids:
            errores.append(f"suerte '{nombre}': id repetido")
        ids.add(nombre)
        tipo = s.get("tipo")
        if tipo not in TIPOS:
            errores.append(f"suerte '{nombre}': tipo '{tipo}' no existe ({', '.join(sorted(TIPOS))})")
        if not isinstance(s.get("peso"), int) or s["peso"] <= 0:
            errores.append(f"suerte '{nombre}': `peso` debe ser un entero mayor que 0")
        if not s.get("mensaje"):
            errores.append(f"suerte '{nombre}': falta `mensaje`")
        for tabla in s.get("tablas", ["survival"]):
            if tabla not in TABLAS:
                errores.append(f"suerte '{nombre}': la tabla '{tabla}' no existe ({', '.join(sorted(TABLAS))})")
        if tipo in REQUERIDOS and REQUERIDOS[tipo] not in s:
            errores.append(f"suerte '{nombre}': el tipo '{tipo}' necesita `{REQUERIDOS[tipo]}`")
        for v in [s.get("cantidad")] + [it.get("cantidad") for it in s.get("items", [])]:
            if isinstance(v, list) and (len(v) != 2 or v[0] > v[1]):
                errores.append(f"suerte '{nombre}': la cantidad {v} debe ser [mínimo, máximo]")
    for tabla in TABLAS:
        if suertes and not any(tabla in s.get("tablas", ["survival"]) for s in suertes):
            errores.append(f"la tabla '{tabla}' no tiene ninguna suerte")
    return errores


def en_dimension(dim) -> str:
    """Los comandos de la consola corren en el Overworld: para el Nether o el End hay que decirlo."""
    nombre = {Dimension.Type.NETHER: "nether", Dimension.Type.THE_END: "the_end"}.get(dim.type, "overworld")
    return f"execute in {nombre} run "


def _vacio(item) -> bool:
    return item is None or item.type.id == AIRE


class Lucky:
    def __init__(self, plugin, datos: dict):
        self.p = plugin
        self.memes_desde = int(datos.get("lucky", {}).get("memes_desde", 1))
        self.suertes: list[dict] = datos.get("suerte", [])
        self._booms: dict[int, float] = {}  # id del actor → cuándo explotó (para no repetir)

    # ---------- la ruleta ----------

    def disponibles(self, tabla: str = "survival") -> list[dict]:
        """Las suertes que pueden salir en esa tabla esta semana."""
        semana = self.p.semana_actual()
        return [s for s in self.suertes
                if tabla in s.get("tablas", ["survival"]) and int(s.get("desde", 0)) <= semana]

    @staticmethod
    def elegir(posibles: list[dict]) -> dict:
        return random.choices(posibles, weights=[s["peso"] for s in posibles])[0]

    # ---------- romper el bloque ----------

    @event_handler(priority=EventPriority.HIGH, ignore_cancelled=True)
    def al_romper(self, event: BlockBreakEvent):
        bloque = event.block
        if bloque.type != BLOQUE:
            return
        # Todo lo del evento se saca AHORA: leer event.* dentro del run_task tumba el server
        jugador = event.player
        nombre = jugador.name  # el Player no se guarda: un tick después se vuelve a pedir por nombre
        dim, x, y, z = bloque.dimension, bloque.x, bloque.y, bloque.z
        tabla = self.p.tabla_lucky(jugador)  # "guerra" en la arena de Lucky Block Wars

        def despues():
            # Un tick después, cuando el bloque ya no está (las suertes usan ese hueco)
            j = self.p.server.get_player(nombre)
            if j is not None:
                self.abrir(j, dim, x, y, z, tabla=tabla)

        self.p.server.scheduler.run_task(self.p, despues, delay=1)

    def abrir(self, jugador: Player, dim, x: int, y: int, z: int,
              forzada: dict | None = None, tabla: str = "survival") -> None:
        """Gira la ruleta y aplica la suerte. `forzada` = una en específico (para probar con /lucky)."""
        posibles = self.disponibles(tabla)
        if not jugador.is_valid or not (posibles or forzada):
            return
        for _ in range(6):
            s = forzada or self.elegir(posibles)
            try:
                mensaje = getattr(self, f"_{s['tipo']}")(s, jugador, dim, x, y, z)
            except Exception:
                self.p.logger.error(f"Lucky '{s['id']}' tronó:\n{traceback.format_exc()}")
                mensaje = None
            if mensaje is not None:
                self._mostrar(s, mensaje, jugador, dim, x, y, z)
                return
            # Esa no se pudo aquí (el MLG bajo techo, el bloque que se escapa sin dónde): sale otra
            if forzada:
                jugador.send_message(f"§7La suerte '{s['id']}' no se puede aquí (mira el log si tronó).")
                return
            posibles = [o for o in posibles if o is not s] or posibles

    def _mostrar(self, s: dict, mensaje: str, jugador: Player, dim, x: int, y: int, z: int) -> None:
        self.p.avisos().titulo(jugador, mensaje, "§8lucky block", 5, 40, 10, ahora=True)
        meme = s.get("meme") if self.p.semana_actual() >= self.memes_desde else None
        sonido = meme or s.get("sonido")
        centro = Location(dim, x + 0.5, y + 0.5, z + 0.5)
        for p in self._cerca(dim, x, y, z, OIR):
            if sonido:
                p.play_sound(centro, sonido, 1.0, 1.0)
            p.spawn_particle("minecraft:totem_particle", x + 0.5, y + 0.8, z + 0.5)
        if s.get("anunciar"):
            self.p.server.broadcast_message(f"§e[Lucky] §f{jugador.name}§7 abrió un lucky block: §r{mensaje}")
        self.p.logger.info(f"Lucky de {jugador.name} en {dim.type.name} ({x}, {y}, {z}): {s['id']}")

    # ---------- los tipos: cada uno devuelve el mensaje, o None si aquí no se puede ----------

    def _items(self, s, jugador, dim, x, y, z):
        centro = Location(dim, x + 0.5, y + 0.3, z + 0.5)
        for it in s["items"]:
            iid, n = it["id"], cantidad(it.get("cantidad", 1))
            if not iid.startswith("minecraft:"):
                # Los de addons (y el propio lucky block) con /give: la API nativa falla con ellos
                self._consola(f'give "{jugador.name}" {iid} {n}')
                continue
            item = ItemStack(iid, n)
            if "encantamientos" in it:
                meta = item.item_meta
                for ench, nivel in it["encantamientos"].items():
                    if not meta.add_enchant(ench, int(nivel), True):
                        self.p.logger.warning(f"Lucky '{s['id']}': no pude encantar {iid} con {ench}")
                item.set_item_meta(meta)
            dim.drop_item(centro, item)  # sale del bloque, como en el mod original
        return s["mensaje"]

    def _pines(self, s, jugador, dim, x, y, z):
        eco = self.p.eco()
        if eco is None:
            return None  # sin economía: sale otra suerte
        n = cantidad(s["cantidad"])
        eco.pagar(jugador, n, f"lucky block ({s['id']})")
        return s["mensaje"].replace("{n}", str(n))

    def _mobs(self, s, jugador, dim, x, y, z):
        n, altura = cantidad(s.get("cantidad", 1)), int(s.get("altura", 0))
        for lugar in self._lugares(dim, x, y, z, n, radio=2, altura=altura):
            actor = dim.spawn_actor(lugar, s["mob"])
            if actor is None:
                continue
            # Se usa AHORA y se suelta: no se guarda (consultarlo después, si ya no existe, tumba el server)
            if "nombre" in s:
                actor.name_tag = s["nombre"]
            if "explota" in s:
                actor.add_scoreboard_tag(f"{TAG_BOOM}{int(s['explota'])}")  # el daño viaja en el tag
        return s["mensaje"]

    def _mlg(self, s, jugador, dim, x, y, z):
        loc = jugador.location
        if loc.dimension.type != Dimension.Type.OVERWORLD:
            return None  # el Nether tiene techo de bedrock
        if loc.dimension.get_highest_block_y_at(math.floor(loc.x), math.floor(loc.z)) > loc.y:
            return None  # algo encima (cueva, árbol, techo): lo subiríamos DENTRO de los bloques
        inv = jugador.inventory
        slot = inv.held_item_slot
        if not _vacio(inv.get_item(slot)):
            slot = next((i for i in range(9) if _vacio(inv.get_item(i))), None)
            if slot is None:
                return None  # barra llena: no hay dónde ponerle la cubeta (no le borramos nada)
        arriba = Location(loc.dimension, loc.x, loc.y + int(s.get("altura", 20)), loc.z, loc.pitch, loc.yaw)
        if not jugador.teleport(arriba):
            return None
        inv.held_item_slot = slot
        inv.set_item(slot, ItemStack("minecraft:water_bucket"))
        return s["mensaje"]

    def _efectos(self, s, jugador, dim, x, y, z):
        for e in s["efectos"]:
            self._consola(f'effect "{jugador.name}" {e["id"]} {int(e.get("segundos", 5))} {int(e.get("nivel", 0))} true')
        return s["mensaje"]

    def _escapa(self, s, jugador, dim, x, y, z):
        radio = int(s.get("radio", 4))
        hub = self.p.hub()
        lugares = [(x + dx, y + dy, z + dz) for dx in range(-radio, radio + 1) for dz in range(-radio, radio + 1)
                   for dy in (0, 1, -1) if abs(dx) + abs(dz) >= 2]
        random.shuffle(lugares)
        for cx, cy, cz in lugares:
            if hub is not None and hub.en_hub(dim, cx, cy, cz):
                continue
            # Aire con suelo abajo. `keep` = setblock solo pone el bloque si ahí hay aire (no borra nada)
            if dim.get_block_at(cx, cy, cz).type == AIRE and dim.get_block_at(cx, cy - 1, cz).type != AIRE:
                self._consola(en_dimension(dim) + f"setblock {cx} {cy} {cz} {BLOQUE} keep")
                for p in self._cerca(dim, cx, cy, cz, OIR):
                    p.spawn_particle("minecraft:villager_happy", cx + 0.5, cy + 0.5, cz + 0.5)
                return s["mensaje"]
        return None

    def _comandos(self, s, jugador, dim, x, y, z):
        for c in s["comandos"]:
            linea = (c.replace("{jugador}", jugador.name)
                     .replace("{x}", str(x)).replace("{y}", str(y)).replace("{z}", str(z)))
            self._consola(en_dimension(dim) + linea)
        return s["mensaje"]

    def _nada(self, s, jugador, dim, x, y, z):
        return s["mensaje"]

    # ---------- explosiones de mentira ----------

    @event_handler(priority=EventPriority.HIGHEST)
    def al_explotar(self, event: ActorExplodeEvent):
        actor = event.actor
        if actor is None:
            return
        tag = next((t for t in actor.scoreboard_tags if t.startswith(TAG_BOOM)), None)
        if tag is None:
            return  # no es de un lucky block: no la tocamos
        event.is_cancelled = True  # la de verdad no pasa (NUNCA asignar event.block_list: SIGSEGV)
        ahora = time.monotonic()
        self._booms = {k: v for k, v in self._booms.items() if ahora - v < 5}
        if actor.id in self._booms:
            return  # un creeper al que le cancelamos la explosión lo vuelve a intentar: una sola vez
        self._booms[actor.id] = ahora
        # Todo lo del evento se saca AHORA (leer event.* después tumba el server)
        loc = event.location
        dim, x, y, z = loc.dimension, loc.x, loc.y, loc.z
        dano = float(tag[len(TAG_BOOM):])
        self.p.server.scheduler.run_task(self.p, lambda: self._boom(tag, dano, dim, x, y, z), delay=1)

    def _boom(self, tag: str, dano_max: float, dim, x: float, y: float, z: float) -> None:
        """Partículas + sonido + daño según la distancia (pegado = `explota` completo; a 5 bloques, nada)."""
        centro = Location(dim, x, y, z)
        for p in self._cerca(dim, x, y, z, 64):
            p.spawn_particle("minecraft:huge_explosion_emitter", x, y, z)
            p.play_sound(centro, "random.explode", 4.0, 1.0)
            d = math.dist((p.location.x, p.location.y, p.location.z), (x, y, z))
            dano = round(dano_max * (1 - d / RADIO_BOOM))
            if dano > 0 and not p.is_dead:
                self._consola(f'damage "{p.name}" {dano} entity_explosion')
        # Si la TNT o el creeper siguen ahí después de cancelar, se quitan por su tag (un comando: sin objetos)
        self._consola(en_dimension(dim) + f"kill @e[tag={tag},x={x:.0f},y={y:.0f},z={z:.0f},r=3]")

    # ---------- /lucky (ops): ver las probabilidades y probar ----------

    def abrir_admin(self, jugador: Player) -> None:
        posibles = self.disponibles()
        total = sum(s["peso"] for s in posibles)

        def probar(j: Player, s: dict):
            loc = j.location
            x, y, z = math.floor(loc.x), math.floor(loc.y), math.floor(loc.z)
            self.abrir(j, loc.dimension, x, y, z, forzada=s)

        botones = [Button("§e§lDarme 5 lucky blocks", on_click=lambda j: self._consola(f'give "{j.name}" {BLOQUE} 5'))]
        botones += [Button(f"{s['id']}  §8{100 * s['peso'] / total:.1f}%\n§r§7{s['tipo']}",
                           on_click=lambda j, s=s: probar(j, s))
                    for s in sorted(posibles, key=lambda s: -s["peso"])]
        jugador.send_form(ActionForm(
            title="§e§lLucky blocks",
            content=f"§7Semana {self.p.semana_actual()}: {len(posibles)} suertes. "
                    f"Toca una para que te salga AHÍ DONDE ESTÁS (prueba).",
            buttons=botones))

    # ---------- ayudantes ----------

    def _consola(self, comando: str) -> bool:
        return self.p.server.dispatch_command(self.p.server.command_sender, comando)

    def _cerca(self, dim, x: float, y: float, z: float, radio: float):
        for p in self.p.server.online_players:
            loc = p.location
            if loc.dimension.type == dim.type and (loc.x - x) ** 2 + (loc.y - y) ** 2 + (loc.z - z) ** 2 <= radio ** 2:
                yield p

    def _lugares(self, dim, x: int, y: int, z: int, n: int, radio: int, altura: int) -> list[Location]:
        """n lugares libres (2 de alto) alrededor del bloque. Con `altura`, lo más alto que se pueda
        hasta esa altura (para que caigan). Si no hay suficientes, el hueco que dejó el bloque."""
        def libre(cx, cy, cz):
            return dim.get_block_at(cx, cy, cz).type == AIRE and dim.get_block_at(cx, cy + 1, cz).type == AIRE

        columnas = [(x + dx, z + dz) for dx in range(-radio, radio + 1) for dz in range(-radio, radio + 1)]
        random.shuffle(columnas)
        lugares = []
        for cx, cz in columnas:
            if len(lugares) >= n:
                break
            if not libre(cx, y, cz):
                continue
            cy = y
            while cy - y < altura and dim.get_block_at(cx, cy + 2, cz).type == AIRE:
                cy += 1
            lugares.append(Location(dim, cx + 0.5, cy, cz + 0.5))
        while len(lugares) < n:
            lugares.append(Location(dim, x + 0.5, y, z + 0.5))
        return lugares
