"""ZeniHub: plugin principal. Junta la protección, el menú, los viajes y los comandos."""

import json
import math
import random
import tomllib
import traceback
from importlib import resources

from endstone import GameMode, Player
from endstone.command import Command, CommandSender
from endstone.form import ActionForm
from endstone.level import Dimension, Location
from endstone.plugin import Plugin

from .avisos import Avisos
from .borde import Borde
from .caja import Caja
from . import inventarios
from .inventarios import Inventarios
from .menu import Menu, es_kit
from .hogar import Hogar
from .intro import Intro
from .kit import KitInicial
from .muerte import Muerte, es_regreso
from .proteccion import Proteccion
from . import zonas

# Arriba de esto no hay suelo válido en el survival (el techo del mundo es 320)
ALTURA_VALIDA = 300


class ZeniHub(Plugin):
    prefix = "ZeniHub"
    api_version = "0.11"

    commands = {
        "menu": {"description": "Abre el menú de ProyectinesCraft", "usages": ["/menu"],
                 "permissions": ["zenicraft.command.menu"]},
        "spawn": {"description": "Regresa al spawn", "usages": ["/spawn"],
                  "permissions": ["zenicraft.command.spawn"]},
        "hubeditar": {"description": "Activa/desactiva editar el spawn (solo ops)", "usages": ["/hubeditar"],
                      "permissions": ["zenicraft.command.hubeditar"]},
        "ideas": {"description": "Ver las ideas del buzón (solo ops)", "usages": ["/ideas"],
                  "permissions": ["zenicraft.command.ideas"]},
    }
    permissions = {
        "zenicraft.command.menu": {"description": "Usar /menu", "default": True},
        "zenicraft.command.spawn": {"description": "Usar /spawn", "default": True},
        "zenicraft.command.hubeditar": {"description": "Editar el spawn protegido", "default": "op"},
        "zenicraft.command.ideas": {"description": "Leer el buzón de ideas", "default": "op"},
    }

    # ---------- ciclo de vida ----------

    def on_enable(self) -> None:
        # La config viene DENTRO de la wheel (vive en git), no en la carpeta del server
        self.ajustes = tomllib.loads(resources.files(__package__).joinpath("config.toml").read_text(encoding="utf-8"))
        # Los avisos en pantalla de TODOS los plugins (un canal para cada cosa, ver avisos.py)
        self.avisos = Avisos(self)
        h = self.ajustes["hub"]
        self.zona_hub = Caja.desde(h["min"], h["max"])
        self.zona_cercana = self.zona_hub.expandida(self.ajustes["caida"]["margen"])
        ps = self.ajustes["portal_survival"]
        self.portal_survival = Caja.desde(ps["min"], ps["max"])

        self.editores: set[str] = set()  # ops con /hubeditar activado
        self.viajando: set[str] = set()  # jugadores en pleno viaje: inmunes SOLO a la caída
        self.data_folder.mkdir(parents=True, exist_ok=True)
        self._archivo_pos = self.data_folder / "posiciones.json"
        self._archivo_ideas = self.data_folder / "ideas.jsonl"
        self.posiciones: dict = self._cargar_posiciones()

        # Inventario del spawn vs. del survival. El kit y la estrella de "volver" NO se guardan.
        self.inv = Inventarios(self, lambda item: es_kit(item) or es_regreso(item), es_kit)
        try:
            self.logger.info(f"Autoprueba de inventarios: {inventarios.autoprueba()}")
        except Exception:
            self.logger.error(f"Autoprueba de inventarios TRONÓ:\n{traceback.format_exc()}")
        self.menu = Menu(self)
        self.comandos_solo_ops = {c.lower() for c in self.ajustes["comandos"]["solo_ops"]}
        self.proteccion = Proteccion(self)
        self.register_events(self.proteccion)
        # Barrido de hostiles en el hub cada 5 s
        self.server.scheduler.run_task(self, self.proteccion.barrer_hostiles, delay=100, period=100)
        self.register_events(self.menu)
        self.hogar = Hogar(self)
        self.register_events(self.hogar)
        self.muerte = Muerte(self)  # volver a donde moriste
        self.register_events(self.muerte)
        self.intro = Intro(self)  # la animación + menú JUGAR al entrar (la arranca Menu._bienvenida)
        self.kit = KitInicial(self)  # con lo que llega cada quien al survival (lo da Inventarios)

        # La temporada viaja en la wheel (ver pyproject.toml): de ahí salen el borde y el menú de la intro
        self.temporada = tomllib.loads(resources.files(__package__).joinpath("temporada.toml")
                                       .read_text(encoding="utf-8"))
        # Borde del mundo: el tamaño sale de la temporada (crece con las semanas)
        semana = self.semana_actual()
        mundo, nether = self._borde_de_la_semana(semana)
        self.borde = Borde(self, mundo, nether, int(self.ajustes["borde"]["aviso"]))
        self.register_events(self.borde)
        self.logger.info(f"Borde del mundo (semana {semana}): ±{mundo}, Nether ±{nether}, End sin borde")
        s = self.ajustes["survival"]
        if mundo and s["rtp_max"] > mundo - 50:
            # El primer viaje al azar no puede caer fuera (o pegado al borde)
            self.logger.warning(f"rtp_max ({s['rtp_max']}) no cabe en el borde: uso {mundo - 50}")
            s["rtp_max"] = mundo - 50
            s["rtp_min"] = min(s["rtp_min"], s["rtp_max"])
        # El último suelo firme de cada quien (por nombre). Lo usan el borde (para regresarte)
        # y "volver a donde moriste" (si moriste en lava o al vacío).
        self.suelo_seguro: dict[str, Location] = {}
        self.server.scheduler.run_task(self, self._cada_segundo, delay=20, period=20)

        # Cada N segundos guardamos dónde está cada quien en el survival (20 ticks = 1 s)
        ticks = int(self.ajustes["survival"]["guardar_cada"]) * 20
        self.server.scheduler.run_task(self, self._guardar_posiciones_survival, delay=ticks, period=ticks)
        self.logger.info(f"Hub protegido: {self.zona_hub}")
        # Las zonas (hub + extras) se publican en un scoreboard para que el Orbital Arsenal parchado las respete.
        # Se hace 1 s después de arrancar, cuando el mundo ya está cargado.
        extras = [Caja.desde(z[:3], z[3:]) for z in self.ajustes["zonas_protegidas"]["extra"]]
        self.server.scheduler.run_task(self, lambda: zonas.publicar(self, [self.zona_hub, *extras]), delay=20)

    def on_disable(self) -> None:
        self._guardar_posiciones_survival()

    # ---------- temporada ----------

    def semana_actual(self) -> int:
        """La semana instalada (la escribe scripts/addons.py en data/survival/zc_semana_max)."""
        try:
            return int((self.data_folder.parent.parent / "zc_semana_max").read_text().strip())
        except (FileNotFoundError, ValueError, OSError):
            return 0

    def _borde_de_la_semana(self, semana: int) -> tuple[int | None, int | None]:
        """(borde del mundo, borde del Nether) de esa semana; la semana 0 usa el de la 1."""
        semanas = self.temporada["semana"]
        s = semanas[min(max(semana, 1), len(semanas)) - 1]
        if "borde" not in s:
            self.logger.warning("La temporada no declara `borde`: el mundo queda SIN borde")
        return s.get("borde"), s.get("borde_nether")

    def _cada_segundo(self) -> None:
        """El borde (capa 2) + anotar el último suelo firme de cada quien en el survival."""
        for j in self.server.online_players:
            if j.is_dead or self.borde.revisar(j):
                continue
            if (j.is_on_ground and not j.is_in_lava and j.name not in self.viajando
                    and self.inv.modo(j) == "survival" and not self.jugador_en_hub(j)):
                self.suelo_seguro[j.name] = j.location

    # ---------- dónde está cada cosa ----------

    @staticmethod
    def es_overworld(dimension) -> bool:
        return dimension is not None and dimension.type == Dimension.Type.OVERWORLD

    def overworld(self):
        return next(d for d in self.server.level.dimensions if self.es_overworld(d))

    def en_hub(self, dimension, x, y, z) -> bool:
        return self.es_overworld(dimension) and self.zona_hub.contiene(x, y, z)

    def jugador_en_hub(self, jugador: Player) -> bool:
        loc = jugador.location
        return self.en_hub(loc.dimension, loc.x, loc.y, loc.z)

    def ubicacion_spawn(self) -> Location:
        x, y, z = self.ajustes["hub"]["spawn"]
        return Location(self.overworld(), x, y, z, 0.0, float(self.ajustes["hub"]["spawn_yaw"]))

    # ---------- viajes ----------

    def ir_spawn(self, jugador: Player, guardar: bool = True) -> None:
        if guardar and self.inv.modo(jugador) != "spawn" and not self.jugador_en_hub(jugador):
            self._recordar(jugador)  # para que "Survival" lo regrese aquí
        # Guarda su inventario de survival y lo deja vacío. Si NO se pudo guardar, no lo movemos.
        if not self.inv.entrar_spawn(jugador):
            return
        jugador.teleport(self.ubicacion_spawn())
        self.menu.dar_kit(jugador)
        self.muerte.asegurar_item(jugador)  # si murió y no ha vuelto, la estrella viene con él
        self.modo_aventura(jugador, True)
        # Sin aviso de "Spawn": se ve que llegaste, y al cambiar el inventario Bedrock ya pinta el nombre
        # de la brújula justo donde va la barra (se encimaban)

    @staticmethod
    def modo_aventura(jugador: Player, en_spawn: bool) -> None:
        """En el spawn: aventura (no se puede romper ni poner NADA, ni con items de addons).
        En el survival: survival. A creativo/espectador (admins probando) no los tocamos."""
        if en_spawn and jugador.game_mode == GameMode.SURVIVAL:
            jugador.game_mode = GameMode.ADVENTURE
        elif not en_spawn and jugador.game_mode == GameMode.ADVENTURE:
            jugador.game_mode = GameMode.SURVIVAL

    def tras_reaparecer(self, jugador: Player) -> None:
        """Después de morir: si NO reapareció en su cama (o sea, cerca del spawn), a la plaza."""
        loc = jugador.location
        if self.es_overworld(loc.dimension) and self.zona_cercana.contiene_xz(loc.x, loc.z):
            # Bedrock "busca un lugar seguro" y te deja en el cielo: lo ponemos exacto en la plaza
            self.ir_spawn(jugador, guardar=False)
        # 2 s después (ya quieto, con el kit si quedó en el spawn): la estrella para volver.
        # Solo el nombre cruza al lambda: si se sale en esos 2 s, el Player guardado da SIGSEGV.
        nombre, xuid = jugador.name, jugador.xuid
        self.server.scheduler.run_task(
            self, lambda: (j := self.server.get_player(nombre)) is not None and self.muerte.al_reaparecer(j),
            delay=40)
        # 3 s después: ¿en cuál de tus camas quieres aparecer? (solo cruza el xuid, no el Player)
        self.server.scheduler.run_task(self, lambda: self.hogar.ofrecer(xuid), delay=60)

    def ir_survival(self, jugador: Player) -> None:
        # Quita el kit del spawn y le regresa su inventario de survival (verificado)
        if not self.inv.entrar_survival(jugador):
            jugador.send_message("§cNo pude preparar tu inventario de survival. Avísale al admin.")
            return
        self.modo_aventura(jugador, False)
        self.muerte.asegurar_item(jugador)
        # 1) ¿Tiene camas? → la más reciente (si no se puede, la siguiente).  2) ¿Ya jugó? → a donde
        #    se quedó.  3) Nuevo → al azar.
        # Si un viaje no se puede (p. ej. la cama quedó fuera del borde de esta semana), el siguiente:
        # el inventario YA es el de survival, no lo podemos dejar parado en el pozo.
        camas = self.hogar.de(jugador)
        guardada = self.posiciones.get(jugador.xuid)
        self.logger.info(f"Al survival: {jugador.name} (camas: {len(camas)}, "
                         f"posición guardada: {'sí' if guardada else 'no'})")
        for i, cama in enumerate(camas):
            if self._llevar_a(jugador, cama, f"§2En tu cama{' ' + str(i + 1) if len(camas) > 1 else ''}"):
                return
        if camas:
            jugador.send_message("§eNo te pude llevar a tu cama (¿quedó fuera del borde del mundo?).")
        if guardada and guardada["y"] < ALTURA_VALIDA:
            if self._llevar_a(jugador, guardada, "§2De vuelta a donde te quedaste"):
                return
        self._viaje_aleatorio(jugador, intentos=6)

    def ir_survival_con(self, jugador: Player, destino: Location, aviso: str) -> bool:
        """Del spawn al survival pero a un lugar exacto (p. ej. con tu pareja: plugin zenicraft-rol).
        Si el viaje se cancela, lo regresa al spawn (no se puede quedar en el pozo con lo del survival).
        Devuelve si llegó."""
        if not self.inv.entrar_survival(jugador):
            jugador.send_message("§cNo pude preparar tu inventario de survival. Avísale al admin.")
            return False
        self.modo_aventura(jugador, False)
        self.muerte.asegurar_item(jugador)
        self._inmune_a_caida(jugador, segundos=5)
        if not jugador.teleport(destino):
            self.logger.warning(f"No pude llevar a {jugador.name} al survival: viaje cancelado")
            self.ir_spawn(jugador, guardar=False)
            return False
        self._aviso_de_viaje(jugador, aviso)
        return True

    def _llevar_a(self, jugador: Player, pos: dict, aviso: str) -> bool:
        """Devuelve False si el viaje se canceló (el borde cancela los que te dejarían afuera)."""
        dim = next((d for d in self.server.level.dimensions if d.type.name == pos["dim"]), self.overworld())
        self._inmune_a_caida(jugador, segundos=5)  # por si quedó un poco en el aire (o la cama ya no está)
        if not jugador.teleport(Location(dim, pos["x"], pos["y"], pos["z"],
                                         pos.get("pitch", 0.0), pos.get("yaw", 0.0))):
            self.logger.warning(f"No pude llevar a {jugador.name} a {pos['dim']} "
                                f"({pos['x']:.0f}, {pos['y']:.0f}, {pos['z']:.0f}): viaje cancelado")
            return False
        self._aviso_de_viaje(jugador, aviso)
        return True

    def _aviso_de_viaje(self, jugador: Player, aviso: str) -> None:
        """A dónde llegaste, como SUBTÍTULO (centro, letra chica) y no sobre la barra: al viajar cambia
        el inventario y Bedrock pinta ahí el nombre del item que quedó en la mano (se encimaban)."""
        self.avisos.titulo(jugador, "", aviso, 5, 40, 10)

    def _inmune_a_caida(self, jugador: Player, segundos: float) -> None:
        """Mientras esté en `viajando`, Proteccion le cancela SOLO el daño por caída."""
        nombre = jugador.name  # el Player no cruza al lambda (si se sale en esos segundos: SIGSEGV)
        self.viajando.add(nombre)
        self.server.scheduler.run_task(self, lambda: self.viajando.discard(nombre), delay=int(segundos * 20))

    def _viaje_aleatorio(self, jugador: Player, intentos: int) -> None:
        """Primer viaje: un punto al azar en un anillo alrededor del centro.

        Truco: primero lo mandamos MUY alto sobre ese punto para que el server cargue el
        chunk (los chunks cargan alrededor de los jugadores), y luego leemos la altura del
        suelo y lo bajamos ahí.
        """
        s = self.ajustes["survival"]
        ang = random.uniform(0, 2 * math.pi)
        r = random.uniform(s["rtp_min"], s["rtp_max"])
        x, z = int(r * math.cos(ang)), int(r * math.sin(ang))
        mundo = self.overworld()
        nombre = jugador.name

        self.viajando.add(nombre)  # inmune a la caída hasta que aterrice (+ unos segundos)
        jugador.teleport(Location(mundo, x + 0.5, 300, z + 0.5))
        self.server.dispatch_command(self.server.command_sender, f'effect "{nombre}" slow_falling 30 0 true')
        self.avisos.titulo(jugador, "§2§lSurvival", "§7buscando un lugar seguro...", 5, 40, 10, ahora=True)

        # Contador propio de ESTE viaje. (Ojo: `def aterrizar(reintentos=[20])` sería un bug:
        # en Python ese valor por defecto se crea UNA vez y se comparte entre todas las llamadas.)
        reintentos = [20]

        def aterrizar():
            # El Player NO se guarda entre ticks: si se salió mientras cargaba el terreno, tocarlo
            # tumba el server (SIGSEGV). Y si en este rato hizo /spawn o murió, ya no aterriza.
            jugador = self.server.get_player(nombre)
            if jugador is None or jugador.is_dead or self.inv.modo(jugador) != "survival":
                self.viajando.discard(nombre)
                return
            try:
                y = mundo.get_highest_block_y_at(x, z)
                tipo = mundo.get_block_at(x, y, z).type
            except Exception:
                y, tipo = 999, ""
            # Si el chunk NO ha cargado, el server responde 319 (el techo) y ahí solo hay aire.
            # Lección aprendida a la mala: hay que validar lo que devuelve la API.
            cargado = -60 < y < ALTURA_VALIDA and tipo not in ("", "minecraft:air")
            if not cargado:
                if reintentos[0] > 0:
                    reintentos[0] -= 1
                    self.server.scheduler.run_task(self, aterrizar, delay=10)  # medio segundo más
                else:
                    self.logger.warning(f"RTP de {nombre}: el terreno en ({x},{z}) nunca cargó")
                    self.ir_spawn(jugador, guardar=False)
                    jugador.send_message("§cNo encontré terreno, intenta otra vez con la brújula.")
                    self._inmune_a_caida(jugador, segundos=3)
                return
            if ("water" in tipo or "lava" in tipo) and intentos > 0:
                self._viaje_aleatorio(jugador, intentos - 1)  # cayó en el mar: probamos otro punto
                return
            jugador.teleport(Location(mundo, x + 0.5, y + 1, z + 0.5))
            self.logger.info(f"RTP de {nombre}: ({x}, {y + 1}, {z}) sobre {tipo}")
            # Guardamos la posición del SUELO (no la de jugador.location, que puede ir atrasada)
            self.posiciones[jugador.xuid] = {"nombre": nombre, "dim": "OVERWORLD",
                                             "x": x + 0.5, "y": y + 1, "z": z + 0.5, "pitch": 0.0, "yaw": 0.0}

            def terminar():
                self.server.dispatch_command(self.server.command_sender, f'effect "{nombre}" slow_falling 0')
                self.viajando.discard(nombre)

            self.server.scheduler.run_task(self, terminar, delay=60)  # 3 s ya en el suelo

        self.server.scheduler.run_task(self, aterrizar, delay=30)

    # ---------- memoria de posiciones ----------

    def _recordar(self, jugador: Player) -> None:
        loc = jugador.location
        if loc.y >= ALTURA_VALIDA:
            return  # nunca guardar una posición en pleno vuelo
        self.posiciones[jugador.xuid] = {"nombre": jugador.name, "dim": loc.dimension.type.name,
                                         "x": loc.x, "y": loc.y, "z": loc.z, "pitch": loc.pitch, "yaw": loc.yaw}

    def _guardar_posiciones_survival(self) -> None:
        for j in self.server.online_players:
            if (self.inv.modo(j) == "survival" and not self.jugador_en_hub(j) and not j.is_dead
                    and j.name not in self.viajando):
                self._recordar(j)
        Inventarios._escribir_atomico(self._archivo_pos, json.dumps(self.posiciones, indent=2, ensure_ascii=False))

    def _cargar_posiciones(self) -> dict:
        try:
            datos = json.loads(self._archivo_pos.read_text(encoding="utf-8"))
            # Limpieza: descartamos posiciones imposibles (como las que guardó el bug del RTP)
            return {k: v for k, v in datos.items() if v.get("y", 999) < ALTURA_VALIDA}
        except (FileNotFoundError, ValueError):
            return {}

    # ---------- buzón ----------

    def guardar_idea(self, jugador: Player, texto: str) -> None:
        linea = {"fecha": self.menu.ahora_texto(), "jugador": jugador.name, "idea": texto}
        with self._archivo_ideas.open("a", encoding="utf-8") as f:
            f.write(json.dumps(linea, ensure_ascii=False) + "\n")
        self.logger.info(f"Idea nueva de {jugador.name}: {texto}")

    def leer_ideas(self, n: int = 15) -> list[dict]:
        try:
            lineas = self._archivo_ideas.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            return []
        return [json.loads(x) for x in lineas[-n:]]

    # ---------- comandos ----------

    def on_command(self, sender: CommandSender, command: Command, args: list[str]) -> bool:
        if not isinstance(sender, Player):
            sender.send_message("Este comando es para jugadores.")
            return True
        match command.name:
            case "menu":
                if self.menu.en_modo_spawn(sender):
                    self.menu.dar_kit(sender)
                    self.menu.abrir_menu(sender)
                else:
                    sender.send_message("§7Estás en el survival. Escribe §b/spawn§7 para ir al spawn y usar el menú.")
            case "spawn":
                self.ir_spawn(sender)
            case "hubeditar":
                if sender.name in self.editores:
                    self.editores.discard(sender.name)
                    if sender.game_mode == GameMode.CREATIVE and self.jugador_en_hub(sender):
                        sender.game_mode = GameMode.ADVENTURE
                    sender.send_message("§aSpawn protegido otra vez.")
                else:
                    self.editores.add(sender.name)
                    sender.game_mode = GameMode.CREATIVE  # en aventura no podría editar nada
                    sender.send_message("§ePuedes editar el spawn (creativo). Escribe /hubeditar al terminar.")
            case "ideas":
                ideas = self.leer_ideas()
                texto = "\n\n".join(f"§7{i['fecha']} §b{i['jugador']}§r\n{i['idea']}" for i in reversed(ideas))
                sender.send_form(ActionForm(title="§6Buzón de ideas", content=texto or "§7Todavía no hay ideas."))
        return True
