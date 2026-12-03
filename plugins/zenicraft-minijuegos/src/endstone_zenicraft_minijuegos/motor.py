"""El motor de los minijuegos: lo que comparten todos los juegos.

- El MENÚ (brújula → Minijuegos), las FILAS y la cuenta regresiva en el spawn.
- Entrar y salir SIN PERDER NADA. Se entra desde el spawn, donde el inventario de survival ya está
  guardado en disco (hub/inventarios.py), así que el de la arena es un inventario "desechable".
  REGLA DE ORO: el inventario solo se limpia si el modo del hub es "spawn" (ver `_limpiar`): así un
  minijuego nunca puede borrar un inventario de survival, aunque algo salga raro.
- La MUERTE FALSA: el golpe que te mataría se cancela y quedas eliminado (no tiras nada, no sale la
  estrella de "volver a donde moriste" y no reapareces en tu cama).
- Los ITEMS DE CONTROL (tinte rojo = salir, esmeralda/reloj del parkour): los de consola no escriben.
- Premios (con límite por día para que no se farmeen) y récords.
- REGLA DE ORO: aquí no se guarda ningún objeto Player ni Actor entre ticks (filas y partidas
  guardan xuids; `jugador(xuid)` lo busca fresco). El 28-oct un husk guardado tumbó el server.

Las arenas están en una zona lejana FUERA del borde (config/minijuegos.toml [zona]). El hub deja
cruzar el borde a quien está en `en_juego` (borde.py), por eso se anota ANTES de teletransportarlo.
"""

import json
import math
import os
import time
import traceback
from datetime import datetime

from endstone import GameMode, Player
from endstone.event import (
    ActorDamageEvent,
    EventPriority,
    PlayerCommandEvent,
    PlayerDeathEvent,
    PlayerDropItemEvent,
    PlayerInteractEvent,
    PlayerJoinEvent,
    PlayerQuitEvent,
    PlayerRespawnEvent,
    event_handler,
)
from endstone.form import ActionForm, Button
from endstone.inventory import ItemStack
from endstone.level import Dimension, Location

from .arenas import Constructor
from .juegos import Guerra, Parkour, Sumo, TntRun
from .juegos.base import Partida
from .juegos.parkour import tiempo
from .records import Records

CUENTA_SPAWN = 10   # segundos de cuenta regresiva en el spawn (los demás todavía se pueden anotar)
LADO_ZONA = 160     # la zona es un cuadrado de 160 x 160 (100 chunks: el máximo de un tickingarea)
# Items de control: (tipo, nombre). Se reconocen por las dos cosas y solo dentro de un minijuego.
CONTROL = {
    "salir": ("minecraft:red_dye", "§c§lSalir del minijuego"),
    "checkpoint": ("minecraft:emerald", "§a§lVolver al checkpoint"),
    "reiniciar": ("minecraft:clock", "§e§lEmpezar de nuevo"),
}


