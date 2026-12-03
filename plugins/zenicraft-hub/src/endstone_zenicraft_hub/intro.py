"""La intro al entrar al server: la cámara vuela alrededor de la isla, sale PROYECTINES CRAFT
y un menú con JUGAR. JUGAR (o cerrar el menú) termina la animación y te deja en la plaza del
spawn; al survival se entra, como siempre, saltando al pozo de la pagoda.

Todo se hace con comandos vanilla de Bedrock (Endstone no trae API de cámara):
  camera <jugador> fade time <entrar> <quedarse> <salir> color <r g b>   pantalla negra suave
  camera <jugador> set minecraft:free ease <segundos> <curva> pos <x y z> facing <x y z>
                                            la cámara se separa del jugador y vuela a ese punto
  camera <jugador> clear                    la cámara regresa al jugador
  hud <jugador> hide <parte> / reset        esconder y regresar partes de la pantalla
  inputpermission set <jugador> movement disabled|enabled    que no se mueva mientras
Los puntos de la cámara están en config.toml [intro]: se ajustan sin tocar código.

Ojo: el cel solo carga el mundo cerca de TU PERSONAJE. Por eso, antes de la intro, el plugin
manda a todos al spawn (guardando dónde estaban, igual que /spawn).
"""

from endstone import Player
from endstone.form import ActionForm, Button

from .guia import MESES

# Lo que escondemos durante la intro. NO los controles táctiles: si algo fallara y se quedaran
# escondidos, en el cel no te podrías mover.
PARTES_HUD = ["hotbar", "health", "hunger", "armor", "crosshair", "paperdoll", "status_effects",
              "progress_bar", "item_text", "air_bubbles"]


