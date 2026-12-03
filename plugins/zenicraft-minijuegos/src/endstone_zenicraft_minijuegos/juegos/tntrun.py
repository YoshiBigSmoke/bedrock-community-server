"""TNT Run: 3 pisos de TNT; el bloque que pisas desaparece 0.4 s después. Gana el último que quede.

Cómo se hace: cada 0.1 s miramos qué bloques tiene abajo cada jugador que está parado en el suelo
(hasta 4: si estás en la orilla de dos bloques, pisas los dos) y los anotamos con el "tic" en que
deben desaparecer. Es una COLA DE PENDIENTES con tiempo: lo mismo que usa cualquier juego para que
algo pase "dentro de un rato" sin congelar nada.
La TNT no explota: solo se cambia por aire. La arena tiene paredes invisibles (barreras).
"""

import math
import random

from ..arenas import limpiar_entidades, rellenar
from .base import Juego

PISOS = (12, 6, 0)   # alturas de los pisos sobre la `y` de la zona (el de arriba primero)
RETRASO = 4          # tics del motor (de 0.1 s) antes de que desaparezca lo que pisaste


class TntRun(Juego):
    id = "tntrun"
    icono = "textures/blocks/tnt_side"

    def __init__(self, motor, cfg: dict):
        super().__init__(motor, cfg)
        lado = int(cfg.get("lado", 25))
        self.x0, self.z0 = motor.zx + 10, motor.zz + 100
        self.x1, self.z1 = self.x0 + lado - 1, self.z0 + lado - 1
        self.pisos = [motor.y + d for d in PISOS]

    # ---------- la arena ----------

    def construir(self) -> list[str]:
        y = self.m.y
        caja = (self.x0 - 3, y - 20, self.z0 - 3, self.x1 + 3, y + 20, self.z1 + 3)
        cmds = [limpiar_entidades(*caja)] + rellenar(*caja, "air")
        # Paredes invisibles alrededor (un bloque afuera de los pisos)
        abajo, arriba = y - 2, self.pisos[0] + 4
        for x0, z0, x1, z1 in ((self.x0 - 1, self.z0 - 1, self.x1 + 1, self.z0 - 1),
                               (self.x0 - 1, self.z1 + 1, self.x1 + 1, self.z1 + 1),
                               (self.x0 - 1, self.z0 - 1, self.x0 - 1, self.z1 + 1),
                               (self.x1 + 1, self.z0 - 1, self.x1 + 1, self.z1 + 1)):
            cmds += rellenar(x0, abajo, z0, x1, arriba, z1, "barrier")
        for py in self.pisos:
            cmds += rellenar(self.x0, py, self.z0, self.x1, py, self.z1, "tnt")
        return cmds

    def bloque_prueba(self):
        return self.x0, self.pisos[0], self.z0, "minecraft:tnt"

    def y_caida(self) -> float:
        return self.m.y - 3

    # ---------- la partida ----------

    def preparar(self, partida) -> None:
        partida.datos = {"pendientes": {}, "tic": 0}
        # Lugares al azar en el piso de arriba, separados (de 4 en 4) y lejos de la orilla
        lugares = [(x, z) for x in range(self.x0 + 3, self.x1 - 2, 4) for z in range(self.z0 + 3, self.z1 - 2, 4)]
        random.shuffle(lugares)
        for j, (x, z) in zip(self.m.vivos(partida), lugares):
            if not self.m.teletransportar(j, x + 0.5, self.pisos[0] + 1, z + 0.5, 0.0):
                self.m.salir(j)
        for j in self.m.vivos(partida):
            # sobre la barra, no en el chat
            self.m.p.avisos().barra(j, "§c¡El piso se cae donde pisas! §7No te detengas", "juego", segundos=4)

    def tic(self, partida) -> None:
        d = partida.datos
        d["tic"] += 1
        caidos = []
        for j in self.m.vivos(partida):
            loc = j.location
            if loc.y < self.y_caida():
                caidos.append(j)
            elif j.is_on_ground:
                by = math.floor(loc.y + 0.01) - 1
                for bx in {math.floor(loc.x - 0.3), math.floor(loc.x + 0.3)}:
                    for bz in {math.floor(loc.z - 0.3), math.floor(loc.z + 0.3)}:
                        d["pendientes"].setdefault((bx, by, bz), d["tic"] + RETRASO)
        listos = [p for p, t in d["pendientes"].items() if t <= d["tic"]]
        if listos:
            mundo = self.m.overworld()
            for p in listos:
                del d["pendientes"][p]
                bloque = mundo.get_block_at(*p)
                if bloque.type == "minecraft:tnt":
                    bloque.set_type("minecraft:air")
        for j in caidos:
            self.m.eliminar(partida, j, "se cayó")
