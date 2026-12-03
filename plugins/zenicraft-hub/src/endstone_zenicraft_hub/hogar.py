"""Las camas de cada quien: hasta [camas] maximo (3) por jugador, la más reciente primero.

En Bedrock, tocar una cama fija tu punto de reaparición. Aprovechamos ese mismo gesto para guardar
la cama en tu lista (Endstone no expone el spawn/cama del jugador, por eso lo guardamos nosotros):
- El POZO del spawn te lleva a la más reciente (ver plugin.ir_survival).
- Al MORIR, cuando reapareces te sale "¿Dónde quieres aparecer?": tus camas (cuesta [camas] precio
  Pines) o "Quedarme aquí" (gratis). Si moriste en un minijuego, no sale.

- El LLAVERO DE VIAJE (item zenicraft:llavero_camas, se compra en la tienda; hasta el 3-nov se llamaba
  "de camas"): tocarlo → viajar a una de tus camas o IR CON UN AMIGO cuando quieras. No se gasta; gratis,
  pero con [camas] llavero_espera_segundos entre viajes (los dos comparten la espera), y no sirve si te
  pegaron hace menos de llavero_sin_dano_segundos (para no huir de una pelea).
  Ir con un amigo: escoges a alguien que ande en el survival y a él le sale "¿Viene contigo?". Si dice
  que sí (antes de SOLICITUD_VALE segundos), llegas a donde está, aunque sea en otra dimensión. Así los
  de consola, que no pueden escribir comandos, se juntan rápido.

Si la cama ya no está (la rompieron), no se sabe hasta llegar: el chunk de una cama lejana no está
cargado y el server responde "aire". Por eso se revisa AL LLEGAR: si no hay cama, se te regresan los
Pines y se quita de tu lista.

Entre ticks solo se guardan xuids (nunca el objeto Player): consultarlo después puede tumbar el server.
Las camas viven en casas.json: {xuid: [cama, ...]} (antes era UNA cama por xuid; se migra solo).
"""

import json
import math
import os
import time

from endstone import GameMode, Player
from endstone.event import ActorDamageEvent, EventPriority, PlayerInteractEvent, event_handler
from endstone.form import ActionForm, Button
from endstone.level import Location

LLAVERO = "zenicraft:llavero_camas"
DIMENSIONES = {"OVERWORLD": "mundo normal", "NETHER": "Nether", "THE_END": "End"}
SOLICITUD_VALE = 60  # segundos para contestar "¿Viene contigo?"; después el "sí" ya no cuenta


def es_cama(tipo: str | None) -> bool:
    """Camas de vanilla y de addons (p. ej. 'minecraft:bed', 'minecraft:white_bed')."""
    return bool(tipo) and (tipo == "minecraft:bed" or tipo.endswith("_bed"))


def _texto(cama: dict) -> str:
    return f"{int(math.floor(cama['x']))}, {int(cama['y'])}, {int(math.floor(cama['z']))} · " \
           f"{DIMENSIONES.get(cama['dim'], cama['dim'])}"


