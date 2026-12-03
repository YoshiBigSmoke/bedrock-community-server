"""ZeniEconomia: los Pines de ProyectinesCraft.

Paso 1 (esto): cuenta de cada quien, saldo inicial, bono diario y el marcador lateral con el saldo.
Paso 2 (después): la tienda (comprar/vender) desde la brújula.

Casi sin comandos a propósito: los amigos juegan en consola y escribir es un dolor. El saldo se ve
solo (marcador a la derecha) y la tienda se abrirá desde el menú de la brújula. El único comando
es de admin (/darpines), para la PC.

Otros plugins (misiones, bosses, tienda) usan pagar()/cobrar()/saldo() de aquí: así todo el dinero
pasa por el mismo lugar y el marcador se actualiza solo.
"""

import tomllib
from datetime import datetime
from importlib import resources
from zoneinfo import ZoneInfo

from endstone import Player
from endstone.command import Command, CommandSender
from endstone.event import PlayerJoinEvent, PlayerQuitEvent, event_handler
from endstone.plugin import Plugin

from .banco import Banco
from .tablero import Tablero
from .tienda import Tienda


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


class ZeniEconomia(Plugin):
    prefix = "ZeniEconomia"
    api_version = "0.11"

    commands = {
        "darpines": {
            "description": "Dar (o quitar, con número negativo) Pines a un jugador. Solo admins.",
            "usages": ["/darpines <jugador: str> <cantidad: int>"],
            "permissions": ["zenicraft.economia.admin"],
        },
    }
    permissions = {
        "zenicraft.economia.admin": {"description": "Administrar Pines", "default": "op"},
    }

    # ---------- ciclo de vida ----------

    def on_enable(self) -> None:
        self.ajustes = tomllib.loads(
            resources.files(__package__).joinpath("economia.toml").read_text(encoding="utf-8"))
        eco = self.ajustes["economia"]
        self.saldo_inicial = int(eco["saldo_inicial"])
        self.bono_diario = int(eco["bono_diario"])
        self.zona = ZoneInfo(eco["zona"])

        self.data_folder.mkdir(parents=True, exist_ok=True)
        self.banco = Banco(self.data_folder / "economia.db")
        self.tablero = Tablero(self)
        self.tienda = Tienda(self)
        self.register_events(self)

        # El marcador se crea con comandos vanilla, ya arrancado el server (delay 1 s). Después,
        # por si recargamos con gente conectada, les ponemos su cuenta y saldo en el ranking.
        def arrancar_marcador():
            self.tablero.iniciar()
            for j in self.server.online_players:
                self._preparar(j)
        self.server.scheduler.run_task(self, arrancar_marcador, delay=20)
        self.logger.info(f"Economía lista: {eco['moneda']} (inicial {self.saldo_inicial}, bono {self.bono_diario})")

    def on_disable(self) -> None:
        if hasattr(self, "banco"):
            self.banco.cerrar()

    # ---------- entrada / salida ----------

    @event_handler
    def al_entrar(self, event: PlayerJoinEvent):
        # OJO (esto crasheaba el server): ni el `event` ni el `Player` cruzan al lambda. Si se
        # desconecta en ese segundo, el objeto apunta a memoria liberada y hasta `is_valid` da SIGSEGV
        # (crash del 28-oct). Solo cruza el xuid y el jugador se pide fresco.
        xuid = event.player.xuid
        # Esperamos 1 s: justo al entrar, el jugador aún no está del todo listo
        self.server.scheduler.run_task(self, lambda: self._preparar(xuid), delay=20)

    @event_handler
    def al_salir(self, event: PlayerQuitEvent):
        self.tablero.quitar(event.player)

    def _preparar(self, xuid: str) -> None:
        jugador = next((j for j in self.server.online_players if j.xuid == xuid), None)
        if jugador is None:
            return  # se desconectó en este 1 s
        try:
            saldo, nueva = self.banco.asegurar_cuenta(jugador.xuid, jugador.name, self.saldo_inicial)
            aviso = None   # (título, texto) del toast
            simbolo = self.ajustes["economia"]["simbolo"]
            if nueva:
                aviso = (f"§6{simbolo} ¡Bienvenido!", f"§7Empiezas con §e{saldo} Pines")
            else:
                hoy = datetime.now(self.zona).strftime("%Y-%m-%d")
                bono = self.banco.dar_bono_si_toca(jugador.xuid, hoy, self.bono_diario)
                if bono:
                    saldo = self.banco.saldo(jugador.xuid)
                    aviso = (f"§6{simbolo} Bono diario", f"§a+{bono} Pines §7· tienes §e{saldo}")
        except Exception as e:
            # Nunca dejar que un error aquí rompa en silencio la creación de cuentas (lección del is_online)
            self.logger.error(f"Error preparando la economía de {jugador.name}: {e}")
            return
        # La cuenta se crea YA (otros plugins la usan desde el primer segundo), pero el aviso y el saldo
        # se muestran cuando se va el título de bienvenida del hub (~5.5 s): si salen junto con él, todo
        # se encima en la pantalla del cel. Solo el xuid cruza al lambda (nunca el objeto Player).
        xuid = jugador.xuid
        self.server.scheduler.run_task(self, lambda: self._mostrar_al_entrar(xuid, aviso), delay=110)

    def _mostrar_al_entrar(self, xuid: str, aviso: tuple[str, str] | None) -> None:
        jugador = next((j for j in self.server.online_players if j.xuid == xuid), None)
        if jugador is None:
            return  # se salió mientras tanto
        try:
            if aviso:
                self.avisos().toast(jugador, *aviso)
            self.tablero.mostrar(jugador, int(self.banco.saldo(xuid)))
        except Exception as e:
            self.logger.warning(f"no pude mostrar el saldo al entrar de {jugador.name}: {e}")

    def avisos(self):
        """Los avisos en pantalla (barra, títulos, toasts) los ordena el hub para que no se encimen."""
        hub = self.server.plugin_manager.get_plugin("zenicraft_hub")
        return getattr(hub, "avisos", None) or AvisosDirectos

    # ---------- API para otros plugins (y la tienda del paso 2) ----------

    def abrir_tienda(self, jugador: Player) -> None:
        """La llama la brújula del hub (y cualquier otro plugin que quiera abrir la tienda)."""
        self.tienda.abrir(jugador)

    def semana_actual(self) -> int:
        """La semana de la temporada que está instalada. La escribe scripts/addons.py en
        data/survival/zc_semana_max; la tienda la usa para no mostrar items de addons aún cerrados."""
        try:
            return int((self.data_folder.parent.parent / "zc_semana_max").read_text().strip())
        except (FileNotFoundError, ValueError, OSError):
            return 0

    def saldo(self, jugador: Player) -> int:
        return self.banco.saldo(jugador.xuid)

    def pagar(self, jugador: Player, monto: int, motivo: str) -> int:
        """Le abona Pines y le refresca el marcador. Devuelve el saldo nuevo."""
        nuevo = self.banco.pagar(jugador.xuid, monto, motivo)
        self.tablero.mostrar(jugador, nuevo)
        return nuevo

    def cobrar(self, jugador: Player, monto: int, motivo: str) -> bool:
        """Intenta descontar Pines. Si alcanza, descuenta, refresca el marcador y devuelve True."""
        if not self.banco.cobrar(jugador.xuid, monto, motivo):
            return False
        self.tablero.mostrar(jugador, self.banco.saldo(jugador.xuid))
        return True

    # ---------- comando de admin ----------

    def on_command(self, sender: CommandSender, command: Command, args: list[str]) -> bool:
        if command.name != "darpines":
            return False
        if len(args) != 2:
            sender.send_message("§cUso: /darpines <jugador> <cantidad>  (cantidad negativa para quitar)")
            return True
        nombre, texto = args[0], args[1]
        try:
            cantidad = int(texto)
        except ValueError:
            sender.send_message(f"§c'{texto}' no es un número.")
            return True
        if cantidad == 0:
            sender.send_message("§cLa cantidad no puede ser 0.")
            return True

        destino = self.server.get_player(nombre)                 # ¿está conectado?
        xuid = destino.xuid if destino else self.banco.xuid_por_nombre(nombre)
        if xuid is None:
            sender.send_message(f"§cNo encuentro a '{nombre}' (¿nunca ha entrado?).")
            return True

        nuevo = self.banco.ajustar(xuid, cantidad, f"admin: {sender.name}")
        if nuevo is None:
            sender.send_message(f"§c{nombre} no tiene suficientes Pines para quitarle {-cantidad}.")
            return True
        if destino:
            self.tablero.mostrar(destino, nuevo)
            signo = f"§a+{cantidad}" if cantidad > 0 else f"§c{cantidad}"
            destino.send_message(f"§6{signo}§6 Pines (admin). Tienes §e{nuevo}§6.")
        sender.send_message(f"§aListo: {nombre} ahora tiene §e{nuevo}§a Pines.")
        return True