class Motor:
    def __init__(self, plugin, cfg: dict, zona_horaria):
        self.p = plugin
        zona = cfg["zona"]
        self.zx, self.zz, self.y = int(zona["x"]), int(zona["z"]), int(zona["y"])
        self.por_dia = int(cfg.get("premios", {}).get("por_dia", 3))
        self.zona_horaria = zona_horaria
        self.juegos = {}
        for clase in (Parkour, Sumo, TntRun, Guerra):
            juego = clase(self, cfg[clase.id])
            self.juegos[juego.id] = juego
        self.parkour: Parkour = self.juegos["parkour"]
        self.filas: dict[str, list[str]] = {i: [] for i, j in self.juegos.items() if not j.solo}  # xuids
        self.cuentas: dict[str, float] = {}      # juego → cuándo termina la cuenta en el spawn
        self.partidas: dict[str, Partida] = {}   # juego → su partida (una a la vez por arena)
        self.en_juego: dict[str, str] = {}       # xuid → juego en el que está
        self._desde: dict[str, float] = {}       # xuid → cuándo entró (para no revisarlo recién llegado)
        self._modo_previo: dict[str, GameMode] = {}
        self._murio: set[str] = set()
        self._ultimo_toque: dict[str, float] = {}
        self.records = Records(plugin.data_folder / "records.json")
        # Quién estaba en un minijuego (en disco): si se desconecta o el server se cae a media
        # partida, al volver a entrar se le limpia el inventario de la arena
        self._archivo_pendientes = plugin.data_folder / "en_juego.json"
        try:
            self.pendientes: set[str] = set(json.loads(self._archivo_pendientes.read_text(encoding="utf-8")))
        except (FileNotFoundError, ValueError):
            self.pendientes = set()
        self.constructor = Constructor(plugin)
        self._intentos_zona = 0
        self._reintentos = 0
        sched = plugin.server.scheduler
        sched.run_task(plugin, self._tic, delay=40, period=2)       # 0.1 s
        sched.run_task(plugin, self._segundo, delay=40, period=20)  # 1 s
        sched.run_task(plugin, self.preparar_zona, delay=40)

    # ================= la zona y las arenas =================

    def overworld(self):
        return next(d for d in self.p.server.level.dimensions if d.type == Dimension.Type.OVERWORLD)

    def cmd(self, comando: str) -> bool:
        return self.p.server.dispatch_command(self.p.server.command_sender, comando)

    def en_zona(self, loc) -> bool:
        return (loc.dimension.type == Dimension.Type.OVERWORLD
                and self.zx - 8 <= loc.x <= self.zx + LADO_ZONA + 8
                and self.zz - 8 <= loc.z <= self.zz + LADO_ZONA + 8)

    def preparar_zona(self) -> None:
        """Un tickingarea mantiene la zona cargada siempre (si no, /fill falla y no se resetean las
        arenas). Esperamos a que carguen los chunks y construimos todo."""
        x1, z1 = self.zx + LADO_ZONA - 1, self.zz + LADO_ZONA - 1
        self.cmd(f"tickingarea add {self.zx} 0 {self.zz} {x1} 0 {z1} zc_minijuegos")  # si ya existe, no pasa nada
        self._esperar_zona()

    def _zona_cargada(self) -> bool:
        mundo = self.overworld()
        for dx in (8, LADO_ZONA // 2, LADO_ZONA - 8):
            for dz in (8, LADO_ZONA // 2, LADO_ZONA - 8):
                try:
                    # Un chunk que no ha cargado responde 319 (el techo): lección del RTP del hub
                    if mundo.get_highest_block_y_at(self.zx + dx, self.zz + dz) >= 319:
                        return False
                except Exception:
                    return False
        return True

    def _esperar_zona(self) -> None:
        if self._zona_cargada():
            self.p.logger.info("Zona de minijuegos cargada: construyendo las arenas")
            self.construir_arenas(list(self.juegos.values()))
            return
        self._intentos_zona += 1
        if self._intentos_zona > 120:
            self.p.logger.error("La zona de minijuegos nunca cargó: no hay arenas (¿el tickingarea?)")
            return
        self.p.server.scheduler.run_task(self.p, self._esperar_zona, delay=20)

    def construir_arenas(self, juegos: list) -> None:
        cmds = []
        for juego in juegos:
            if juego.id in self.partidas:
                continue  # no se reconstruye una arena con gente jugando
            juego.lista = False
            cmds += juego.construir()
        self.constructor.encolar(cmds, al_terminar=lambda: self._verificar(juegos))

    def _verificar(self, juegos: list) -> None:
        """¿Quedó cada arena? (un bloque de prueba). Si no, se reintenta en 10 s."""
        mundo = self.overworld()
        malas = []
        for juego in juegos:
            if juego.id in self.partidas:
                continue
            x, y, z, tipo = juego.bloque_prueba()
            if mundo.get_block_at(x, y, z).type == tipo:
                self._arena_lista(juego)
            else:
                malas.append(juego)
        if not malas:
            self.p.logger.info(f"Arenas listas: {', '.join(j.id for j in juegos)}")
            return
        self._reintentos += 1
        nombres = ", ".join(j.id for j in malas)
        if self._reintentos > 5:
            self.p.logger.error(f"No pude construir las arenas: {nombres} (mira los errores de /fill en el log)")
            return
        self.p.logger.warning(f"Las arenas {nombres} no quedaron: reintento en 10 s")
        self.p.server.scheduler.run_task(self.p, lambda: self.construir_arenas(malas), delay=200)

    def _arena_lista(self, juego) -> None:
        juego.lista = True
        if not juego.solo:
            self._revisar_fila(juego)

    # ================= el menú de la brújula =================

    def puede_entrar(self, jugador: Player, avisar: bool = True) -> bool:
        hub = self.p.hub()
        if hub is None:
            avisar and jugador.send_message("§cLos minijuegos no están disponibles ahorita.")
            return False
        if jugador.xuid in self.en_juego:
            avisar and jugador.send_message("§7Ya estás en un minijuego.")
            return False
        if hub.inv.modo(jugador) != "spawn" or not hub.jugador_en_hub(jugador):
            avisar and jugador.send_message("§7Los minijuegos se abren desde la brújula del spawn (§b/spawn§7).")
            return False
        return True

    def abrir_menu(self, jugador: Player) -> None:
        if not self.puede_entrar(jugador):
            return
        botones = []
        fila = self._fila_de(jugador)
        if fila is not None:
            botones.append(Button(f"§c§lSalir de la fila\n§r§8de {self._limpio(self.juegos[fila].nombre)}",
                                  icon="textures/items/dye_powder_red", on_click=self.salir_fila))
        for juego in self.juegos.values():
            botones.append(Button(f"{juego.nombre}\n§r§8{self._estado(juego)}", icon=juego.icono,
                                  on_click=lambda j, g=juego: self.abrir_juego(j, g)))
        botones.append(Button("§6§lRécords\n§r§8tiempos y victorias", icon="textures/items/clock_item",
                              on_click=self.abrir_records))
        jugador.send_form(ActionForm(
            title="§5§lMinijuegos",
            content="§7Elige un juego. Tu inventario del survival se queda guardado mientras juegas.",
            buttons=botones))

    @staticmethod
    def _limpio(texto: str) -> str:
        """Sin los códigos de color (§x)."""
        out, saltar = [], False
        for c in texto:
            if saltar:
                saltar = False
            elif c == "§":
                saltar = True
            else:
                out.append(c)
        return "".join(out)

    def _estado(self, juego) -> str:
        if not juego.lista and juego.id not in self.partidas:
            return "preparando la arena..."
        if juego.solo:
            top = self.records.parkour_top(self.parkour.pista, 1)
            return f"solo · récord {tiempo(top[0][1])} ({top[0][0]})" if top else "solo · ¡sin récord todavía!"
        texto = f"{juego.min} jugadores" if juego.min == juego.max else f"{juego.min}-{juego.max} jugadores"
        if juego.id in self.partidas:
            texto += " · jugando ahora"
        elif juego.id in self.cuentas:
            texto += " · ¡ya va a empezar!"
        if self.filas[juego.id]:
            texto += f" · en la fila: {len(self.filas[juego.id])}"
        return texto

    def abrir_juego(self, jugador: Player, juego) -> None:
        if not self.puede_entrar(jugador):
            return
        if not juego.lista and juego.id not in self.partidas:
            jugador.send_message("§7La arena se está preparando, intenta en unos segundos.")
            return
        if juego.solo:
            juego.entrar_solo(jugador)
            return
        fila = self.filas[juego.id]
        anotado = jugador.xuid in fila
        partida = self.partidas.get(juego.id)
        lineas = [f"§f{juego.descripcion}", "", f"§7Jugadores: {juego.min} a {juego.max}"]
        if fila:
            lineas.append("§7En la fila: §f" + ", ".join(j.name for x in fila if (j := self.jugador(x))))
        if partida is not None:
            lineas.append("§eHay una partida en curso: anótate para la siguiente.")
        botones = []
        if anotado:
            botones.append(Button("§c§lSalir de la fila", on_click=self.salir_fila))
        else:
            botones.append(Button(f"§a§lAnotarme\n§r§8empieza cuando haya {juego.min}",
                                  on_click=lambda j: self.anotar(j, juego)))
        if partida is None and juego.id not in self.cuentas:
            botones.append(Button("§e§lJugar solo (práctica)\n§r§8para probar · sin premios",
                                  on_click=lambda j: self.practicar(j, juego)))
        botones.append(Button("§8« Volver", on_click=self.abrir_menu))
        jugador.send_form(ActionForm(title=juego.nombre, content="\n".join(lineas), buttons=botones))

    def abrir_records(self, jugador: Player) -> None:
        lineas = ["§a§lParkour§r §7(mejores tiempos)"]
        top = self.records.parkour_top(self.parkour.pista, 10)
        lineas += [f"§e{i}. §f{n} §7{tiempo(ms)}" for i, (n, ms) in enumerate(top, 1)] or ["§7Nadie todavía."]
        for juego in self.juegos.values():
            if juego.solo:
                continue
            lineas += ["", f"{juego.nombre}§r §7(victorias)"]
            top = self.records.victorias_top(juego.id)
            lineas += [f"§e{i}. §f{n} §7{v}" for i, (n, v) in enumerate(top, 1)] or ["§7Nadie todavía."]
        jugador.send_form(ActionForm(title="§6§lRécords", content="\n".join(lineas),
                                     buttons=[Button("§8« Volver", on_click=self.abrir_menu)]))

    # ================= filas y cuenta regresiva =================

    def _fila_de(self, jugador) -> str | None:
        return next((i for i, f in self.filas.items() if jugador.xuid in f), None)

    def anotar(self, jugador: Player, juego) -> None:
        if not self.puede_entrar(jugador):
            return
        self.salir_fila(jugador, avisar=False)
        fila = self.filas[juego.id]
        fila.append(jugador.xuid)
        jugador.send_message(f"§aTe anotaste a {juego.nombre}§r§a ({len(fila)}/{juego.min}). §7Te avisamos.")
        # La invitación va a los DEMÁS (antes le llegaba también a él: dos mensajes de lo mismo)
        invitacion = (f"§d[Minijuegos] §f{jugador.name}§7 quiere jugar {juego.nombre}§r§7 "
                      f"({len(fila)}/{juego.min}) · brújula → Minijuegos")
        for j in self.p.server.online_players:
            if j.xuid != jugador.xuid:
                j.send_message(invitacion)
        self._revisar_fila(juego)

    def salir_fila(self, jugador: Player, avisar: bool = True) -> None:
        for fila in self.filas.values():
            fila[:] = [x for x in fila if x != jugador.xuid]
        if avisar:
            jugador.send_message("§7Saliste de la fila.")

    def practicar(self, jugador: Player, juego) -> None:
        if not self.puede_entrar(jugador):
            return
        if juego.id in self.partidas or juego.id in self.cuentas or not juego.lista:
            jugador.send_message("§7La arena está ocupada: anótate en la fila.")
            return
        self.salir_fila(jugador, avisar=False)
        self.arrancar(juego, [jugador.xuid], practica=True)

    def _limpiar_fila(self, juego) -> list:
        """Quita de la fila a quien ya no está en el spawn (se fue al survival, se desconectó...)."""
        fila = self.filas[juego.id]
        fila[:] = [x for x in fila if (j := self.jugador(x)) is not None and self.puede_entrar(j, avisar=False)]
        return fila

    def _revisar_fila(self, juego) -> None:
        fila = self._limpiar_fila(juego)
        if juego.id in self.partidas or juego.id in self.cuentas or not juego.lista:
            return
        if len(fila) >= juego.min:
            self.cuentas[juego.id] = time.monotonic() + CUENTA_SPAWN

    # ================= partidas =================

    def arrancar(self, juego, xuids: list[str], practica: bool) -> None:
        dentro = [j for x in xuids if (j := self.jugador(x)) is not None and self.entrar(j, juego)]
        if not dentro:
            return
        partida = Partida(juego, dentro, practica)
        self.partidas[juego.id] = partida
        juego.lista = False  # ocupada hasta que se resetee
        for j in dentro:
            self.congelar(j, True)
        try:
            juego.preparar(partida)
        except Exception:
            self.p.logger.error(f"{juego.id}: preparar tronó:\n{traceback.format_exc()}")
            self.terminar(partida, [], "§cAlgo falló al preparar la arena. Avísale al admin.")
            return
        if not partida.vivos:
            self.terminar(partida, [])
            return
        nombres = ", ".join(partida.nombre(x) for x in partida.vivos)
        if practica:
            self.p.logger.info(f"Práctica de {juego.id}: {nombres}")
        else:
            # Sin anuncio al chat de todos: ya supieron por la invitación, y al final sale quién ganó
            self.p.logger.info(f"Partida de {juego.id}: {nombres}")

    def _empezar(self, partida: Partida) -> None:
        partida.fase = "jugando"
        if partida.inicio is None:
            partida.inicio = time.monotonic()
        for j in self.vivos(partida):
            self.congelar(j, False)
            self.p.avisos().titulo(j, "§a§l¡YA!", "", 0, 20, 10, ahora=True)
            j.play_sound(j.location, "random.levelup", 0.6, 1.5)
        partida.juego.empezar(partida)

    def eliminar(self, partida: Partida, jugador: Player, motivo: str, asesino: str | None = None) -> None:
        """`asesino` = xuid de quien lo eliminó (si fue otro jugador)."""
        if partida.fase == "fin" or not partida.vivo(jugador.xuid):
            return
        partida.quitar(jugador.xuid)
        lugar = len(partida.vivos) + 1
        if asesino is not None:
            partida.kills[asesino] = partida.kills.get(asesino, 0) + 1
            texto = f"§c{jugador.name}§7 fue eliminado por §a{partida.nombre(asesino)}"
        else:
            texto = f"§c{jugador.name}§7 {motivo}"
        for x in self.vivos(partida):
            x.send_message(texto)
        if partida.practica:
            self.p.avisos().titulo(jugador, "§c§lEliminado", f"§7aguantaste {int(partida.segundos())} s",
                                   5, 50, 15, ahora=True)
        else:
            self.p.avisos().titulo(jugador, "§c§lEliminado", f"§7quedaste en el lugar {lugar}", 5, 50, 15, ahora=True)
        self.salir(jugador)  # de vuelta a la plaza (y revisa si ya se acabó)

    def terminar(self, partida: Partida, ganadores: list[str], texto: str | None = None) -> None:
        """`ganadores` = xuids."""
        if partida.fase == "fin":
            return
        partida.fase = "fin"
        juego = partida.juego
        for x in partida.xuids:
            j = self.jugador(x)
            if j is None:
                continue
            if texto:
                j.send_message(texto)
            if self.en_juego.get(x) == juego.id:
                if x in ganadores:
                    self.p.avisos().titulo(j, "§a§l¡GANASTE!", juego.nombre, 5, 60, 15, ahora=True)
                    j.play_sound(j.location, "random.totem", 0.8, 1.0)
                else:
                    self.p.avisos().titulo(j, "§6§lFin", "", 5, 40, 15, ahora=True)
        if ganadores and not partida.practica:
            nombres = ", ".join(partida.nombre(g) for g in ganadores)
            self.p.server.broadcast_message(f"§d[Minijuegos] §f{nombres}§7 ganó {juego.nombre}§r§7.")
            monto = juego.premio // len(ganadores)
            for g in ganadores:
                self.records.sumar_victoria(juego.id, g, partida.nombre(g))
                j = self.jugador(g)
                if j is not None:
                    self.premiar(j, juego.id, monto)
        try:
            juego.al_terminar(partida)
        except Exception:
            self.p.logger.error(f"{juego.id}: al_terminar tronó:\n{traceback.format_exc()}")

        def cerrar():
            for x in list(partida.vivos):
                j = self.jugador(x)
                if j is not None and self.en_juego.get(x) == juego.id:
                    self.salir(j)
            self.partidas.pop(juego.id, None)
            self.constructor.encolar(juego.construir(), al_terminar=lambda: self._arena_lista(juego))

        self.p.server.scheduler.run_task(self.p, cerrar, delay=60)  # 3 s para ver quién ganó

    # ================= entrar y salir (sin perder nada) =================

    def _limpiar(self, jugador: Player) -> bool:
        """Vacía el inventario de la arena. SOLO si el hub dice que está en modo "spawn" (o sea, que su
        inventario de survival está a salvo en disco). Si no, no toca nada y lo anota en el log."""
        hub = self.p.hub()
        modo = hub.inv.modo(jugador) if hub is not None else None
        if modo != "spawn":
            self.p.logger.warning(f"No limpio el inventario de {jugador.name}: su modo es {modo!r}, no 'spawn'")
            return False
        hub.inv.limpiar(jugador)
        self.cmd(f'effect "{jugador.name}" clear')
        self.congelar(jugador, False)
        return True

    def entrar(self, jugador: Player, juego) -> bool:
        if not jugador.is_valid or not self.puede_entrar(jugador):
            return False
        # Se anota ANTES de viajar: el borde del hub solo deja salir a quien está en un minijuego
        self.en_juego[jugador.xuid] = juego.id
        self._desde[jugador.xuid] = time.monotonic()
        self.pendientes.add(jugador.xuid)
        self._guardar_pendientes()
        self._modo_previo[jugador.xuid] = jugador.game_mode
        if not self._limpiar(jugador):
            self.en_juego.pop(jugador.xuid, None)
            return False
        jugador.game_mode = juego.modo
        jugador.health = jugador.max_health
        nombre = f'"{jugador.name}"'
        self.cmd(f"effect {nombre} saturation 99999 9 true")      # sin hambre
        self.cmd(f"effect {nombre} night_vision 99999 0 true")    # para jugar de noche
        if not juego.pvp_real:
            self.cmd(f"effect {nombre} resistance 99999 4 true")  # Resistencia V: el daño queda en 0
        self.dar_item(jugador, 8, "salir")
        return True

    def salir(self, jugador: Player) -> None:
        """Sale del minijuego (por la razón que sea) y regresa a la plaza del spawn."""
        partida = self._quitar(jugador)
        if jugador.is_valid and not jugador.is_dead:
            self._devolver(jugador)
        if partida is not None:
            partida.juego.revisar_fin(partida)

    def salir_voluntario(self, jugador: Player) -> None:
        jid = self.en_juego.get(jugador.xuid)
        partida = self.partidas.get(jid) if jid else None
        if partida is not None and partida.fase == "jugando" and partida.vivo(jugador.xuid):
            self.eliminar(partida, jugador, "se salió")
        elif jid:
            self.salir(jugador)

    def _quitar(self, jugador: Player) -> Partida | None:
        """Lo saca de las listas del minijuego (sin moverlo). Devuelve su partida, si tenía."""
        jid = self.en_juego.pop(jugador.xuid, None)
        self._desde.pop(jugador.xuid, None)
        if jid is None:
            return None
        partida = self.partidas.get(jid)
        try:
            self.juegos[jid].al_salir(partida, jugador.xuid)
        except Exception:
            self.p.logger.error(f"{jid}: al_salir tronó:\n{traceback.format_exc()}")
        if partida is not None:
            partida.quitar(jugador.xuid)
        return partida

    def _devolver(self, jugador: Player) -> None:
        """Inventario vacío, modo aventura y a la plaza (el hub le da la brújula y la guía)."""
        if not self._limpiar(jugador):
            return
        previo = self._modo_previo.pop(jugador.xuid, GameMode.ADVENTURE)
        jugador.game_mode = GameMode.CREATIVE if previo == GameMode.CREATIVE else GameMode.ADVENTURE
        jugador.health = jugador.max_health
        self.pendientes.discard(jugador.xuid)
        self._guardar_pendientes()
        hub = self.p.hub()
        if hub is not None:
            hub.ir_spawn(jugador, guardar=False)

    def _guardar_pendientes(self) -> None:
        tmp = self._archivo_pendientes.with_suffix(".tmp")
        tmp.write_text(json.dumps(sorted(self.pendientes)), encoding="utf-8")
        os.replace(tmp, self._archivo_pendientes)

    # ================= ayudantes para los juegos =================

    def teletransportar(self, jugador: Player, x: float, y: float, z: float, yaw: float = 0.0) -> bool:
        ok = jugador.teleport(Location(self.overworld(), x, y, z, 0.0, yaw))
        if not ok:
            self.p.logger.warning(f"Minijuegos: no pude llevar a {jugador.name} a ({x:.0f}, {y:.0f}, {z:.0f})")
        return ok

    def congelar(self, jugador: Player, si: bool) -> None:
        self.cmd(f'inputpermission set "{jugador.name}" movement {"disabled" if si else "enabled"}')

    @staticmethod
    def item_control(clave: str) -> ItemStack:
        tipo, nombre = CONTROL[clave]
        item = ItemStack(tipo)
        meta = item.item_meta
        meta.display_name = nombre
        meta.lore = ["§7Tócalo"]
        item.set_item_meta(meta)
        return item

    def dar_item(self, jugador: Player, slot: int, cosa) -> None:
        jugador.inventory.set_item(slot, self.item_control(cosa) if isinstance(cosa, str) else cosa)

    @staticmethod
    def control_de(item) -> str | None:
        if item is None:
            return None
        for clave, (tipo, nombre) in CONTROL.items():
            if item.type.id == tipo and item.item_meta.display_name == nombre:
                return clave
        return None

    def premiar(self, jugador: Player, clave: str, monto: int, limite: int | None = None) -> None:
        """Paga con el plugin de economía, máximo `limite` veces al día por juego (default: por_dia)."""
        eco = self.p.eco()
        if monto <= 0 or eco is None:
            return
        dia = datetime.now(self.zona_horaria).strftime("%Y-%m-%d")
        if self.records.premios_hoy(dia, jugador.xuid, clave) >= (self.por_dia if limite is None else limite):
            jugador.send_message("§7(Hoy ya cobraste los premios de este juego: mañana hay más.)")
            return
        eco.pagar(jugador, monto, f"minijuego {clave}")
        self.records.anotar_premio(dia, jugador.xuid, clave)
        self.p.avisos().toast(jugador, f"§e+{monto} Pines", "§7premio de minijuego")

    def tabla_lucky(self, jugador: Player) -> str:
        """Qué tabla de lucky.toml usa un lucky block roto por este jugador."""
        jid = self.en_juego.get(jugador.xuid)
        return self.juegos[jid].tabla_lucky if jid else "survival"

    def jugador(self, xuid: str) -> Player | None:
        """El jugador FRESCO con ese xuid (None si no está). Siempre así, nunca uno guardado."""
        return next((j for j in self.p.server.online_players if j.xuid == xuid), None)

    def vivos(self, partida: Partida) -> list[Player]:
        """Los jugadores (frescos) que siguen en la partida y conectados."""
        return [j for x in partida.vivos if (j := self.jugador(x)) is not None]

    # ================= el reloj =================

    def _tic(self) -> None:
        for partida in list(self.partidas.values()):
            if partida.fase == "jugando":
                try:
                    partida.juego.tic(partida)
                except Exception:
                    self.p.logger.error(f"{partida.juego.id}: tic tronó:\n{traceback.format_exc()}")
        try:
            self.parkour.tic_solo()
        except Exception:
            self.p.logger.error(f"parkour: tic tronó:\n{traceback.format_exc()}")

    def _segundo(self) -> None:
        ahora = time.monotonic()
        # 1) Cuentas regresivas en el spawn
        for jid, fin in list(self.cuentas.items()):
            juego = self.juegos[jid]
            fila = self._limpiar_fila(juego)
            if len(fila) < juego.min:
                del self.cuentas[jid]
                for j in (self.jugador(x) for x in fila):
                    j is not None and j.send_message("§7Alguien se salió de la fila: esperando más jugadores.")
                continue
            quedan = math.ceil(fin - ahora)
            if quedan <= 0:
                del self.cuentas[jid]
                jugadores, self.filas[jid] = fila[:juego.max], fila[juego.max:]
                self.arrancar(juego, jugadores, practica=False)
                continue
            for j in (self.jugador(x) for x in fila):
                if j is None:
                    continue
                self.p.avisos().barra(
                    j, f"{juego.nombre}§r§e empieza en §l{quedan} s§r §7({len(fila)}/{juego.max})", "cuenta")
                if quedan <= 3:
                    j.play_sound(j.location, "random.click", 1.0, 1.0)
        # 2) Las partidas: la cuenta de 3 s en la arena y los tiempos límite
        for partida in list(self.partidas.values()):
            try:
                if partida.fase == "cuenta":
                    quedan = math.ceil(partida.fin_cuenta - ahora)
                    if quedan <= 0:
                        self._empezar(partida)
                    else:
                        for j in self.vivos(partida):
                            self.p.avisos().titulo(j, f"§e§l{quedan}", "", 0, 22, 0, ahora=True)
                elif partida.fase == "jugando":
                    partida.juego.segundo(partida)
            except Exception:
                self.p.logger.error(f"{partida.juego.id}: segundo tronó:\n{traceback.format_exc()}")
        # 3) Quien está en un minijuego pero ya no está en la zona (p. ej. lo movió otra cosa): fuera
        for xuid in list(self.en_juego):
            j = self.jugador(xuid)
            if j is None or ahora - self._desde.get(xuid, 0) < 5 or j.is_dead:
                continue
            if not self.en_zona(j.location):
                self.p.logger.info(f"{j.name} salió de la zona de minijuegos: lo saco del juego")
                self.salir(j)

    # ================= eventos =================

    @event_handler
    def al_tocar(self, event: PlayerInteractEvent):
        jugador = event.player
        jid = self.en_juego.get(jugador.xuid)
        if jid is None:
            return
        clave = self.control_de(event.item)
        if clave is None:
            return
        event.is_cancelled = True
        # En el cel, un toque puede mandar varios eventos seguidos: uno por segundo
        ahora = time.monotonic()
        if ahora - self._ultimo_toque.get(jugador.name, 0) < 1:
            return
        self._ultimo_toque[jugador.name] = ahora
        xuid = jugador.xuid
        self.p.server.scheduler.run_task(self.p, lambda: self._usar_control(xuid, clave), delay=1)

    def _usar_control(self, xuid: str, clave: str) -> None:
        jugador = self.jugador(xuid)
        if jugador is None or xuid not in self.en_juego:
            return
        if clave == "checkpoint":
            self.parkour.volver(jugador)
        elif clave == "reiniciar":
            self.parkour.reiniciar(jugador)
        else:
            jugador.send_form(ActionForm(
                title="§c§l¿Salir del minijuego?", content="§7Si sales, pierdes esta partida.",
                buttons=[Button("§c§lSí, salir", on_click=self.salir_voluntario),
                         Button("§a§lSeguir jugando")]))

    @event_handler
    def al_tirar(self, event: PlayerDropItemEvent):
        if self.control_de(event.item) is not None:
            event.is_cancelled = True

    @event_handler(priority=EventPriority.HIGH, ignore_cancelled=True)
    def al_recibir_dano(self, event: ActorDamageEvent):
        actor = event.actor
        if not isinstance(actor, Player):
            return
        jid = self.en_juego.get(actor.xuid)
        if jid is None:
            return
        juego = self.juegos[jid]
        partida = self.partidas.get(jid)
        if juego.solo or partida is None or partida.fase != "jugando":
            event.is_cancelled = True  # en el parkour, en la cuenta y al final nadie se lastima
            return
        if not juego.pvp_real:
            return  # sumo / TNT Run: la Resistencia V deja el daño en 0 y el empujón sí cuenta
        if event.damage >= actor.health:
            # MUERTE FALSA: el golpe que lo mataría no pasa; queda eliminado
            event.is_cancelled = True
            atacante = event.damage_source.actor
            asesino = (atacante.xuid if isinstance(atacante, Player) and atacante.xuid != actor.xuid
                       and self.en_juego.get(atacante.xuid) == jid else None)
            xuid = actor.xuid

            def eliminar():
                j = self.jugador(xuid)
                if j is not None:
                    self.eliminar(partida, j, "cayó", asesino)

            self.p.server.scheduler.run_task(self.p, eliminar, delay=1)

    @event_handler(priority=EventPriority.MONITOR)
    def al_morir(self, event: PlayerDeathEvent):
        # Por si algo se salta la muerte falsa: lo sacamos y al reaparecer lo llevamos a la plaza.
        # MONITOR = al último: muerte.py del hub tiene que ver que estaba en un minijuego (y no
        # anotar la muerte) ANTES de que lo saquemos de `en_juego`.
        jugador = event.player
        if jugador.xuid not in self.en_juego:
            return
        self._murio.add(jugador.xuid)
        partida = self._quitar(jugador)
        if partida is not None:
            self.p.server.scheduler.run_task(self.p, lambda: partida.juego.revisar_fin(partida), delay=1)

    @event_handler
    def al_reaparecer(self, event: PlayerRespawnEvent):
        xuid = event.player.xuid
        if xuid in self._murio:
            self._murio.discard(xuid)
            self.p.server.scheduler.run_task(
                self.p, lambda: (j := self.jugador(xuid)) is not None and self._devolver(j), delay=10)

    @event_handler
    def al_desconectarse(self, event: PlayerQuitEvent):
        jugador = event.player
        self.salir_fila(jugador, avisar=False)
        if jugador.xuid in self.en_juego:
            # Se queda en `pendientes`: al volver a entrar se le limpia el inventario de la arena
            partida = self._quitar(jugador)
            if partida is not None:
                self.p.server.scheduler.run_task(self.p, lambda: partida.juego.revisar_fin(partida), delay=1)

    @event_handler
    def al_conectarse(self, event: PlayerJoinEvent):
        xuid = event.player.xuid
        if xuid in self.pendientes:
            # Antes de la bienvenida del hub (que corre al segundo y lo lleva a la plaza)
            self.p.server.scheduler.run_task(self.p, lambda: self._limpiar_al_volver(xuid), delay=5)

    def _limpiar_al_volver(self, xuid: str) -> None:
        jugador = self.jugador(xuid)
        if jugador is None or xuid in self.en_juego:
            return
        if self._limpiar(jugador):
            if jugador.game_mode == GameMode.SURVIVAL:
                jugador.game_mode = GameMode.ADVENTURE
            self.pendientes.discard(jugador.xuid)
            self._guardar_pendientes()
            self.p.logger.info(f"{jugador.name} volvió después de salirse a media partida: inventario de la arena limpio")

    @event_handler(priority=EventPriority.HIGH)
    def al_usar_comando(self, event: PlayerCommandEvent):
        # /spawn o /menu dentro de un minijuego = salirse (si /menu le diera la brújula ahí, podría
        # brincar al survival desde la arena)
        jugador = event.player
        if jugador.xuid not in self.en_juego:
            return
        nombre = event.command.lstrip("/").split(" ")[0].lower()
        if nombre in ("spawn", "menu"):
            event.is_cancelled = True
            xuid = jugador.xuid
            self.p.server.scheduler.run_task(
                self.p, lambda: (j := self.jugador(xuid)) is not None and self.salir_voluntario(j), delay=1)
