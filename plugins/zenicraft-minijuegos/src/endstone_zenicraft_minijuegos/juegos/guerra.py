"""Lucky Block Wars: 8 islas en círculo alrededor de una isla central, todas con lucky blocks.

Cada quien empieza en su isla con una espada de madera, un pico y tablones para hacer puentes. Los
lucky blocks de esta arena usan la tabla "guerra" de config/lucky.toml (armas, armadura, perlas...).
Aquí SÍ hay daño de verdad (modo survival), pero nadie muere: el golpe que te mataría te elimina
(la "muerte falsa" del motor). Gana el último vivo; si se acaba el tiempo, empate entre los que queden.
"""

import math
import time

from endstone import GameMode
from endstone.inventory import ItemStack

from ..arenas import limpiar_entidades, rellenar
from .base import Juego, yaw_hacia

RADIO = 16       # de la isla central a cada isla
ISLAS = 8
# Dónde van los lucky blocks en una isla de 5x5 (relativo a su centro): esquinas y lados
LUGARES_ISLA = [(-2, -2), (2, 2), (-2, 2), (2, -2), (0, -2), (0, 2), (-2, 0), (2, 0)]


class Guerra(Juego):
    id = "guerra"
    modo = GameMode.SURVIVAL
    pvp_real = True
    tabla_lucky = "guerra"
    icono = "textures/blocks/lucky_block"

    def __init__(self, motor, cfg: dict):
        super().__init__(motor, cfg)
        self.cx, self.cz = motor.zx + 125, motor.zz + 125
        self.minutos = float(cfg.get("minutos", 8))
        self.por_isla = int(cfg.get("lucky_por_isla", 6))
        self.en_centro = int(cfg.get("lucky_centro", 12))
        self.tablones = int(cfg.get("tablones", 32))
        self.islas = [(self.cx + round(RADIO * math.cos(2 * math.pi * k / ISLAS)),
                       self.cz + round(RADIO * math.sin(2 * math.pi * k / ISLAS))) for k in range(ISLAS)]

    # ---------- la arena ----------

    def construir(self) -> list[str]:
        y, cx, cz = self.m.y, self.cx, self.cz
        cmds = [limpiar_entidades(cx - 30, y - 30, cz - 30, cx + 30, y + 40, cz + 30)]
        cmds += rellenar(cx - 26, y - 25, cz - 26, cx + 26, y + 25, cz + 26, "air")
        # Isla central (7x7) con lucky blocks en su orilla
        cmds += [f"fill {cx - 3} {y} {cz - 3} {cx + 3} {y} {cz + 3} grass_block",
                 f"fill {cx - 2} {y - 1} {cz - 2} {cx + 2} {y - 1} {cz + 2} dirt",
                 f"fill {cx - 1} {y - 2} {cz - 1} {cx + 1} {y - 2} {cz + 1} dirt"]
        orilla = [(dx, dz) for dx in range(-3, 4) for dz in range(-3, 4) if max(abs(dx), abs(dz)) == 3]
        for dx, dz in orilla[::max(1, len(orilla) // self.en_centro)][:self.en_centro]:
            cmds.append(f"setblock {cx + dx} {y + 1} {cz + dz} zenicraft:lucky_block")
        # Las islas de cada quien (5x5)
        for ix, iz in self.islas:
            cmds += [f"fill {ix - 2} {y} {iz - 2} {ix + 2} {y} {iz + 2} grass_block",
                     f"fill {ix - 1} {y - 1} {iz - 1} {ix + 1} {y - 1} {iz + 1} dirt",
                     f"setblock {ix} {y - 2} {iz} dirt"]
            for dx, dz in LUGARES_ISLA[:self.por_isla]:
                cmds.append(f"setblock {ix + dx} {y + 1} {iz + dz} zenicraft:lucky_block")
        return cmds

    def bloque_prueba(self):
        return self.cx, self.m.y, self.cz, "minecraft:grass_block"

    def y_caida(self) -> float:
        return self.m.y - 10

    # ---------- la partida ----------

    def preparar(self, partida) -> None:
        partida.datos = {"limite": 0.0, "avisado": False}
        n = len(partida.vivos)
        for k, j in enumerate(self.m.vivos(partida)):
            ix, iz = self.islas[round(k * ISLAS / n) % ISLAS]  # repartidos alrededor del círculo
            if not self.m.teletransportar(j, ix + 0.5, self.m.y + 1, iz + 0.5,
                                          yaw_hacia(ix, iz, self.cx, self.cz)):
                self.m.salir(j)
                continue
            self.m.dar_item(j, 0, ItemStack("minecraft:wooden_sword"))
            self.m.dar_item(j, 1, ItemStack("minecraft:wooden_pickaxe"))
            self.m.dar_item(j, 2, ItemStack("minecraft:oak_planks", self.tablones))
            # sobre la barra, no en el chat (lo largo está en la guía de la brújula)
            self.m.p.avisos().barra(j, f"§eRompe tus lucky blocks y elimina a los demás §7· {int(self.minutos)} min",
                                    "juego", segundos=4)

    def empezar(self, partida) -> None:
        partida.datos["limite"] = time.monotonic() + self.minutos * 60

    def segundo(self, partida) -> None:
        d = partida.datos
        quedan = int(d["limite"] - time.monotonic())
        for j in self.m.vivos(partida):
            self.m.p.avisos().barra(j, f"§e{quedan // 60}:{quedan % 60:02d}  §7vivos: {len(partida.vivos)}", "juego")
        if quedan <= 60 and not d["avisado"]:
            d["avisado"] = True
            for j in self.m.vivos(partida):
                j.send_message("§c¡Queda 1 minuto!")
        if quedan <= 0:
            texto = "§7Se acabó el tiempo: empate." if len(partida.vivos) > 1 else None
            self.m.terminar(partida, [] if partida.practica else list(partida.vivos), texto)
