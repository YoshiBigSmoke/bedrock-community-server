"""ZeniTemporada: misiones diarias (3 por día, por tipo) + la semanal del server (entre todos).

Lee las misiones de config/temporada.toml (dentro de la wheel). El progreso vive en SQLite.
Rastrea con eventos del juego (romper/poner/matar/comer/dormir/recorrer) SOLO en survival.
Al completar: paga Pines (vía el plugin de economía) y, si la misión lo trae, da un item (con /give,
que crea bien los items de addon y los suelta a los pies si no caben). Se ve en la brújula → Misiones.

Consola-friendly: sin comandos para jugadores. Casi todo se ve y se premia solo.
"""

import fnmatch
import random
import tomllib
from datetime import datetime, timedelta
from importlib import resources
from zoneinfo import ZoneInfo

from endstone import Player
from endstone.command import Command, CommandSender
from endstone.event import (
    ActorDeathEvent, BlockBreakEvent, BlockPlaceEvent, PlayerBedEnterEvent,
    PlayerItemConsumeEvent, PlayerJoinEvent, event_handler,
)
from endstone.plugin import Plugin

from .progreso import Progreso


class AvisosDirectos:
    """Si el hub no está (él ordena los avisos en pantalla: ver su avisos.py), cada aviso va directo."""

    @staticmethod
    def barra(jugador, texto: str, prioridad: str = "info", segundos: float = 2.0) -> bool:
        jugador.send_tip(texto)
        return True

    @staticmethod
    def titulo(jugador, titulo: str, subtitulo: str = "", entra: int = 5, dura: int = 60,
               sale: int = 15, ahora: bool = False) -> None:
        jugador.send_title(titulo, subtitulo, entra, dura, sale)

    @staticmethod
    def toast(jugador, titulo: str, texto: str = "") -> None:
        jugador.send_message(f"{titulo}§r {texto}".strip())

TIPOS_DIARIOS = ["casual", "minero", "constructor"]   # un slot por tipo (0, 1, 2)


