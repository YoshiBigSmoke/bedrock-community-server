"""El kit del spawn (brújula + guía) y todo lo que lo rodea: dárselo a la gente, abrir los
menús al tocarlos, y los "portales" (el pozo de la pagoda y la red para quien se cae de la isla).

El kit SOLO existe en el spawn: en el survival cada quien tiene su inventario aparte
(ver inventarios.py) y para volver se usa /spawn.
"""

import json
import time
from datetime import datetime

from endstone import Player
from endstone.event import (
    PlayerDropItemEvent,
    PlayerInteractEvent,
    PlayerJoinEvent,
    PlayerMoveEvent,
    PlayerRespawnEvent,
    event_handler,
)
from endstone.form import ActionForm, Button, ModalForm, TextInput
from endstone.inventory import ItemStack

from .guia import abrir_guia

# Sin negritas: el nombre del item seleccionado se pinta sobre la barra cada vez que entras al spawn
# (el slot 0 es la brújula) y en negritas se encimaba feo con los avisos.
NOMBRE_BRUJULA = "§bMenú ProyectinesCraft"
NOMBRE_GUIA = "§eGuía ProyectinesCraft"
# Nombres anteriores: también cuentan como kit (y dar_kit los reemplaza por los nuevos)
NOMBRES_VIEJOS = {"§b§lMenú ZeniCraft", "§b§lMenú ProyectinesCraft"}
NOMBRES_VIEJOS_GUIA = {"§e§lGuía ProyectinesCraft"}
SLOT_BRUJULA, SLOT_GUIA = 0, 1


def _nombre(item: ItemStack | None, tipo: str) -> str | None:
    if item is None or item.type.id != tipo:
        return None
    return item.item_meta.display_name


# OJO: cualquiera puede renombrar una brújula o un libro en un yunque con estos nombres.
# Aquí no importa: el kit no da nada que los demás no tengan. Si un item diera VENTAJAS,
# identificarlo por el nombre NO bastaría (habría que usar un item custom de un pack).
def es_brujula(item) -> bool:
    return _nombre(item, "minecraft:compass") in {NOMBRE_BRUJULA} | NOMBRES_VIEJOS


def es_guia(item) -> bool:
    return _nombre(item, "minecraft:book") in {NOMBRE_GUIA} | NOMBRES_VIEJOS_GUIA


def es_kit(item) -> bool:
    return es_brujula(item) or es_guia(item)


def _item(tipo: str, nombre: str, lore: list[str]) -> ItemStack:
    item = ItemStack(tipo)
    meta = item.item_meta
    meta.display_name = nombre
    meta.lore = lore
    item.set_item_meta(meta)
    return item


def nueva_brujula() -> ItemStack:
    return _item("minecraft:compass", NOMBRE_BRUJULA, ["§7Tócala para viajar", "§7Survival · Minijuegos · Ideas"])


def nueva_guia() -> ItemStack:
    return _item("minecraft:book", NOMBRE_GUIA, ["§7Tócalo para ver todo lo que hay", "§7en ProyectinesCraft"])


