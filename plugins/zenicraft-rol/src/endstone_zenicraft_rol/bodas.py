"""Bodas entre jugadores, desde la brújula del spawn (botón "Bodas" del hub).

1. Proponer: eliges a alguien conectado y soltero. Le sale "¿Aceptas?".
   - Sí → boda: anuncio para todo el server, título en pantalla y fuegos artificiales.
   - No → también se entera todo el server (de ahí salen las risas).
   El anillo lo paga quien propone, pero se cobra hasta que le dicen que SÍ: así un "no" (o
   cerrar el formulario) no le cuesta nada y no hay que regresar dinero.
2. Casados: "Ir con mi pareja" (te manda al survival junto a tu pareja, con costo y espera) y
   "Divorciarse" (más caro que casarse, y también con anuncio).
3. Debajo del nombre sale "se casó con X" (score_tag), si `bajo_el_nombre = true`.

Las parejas viven en parejas.json (por xuid, en las DOS direcciones: A → B y B → A).
"""

import json
import os
import time
from datetime import datetime

from endstone import Player
from endstone.event import PlayerJoinEvent, event_handler
from endstone.form import ActionForm, Button

PROPUESTA_VALE = 120  # segundos: después de esto, el "sí" ya no cuenta (hay que volver a proponer)


class Bodas:
    def __init__(self, plugin, ajustes: dict):
        self.plugin = plugin
        self.anillo = int(ajustes["anillo"])
        self.divorcio = int(ajustes["divorcio"])
        self.precio_viaje = int(ajustes["ir_con_pareja"])
        self.espera = int(ajustes["espera_minutos"]) * 60
        self.bajo_el_nombre = bool(ajustes["bajo_el_nombre"])
        self._archivo = plugin.data_folder / "parejas.json"
        try:
            self.parejas: dict = json.loads(self._archivo.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            self.parejas = {}
        self.propuestas: dict[str, tuple[str, float]] = {}  # xuid de quien propone → (xuid del otro, cuándo)
        self._ultimo_viaje: dict[str, float] = {}

    # ---------- datos ----------

    def _guardar(self) -> None:
        # Temporal + renombrar: si el server truena a la mitad, queda el archivo viejo o el nuevo, nunca uno a medias
        tmp = self._archivo.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.parejas, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self._archivo)

    def pareja_de(self, jugador: Player) -> dict | None:
        return self.parejas.get(jugador.xuid)

    def _en_linea(self, xuid: str) -> Player | None:
        return next((j for j in self.plugin.server.online_players if j.xuid == xuid), None)

    def _poner_etiqueta(self, jugador: Player) -> None:
        if not self.bajo_el_nombre or not jugador.is_valid:
            return
        datos = self.pareja_de(jugador)
        jugador.score_tag = f"§dse casó con {datos['nombre']}" if datos else ""

    @event_handler
    def al_entrar(self, event: PlayerJoinEvent):
        # Solo el xuid cruza al lambda (NUNCA el objeto Player: entre ticks puede quedar colgado y
        # consultarlo tumba el server, así tronó el sumo de minijuegos el 28-oct). Se busca fresco después.
        xuid = event.player.xuid
        self.plugin.server.scheduler.run_task(self.plugin, lambda: self._al_entrar(xuid), delay=40)

    def _al_entrar(self, xuid: str) -> None:
        jugador = self._en_linea(xuid)
        if jugador is None:
            return  # se salió en estos 2 s
        datos = self.pareja_de(jugador)
        if datos is None:
            return
        # Si cambió de gamertag, su pareja lo ve con el nombre nuevo
        otro = self.parejas.get(datos["xuid"])
        if otro is not None and otro["nombre"] != jugador.name:
            otro["nombre"] = jugador.name
            self._guardar()
        self._poner_etiqueta(jugador)

    # ---------- el menú ----------

    def abrir(self, jugador: Player) -> None:
        datos = self.pareja_de(jugador)
        if datos:
            self._menu_casado(jugador, datos)
        else:
            self._menu_soltero(jugador)

    def _menu_soltero(self, jugador: Player) -> None:
        candidatos = [(j.xuid, j.name) for j in self.plugin.server.online_players
                      if j.xuid != jugador.xuid and self.pareja_de(j) is None]
        if not candidatos:
            jugador.send_message("§7No hay nadie conectado y soltero a quien proponerle. Suerte para la próxima.")
            return
        # El botón guarda el xuid (no el Player): se contesta segundos después
        botones = [Button(f"§d{nombre}", on_click=lambda yo, x=x, n=nombre: self._proponer(yo, x, n))
                   for x, nombre in candidatos]
        jugador.send_form(ActionForm(
            title="§d§lBodas",
            content=(f"§7¿A quién le propones matrimonio?\n\nEl anillo cuesta §6{self.anillo} Pines§7 y se cobra "
                     f"solo si te dice que sí. Si te dice que no... se entera todo el server."),
            buttons=botones))

    def _menu_casado(self, jugador: Player, datos: dict) -> None:
        jugador.send_form(ActionForm(
            title="§d§lBodas",
            content=f"§7Te casaste con §d{datos['nombre']}§7 el {datos['desde']}.",
            buttons=[
                Button(f"§a§lIr con mi pareja\n§r§8{self.precio_viaje} Pines · cada {self.espera // 60} min",
                       on_click=self._ir_con_pareja),
                Button(f"§c§lDivorciarme\n§r§8{self.divorcio} Pines", on_click=self._confirmar_divorcio),
            ]))

    # ---------- proponer ----------
    # Entre la propuesta y la respuesta pueden pasar minutos: solo se guardan xuids y nombres, y a los
    # jugadores se les busca frescos (self._en_linea) cuando contestan.

    def _proponer(self, yo: Player, otro_xuid: str, otro_nombre: str) -> None:
        otro = self._en_linea(otro_xuid)
        if otro is None:
            yo.send_message(f"§7{otro_nombre} se desconectó. Será otro día.")
            return
        if self.pareja_de(yo) or self.pareja_de(otro):
            yo.send_message("§7Alguno de los dos ya está casado.")
            return
        eco = self.plugin.eco()
        if eco is not None and eco.saldo(yo) < self.anillo:
            yo.send_message(f"§cEl anillo cuesta {self.anillo} Pines y tienes {eco.saldo(yo)}. Junta con misiones.")
            return
        yo_xuid, yo_nombre = yo.xuid, yo.name
        self.propuestas[yo_xuid] = (otro_xuid, time.monotonic())
        yo.send_message(f"§dLe propusiste matrimonio a §f{otro.name}§d. Esperando respuesta...")
        otro.send_form(ActionForm(
            title="§d§l¡Propuesta de matrimonio!",
            content=f"§f{yo_nombre}§d te propone matrimonio.\n\n§7¿Aceptas?",
            buttons=[Button("§a§lSí, acepto", on_click=lambda j: self._responder(yo_xuid, yo_nombre, j, True)),
                     Button("§c§lNo", on_click=lambda j: self._responder(yo_xuid, yo_nombre, j, False))],
            on_close=lambda j: self._sin_respuesta(yo_xuid, j),
        ))

    def _vigente(self, yo_xuid: str, otro: Player) -> bool:
        """¿Sigue en pie la propuesta de `yo` a `otro`? (la borra en cualquier caso: se contesta una vez)"""
        prop = self.propuestas.pop(yo_xuid, None)
        return prop is not None and prop[0] == otro.xuid and time.monotonic() - prop[1] <= PROPUESTA_VALE

    def _sin_respuesta(self, yo_xuid: str, otro: Player) -> None:
        if not self._vigente(yo_xuid, otro):
            return
        yo = self._en_linea(yo_xuid)
        if yo is not None:
            yo.send_message(f"§7{otro.name} cerró la propuesta sin contestar. No se te cobró nada.")

    def _responder(self, yo_xuid: str, yo_nombre: str, otro: Player, acepta: bool) -> None:
        # `otro` es quien contesta: el formulario nos lo da fresco
        if not self._vigente(yo_xuid, otro):
            otro.send_message("§7Esa propuesta ya no vale (pasó mucho tiempo).")
            return
        if not acepta:
            self.plugin.server.broadcast_message(
                f"§c§l¡Auch!§r §f{otro.name}§c rechazó la propuesta de matrimonio de §f{yo_nombre}§c.")
            self.plugin.logger.info(f"Bodas: {otro.name} rechazó a {yo_nombre}")
            self.plugin.memes.para_todos("rechazo")  # trompeta triste para todo el server
            return
        yo = self._en_linea(yo_xuid)
        if yo is None:
            otro.send_message(f"§7{yo_nombre} se desconectó antes de que contestaras. Será otro día.")
            return
        if self.pareja_de(yo) or self.pareja_de(otro):
            otro.send_message("§7Alguno de los dos ya se casó con alguien más mientras tanto.")
            return
        eco = self.plugin.eco()
        # Sin economía (se cayó el plugin) la boda sale gratis: no es culpa de ellos
        if eco is not None and not eco.cobrar(yo, self.anillo, f"anillo: boda con {otro.name}"):
            for j in (yo, otro):
                j.send_message(f"§c{yo.name} ya no tiene los {self.anillo} Pines del anillo. La boda se cancela.")
            return
        self._casar(yo, otro)

    def _casar(self, a: Player, b: Player) -> None:
        hoy = datetime.now().strftime("%d/%m/%Y")
        self.parejas[a.xuid] = {"xuid": b.xuid, "nombre": b.name, "desde": hoy}
        self.parejas[b.xuid] = {"xuid": a.xuid, "nombre": a.name, "desde": hoy}
        self._guardar()
        server = self.plugin.server
        server.broadcast_message(f"§d§l¡BODA!§r §f{a.name}§d y §f{b.name}§d se acaban de casar. ¡Felicidades!")
        avisos = self.plugin.avisos()  # el título espera su turno si alguien ya tiene uno en pantalla
        for j in server.online_players:
            avisos.titulo(j, "§d§l¡Boda!", f"§f{a.name} §dy§f {b.name}", 10, 80, 20)
        for j in (a, b):
            loc = j.location
            for dx in (-2, 2):  # un par de cohetes alrededor de cada uno
                server.dispatch_command(server.command_sender,
                                        f"summon fireworks_rocket {loc.x + dx:.1f} {loc.y + 1:.1f} {loc.z:.1f}")
            j.play_sound(loc, "random.levelup", 1.0, 1.0)
            self._poner_etiqueta(j)
        self.plugin.memes.para_todos("boda")  # aplausos para todo el server
        self.plugin.logger.info(f"Bodas: {a.name} y {b.name} se casaron")

    # ---------- casados ----------

    def _ir_con_pareja(self, yo: Player) -> None:
        datos = self.pareja_de(yo)
        if datos is None:
            return
        pareja = self._en_linea(datos["xuid"])
        if pareja is None:
            yo.send_message(f"§7{datos['nombre']} no está conectado.")
            return
        hub = self.plugin.hub()
        # Solo si tu pareja está en el survival: al spawn se llega con la brújula, y no te podemos
        # dejar en el spawn con tu inventario de survival
        if hub is not None and (hub.inv.modo(pareja) != "survival" or hub.jugador_en_hub(pareja)):
            yo.send_message(f"§7{pareja.name} está en el spawn. Cuando salga al survival, ya puedes ir.")
            return
        falta = self.espera - (time.monotonic() - self._ultimo_viaje.get(yo.xuid, -self.espera))
        if falta > 0:
            yo.send_message(f"§7Espera {int(falta // 60)} min {int(falta % 60)} s para volver a ir con tu pareja.")
            return
        eco = self.plugin.eco()
        if eco is not None and not eco.cobrar(yo, self.precio_viaje, f"ir con {pareja.name}"):
            yo.send_message(f"§cIr con tu pareja cuesta {self.precio_viaje} Pines y tienes {eco.saldo(yo)}.")
            return
        destino = pareja.location
        if hub is not None and hub.inv.modo(yo) == "spawn":
            llego = hub.ir_survival_con(yo, destino, f"§dCon {pareja.name}")  # cambia el inventario
        else:
            llego = yo.teleport(destino)
        if not llego:
            if eco is not None:
                eco.pagar(yo, self.precio_viaje, f"reembolso: ir con {pareja.name}")
            yo.send_message("§cNo te pude llevar. Te regresé tus Pines.")
            return
        self._ultimo_viaje[yo.xuid] = time.monotonic()
        pareja.send_message(f"§d{yo.name} llegó contigo.")

    def _confirmar_divorcio(self, yo: Player) -> None:
        datos = self.pareja_de(yo)
        if datos is None:
            return
        yo.send_form(ActionForm(
            title="§c§l¿Divorciarte?",
            content=(f"§7Te vas a divorciar de §f{datos['nombre']}§7.\n\nCuesta §6{self.divorcio} Pines§7 "
                     f"y se entera todo el server."),
            buttons=[Button("§c§lSí, me divorcio", on_click=self._divorciar), Button("§7No, me arrepentí")]))

    def _divorciar(self, yo: Player) -> None:
        datos = self.pareja_de(yo)
        if datos is None:
            return
        eco = self.plugin.eco()
        if eco is not None and not eco.cobrar(yo, self.divorcio, f"divorcio de {datos['nombre']}"):
            yo.send_message(f"§cDivorciarte cuesta {self.divorcio} Pines y tienes {eco.saldo(yo)}. "
                            f"Por ahora siguen casados.")
            return
        self.parejas.pop(yo.xuid, None)
        self.parejas.pop(datos["xuid"], None)
        self._guardar()
        self.plugin.server.broadcast_message(
            f"§7§l¡Divorcio!§r §f{yo.name}§7 se divorció de §f{datos['nombre']}§7 (y pagó {self.divorcio} Pines).")
        self._poner_etiqueta(yo)
        pareja = self._en_linea(datos["xuid"])
        if pareja is not None:
            self._poner_etiqueta(pareja)
        self.plugin.logger.info(f"Bodas: {yo.name} se divorció de {datos['nombre']}")
