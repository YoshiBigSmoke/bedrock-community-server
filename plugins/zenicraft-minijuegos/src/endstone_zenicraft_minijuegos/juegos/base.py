"""Lo que tienen en común todos los minijuegos.

- `Partida`: quiénes juegan, quiénes siguen vivos y en qué FASE va. Es una máquina de estados:
      cuenta (3 s congelados en la arena) → jugando → fin
  (La fila y la cuenta regresiva en el spawn las lleva el motor, antes de que exista la partida.)
- `Juego`: la arena (los comandos que la construyen) y las reglas. Cada juego (parkour.py, sumo.py,
  tntrun.py, guerra.py) HEREDA de Juego y solo cambia lo que necesita: eso es la herencia.

REGLA DE ORO (el crash del 28-oct): aquí NUNCA se guarda un objeto Player ni Actor entre ticks.
La partida guarda solo el `xuid` (y el nombre) de cada quien, y en cada tick se pide el jugador
FRESCO con `motor.jugador(xuid)` (None si ya no está). Consultar un objeto guardado que ya no
existe (p. ej. `is_valid` de un husk que no se creó) tumba el server con SIGSEGV, no da error.
"""

import math
import time

from endstone import GameMode

# Hacia dónde mira el jugador (yaw de Bedrock) según la dirección (dx, dz)
YAW = {(1, 0): -90.0, (0, 1): 0.0, (-1, 0): 90.0, (0, -1): 180.0}


def yaw_hacia(desde_x: float, desde_z: float, a_x: float, a_z: float) -> float:
    """El yaw para mirar de un punto a otro. En Bedrock, yaw 0 = sur (+z) y 90 = oeste (-x)."""
    return math.degrees(math.atan2(-(a_x - desde_x), a_z - desde_z))


class Partida:
    def __init__(self, juego, jugadores: list, practica: bool):
        self.juego = juego
        self.xuids = [j.xuid for j in jugadores]        # todos los que empezaron (para los mensajes)
        self.nombres = {j.xuid: j.name for j in jugadores}
        self.vivos = list(self.xuids)                   # xuids de los que siguen en juego
        self.practica = practica                        # una sola persona, sin premios
        self.fase = "cuenta"
        self.fin_cuenta = time.monotonic() + 3
        self.inicio: float | None = None                # cuándo empezó a jugarse
        self.kills: dict[str, int] = {}
        self.datos: dict = {}                           # lo que cada juego necesite guardar

    def nombre(self, xuid: str) -> str:
        return self.nombres.get(xuid, "?")

    def vivo(self, xuid: str) -> bool:
        return xuid in self.vivos

    def quitar(self, xuid: str) -> bool:
        if xuid not in self.vivos:
            return False
        self.vivos.remove(xuid)
        return True

    def segundos(self) -> float:
        return 0.0 if self.inicio is None else time.monotonic() - self.inicio


class Juego:
    id = ""
    solo = False                  # True = sin fila ni partida: cada quien a su ritmo (parkour)
    modo = GameMode.ADVENTURE     # aventura = no se rompe ni se pone nada
    pvp_real = False              # True = el daño cuenta y hay "muerte falsa" (Lucky Block Wars)
    tabla_lucky = "survival"      # qué tabla de lucky.toml usan los lucky blocks de su arena
    icono = "textures/items/diamond_sword"

    def __init__(self, motor, cfg: dict):
        self.m = motor
        self.cfg = cfg
        self.nombre = cfg["nombre"]
        self.descripcion = cfg.get("descripcion", "")
        self.min = int(cfg.get("min", 1))
        self.max = int(cfg.get("max", 1))
        self.premio = int(cfg.get("premio", 0))
        self.lista = False  # ¿la arena está construida y libre?

    # ---------- la arena ----------

    def construir(self) -> list[str]:
        """Los comandos que dejan la arena como nueva (se corren al prender y después de cada partida)."""
        return []

    def bloque_prueba(self) -> tuple[int, int, int, str]:
        """Un bloque que debe existir si la arena se construyó bien: (x, y, z, tipo)."""
        raise NotImplementedError

    def y_caida(self) -> float:
        """Más abajo de esto, te caíste."""
        return self.m.y - 10

    # ---------- la partida ----------

    def preparar(self, partida: Partida) -> None:
        """Llevar a cada quien a su lugar y darle sus cosas (ya están congelados)."""

    def empezar(self, partida: Partida) -> None:
        """Al terminar la cuenta de 3 s."""

    def tic(self, partida: Partida) -> None:
        """Cada 2 ticks (0.1 s) mientras se juega. Lo normal: el que se cae, queda eliminado."""
        for j in self.m.vivos(partida):
            if j.location.y < self.y_caida():
                self.m.eliminar(partida, j, "se cayó")

    def segundo(self, partida: Partida) -> None:
        """Cada segundo mientras se juega (tiempos límite)."""

    def revisar_fin(self, partida: Partida) -> None:
        """¿Ya se acabó? Normal: gana el último vivo. En práctica: cuando ya no queda nadie."""
        if partida.fase == "fin":
            return
        if partida.practica:
            if not partida.vivos:
                self.m.terminar(partida, [], f"§7Aguantaste §e{int(partida.segundos())} s§7.")
        elif len(partida.vivos) <= 1:
            self.m.terminar(partida, list(partida.vivos))

    def al_salir(self, partida: Partida | None, xuid: str) -> None:
        """Alguien se fue (eliminado, se salió o se desconectó)."""

    def al_terminar(self, partida: Partida) -> None:
        """Limpieza propia del juego (p. ej. el rival de práctica del sumo)."""