class Intro:
    def __init__(self, plugin):
        self.plugin = plugin
        c = plugin.ajustes["intro"]
        self.activa = bool(c.get("activa", True))  # false = la bienvenida de antes, sin animación
        self.mira = " ".join(str(v) for v in c["mira"])
        self.inicio = " ".join(str(v) for v in c["inicio"])
        self.puntos = [" ".join(str(v) for v in p) for p in c["puntos"]]
        self.primer_vuelo = float(c["primer_vuelo"])
        self.tramo = float(c["segundos_por_tramo"])
        # Cada intro tiene un número. Las tareas programadas revisan que su número siga vigente:
        # así, si alguien sale y vuelve a entrar, la órbita vieja se detiene sola.
        self._turno: dict[str, int] = {}
        self._contador = 0

    def _cmd(self, texto: str) -> None:
        self.plugin.server.dispatch_command(self.plugin.server.command_sender, texto)

    def _luego(self, ticks: int, funcion) -> None:
        self.plugin.server.scheduler.run_task(self.plugin, funcion, delay=ticks)

    def _vigente(self, jugador: Player, turno: int) -> bool:
        return jugador.is_valid and self._turno.get(jugador.name) == turno

    # ---------- empezar ----------

    def empezar(self, jugador: Player) -> None:
        self._contador += 1
        turno = self._contador
        self._turno[jugador.name] = turno
        self.plugin.logger.info(f"Intro #{turno} de {jugador.name}: empieza")
        q = f'"{jugador.name}"'
        self._cmd(f"inputpermission set {q} movement disabled")
        for parte in PARTES_HUD:
            self._cmd(f"hud {q} hide {parte}")
        # Negro de golpe, 1 s negro y se aclara en 1.5 s: tapa el salto de la cámara
        self._cmd(f"camera {q} fade time 0 1 1.5 color 0 0 0")
        self._cmd(f"camera {q} set minecraft:free pos {self.inicio} facing {self.mira}")
        # Primer vuelo: de lejos al primer punto de la órbita, con una curva suave (empieza y acaba lento)
        self._cmd(f"camera {q} set minecraft:free ease {self.primer_vuelo} in_out_sine "
                  f"pos {self.puntos[0]} facing {self.mira}")
        self._luego(30, lambda: self._titulo(jugador, turno))
        fin_vuelo = int(self.primer_vuelo * 20)
        self._luego(fin_vuelo, lambda: self._orbitar(jugador, turno, 1))
        self._luego(fin_vuelo, lambda: self._menu(jugador, turno))

    def _titulo(self, jugador: Player, turno: int) -> None:
        if not self._vigente(jugador, turno):
            return
        self.plugin.avisos.titulo(jugador, "§d§lPROYECTINES", "§6§lC  R  A  F  T", 20, 80, 20)
        # El último 1 = volumen mínimo: se oye completo aunque la cámara esté lejos del personaje
        loc = jugador.location
        self._cmd(f'playsound beacon.activate "{jugador.name}" {loc.x:.1f} {loc.y:.1f} {loc.z:.1f} 1 1 1')

    def _orbitar(self, jugador: Player, turno: int, i: int) -> None:
        """Un tramo de la órbita; al terminar programa el siguiente. Gira hasta que elija."""
        if not self._vigente(jugador, turno):
            return
        punto = self.puntos[i % len(self.puntos)]
        # `linear` = velocidad pareja: tramo tras tramo se ve como un giro continuo
        self._cmd(f'camera "{jugador.name}" set minecraft:free ease {self.tramo} linear '
                  f'pos {punto} facing {self.mira}')
        self._luego(int(self.tramo * 20), lambda: self._orbitar(jugador, turno, i + 1))

    # ---------- el menú ----------

    def _menu(self, jugador: Player, turno: int) -> None:
        if not self._vigente(jugador, turno):
            return
        p = self.plugin
        p.logger.info(f"Intro #{turno} de {jugador.name}: menú JUGAR")
        semana = p.semana_actual()
        semanas = p.temporada["semana"]
        if 1 <= semana <= len(semanas):
            s = semanas[semana - 1]
            texto = f"{s.get('color', '§a')}§l{p.temporada['temporada']['nombre']} · semana {semana}: " \
                    f"{s['nombre']}§r\n§7{s['anuncio']}"
        else:
            inicio = p.temporada["temporada"]["inicio"]
            texto = (f"§6§l{p.temporada['temporada']['nombre']}§r §7empieza el lunes "
                     f"{inicio.day} de {MESES[inicio.month - 1]}")
        conectados = len(p.server.online_players)
        texto += f"\n\n§7Conectados ahorita: §f{conectados}"
        texto += "\n§7Para ir al survival: salta al §2pozo§7 de la pagoda."

        jugador.send_form(ActionForm(
            title="§d§lProyectinesCraft",
            content=texto,
            buttons=[Button("§a§lJUGAR", icon="textures/blocks/grass_side_carried",
                            on_click=lambda j: self._jugar(j, turno))],
            on_close=lambda j: self._jugar(j, turno),  # la X (o el botón de atrás en consola): lo mismo
        ))

    def _jugar(self, jugador: Player, turno: int) -> None:
        """Termina la animación y lo deja en la plaza (ya está ahí: la cámara regresa a él)."""
        if not self._vigente(jugador, turno):
            return
        self._terminar(jugador)
        nombre = jugador.name  # entre ticks, el nombre (nunca el objeto Player: ver README.md, Lessons learned)
        self._luego(20, lambda: self._pista(nombre))

    def _pista(self, nombre: str) -> None:
        jugador = self.plugin.server.get_player(nombre)
        if jugador is not None:
            self.plugin.avisos.barra(
                jugador, "§7Salta al §2pozo§7 para ir al survival · toca la §bbrújula§7 para el menú")

    # ---------- terminar ----------

    def _terminar(self, jugador: Player) -> None:
        self._turno.pop(jugador.name, None)  # detiene la órbita
        self._cmd(f'camera "{jugador.name}" fade time 0.4 0.4 0.6 color 0 0 0')
        self._luego(8, lambda: jugador.is_valid and self.restaurar(jugador))

    def restaurar(self, jugador: Player) -> None:
        """Cámara, pantalla y movimiento normales. También se llama al ENTRAR, por si alguien se
        salió a media intro (el movimiento bloqueado se queda guardado en su jugador)."""
        q = f'"{jugador.name}"'
        self._cmd(f"camera {q} clear")
        self._cmd(f"hud {q} reset")
        self._cmd(f"inputpermission set {q} movement enabled")
