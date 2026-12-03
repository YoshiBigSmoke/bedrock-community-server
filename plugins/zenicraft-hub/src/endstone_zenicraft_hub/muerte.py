"""Volver a donde moriste: un item propio (zenicraft:regreso) que te llega al morir.

Cómo funciona:
1. Al morir (PlayerDeathEvent) anotamos A DÓNDE se puede volver: donde moriste, que es donde
   quedaron tus cosas. Si moriste en lava o cayendo al vacío, justo ahí no sirve: usamos el último
   suelo firme donde estuviste (lo anota el plugin cada segundo en `suelo_seguro`), si está cerca.
2. Al reaparecer (en tu cama o en el spawn) te llega la estrella "Volver a donde moriste": un item
   de NUESTRO behavior pack (packs/zenicraft_bp/items/regreso.json), aparte de la brújula del menú
   para que no se confundan. Al tocarla te lleva (con confirmación, porque cuesta Pines). Una vez por muerte.
3. Al volver: se cobra, te regresa tu inventario de survival (si venías del spawn) y te lleva.
   Durante la inmunidad Proteccion te cancela TODO el daño, y tampoco puedes pegarle a otros
   jugadores (si no, serviría para vengarte gratis).

La estrella NO se guarda con tu inventario (como el kit del spawn): se vuelve a dar en cada cambio
spawn ↔ survival mientras tengas a dónde volver. Por qué un item PROPIO y no uno vanilla renombrado:
como se re-da, uno vanilla se podría farmear (guardarlo en un cofre, cruzar el pozo, te dan otro) y
usarlo para craftear; el nuestro no sirve para nada más y un yunque no lo puede imitar. Además se da
"bloqueado en el inventario" (no se tira ni se mete a cofres) y "se queda al morir".
Y aun así, el destino no viene en el item: sale de lo que el SERVER anotó cuando moriste.

Al morir también se olvida "donde te quedaste": el pozo del spawn te lleva a tu cama, no aquí.
"""

import json
import math
import os
import time

from endstone import Player
from endstone.event import PlayerDeathEvent, PlayerDropItemEvent, PlayerInteractEvent, event_handler
from endstone.form import ActionForm, Button
from endstone.inventory import ItemStack
from endstone.level import Dimension

TIPO = "zenicraft:regreso"
# Componentes de /give (los items de addon se dan con /give: la API nativa con ellos falla)
COMPONENTES = '{"minecraft:item_lock":{"mode":"lock_in_inventory"},"minecraft:keep_on_death":{}}'
# Debajo de esta altura ya es el vacío (el suelo del Overworld está en -64; el del Nether y el End en 0)
FONDO = {Dimension.Type.OVERWORLD: -64}
DIMENSIONES = {"OVERWORLD": "mundo normal", "NETHER": "Nether", "THE_END": "End"}


def es_regreso(item: ItemStack | None) -> bool:
    return item is not None and item.type.id == TIPO


def _coords(datos: dict) -> str:
    x, y, z = (int(math.floor(datos[k])) for k in ("x", "y", "z"))
    return f"{x} {y} {z} ({DIMENSIONES.get(datos['dim'], datos['dim'])})"


