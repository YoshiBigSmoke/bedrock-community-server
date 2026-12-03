"""Construir arenas con comandos vanilla (/fill, /setblock), como la arena de bosses.

- `rellenar()`: un /fill acepta máximo 32768 bloques. Una caja más grande se parte a la mitad (por su
  lado más largo) hasta que cada pedazo cabe: es una función RECURSIVA (se llama a sí misma).
- `Constructor`: manda los comandos de a poquito (40 por tick) en vez de todos de golpe, para no
  congelar el server. Al final de cada tanda puede correr una función (p. ej. "arena lista").
"""

from collections import deque

MAX_FILL = 32768
POR_TICK = 40


def rellenar(x0: int, y0: int, z0: int, x1: int, y1: int, z1: int, bloque: str, modo: str = "") -> list[str]:
    """Comandos /fill para llenar la caja (esquinas incluidas) con `bloque`, partida si hace falta."""
    x0, x1 = sorted((x0, x1))
    y0, y1 = sorted((y0, y1))
    z0, z1 = sorted((z0, z1))
    lados = (x1 - x0 + 1, y1 - y0 + 1, z1 - z0 + 1)
    if lados[0] * lados[1] * lados[2] <= MAX_FILL:
        return [f"fill {x0} {y0} {z0} {x1} {y1} {z1} {bloque} {modo}".rstrip()]
    # Partimos por el lado más largo
    eje = lados.index(max(lados))
    a, b = [(x0, x1), (y0, y1), (z0, z1)][eje]
    mitad = (a + b) // 2
    caja1, caja2 = [x0, y0, z0, x1, y1, z1], [x0, y0, z0, x1, y1, z1]
    caja1[eje + 3] = mitad
    caja2[eje] = mitad + 1
    return rellenar(*caja1, bloque, modo) + rellenar(*caja2, bloque, modo)


def limpiar_entidades(x0: int, y0: int, z0: int, x1: int, y1: int, z1: int) -> str:
    """Mata todo lo que no sea jugador dentro de la caja (items tirados, mobs de los lucky blocks)."""
    return f"kill @e[type=!player,x={x0},y={y0},z={z0},dx={x1 - x0},dy={y1 - y0},dz={z1 - z0}]"


class Constructor:
    def __init__(self, plugin):
        self.p = plugin
        self.cola: deque = deque()
        plugin.server.scheduler.run_task(plugin, self._tic, delay=1, period=1)

    def encolar(self, comandos: list[str], al_terminar=None) -> None:
        self.cola.extend(comandos)
        if al_terminar is not None:
            self.cola.append(al_terminar)  # una función en la cola = "llegamos aquí"

    def _tic(self) -> None:
        for _ in range(POR_TICK):
            if not self.cola:
                return
            cosa = self.cola.popleft()
            try:
                if callable(cosa):
                    cosa()
                else:
                    self.p.server.dispatch_command(self.p.server.command_sender, cosa)
            except Exception as e:
                self.p.logger.error(f"Constructor: falló {cosa!r}: {e}")
