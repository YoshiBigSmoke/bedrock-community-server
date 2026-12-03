"""Noches de boss: se disparan solas en el horario de temporada.toml, avisan (juego + Discord),
dan un botón en la brújula para ir a la arena, invocan un boss si hay >= min jugadores, cuentan
el daño de cada quien y reparten loot cheto al matarlo.

La arena es una plataforma protegida DEBAJO del hub (en chunks del spawn, que sí cargan). Se
construye al arrancar el plugin y se mantiene cargada con un tickingarea.
"""

import json
import threading
import unicodedata
import urllib.request
from datetime import datetime, timedelta

from endstone import Player
from endstone.event import ActorDamageEvent, ActorDeathEvent, event_handler
from endstone.level import Location

DIAS = ["lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo"]


def _sin_acentos(t: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", t) if unicodedata.category(c) != "Mn")


class NocheBoss:
    def __init__(self, plugin):
        self.p = plugin
        cfg = plugin.datos.get("boss", {})
        self.min_jug = int(cfg.get("min_jugadores", 3))
        self.min_reunion = int(cfg.get("minutos_reunion", 4))
        self.min_limite = int(cfg.get("minutos_limite", 15))
        self.premio_item_sem = {int(k): v for k, v in cfg.get("premio_item", {}).items()}
        ar = cfg.get("arena", {})
        self.region = ar.get("region", [4, 110, 4, 28, 125, 28])
        self.centro = ar.get("centro", [16, 112, 16])
        self.spawn = ar.get("spawn", [16, 111, 10])
        self.webhook = self._leer_webhook()
        self.estado = None           # None | {"fase","ev","boss","dano":{xuid:dmg}}
        self._fired: set[str] = set()  # ocurrencias (aviso/inicio) ya disparadas, para no repetir

    def _leer_webhook(self) -> str | None:
        f = self.p.data_folder / "discord_webhook.txt"
        try:
            url = f.read_text(encoding="utf-8").strip()
            return url if url.startswith("https://") else None
        except (FileNotFoundError, OSError):
            return None

    # ---------- construir la arena (al arrancar) ----------

    def preparar_arena(self) -> None:
        c = self.p.server.command_sender
        x0, y0, z0, x1, y1, z1 = self.region
        # Tickingarea permanente: mantiene cargados los chunks de la arena (si no, /fill falla)
        self.p.server.dispatch_command(c, f"tickingarea add {x0} 0 {z0} {x1} 255 {z1} zc_arena")

        def construir():
            cmds = [
                f"fill {x0} {y0} {z0} {x1} {y0} {z1} bedrock",                 # piso
                f"fill {x0} {y0 + 1} {z0} {x1} {y1 - 1} {z1} air",            # interior
                f"fill {x0} {y1} {z0} {x1} {y1} {z1} barrier",                # techo
                f"fill {x0} {y0 + 1} {z0} {x1} {y1 - 1} {z0} barrier",        # muro norte
                f"fill {x0} {y0 + 1} {z1} {x1} {y1 - 1} {z1} barrier",        # muro sur
                f"fill {x0} {y0 + 1} {z0} {x0} {y1 - 1} {z1} barrier",        # muro oeste
                f"fill {x1} {y0 + 1} {z0} {x1} {y1 - 1} {z1} barrier",        # muro este
                f"setblock {x0 + 2} {y0} {z0 + 2} glowstone",
                f"setblock {x1 - 2} {y0} {z1 - 2} glowstone",
                f"setblock {x0 + 2} {y0} {z1 - 2} glowstone",
                f"setblock {x1 - 2} {y0} {z0 + 2} glowstone",
            ]
            for cmd in cmds:
                self.p.server.dispatch_command(c, cmd)
            self.p.logger.info("Arena de boss lista")

        # Esperamos 8 s a que carguen los chunks (lección del /fill en chunks nuevos)
        self.p.server.scheduler.run_task(self.p, construir, delay=160)

    # ---------- horario (se revisa cada pocos segundos) ----------

    def tic(self) -> None:
        try:
            self._revisar_horario()
        except Exception as e:
            self.p.logger.error(f"noche de boss (tic): {e}")

    def _revisar_horario(self) -> None:
        semana = self.p.semana_actual()
        ahora = datetime.now(self.p.zona)
        for ev in self.p.eventos_boss:
            if ev.get("semana", 0) > semana:   # desde su semana en adelante
                continue
            for cuando in ev.get("cuando", []):
                target = self._fecha_de_hoy(cuando, ahora)
                if target is None:
                    continue
                for mins in ev.get("avisos_min", []):
                    self._una_vez(ev, target, f"aviso{mins}", target - timedelta(minutes=mins),
                                  ahora, lambda m=mins: self._aviso_previo(m))
                self._una_vez(ev, target, "inicio", target, ahora, lambda e=ev: self.iniciar(e))

    def _una_vez(self, ev, target, fase, momento, ahora, accion) -> None:
        # Dispara una sola vez cuando 'ahora' entra en [momento, momento+25s). El tic corre c/20s.
        if 0 <= (ahora - momento).total_seconds() < 25:
            clave = f"{ev['id']}|{target.date()}|{fase}"
            if clave not in self._fired:
                self._fired.add(clave)
                accion()

    def _fecha_de_hoy(self, cuando: str, ahora: datetime):
        try:
            dia_txt, hora = cuando.split()
            h, m = (int(x) for x in hora.split(":"))
        except (ValueError, KeyError):
            return None
        dia = _sin_acentos(dia_txt.lower())
        if dia not in DIAS or ahora.weekday() != DIAS.index(dia):
            return None
        return ahora.replace(hour=h, minute=m, second=0, microsecond=0)

    def _aviso_previo(self, mins: int) -> None:
        self.p.server.broadcast_message(f"§5⚔ La noche de boss empieza en §l{mins} min§r§5. ¡Prepárense!")
        self._discord(f"⏳ La noche de boss en ProyectinesCraft empieza en **{mins} min**. ¡Alístense! ⚔️")

    # ---------- arranque del evento ----------

    def iniciar(self, ev: dict, forzado: bool = False) -> None:
        if self.estado is not None:
            return
        online = list(self.p.server.online_players)
        if not forzado and len(online) < self.min_jug:
            self.p.server.broadcast_message(
                f"§c⚔ La noche de boss se canceló: faltan jugadores ({len(online)}/{self.min_jug}).")
            return
        boss = (ev.get("bosses") or ["bomd:night_lich"])[0]
        self.estado = {"fase": "reunion", "ev": ev, "boss": boss, "dano": {}, "forzado": forzado}
        self.p.server.broadcast_message(
            f"§5§l⚔ ¡NOCHE DE BOSS! §r§dAbran la brújula → 'Ir a la noche de boss'. "
            f"Tienen §l{self.min_reunion} min§r§d.")
        for j in online:
            try:
                self.p.avisos().titulo(j, "§5§l⚔ NOCHE DE BOSS", "§dBrújula → Ir a la noche de boss", 10, 80, 20)
            except Exception:
                pass
        self._discord(f"⚔️ **¡Empezó la noche de boss en ProyectinesCraft!** "
                      f"Entren ya — {self.min_reunion} min para llegar a la arena. 🗡️")
        # Forzado (prueba del admin): reunión corta de 30 s. Normal (horario): la ventana completa.
        espera = 600 if forzado else self.min_reunion * 60 * 20
        self.p.server.scheduler.run_task(self.p, self._invocar, delay=espera)

    def ir_a_arena(self, jugador: Player) -> None:
        if self.estado is None or self.estado["fase"] not in ("reunion", "pelea"):
            jugador.send_message("§7No hay una noche de boss ahorita.")
            return
        hub = self.p._hub()
        if hub is None:
            jugador.send_message("§cNo disponible ahorita.")
            return
        # Si está en el spawn (kit), le devolvemos su inventario de survival para que pelee con su equipo
        if hub.inv.modo(jugador) == "spawn":
            if not hub.inv.entrar_survival(jugador):
                jugador.send_message("§cNo pude preparar tu inventario.")
                return
            hub.modo_aventura(jugador, False)
        x, y, z = self.spawn
        jugador.teleport(Location(self.p._overworld(), x + 0.5, y, z + 0.5))
        jugador.send_message("§5⚔ ¡A la arena! Prepárate para pelear.")

    def _invocar(self) -> None:
        if self.estado is None or self.estado["fase"] != "reunion":
            return
        en_arena = [j for j in self.p.server.online_players if self._en_arena(j)]
        if len(en_arena) < self.min_jug and not self.estado.get("forzado"):
            self.p.server.broadcast_message(
                f"§c⚔ No llegaron suficientes a la arena ({len(en_arena)}/{self.min_jug}). Se cancela.")
            self._fin()
            return
        self.estado["fase"] = "pelea"
        cx, cy, cz = self.centro
        self.p.server.dispatch_command(self.p.server.command_sender,
                                       f"summon {self.estado['boss']} {cx} {cy} {cz}")
        self.p.server.broadcast_message("§5§l⚔ ¡APARECIÓ EL BOSS! ¡A pelear, equipo!")
        self.p.server.scheduler.run_task(self.p, self._timeout, delay=self.min_limite * 60 * 20)

    def _en_arena(self, jugador: Player) -> bool:
        try:
            loc = jugador.location
            x0, y0, z0, x1, y1, z1 = self.region
            return (self.p.es_overworld(loc.dimension) and x0 <= loc.x <= x1
                    and y0 <= loc.y <= y1 and z0 <= loc.z <= z1)
        except Exception:
            return False

    # ---------- daño y muerte ----------

    @staticmethod
    def _jugador_de(src) -> Player | None:
        if src is None:
            return None
        for cand in (src.actor, src.damaging_actor):
            if isinstance(cand, Player):
                return cand
        return None

    @event_handler
    def al_danar(self, event: ActorDamageEvent):
        if self.estado is None or self.estado["fase"] != "pelea":
            return
        if self.p._como_id(event.actor.type) != self.estado["boss"]:
            return
        atacante = self._jugador_de(event.damage_source)
        if atacante is not None:
            d = self.estado["dano"]
            d[atacante.xuid] = d.get(atacante.xuid, 0.0) + float(event.damage)

    @event_handler
    def al_morir(self, event: ActorDeathEvent):
        if self.estado is None or self.estado["fase"] != "pelea":
            return
        if self.p._como_id(event.actor.type) == self.estado["boss"]:
            self._boss_muerto()

    def _boss_muerto(self) -> None:
        ev = self.estado["ev"]
        dano = self.estado["dano"]
        premio = int(ev.get("premio", 300))
        bono = int(ev.get("premio_mas_dano", 200))
        item = self.premio_item_sem.get(self.p.semana_actual())
        top = max(dano, key=dano.get) if dano else None
        eco = self.p._eco()
        conect = {j.xuid: j for j in self.p.server.online_players}

        self.p.server.broadcast_message("§6§l★ ¡BOSS DERROTADO! ¡Buen trabajo, equipo!")
        self._discord("🏆 **¡Boss derrotado en ProyectinesCraft!** El equipo lo logró. 🗡️")
        for xuid in dano:
            total = premio + (bono if xuid == top else 0)
            j = conect.get(xuid)
            try:
                if j is not None and eco is not None:
                    eco.pagar(j, total, "noche de boss")
                    if item:
                        try:
                            self.p._dar_item(j, {"id": item, "cantidad": 1})
                        except Exception as e:
                            self.p.logger.error(f"loot de boss no se dio a {xuid}: {e}")
                    extra = " §6(¡+bono por más daño!)" if xuid == top else ""
                    self.p.avisos().toast(j, "§6★ Loot de boss", f"§e+{total} Pines{extra}")
                elif eco is not None:
                    eco.banco.pagar(xuid, total, "noche de boss")   # offline: solo Pines
            except Exception as e:
                self.p.logger.error(f"premio de boss para {xuid} falló: {e}")
        self._fin()

    def _timeout(self) -> None:
        if self.estado is None or self.estado["fase"] != "pelea":
            return
        self.p.server.dispatch_command(self.p.server.command_sender,
                                       f"kill @e[type={self.estado['boss']}]")
        self.p.server.broadcast_message("§c⚔ El boss se fue... será para la próxima.")
        self._discord("💨 El boss escapó esta vez. ¡La próxima será!")
        self._fin()

    def _fin(self) -> None:
        # A quien quedó en la arena lo mandamos de regreso a su survival (casa/última posición)
        hub = self.p._hub()
        if hub is not None and self.estado is not None:
            for j in list(self.p.server.online_players):
                if self._en_arena(j):
                    try:
                        hub.ir_survival(j)
                    except Exception:
                        pass
        self.estado = None

    # ---------- Discord ----------

    def _discord(self, texto: str) -> None:
        if not self.webhook:
            return

        def enviar():
            try:
                data = json.dumps({"content": texto}).encode("utf-8")
                # User-Agent propio: Cloudflare (delante de Discord) rechaza el de Python con un 403 (1010)
                req = urllib.request.Request(self.webhook, data=data,
                                             headers={"Content-Type": "application/json",
                                                      "User-Agent": "ProyectinesCraft/1.0"})
                urllib.request.urlopen(req, timeout=10)
            except Exception as e:
                self.p.logger.warning(f"Discord no se pudo enviar: {e}")

        threading.Thread(target=enviar, daemon=True).start()   # no bloquear el tick del server