class Muerte:
    def __init__(self, plugin):
        self.plugin = plugin
        m = plugin.ajustes["muerte"]
        self.precio = int(m["precio"])
        self.segundos = int(m["inmune_segundos"])
        self.orilla_max = float(m["orilla_max"])
        self.inmunes: set[str] = set()  # nombres; los revisa Proteccion.al_recibir_dano
        self._sin_regreso: set[str] = set()  # xuids que murieron sin a dónde volver (para avisarles)
        self._ultimo_toque: dict[str, float] = {}
        self._archivo = plugin.data_folder / "muertes.json"
        try:
            self.pendientes: dict = json.loads(self._archivo.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            self.pendientes = {}

    def _guardar(self) -> None:
        # Atómico (temporal + renombrar): si el server truena a la mitad, nunca queda a medias
        tmp = self._archivo.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self.pendientes, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self._archivo)

    def pendiente(self, jugador: Player) -> dict | None:
        return self.pendientes.get(jugador.xuid)

    def _eco(self):
        return self.plugin.server.plugin_manager.get_plugin("zenicraft_economia")

    # ---------- al morir ----------

    @event_handler
    def al_morir(self, event: PlayerDeathEvent):
        jugador = event.player
        # Por DÓNDE murió, no por el modo: si el modo quedó desfasado (el server se apagó sin
        # guardar), igual murió en el survival y sus cosas quedaron ahí.
        if self.plugin.jugador_en_hub(jugador):
            return  # en el spawn no se muere (Proteccion cancela el daño), pero por si acaso
        mj = self.plugin.server.plugin_manager.get_plugin("zenicraft_minijuegos")
        if mj is not None and mj.en_minijuego(jugador):
            return  # en un minijuego no se tira nada de valor: ahí no hay a dónde "volver"
        xuid = jugador.xuid
        # El pozo ya no te trae aquí: "donde te quedaste" se olvida al morir
        self.plugin.posiciones.pop(xuid, None)

        punto = self._a_donde_volver(jugador)
        if punto is None:
            self.pendientes.pop(xuid, None)
            self._sin_regreso.add(xuid)
            self.plugin.logger.info(f"{jugador.name} murió en el vacío: no hay a dónde volver")
        else:
            self.pendientes[xuid] = {"nombre": jugador.name, **punto}
            self._sin_regreso.discard(xuid)
            self.plugin.logger.info(f"{jugador.name} murió: puede volver a {_coords(punto)}")
        self._guardar()

    def _a_donde_volver(self, jugador: Player) -> dict | None:
        loc = jugador.location
        al_vacio = loc.y < FONDO.get(loc.dimension.type, 0)
        suelo = self.plugin.suelo_seguro.get(jugador.name)
        if suelo is not None and (al_vacio or jugador.is_in_lava):
            # Ahí no se puede volver: lo dejamos en el último suelo firme, si está cerca.
            # (Ahogado o por caída SÍ volvemos exacto: ahí están sus cosas y no es peligroso.)
            mismo_lugar = suelo.dimension.type == loc.dimension.type
            if mismo_lugar and math.dist((suelo.x, suelo.z), (loc.x, loc.z)) <= self.orilla_max:
                loc = suelo
                al_vacio = False
        if al_vacio:
            return None  # cayó al vacío lejos de cualquier suelo: no hay a dónde volver
        return {"dim": loc.dimension.type.name, "x": loc.x, "y": loc.y, "z": loc.z,
                "pitch": loc.pitch, "yaw": loc.yaw}

    # ---------- la estrella "Volver a donde moriste" ----------

    def al_reaparecer(self, jugador: Player) -> None:
        """La llama el plugin unos segundos después de reaparecer."""
        if not jugador.is_valid:
            return
        if jugador.xuid in self._sin_regreso:
            self._sin_regreso.discard(jugador.xuid)
            jugador.send_message("§cCaíste al vacío: tus cosas se perdieron y no hay a dónde volver.")
            return
        datos = self.pendiente(jugador)
        if datos is None:
            return
        self.asegurar_item(jugador)
        jugador.send_message(f"§7Moriste en §f{_coords(datos)}§7. Toca la §cestrella brillante§7 de tu "
                             f"inventario para volver ({self.precio} Pines).")

    def asegurar_item(self, jugador: Player) -> None:
        """Deja UNA estrella si tiene a dónde volver, y ninguna si no. Se llama en cada cambio
        spawn ↔ survival, porque la estrella no se guarda con el inventario."""
        if not jugador.is_valid:
            return
        inv = jugador.inventory
        tiene = any(es_regreso(inv.get_item(i)) for i in range(inv.size))
        if self.pendiente(jugador) is None:
            if tiene:
                self.quitar_item(jugador)
            return
        if tiene:
            return
        if inv.first_empty < 0:  # OJO: es un valor (property), no una función
            jugador.send_message("§eTu inventario está lleno: no cupo la estrella para volver a donde "
                                 "moriste. Haz espacio y pasa por el spawn.")
            return
        # Al ÚLTIMO slot de la barra si está libre, no a la mano: el nombre del item seleccionado se
        # pinta en el mismo lugar que los avisos de la barra y se encimaba con ellos.
        ultimo = inv.get_item(8)
        if ultimo is None or ultimo.type.id == "minecraft:air":
            comando = f'replaceitem entity "{jugador.name}" slot.hotbar 8 {TIPO} 1 0 {COMPONENTES}'
        else:
            comando = f'give "{jugador.name}" {TIPO} 1 0 {COMPONENTES}'
        self.plugin.server.dispatch_command(self.plugin.server.command_sender, comando)
        self.plugin.logger.info(f"Estrella de volver para {jugador.name}")

    @staticmethod
    def quitar_item(jugador: Player) -> None:
        inv = jugador.inventory
        for i in range(inv.size):
            if es_regreso(inv.get_item(i)):
                inv.set_item(i, None)

    @event_handler
    def al_tirar(self, event: PlayerDropItemEvent):
        if es_regreso(event.item):
            event.is_cancelled = True  # que no se pierda por accidente

    @event_handler
    def al_tocar(self, event: PlayerInteractEvent):
        if not es_regreso(event.item):
            return
        event.is_cancelled = True
        jugador = event.player
        # En el cel, un toque puede mandar varios eventos seguidos: una confirmación por segundo
        ahora = time.monotonic()
        if ahora - self._ultimo_toque.get(jugador.name, 0) < 1:
            return
        self._ultimo_toque[jugador.name] = ahora
        self.confirmar(jugador)

    def confirmar(self, jugador: Player) -> None:
        datos = self.pendiente(jugador)
        if datos is None:
            self.quitar_item(jugador)  # no debería pasar, pero por si acaso
            jugador.send_message("§7No tienes a dónde volver.")
            return
        # "No" = tirar la estrella (es opcional y ocupa un lugar del inventario, que además no se puede
        # tirar a mano: está bloqueada). Cerrar con la X no hace nada: la estrella se queda.
        jugador.send_form(ActionForm(
            title="§c§l¿Volver a donde moriste?",
            content=(f"§7Tus cosas quedaron en §f{_coords(datos)}§7.\n\n"
                     f"§fCuesta {self._texto_precio(jugador)}.\n"
                     f"Llegas con §a{self.segundos} s de inmunidad§f: no te pasa nada, pero tú tampoco "
                     f"le puedes pegar a otros jugadores.\n\n"
                     f"§8¿Lo piensas? Cierra con la X y la estrella se queda."),
            buttons=[Button(f"§a§lSí, volver\n§r§8{self.precio} Pines · {self.segundos} s inmune",
                            icon="textures/items/nether_star", on_click=self.volver),
                     Button("§cNo, quitar la estrella\n§r§8ya no podrás volver", on_click=self.descartar)],
        ))

    def descartar(self, jugador: Player) -> None:
        """Dijo que no: se le quita la estrella y se olvida a dónde volver (si no, asegurar_item se la
        volvería a dar en el siguiente cambio spawn ↔ survival)."""
        if self.pendientes.pop(jugador.xuid, None) is not None:
            self._guardar()
        self.quitar_item(jugador)
        self.plugin.avisos.toast(jugador, "§7Estrella quitada", "§8Ya no puedes volver a donde moriste")
        self.plugin.logger.info(f"{jugador.name} no quiso volver a donde murió: estrella quitada")

    def _texto_precio(self, jugador: Player) -> str:
        eco = self._eco()
        if eco is None:
            return "§anada§f (la tienda no está disponible ahorita)"
        return f"§6{self.precio} Pines§f (tienes {eco.saldo(jugador)})"

    # ---------- volver ----------

    def volver(self, jugador: Player) -> None:
        p = self.plugin
        datos = self.pendiente(jugador)
        if datos is None:
            jugador.send_message("§7No tienes a dónde volver.")
            return
        eco = self._eco()
        if eco is None:
            # Si la economía se cayó no le cobramos: no es culpa del jugador perder sus cosas
            p.logger.warning(f"Sin plugin de economía: {jugador.name} vuelve a donde murió gratis")
        elif not eco.cobrar(jugador, self.precio, "volver a donde moriste"):
            jugador.send_message(f"§cVolver cuesta {self.precio} Pines y tienes {eco.saldo(jugador)}.")
            return
        # Si está en el spawn (con el kit), primero le regresamos su inventario de survival
        desde_spawn = p.inv.modo(jugador) == "spawn"
        if desde_spawn:
            if not p.inv.entrar_survival(jugador):
                if eco is not None:
                    eco.pagar(jugador, self.precio, "reembolso: volver a donde moriste")
                jugador.send_message("§cNo pude preparar tu inventario de survival. Avísale al admin.")
                return
            p.modo_aventura(jugador, False)
        self.hacer_inmune(jugador)
        if not p._llevar_a(jugador, datos, "§c☠ De vuelta a donde moriste"):
            # El viaje se canceló: le regresamos sus Pines y la estrella sigue sirviendo
            if eco is not None:
                eco.pagar(jugador, self.precio, "reembolso: volver a donde moriste")
            if desde_spawn:
                p.ir_spawn(jugador, guardar=False)  # que no se quede en el spawn con lo del survival
            jugador.send_message("§cNo te pude llevar a donde moriste. Te regresé tus Pines.")
            return
        # Ya llegó: ahora sí se gasta el viaje
        del self.pendientes[jugador.xuid]
        self._guardar()
        self.quitar_item(jugador)
        p.logger.info(f"{jugador.name} volvió a donde murió: {datos['dim']} "
                      f"({datos['x']:.0f}, {datos['y']:.0f}, {datos['z']:.0f})")

    def hacer_inmune(self, jugador: Player) -> None:
        nombre = jugador.name
        self.inmunes.add(nombre)
        # Solo la cuenta sobre la barra (antes también un título grande: lo mismo dos veces)
        avisos = self.plugin.avisos
        avisos.barra(jugador, f"§aInmune: {self.segundos} s", "cuenta", segundos=1.5)
        sched = self.plugin.server.scheduler

        def tic(quedan: int):
            # Fresco por nombre en cada vuelta: guardar el Player y preguntarle is_valid segundos
            # después puede tumbar el server si ya se fue (ver README.md, Lessons learned)
            j = self.plugin.server.get_player(nombre)
            if quedan > 0:
                if j is not None:
                    avisos.barra(j, f"§aInmune: {quedan} s", "cuenta", segundos=1.5)
                return
            self.inmunes.discard(nombre)
            if j is not None:
                avisos.barra(j, "§eYa no eres inmune", "cuenta")

        # Una cuenta regresiva: a los 1, 2, 3... segundos. `q=...` congela el número de CADA vuelta
        # (sin eso, todas las lambdas verían el último valor del for).
        for s in range(1, self.segundos + 1):
            sched.run_task(self.plugin, lambda q=self.segundos - s: tic(q), delay=s * 20)
