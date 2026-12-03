"""ZeniMinijuegos: minijuegos y lucky blocks.

- Minijuegos (motor.py + juegos/): brújula del spawn → Minijuegos. Parkour (solo, con récords),
  Sumo (2), TNT Run (2-8) y Lucky Block Wars (2-8), con fila, cuenta regresiva y práctica en solitario.
  Las arenas se construyen solas al prender, lejos y fuera del borde (config/minijuegos.toml).

- Lucky blocks (lucky.py): el bloque zenicraft:lucky_block (packs/zenicraft_bp). Al romperlo sale una
  "suerte" al azar de config/lucky.toml. Se consiguen en la tienda (economia.toml), crafteando (8
  lingotes de oro alrededor de un soltador), como premio de misiones (temporada.toml) y en la lluvia.
- Lluvia (lluvia.py): [[evento]] tipo "lluvia_lucky" de config/temporada.toml, o /lluvialucky (ops).

Comandos solo para ops (los amigos juegan en consola: a ellos les basta con romper el bloque):
  /lucky              probabilidades de esta semana + probar cualquier suerte donde estás parado
  /lluvialucky [n]    lluvia de lucky blocks AHORA para todos los conectados (n por cabeza)
  /minijuegos [reconstruir]   abrir el menú (desde el spawn) o volver a construir las arenas libres
"""

import tomllib
from importlib import resources
from zoneinfo import ZoneInfo

from endstone import Player
from endstone.command import Command, CommandSender
from endstone.plugin import Plugin

from . import lucky
from .lluvia import Lluvia
from .lucky import Lucky
from .motor import Motor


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


class ZeniMinijuegos(Plugin):
    prefix = "ZeniMinijuegos"
    api_version = "0.11"

    commands = {
        "lucky": {"description": "Lucky blocks: probabilidades y probar suertes (solo ops)",
                  "usages": ["/lucky"], "permissions": ["zenicraft.command.lucky"]},
        "lluvialucky": {"description": "Lluvia de lucky blocks para los conectados (solo ops)",
                        "usages": ["/lluvialucky [cantidad: int]"],
                        "permissions": ["zenicraft.command.lluvialucky"]},
        "minijuegos": {"description": "Menú de minijuegos / reconstruir las arenas (solo ops)",
                       "usages": ["/minijuegos [accion: string]"],
                       "permissions": ["zenicraft.command.minijuegos"]},
    }
    permissions = {
        "zenicraft.command.lucky": {"description": "Usar /lucky", "default": "op"},
        "zenicraft.command.lluvialucky": {"description": "Usar /lluvialucky", "default": "op"},
        "zenicraft.command.minijuegos": {"description": "Usar /minijuegos", "default": "op"},
    }

    # ---------- ciclo de vida ----------

    def on_enable(self) -> None:
        # Las suertes y la temporada vienen DENTRO de la wheel (viven en git)
        paquete = resources.files(__package__)
        datos = tomllib.loads(paquete.joinpath("lucky.toml").read_text(encoding="utf-8"))
        temporada = tomllib.loads(paquete.joinpath("temporada.toml").read_text(encoding="utf-8"))
        self.data_folder.mkdir(parents=True, exist_ok=True)

        errores = lucky.validar(datos.get("suerte", []))
        if errores:
            # Un lucky block a medias es peor que ninguno: que se vea en el log al arrancar
            self.logger.error("config/lucky.toml tiene errores, los lucky blocks NO hacen nada:\n  "
                              + "\n  ".join(errores))
            self.lucky = None
        else:
            self.lucky = Lucky(self, datos)
            self.register_events(self.lucky)
            self.logger.info(f"Lucky blocks listos: {len(self.lucky.suertes)} suertes, "
                             f"{len(self.lucky.disponibles())} abiertas en la semana {self.semana_actual()}")

        # Minijuegos: el motor construye las arenas solo (en cuanto carga la zona)
        cfg = tomllib.loads(paquete.joinpath("minijuegos.toml").read_text(encoding="utf-8"))
        self.motor = Motor(self, cfg, ZoneInfo(temporada["temporada"]["zona"]))
        self.register_events(self.motor)
        self.logger.info(f"Minijuegos: {', '.join(self.motor.juegos)} (zona en x={self.motor.zx}, "
                         f"z={self.motor.zz})")

        self.lluvia = Lluvia(self, temporada)
        self.server.scheduler.run_task(self, self.lluvia.tic, delay=200, period=200)  # cada 10 s
        horarios = [c for e in self.lluvia.eventos for c in e.get("cuando", [])]
        self.logger.info(f"Lluvia de lucky blocks: {', '.join(horarios) or 'sin horario (solo /lluvialucky)'}")

    # ---------- temporada ----------

    def semana_actual(self) -> int:
        """La semana instalada (la escribe scripts/addons.py en data/survival/zc_semana_max)."""
        try:
            return int((self.data_folder.parent.parent / "zc_semana_max").read_text().strip())
        except (FileNotFoundError, ValueError, OSError):
            return 0

    # ---------- los otros plugins (pueden no estar: get_plugin devuelve None) ----------

    def eco(self):
        return self.server.plugin_manager.get_plugin("zenicraft_economia")

    def hub(self):
        return self.server.plugin_manager.get_plugin("zenicraft_hub")

    def avisos(self):
        """Los avisos en pantalla (barra, títulos, toasts) los ordena el hub para que no se encimen."""
        return getattr(self.hub(), "avisos", None) or AvisosDirectos

    def abrir_minijuegos(self, jugador) -> None:
        """La llama el botón "Minijuegos" de la brújula del hub."""
        self.motor.abrir_menu(jugador)

    def en_minijuego(self, jugador) -> bool:
        """¿Está en un minijuego? (el borde del hub lo deja estar afuera; muerte.py no anota su muerte)"""
        return jugador.xuid in self.motor.en_juego

    def tabla_lucky(self, jugador) -> str:
        return self.motor.tabla_lucky(jugador)

    def avisar_discord(self, texto: str) -> None:
        """El webhook de Discord lo tiene el plugin de temporada (data/.../zenicraft_temporada/)."""
        temp = self.server.plugin_manager.get_plugin("zenicraft_temporada")
        if temp is not None and hasattr(temp, "avisar_discord"):
            temp.avisar_discord(texto)

    # ---------- comandos (solo ops) ----------

    def on_command(self, sender: CommandSender, command: Command, args: list[str]) -> bool:
        match command.name:
            case "lucky":
                if not isinstance(sender, Player):
                    sender.send_message("Este comando es para jugadores.")
                elif self.lucky is None:
                    sender.send_message("§cconfig/lucky.toml tiene errores: mira el log (scripts/zeni.sh logs).")
                else:
                    self.lucky.abrir_admin(sender)
            case "lluvialucky":
                try:
                    n = max(1, min(int(args[0]) if args else 2, 16))
                except ValueError:
                    n = 2
                cuantos = self.lluvia.llover(n)
                sender.send_message(f"§eLlovieron {n} lucky blocks a {cuantos} jugador(es).")
            case "minijuegos":
                if args and args[0].lower() == "reconstruir":
                    self.motor.construir_arenas(list(self.motor.juegos.values()))
                    sender.send_message("§eReconstruyendo las arenas libres (mira el log).")
                elif isinstance(sender, Player):
                    self.motor.abrir_menu(sender)
        return True