class Hogar:
    def __init__(self, plugin):
        self.plugin = plugin
        c = plugin.ajustes.get("camas", {})
        self.maximo = int(c.get("maximo", 3))
        self.precio = int(c.get("precio", 5))
        self.llavero_espera = int(c.get("llavero_espera_segundos", 120))
        self.sin_dano = int(c.get("llavero_sin_dano_segundos", 10))
        self._ultimo_viaje: dict[str, float] = {}  # xuid → último viaje con el llavero
        self._ultimo_dano: dict[str, float] = {}   # xuid → último golpe recibido
        self._ultimo_toque: dict[str, float] = {}
        # xuid de quien pide ir → (xuid del amigo, su nombre, cuándo). Una a la vez por jugador
        self._solicitudes: dict[str, tuple[str, str, float]] = {}
        self._archivo = plugin.data_folder / "casas.json"
        self.camas: dict[str, list[dict]] = self._cargar()

    # ---------- datos ----------

    def _cargar(self) -> dict:
        try:
            datos = json.loads(self._archivo.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            return {}
        # Antes era una sola cama por jugador (un dict): ahora es una lista
        return {xuid: (v if isinstance(v, list) else [v]) for xuid, v in datos.items()}

    def _guardar(self) -> None:
        tmp = self._archivo.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.camas, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self._archivo)

    def de(self, jugador: Player) -> list[dict]:
        """Sus camas, la más reciente primero."""
        return self.camas.get(jugador.xuid, [])

    @staticmethod
    def _misma(a: dict, b: dict) -> bool:
        # Una cama son DOS bloques (cabecera y pies): tocar cualquiera de los dos es la misma cama
        return a["dim"] == b["dim"] and math.dist((a["x"], a["y"], a["z"]), (b["x"], b["y"], b["z"])) <= 2

    # ---------- guardar al tocar una cama ----------

    @event_handler
    def al_tocar_cama(self, event: PlayerInteractEvent):
        if event.action != PlayerInteractEvent.Action.RIGHT_CLICK_BLOCK or not event.has_block:
            return
        bloque = event.block
        if not es_cama(bloque.type):
            return
        # En el Nether y el End la cama EXPLOTA al tocarla: si se guardara, el pozo lo mandaría al cráter
        if not self.plugin.es_overworld(bloque.dimension):
            return
        jugador = event.player
        # En el spawn no hay camas y se juega en aventura; solo registramos camas del survival.
        if self.plugin.jugador_en_hub(jugador) or self.plugin.inv.modo(jugador) == "spawn":
            return
        self.guardar(jugador, bloque)

    def guardar(self, jugador: Player, bloque) -> None:
        """La cama tocada pasa a ser la más reciente (se teletransporta UN bloque arriba de ella)."""
        cama = {"nombre": jugador.name, "dim": bloque.dimension.type.name,
                "x": bloque.x + 0.5, "y": bloque.y + 1, "z": bloque.z + 0.5}
        antes = [c for c in self.de(jugador) if not self._misma(c, cama)]
        lista = [cama] + antes
        olvidada = lista[self.maximo] if len(lista) > self.maximo else None
        self.camas[jugador.xuid] = lista[:self.maximo]
        self._guardar()
        jugador.send_tip(f"§aCama guardada ({len(self.camas[jugador.xuid])} de {self.maximo}): "
                         f"el pozo del spawn te traerá aquí")
        if olvidada is not None:
            jugador.send_message(f"§7Ya tenías {self.maximo} camas: olvidé la más vieja ({_texto(olvidada)}).")

    # ---------- al morir: ¿dónde quieres aparecer? ----------

    def ofrecer(self, xuid: str) -> None:
        """La llama el plugin unos segundos después de reaparecer (tras_reaparecer)."""
        jugador = next((j for j in self.plugin.server.online_players if j.xuid == xuid), None)
        if jugador is None or jugador.is_dead:
            return
        mj = self.plugin.server.plugin_manager.get_plugin("zenicraft_minijuegos")
        if mj is not None and mj.en_minijuego(jugador):
            return  # murió en un minijuego: de eso se encarga el minijuego
        camas = self.de(jugador)
        if not camas:
            return
        botones = [Button(f"§2§lCama {i + 1}{' (la más reciente)' if i == 0 else ''}\n§r§8{_texto(c)}",
                          on_click=lambda j, i=i: self.ir(j, i))
                   for i, c in enumerate(camas)]
        botones.append(Button("§7Quedarme aquí\n§r§8gratis"))
        jugador.send_form(ActionForm(
            title="§2§l¿Dónde quieres aparecer?",
            content=f"§7Ir a una de tus camas cuesta §6{self.precio} Pines§7.",
            buttons=botones))

    def ir(self, jugador: Player, i: int) -> None:
        """Botón del menú de la muerte: cuesta [camas] precio."""
        self._viajar(jugador, i, self.precio)

    def _viajar(self, jugador: Player, i: int, precio: int) -> bool:
        """Lo lleva a su cama número i (cobrando `precio`). Lo usan el menú de la muerte y el llavero."""
        camas = self.de(jugador)
        if i >= len(camas):
            jugador.send_message("§7Esa cama ya no está en tu lista.")
            return False
        cama = camas[i]
        eco = self.plugin.server.plugin_manager.get_plugin("zenicraft_economia")
        if precio and eco is not None and not eco.cobrar(jugador, precio, "ir a mi cama"):
            jugador.send_message(f"§cIr a tu cama cuesta {precio} Pines y tienes {eco.saldo(jugador)}.")
            return False
        p = self.plugin
        aviso = f"§2En tu cama {i + 1}"
        if p.inv.modo(jugador) == "spawn":
            # Está en el spawn: se le regresa su inventario de survival y va directo a la cama
            dim = next((d for d in p.server.level.dimensions if d.type.name == cama["dim"]), p.overworld())
            llego = p.ir_survival_con(jugador, Location(dim, cama["x"], cama["y"], cama["z"]), aviso)
        else:
            llego = p._llevar_a(jugador, cama, aviso)
        if not llego:
            if precio and eco is not None:
                eco.pagar(jugador, precio, "reembolso: ir a mi cama")
            jugador.send_message("§cNo te pude llevar a esa cama (¿quedó fuera del borde?)."
                                 + (" Te regresé tus Pines." if precio else ""))
            return False
        # 2 s después, ya con el chunk cargado: ¿sigue ahí la cama?
        xuid = jugador.xuid
        p.server.scheduler.run_task(p, lambda: self._revisar_al_llegar(xuid, cama, precio), delay=40)
        return True

    def _revisar_al_llegar(self, xuid: str, cama: dict, precio: int) -> None:
        jugador = next((j for j in self.plugin.server.online_players if j.xuid == xuid), None)
        if jugador is None:
            return
        dim = next((d for d in self.plugin.server.level.dimensions if d.type.name == cama["dim"]), None)
        if dim is None:
            return
        bx, by, bz = int(math.floor(cama["x"])), int(cama["y"]) - 1, int(math.floor(cama["z"]))
        try:
            hay = any(es_cama(dim.get_block_at(bx + dx, by, bz + dz).type)
                      for dx in (-1, 0, 1) for dz in (-1, 0, 1))
        except Exception:
            return  # no se pudo leer: mejor no borrar nada
        if hay:
            return
        self.camas[xuid] = [c for c in self.camas.get(xuid, []) if not self._misma(c, cama)]
        self._guardar()
        eco = self.plugin.server.plugin_manager.get_plugin("zenicraft_economia")
        if precio and eco is not None:
            eco.pagar(jugador, precio, "reembolso: la cama ya no estaba")
        self._ultimo_viaje.pop(xuid, None)  # con el llavero: este viaje no cuenta para la espera
        jugador.send_message("§eTu cama ya no estaba aquí: la quité de tu lista"
                             + (" y te regresé tus Pines" if precio else "") + ". Toca otra cama para guardarla.")

    # ---------- el llavero de camas ----------

    @event_handler(priority=EventPriority.MONITOR)
    def al_recibir_dano(self, event: ActorDamageEvent):
        actor = event.actor
        if not event.is_cancelled and isinstance(actor, Player):
            self._ultimo_dano[actor.xuid] = time.monotonic()

    @event_handler
    def al_usar_llavero(self, event: PlayerInteractEvent):
        item = event.item
        if item is None or item.type.id != LLAVERO:
            return
        if event.has_block and es_cama(event.block.type):
            return  # tocar una cama con el llavero en la mano: solo se guarda la cama
        event.is_cancelled = True
        jugador = event.player
        ahora = time.monotonic()
        if ahora - self._ultimo_toque.get(jugador.xuid, 0) < 1:
            return  # en el cel un toque manda varios eventos
        self._ultimo_toque[jugador.xuid] = ahora
        self.abrir_llavero(jugador)

    def _no_puede_viajar(self, jugador: Player) -> str | None:
        """Por qué NO puede usar el llavero ahorita (o None si sí puede)."""
        if self.plugin.jugador_en_hub(jugador) or self.plugin.inv.modo(jugador) == "spawn":
            return "§7El llavero funciona en el survival."
        mj = self.plugin.server.plugin_manager.get_plugin("zenicraft_minijuegos")
        if mj is not None and mj.en_minijuego(jugador):
            return "§7El llavero no funciona en un minijuego."
        ahora = time.monotonic()
        golpe = self.sin_dano - (ahora - self._ultimo_dano.get(jugador.xuid, -self.sin_dano))
        if golpe > 0:
            return f"§cTe acaban de pegar: espera {math.ceil(golpe)} s para usar el llavero."
        falta = self.llavero_espera - (ahora - self._ultimo_viaje.get(jugador.xuid, -self.llavero_espera))
        if falta > 0:
            return f"§7El llavero se está recargando: {int(falta // 60)} min {int(falta % 60)} s."
        return None

    def abrir_llavero(self, jugador: Player) -> None:
        motivo = self._no_puede_viajar(jugador)
        if motivo:
            jugador.send_message(motivo)
            return
        camas = self.de(jugador)
        botones = [Button(f"§2§lCama {i + 1}{' (la más reciente)' if i == 0 else ''}\n§r§8{_texto(c)}",
                          on_click=lambda j, i=i: self._usar_llavero(j, i))
                   for i, c in enumerate(camas)]
        botones.append(Button("§b§lIr con un amigo\n§r§8si te dice que sí", on_click=self._elegir_amigo))
        botones.append(Button("§7Cancelar"))
        jugador.send_form(ActionForm(
            title="§2§lLlavero de viaje",
            content=f"§7¿A dónde vas? Es gratis; después hay que esperar "
                    f"{self.llavero_espera // 60} min para volver a usarlo."
                    + ("" if camas else "\n\n§7No tienes camas guardadas: toca una cama para guardarla."),
            buttons=botones))

    def _usar_llavero(self, jugador: Player, i: int) -> None:
        motivo = self._no_puede_viajar(jugador)  # otra vez: pudieron pegarle con el menú abierto
        if motivo:
            jugador.send_message(motivo)
            return
        if self._viajar(jugador, i, precio=0):
            self._ultimo_viaje[jugador.xuid] = time.monotonic()

    # ---------- ir con un amigo ----------
    # Entre la pregunta y la respuesta pasan segundos: solo se guardan xuids y nombres, y a los jugadores
    # se les busca frescos (_en_linea) o los da el formulario al contestar.

    def _en_linea(self, xuid: str) -> Player | None:
        return next((j for j in self.plugin.server.online_players if j.xuid == xuid), None)

    def _en_survival(self, jugador: Player) -> bool:
        """¿Anda en el survival? A alguien en el spawn o en un minijuego no se le puede caer encima."""
        p = self.plugin
        if p.jugador_en_hub(jugador) or p.inv.modo(jugador) != "survival":
            return False
        mj = p.server.plugin_manager.get_plugin("zenicraft_minijuegos")
        return mj is None or not mj.en_minijuego(jugador)

    def _elegir_amigo(self, yo: Player) -> None:
        motivo = self._no_puede_viajar(yo)
        if motivo:
            yo.send_message(motivo)
            return
        pendiente = self._solicitudes.get(yo.xuid)
        if pendiente is not None and time.monotonic() - pendiente[2] <= SOLICITUD_VALE:
            yo.send_message(f"§7Todavía esperas a que {pendiente[1]} te conteste.")
            return
        # (los admins en espectador no salen: andan viendo sin que nadie sepa)
        amigos = [(j.xuid, j.name, DIMENSIONES.get(j.location.dimension.type.name, ""))
                  for j in self.plugin.server.online_players
                  if j.xuid != yo.xuid and j.game_mode != GameMode.SPECTATOR and self._en_survival(j)]
        if not amigos:
            yo.send_message("§7No hay nadie más en el survival ahorita.")
            return
        botones = [Button(f"§b§l{nombre}\n§r§8{donde}", on_click=lambda j, x=x, n=nombre: self._pedir(j, x, n))
                   for x, nombre, donde in amigos]
        botones.append(Button("§7Cancelar"))
        yo.send_form(ActionForm(title="§b§lIr con un amigo",
                                content="§7¿Con quién vas? Le va a preguntar si te deja llegar.",
                                buttons=botones))

    def _pedir(self, yo: Player, otro_xuid: str, otro_nombre: str) -> None:
        motivo = self._no_puede_viajar(yo)  # otra vez: pudieron pegarle con el menú abierto
        if motivo:
            yo.send_message(motivo)
            return
        otro = self._en_linea(otro_xuid)
        if otro is None or not self._en_survival(otro):
            yo.send_message(f"§7{otro_nombre} ya no anda en el survival.")
            return
        yo_xuid, yo_nombre = yo.xuid, yo.name
        self._solicitudes[yo_xuid] = (otro_xuid, otro_nombre, time.monotonic())
        self.plugin.avisos.barra(yo, f"§7Esperando a que §f{otro_nombre}§7 te diga que sí...", "info", 4)
        otro.send_form(ActionForm(
            title="§b§l¿Viene contigo?",
            content=f"§f{yo_nombre}§7 quiere llegar a donde estás con su llavero.",
            buttons=[Button("§a§lSí, que venga", on_click=lambda j: self._responder(yo_xuid, yo_nombre, j, True)),
                     Button("§c§lAhorita no", on_click=lambda j: self._responder(yo_xuid, yo_nombre, j, False))],
            on_close=lambda j: self._responder(yo_xuid, yo_nombre, j, False),
        ))

    def _responder(self, yo_xuid: str, yo_nombre: str, otro: Player, acepta: bool) -> None:
        """`otro` es quien contesta (el formulario lo da fresco). Se contesta una vez."""
        sol = self._solicitudes.get(yo_xuid)
        if sol is None or sol[0] != otro.xuid:
            # Ya se contestó, o el que pidió ya le preguntó a alguien más (esa no se toca)
            if acepta:
                otro.send_message(f"§7Eso ya no vale: {yo_nombre} ya no está esperando.")
            return
        del self._solicitudes[yo_xuid]
        if time.monotonic() - sol[2] > SOLICITUD_VALE:
            if acepta:
                otro.send_message(f"§7Tardaste mucho: {yo_nombre} tiene que volver a pedirlo.")
            return
        yo = self._en_linea(yo_xuid)
        if yo is None:
            if acepta:
                otro.send_message(f"§7{yo_nombre} se desconectó.")
            return
        if not acepta:
            self.plugin.avisos.toast(yo, "§bLlavero", f"§f{otro.name}§7 no aceptó ahorita.")
            return
        motivo = self._no_puede_viajar(yo)  # mientras esperaba pudieron pegarle o se fue al spawn
        if motivo is None and not self._en_survival(otro):
            motivo = "§7Tu amigo ya no anda en el survival."
        if motivo:
            yo.send_message(motivo)
            otro.send_message(f"§7{yo_nombre} ya no puede llegar ahorita.")
            return
        loc = otro.location
        pos = {"dim": loc.dimension.type.name, "x": loc.x, "y": loc.y, "z": loc.z}
        if not self.plugin._llevar_a(yo, pos, f"§bCon {otro.name}"):
            yo.send_message(f"§cNo te pude llevar con {otro.name} (¿está fuera del borde?).")
            return
        self._ultimo_viaje[yo_xuid] = time.monotonic()
        self.plugin.avisos.toast(otro, "§bLlavero", f"§f{yo_nombre}§7 llegó contigo.")