class Menu:
    def __init__(self, plugin):
        self.plugin = plugin
        self._ultimo_menu: dict[str, float] = {}
        self._ultimo_portal: dict[str, float] = {}
        self._intro_al_reaparecer: set[str] = set()  # entraron muertos: la intro va al reaparecer

    # ---------- el kit del spawn ----------

    def dar_kit(self, jugador: Player) -> None:
        """Pone la brújula y la guía en su lugar (solo debe llamarse en modo spawn)."""
        inv = jugador.inventory
        for i in range(inv.size):  # quita kits repetidos o con nombre viejo
            if es_kit(inv.get_item(i)):
                inv.set_item(i, None)
        inv.set_item(SLOT_BRUJULA, nueva_brujula())
        inv.set_item(SLOT_GUIA, nueva_guia())

    def en_modo_spawn(self, jugador: Player) -> bool:
        modo = self.plugin.inv.modo(jugador)
        return modo == "spawn" or (modo is None and self.plugin.jugador_en_hub(jugador))

    @event_handler
    def al_entrar(self, event: PlayerJoinEvent):
        # Esperamos 1 s (20 ticks): justo al entrar el inventario aún no está listo.
        # Solo el nombre cruza al lambda: si se sale en ese segundo, el Player guardado apunta a
        # memoria liberada y hasta `is_valid` da SIGSEGV (crash del 28-oct).
        nombre = event.player.name
        self.plugin.server.scheduler.run_task(self.plugin, lambda: self._bienvenida(nombre), delay=20)

    def _bienvenida(self, nombre: str):
        p = self.plugin
        jugador = p.server.get_player(nombre)
        if jugador is None:
            p.logger.info(f"Bienvenida: {nombre} ya no está (se salió en el primer segundo)")
            return
        p.logger.info(f"Bienvenida de {jugador.name}: modo={p.inv.modo(jugador)} muerto={jugador.is_dead} "
                      f"intro={'sí' if p.intro.activa else 'no'}")
        if not p.intro.activa:
            self._bienvenida_sin_intro(jugador)
            return
        p.intro.restaurar(jugador)  # por si se salió a media intro la vez pasada
        if jugador.is_dead:
            # Entró en la pantalla de "moriste": la intro sale en cuanto reaparezca
            self._intro_al_reaparecer.add(jugador.name)
            p.logger.info(f"Bienvenida de {jugador.name}: entró muerto, la intro va al reaparecer")
            return
        # TODOS empiezan en el spawn: la intro necesita la isla cargada en su cel, y JUGAR los deja
        # en la plaza. Si venía del survival, se guarda dónde estaba (como con /spawn): sin cama,
        # el pozo lo regresa ahí. guardar=False para el jugador nuevo: entra por el spawn.
        p.ir_spawn(jugador, guardar=not self.en_modo_spawn(jugador))
        if p.inv.modo(jugador) != "spawn":
            return  # no se pudo guardar su inventario: ir_spawn ya le avisó y lo dejó donde estaba
        # Medio segundo después, ya en la plaza, arranca la animación
        p.server.scheduler.run_task(
            p, lambda: (j := p.server.get_player(nombre)) is not None and p.intro.empezar(j), delay=10)

    def _bienvenida_sin_intro(self, jugador: Player):
        """Sin animación (config.toml [intro] activa = false): todos aparecen en la plaza del spawn,
        sin cámara ni HUD. Si venía del survival se guarda dónde estaba (como con /spawn): sin cama,
        el pozo lo regresa ahí. guardar=False para el jugador nuevo: entra por el spawn."""
        p = self.plugin
        if jugador.is_dead:
            return  # entró en la pantalla de "moriste": de eso se encarga el reaparecer
        if p.inv.modo(jugador) == "spawn":
            if not p.jugador_en_hub(jugador):
                # modos.json dice "spawn" pero Minecraft lo cargó fuera de la isla: el server se cayó
                # sin guardar (lo cargó como estaba en el survival, con una copia VIEJA de sus cosas: lo
                # bueno es lo guardado en disco) o se salió a media partida de un minijuego. Lo que trae
                # se anota en el historial y se quita (si no, se duplica), y a la plaza.
                p.inv.descartar_lo_que_trae(jugador, "entró fuera de la isla en modo spawn")
                jugador.teleport(p.ubicacion_spawn())
            # Ya está en el spawn: solo el kit. (El SIGSEGV en Level::tick del 28-oct que se le
            # achacaba a teletransportar al entrar era del mundo dañado: commit 0239f1f.)
            self.dar_kit(jugador)
            p.muerte.asegurar_item(jugador)
            p.modo_aventura(jugador, True)
        else:
            p.ir_spawn(jugador, guardar=not self.en_modo_spawn(jugador))
            if p.inv.modo(jugador) != "spawn":
                return  # no se pudo guardar su inventario: ir_spawn ya le avisó y lo dejó donde estaba
        # El título grande de la intro (sin la cámara) + el sonido del faro
        p.avisos.titulo(jugador, "§d§lPROYECTINES", "§6§lC  R  A  F  T", 20, 70, 20)
        loc = jugador.location
        p.server.dispatch_command(p.server.command_sender,
                                  f'playsound beacon.activate "{jugador.name}" {loc.x:.1f} {loc.y:.1f} {loc.z:.1f} 1 1 1')
        # En orden, para que nada se encime: el título (5.5 s) → el saldo de Pines (economía, a los 5.5 s)
        # → esta pista, 3 s después, cuando el saldo ya se leyó. Entre ticks, el nombre (nunca el Player).
        nombre = jugador.name
        p.server.scheduler.run_task(p, lambda: self._pista_del_pozo(nombre), delay=170)

    def _pista_del_pozo(self, nombre: str) -> None:
        jugador = self.plugin.server.get_player(nombre)
        if jugador is not None:
            self.plugin.avisos.barra(jugador, "§7Salta al §2pozo§7 para jugar · toca la §bbrújula§7 para el menú")

    @event_handler
    def al_reaparecer(self, event: PlayerRespawnEvent):
        p = self.plugin
        nombre = event.player.name  # solo el nombre cruza a los lambdas (nunca el Player)
        # Unos ticks después, ya con su posición nueva: ¿reapareció en su cama o en el spawn?
        p.server.scheduler.run_task(
            p, lambda: (j := p.server.get_player(nombre)) is not None and p.tras_reaparecer(j), delay=5)
        if nombre in self._intro_al_reaparecer:
            self._intro_al_reaparecer.discard(nombre)
            p.server.scheduler.run_task(p, lambda: self._bienvenida(nombre), delay=15)

    @event_handler
    def al_tirar(self, event: PlayerDropItemEvent):
        if es_kit(event.item):
            event.is_cancelled = True  # el kit no se tira

    @event_handler
    def al_tocar(self, event: PlayerInteractEvent):
        item = event.item
        if not es_kit(item):
            return
        event.is_cancelled = True  # que no haga lo normal de una brújula / un libro
        # En el cel, un toque puede mandar varios eventos seguidos: abrimos solo uno por segundo
        ahora = time.monotonic()
        if ahora - self._ultimo_menu.get(event.player.name, 0) < 1:
            return
        self._ultimo_menu[event.player.name] = ahora
        if es_brujula(item):
            self.abrir_menu(event.player)
        else:
            abrir_guia(event.player)

    # ---------- formularios ----------

    def abrir_menu(self, jugador: Player) -> None:
        p = self.plugin
        botones = [
            Button("§2§lSurvival\n§r§8a tu cama o donde lo dejaste", icon="textures/blocks/grass_side_carried",
                   on_click=p.ir_survival),
            Button("§6§lTienda\n§r§8comprar y vender con Pines", icon="textures/items/gold_ingot",
                   on_click=self._abrir_tienda),
            Button("§a§lMisiones\n§r§8gana Pines e items", icon="textures/items/book_written",
                   on_click=self._abrir_misiones),
            Button("§5§l⚔ Noche de boss\n§r§8ir a la arena (si hay)", icon="textures/items/netherite_sword",
                   on_click=self._ir_noche_boss),
            Button("§d§lBodas\n§r§8casarte o ir con tu pareja", icon="textures/items/gold_nugget",
                   on_click=self._abrir_bodas),
            Button("§5§lMinijuegos\n§r§8parkour, sumo, TNT run, lucky wars", icon="textures/items/diamond_sword",
                   on_click=self._abrir_minijuegos),
            Button("§6§lBuzón de ideas\n§r§8¿qué le agregamos?", icon="textures/items/book_writable",
                   on_click=self.abrir_buzon),
            Button("§e§lGuía\n§r§8todo lo que hay", icon="textures/items/book_normal",
                   on_click=abrir_guia),
        ]
        jugador.send_form(ActionForm(title="§d§lProyectinesCraft", content="§7¿A dónde vamos?", buttons=botones))

    def _abrir_minijuegos(self, jugador: Player) -> None:
        mj = self.plugin.server.plugin_manager.get_plugin("zenicraft_minijuegos")
        if mj is None:
            jugador.send_message("§cLos minijuegos no están disponibles ahorita.")
            return
        mj.abrir_minijuegos(jugador)

    def _abrir_bodas(self, jugador: Player) -> None:
        rol = self.plugin.server.plugin_manager.get_plugin("zenicraft_rol")
        if rol is None:
            jugador.send_message("§cLas bodas no están disponibles ahorita.")
            return
        rol.abrir_bodas(jugador)

    def _abrir_tienda(self, jugador: Player) -> None:
        # La tienda vive en el plugin de economía; aquí solo la abrimos (si está cargado).
        eco = self.plugin.server.plugin_manager.get_plugin("zenicraft_economia")
        if eco is None:
            jugador.send_message("§cLa tienda no está disponible ahorita.")
            return
        eco.abrir_tienda(jugador)

    def _abrir_misiones(self, jugador: Player) -> None:
        temp = self.plugin.server.plugin_manager.get_plugin("zenicraft_temporada")
        if temp is None:
            jugador.send_message("§cLas misiones no están disponibles ahorita.")
            return
        temp.abrir_misiones(jugador)

    def _ir_noche_boss(self, jugador: Player) -> None:
        temp = self.plugin.server.plugin_manager.get_plugin("zenicraft_temporada")
        if temp is None:
            jugador.send_message("§cNo disponible ahorita.")
            return
        temp.ir_a_noche_boss(jugador)

    def abrir_buzon(self, jugador: Player) -> None:
        def recibir(j: Player, respuesta: str):
            # La respuesta de un ModalForm es un JSON con un valor por control: ["texto"]
            try:
                texto = (json.loads(respuesta)[0] or "").strip()
            except (ValueError, IndexError, TypeError):
                texto = ""
            if not texto:
                j.send_message("§7No escribiste nada, no se guardó.")
                return
            self.plugin.guardar_idea(j, texto[:300])
            self.plugin.avisos.toast(j, "§6Idea guardada", "§7¡Gracias! La lee el admin.")

        jugador.send_form(ModalForm(
            title="§6Buzón de ideas",
            controls=[TextInput("¿Qué le agregarías a ProyectinesCraft?", "ej. un taladro que rompa 3x3")],
            submit_button="Enviar",
            on_submit=recibir,
        ))

    # ---------- portales por movimiento ----------

    @event_handler
    def al_moverse(self, event: PlayerMoveEvent):
        # Este evento llega MUCHÍSIMAS veces por segundo por jugador: hay que salir rápido
        to = event.to_location
        p = self.plugin
        if not p.es_overworld(to.dimension) or not p.zona_cercana.contiene_xz(to.x, to.z):
            return
        jugador = event.player
        if not self.en_modo_spawn(jugador):
            return  # los portales y la red son solo para quien está en el spawn
        ahora = time.monotonic()
        if ahora - self._ultimo_portal.get(jugador.name, 0) < 3:
            return

        # 1) Saltó al pozo de la pagoda → survival
        if p.portal_survival.contiene(to.x, to.y, to.z):
            self._ultimo_portal[jugador.name] = ahora
            nombre = jugador.name
            p.server.scheduler.run_task(
                p, lambda: (j := p.server.get_player(nombre)) is not None and p.ir_survival(j), delay=1)
            return

        # 2) Se cayó de la isla (cruzó hacia abajo la altura límite) → de vuelta a la plaza
        y_lim = p.ajustes["caida"]["y_limite"]
        if event.from_location.y >= y_lim > to.y:
            self._ultimo_portal[jugador.name] = ahora
            p.avisos.barra(jugador, "§e¡Cuidado! Te regresamos a la plaza", "zona")
            nombre = jugador.name
            p.server.scheduler.run_task(
                p, lambda: (j := p.server.get_player(nombre)) is not None and p.ir_spawn(j, guardar=False),
                delay=1)

    @staticmethod
    def ahora_texto() -> str:
        return datetime.now().strftime("%Y-%m-%d %H:%M")