class ZeniTemporada(Plugin):
    prefix = "ZeniTemporada"
    api_version = "0.11"

    commands = {
        "nocheboss": {"description": "Forzar una noche de boss ahora (admin)", "usages": ["/nocheboss"],
                      "permissions": ["zenicraft.temporada.admin"]},
    }
    permissions = {
        "zenicraft.temporada.admin": {"description": "Administrar la temporada", "default": "op"},
    }

    # ---------- ciclo de vida ----------

    def on_enable(self) -> None:
        datos = tomllib.loads(
            resources.files(__package__).joinpath("temporada.toml").read_text(encoding="utf-8"))
        self.zona = ZoneInfo(datos["temporada"]["zona"])
        self.hora_reset = self._leer_hora(datos["temporada"].get("reinicio_diarias", "05:00"))
        misiones = datos.get("mision", [])
        self.por_id = {m["id"]: m for m in misiones}
        self.pool = {t: [m for m in misiones if m.get("para") == t] for t in TIPOS_DIARIOS}
        self.semanales = {m["semana"]: m for m in misiones if m.get("para") == "server" and "semana" in m}

        self.datos = datos   # lo usa la noche de boss (config [boss])
        self.eventos_boss = [e for e in datos.get("evento", []) if e.get("tipo") == "noche_boss"]

        self.data_folder.mkdir(parents=True, exist_ok=True)
        self.prog = Progreso(self.data_folder / "misiones.db")
        self._ultima_pos: dict[str, tuple] = {}   # para contar "recorrer"
        self.register_events(self)

        # Noches de boss
        from .bosses import NocheBoss
        self.noche = NocheBoss(self)
        self.register_events(self.noche)
        self.noche.preparar_arena()
        # El horario se revisa cada 20 s
        self.server.scheduler.run_task(self, self.noche.tic, delay=200, period=400)

        # Contar lo caminado cada 5 s (más barato que escuchar cada movimiento)
        self.server.scheduler.run_task(self, self._contar_caminado, delay=100, period=100)
        for j in self.server.online_players:
            self._preparar(j)
        self.logger.info(f"Misiones listas: {len(self.por_id)} en el pool · noches de boss activas")

    def on_disable(self) -> None:
        if hasattr(self, "prog"):
            self.prog.cerrar()

    # ---------- utilidades ----------

    @staticmethod
    def _leer_hora(texto: str) -> tuple[int, int]:
        try:
            h, m = (int(x) for x in texto.split(":"))
            return h, m
        except ValueError:
            return 5, 0

    def dia_mision(self) -> str:
        """El 'día' de las misiones rueda a la hora de reinicio (5am), no a medianoche."""
        ahora = datetime.now(self.zona)
        if (ahora.hour, ahora.minute) < self.hora_reset:
            ahora -= timedelta(days=1)
        return ahora.date().isoformat()

    def semana_actual(self) -> int:
        try:
            return int((self.data_folder.parent.parent / "zc_semana_max").read_text().strip())
        except (FileNotFoundError, ValueError, OSError):
            return 0

    def _eco(self):
        return self.server.plugin_manager.get_plugin("zenicraft_economia")

    def _hub(self):
        return self.server.plugin_manager.get_plugin("zenicraft_hub")

    def avisos(self):
        """Los avisos en pantalla (barra, títulos, toasts) los ordena el hub para que no se encimen."""
        return getattr(self._hub(), "avisos", None) or AvisosDirectos

    def _en_survival(self, jugador: Player) -> bool:
        hub = self._hub()
        return hub is None or hub.inv.modo(jugador) == "survival"

    def es_overworld(self, dimension) -> bool:
        return dimension is not None and dimension.type.name == "OVERWORLD"

    def _overworld(self):
        return next(d for d in self.server.level.dimensions if self.es_overworld(d))

    def ir_a_noche_boss(self, jugador: Player) -> None:
        """La llama la brújula del hub."""
        self.noche.ir_a_arena(jugador)

    def avisar_discord(self, texto: str) -> None:
        """Manda un mensaje al Discord (el webhook es data/.../zenicraft_temporada/discord_webhook.txt).
        La usan otros plugins (la lluvia de lucky blocks de zenicraft-minijuegos)."""
        self.noche._discord(texto)

    def on_command(self, sender: CommandSender, command: Command, args: list[str]) -> bool:
        if command.name != "nocheboss":
            return False
        semana = self.semana_actual()
        ev = next((e for e in self.eventos_boss if e.get("semana", 0) <= semana), None)
        if ev is None:
            sender.send_message("§cNo hay evento de boss disponible (se necesita semana 3+).")
            return True
        self.noche.iniciar(ev, forzado=True)
        sender.send_message("§a⚔ Noche de boss forzada.")
        return True

    # ---------- asignar misiones ----------

    def _preparar(self, jugador: Player) -> None:
        if not jugador.is_valid:
            return
        try:
            self._asignar_dia(jugador.xuid)
            self._asegurar_semanal()
            self._reclamar(jugador)   # entrega premios que quedaron pendientes (red de seguridad)
        except Exception as e:
            self.logger.error(f"Error preparando misiones de {jugador.name}: {e}")

    def _reclamar(self, jugador: Player) -> None:
        """Reintenta premios que se completaron pero no se llegaron a entregar (desconexión, etc.)."""
        dia, semana, xuid = self.dia_mision(), self.semana_actual(), jugador.xuid
        for mid in self.prog.diarias_sin_premio(xuid, dia):
            m = self.por_id.get(mid)
            if m and self._premiar(jugador, m):
                self.prog.marcar_diaria_premiada(xuid, dia, mid)
        sm = self.prog.semanal(semana)
        if sm and sm[2] and xuid in self.prog.aportantes_sin_premio(semana):
            m = self.por_id.get(sm[0])
            if m:
                self._reclamar_semanal(semana, m)

    def _asignar_dia(self, xuid: str) -> None:
        dia, semana = self.dia_mision(), self.semana_actual()
        if self.prog.diarias(xuid, dia):
            return  # ya tiene las de hoy
        asignadas = []
        for slot, tipo in enumerate(TIPOS_DIARIOS):
            elegibles = [m for m in self.pool[tipo] if m.get("desde", 1) <= semana]
            if elegibles:
                asignadas.append((slot, random.choice(elegibles)["id"]))
        self.prog.crear_diarias(xuid, dia, asignadas)

    def _asegurar_semanal(self) -> None:
        semana = self.semana_actual()
        m = self.semanales.get(semana)
        if m:
            self.prog.crear_semanal(semana, m["id"])

    # ---------- rastreo por eventos ----------

    @event_handler
    def al_entrar(self, event: PlayerJoinEvent):
        # Solo el xuid cruza al lambda: si se desconecta en ese segundo, el Player apunta a memoria
        # liberada y hasta `is_valid` da SIGSEGV (crash del 28-oct). El jugador se pide fresco.
        xuid = event.player.xuid
        self.server.scheduler.run_task(self, lambda: self._preparar_xuid(xuid), delay=20)

    def _preparar_xuid(self, xuid: str) -> None:
        jugador = next((j for j in self.server.online_players if j.xuid == xuid), None)
        if jugador is not None:
            self._preparar(jugador)

    @staticmethod
    def _como_id(x) -> str | None:
        """La API a veces da un string ('minecraft:stone') y a veces un objeto con .id. Normalizamos."""
        if x is None:
            return None
        return x if isinstance(x, str) else getattr(x, "id", str(x))

    # ignore_cancelled: lo que la protección del spawn cancela no cuenta para las misiones
    @event_handler(ignore_cancelled=True)
    def al_romper(self, event: BlockBreakEvent):
        self._avanzar(event.player, "romper", self._como_id(event.block.type))

    @event_handler(ignore_cancelled=True)
    def al_poner(self, event: BlockPlaceEvent):
        self._avanzar(event.player, "poner", self._como_id(event.block.type))

    @event_handler
    def al_comer(self, event: PlayerItemConsumeEvent):
        if event.item is not None:
            self._avanzar(event.player, "comer", self._como_id(event.item.type))

    @event_handler
    def al_dormir(self, event: PlayerBedEnterEvent):
        self._avanzar(event.player, "dormir", None)

    @event_handler
    def al_morir_mob(self, event: ActorDeathEvent):
        matador = self._matador(event)
        if matador is not None:
            self._avanzar(matador, "matar", self._como_id(event.actor.type))

    @staticmethod
    def _matador(event: ActorDeathEvent) -> Player | None:
        src = event.damage_source
        if src is None:
            return None
        for cand in (src.actor, src.damaging_actor):   # melee: actor; flecha: el que disparó
            if isinstance(cand, Player):
                return cand
        return None

    def _contar_caminado(self) -> None:
        for j in self.server.online_players:
            try:
                loc = j.location
                ant = self._ultima_pos.get(j.name)
                self._ultima_pos[j.name] = (loc.x, loc.z)
                if ant is not None:
                    d = int(((loc.x - ant[0]) ** 2 + (loc.z - ant[1]) ** 2) ** 0.5)
                    if 0 < d < 200:   # <200: ignora teletransportes
                        self._avanzar(j, "recorrer", None, inc=d)
            except Exception:
                continue

    # ---------- avanzar / premiar ----------

    def _coincide(self, m: dict, ident) -> bool:
        if m["cuenta"] in ("dormir", "recorrer"):
            return True
        return ident is not None and any(fnmatch.fnmatchcase(ident, patron) for patron in m.get("que", []))

    def _avanzar(self, jugador: Player, cuenta: str, ident, inc: int = 1) -> None:
        if not self._en_survival(jugador):
            return
        dia, semana, xuid = self.dia_mision(), self.semana_actual(), jugador.xuid
        # Diarias del jugador (si pasó la hora de reinicio con él conectado, todavía no tiene las de hoy)
        diarias = self.prog.diarias(xuid, dia)
        if not diarias:
            self._asignar_dia(xuid)
            diarias = self.prog.diarias(xuid, dia)
        for _slot, mid, _prog, comp in diarias:
            if comp:
                continue
            m = self.por_id.get(mid)
            if not m or m["cuenta"] != cuenta or not self._coincide(m, ident):
                continue
            nuevo, completa = self.prog.avanzar_diaria(xuid, dia, mid, inc, int(m["cantidad"]))
            if completa and self._premiar(jugador, m):
                self.prog.marcar_diaria_premiada(xuid, dia, mid)
        # Semanal del server
        sm = self.prog.semanal(semana)
        if sm and not sm[2]:
            m = self.por_id.get(sm[0])
            if m and m["cuenta"] == cuenta and self._coincide(m, ident):
                _nuevo, completa = self.prog.avanzar_semanal(semana, xuid, inc, int(m["cantidad"]))
                if completa:
                    self._premiar_semanal(semana, m)

    def _dar_item(self, jugador: Player, item: dict) -> None:
        iid = item["id"]
        cantidad = int(item.get("cantidad", 1))
        hub = self._hub()
        if hub is not None and hub.inv.modo(jugador) == "spawn":
            # En el spawn (o en un minijuego) su inventario de survival está guardado en disco: un
            # /give caería en el del spawn, que se borra al saltar al pozo. Va directo al guardado.
            sobra = hub.inv.agregar_item(jugador.xuid, iid, cantidad)
            if sobra:
                self.logger.error(f"{jugador.name}: no cupieron {sobra} {iid} en su inventario de survival")
                jugador.send_message(f"§cTu inventario de survival está lleno: no cupo tu premio ({iid}).")
            return
        # /give crea bien los items de addon y los tira a los pies si el inventario está lleno
        self.server.dispatch_command(self.server.command_sender, f'give "{jugador.name}" {iid} {cantidad}')

    def _premiar(self, jugador: Player, m: dict) -> bool:
        """Entrega el premio. Devuelve True SOLO si los Pines se pagaron (para marcar 'premiada').
        Si la economía no está lista, devuelve False y se reintenta al volver a entrar."""
        eco = self._eco()
        if eco is None:
            return False
        premio = int(m.get("premio", 0))
        try:
            eco.pagar(jugador, premio, f"misión {m['id']}")   # lo crítico (SQLite, confiable)
        except Exception as e:
            self.logger.error(f"premio Pines de {m['id']} falló: {e}")
            return False
        # Los Pines ya entraron → la misión cuenta como premiada. El item es un extra best-effort
        # (no se vuelve a pagar Pines aunque el item falle, para no duplicar).
        extra = ""
        if "premio_item" in m:
            try:
                self._dar_item(jugador, m["premio_item"])
                extra = " §b+ item"
            except Exception as e:
                self.logger.error(f"item de {m['id']} no se dio: {e}")
        try:
            # Toast (arriba) + sonido. Antes: título grande + línea de chat (lo mismo dos veces), y el
            # título tapaba el centro de la pantalla a media mina.
            self.avisos().toast(jugador, "§a✔ Misión cumplida", f"§f{m['texto']} §r§7→ §e+{premio} Pines{extra}")
            jugador.play_sound(jugador.location, "random.orb", 1.0, 1.2)
        except Exception:
            pass
        return True

    def _premiar_semanal(self, semana: int, m: dict) -> None:
        self.server.broadcast_message(f"§6§l★ ¡Misión del server cumplida!§r §e{m['texto']}")
        self._reclamar_semanal(semana, m)

    def _reclamar_semanal(self, semana: int, m: dict) -> None:
        """Paga a cada aportante que aún no cobró (online: Pines+item+aviso; offline: solo Pines).
        Marca 'premiado' solo si se logró, así los que fallen se reintentan al entrar."""
        eco = self._eco()
        if eco is None:
            return
        premio = int(m.get("premio", 0))
        conectados = {j.xuid: j for j in self.server.online_players}
        for xuid in self.prog.aportantes_sin_premio(semana):
            try:
                j = conectados.get(xuid)
                if j is not None:
                    eco.pagar(j, premio, f"misión server {m['id']}")
                    if "premio_item" in m:
                        try:
                            self._dar_item(j, m["premio_item"])
                        except Exception as e:
                            self.logger.error(f"item semanal de {m['id']} no se dio a {xuid}: {e}")
                    self.avisos().toast(j, "§6★ Premio del server", f"§e+{premio} Pines")
                else:
                    eco.banco.pagar(xuid, premio, f"misión server {m['id']}")   # offline: solo Pines
                self.prog.marcar_aporte_premiado(semana, xuid)
            except Exception as e:
                self.logger.error(f"premio semanal para {xuid} falló (se reintenta): {e}")

    # ---------- menú (lo abre la brújula del hub) ----------

    def abrir_misiones(self, jugador: Player) -> None:
        from endstone.form import ActionForm, Button
        self._asignar_dia(jugador.xuid)
        self._asegurar_semanal()
        dia, semana, xuid = self.dia_mision(), self.semana_actual(), jugador.xuid

        lineas = ["§e§lDiarias §r§7(se renuevan a las 5am)", ""]
        filas = self.prog.diarias(xuid, dia)
        if not filas:
            lineas.append("§7(sin misiones hoy)")
        for _slot, mid, prog, comp in filas:
            m = self.por_id.get(mid)
            if not m:
                continue
            lineas += self._texto_mision(m, prog, comp)

        sm = self.prog.semanal(semana)
        if sm:
            m = self.por_id.get(sm[0])
            if m:
                lineas += ["", "§6§lDel server §r§7(entre todos)", ""]
                lineas += self._texto_mision(m, sm[1], bool(sm[2]))

        jugador.send_form(ActionForm(title="§a§lMisiones", content="\n".join(lineas),
                                     buttons=[Button("§8« Cerrar")]))

    def _texto_mision(self, m: dict, prog: int, comp: bool) -> list[str]:
        meta = int(m["cantidad"])
        marca = "§a✔" if comp else "§7○"
        premio = f"§e{m.get('premio', 0)} Pines" + (" §b+item" if "premio_item" in m else "")
        return [f"{marca} §f{m['texto']}  §7[{min(prog, meta)}/{meta}]  §r{premio}",
                f"   §8{m.get('pista', '')}"]
