"""Sumo: 1 contra 1 en una plataforma redonda. Gana la ronda quien NO se cae; gana la partida el
primero en llevarse `rondas_para_ganar` rondas.

Nadie pierde vida (efecto Resistencia V: el golpe hace 0 de daño pero el empujón sí cuenta) y cada
quien trae el "palo del empujón" (Empuje II). En la práctica, el rival es un husk.
Si en `segundos_ronda` nadie se cae, la ronda se repite.

El rival de práctica NO se guarda como objeto (eso tumbó el server el 28-oct: `is_valid` de un husk
que no se había creado → SIGSEGV). Se invoca con /summon con un tag, y cada medio segundo se busca
FRESCO entre los actores de la arena; se quita con /kill por su tag.
"""

import math
import time

from endstone.inventory import ItemStack

from ..arenas import limpiar_entidades, rellenar
from .base import Juego

RADIO = 6
TAG_RIVAL = "zc_sumo_rival"


class Sumo(Juego):
    id = "sumo"
    icono = "textures/items/stick"

    def __init__(self, motor, cfg: dict):
        super().__init__(motor, cfg)
        self.cx, self.cy, self.cz = motor.zx + 110, motor.y, motor.zz + 20
        self.para_ganar = int(cfg.get("rondas_para_ganar", 2))
        self.seg_ronda = int(cfg.get("segundos_ronda", 60))

    # ---------- la arena ----------

    def _caja(self):
        return self.cx - 10, self.cy - 20, self.cz - 10, self.cx + 10, self.cy + 10, self.cz + 10

    def construir(self) -> list[str]:
        cmds = [limpiar_entidades(*self._caja())] + rellenar(*self._caja(), "air")
        for dz in range(-RADIO, RADIO + 1):
            w = int(math.sqrt((RADIO + 0.4) ** 2 - dz ** 2))
            fila = self.cz + dz
            borde = "red_concrete" if abs(dz) == RADIO else "white_concrete"
            cmds.append(f"fill {self.cx - w} {self.cy} {fila} {self.cx + w} {self.cy} {fila} {borde}")
            cmds.append(f"setblock {self.cx - w} {self.cy} {fila} red_concrete")
            cmds.append(f"setblock {self.cx + w} {self.cy} {fila} red_concrete")
        cmds.append(f"setblock {self.cx} {self.cy - 1} {self.cz} sea_lantern")
        return cmds

    def bloque_prueba(self):
        return self.cx, self.cy, self.cz, "minecraft:white_concrete"

    def y_caida(self) -> float:
        return self.cy - 2

    # ---------- la partida ----------

    def _salidas(self):
        # Uno de cada lado, mirándose
        return [(self.cx - 4 + 0.5, self.cz + 0.5, -90.0), (self.cx + 4 + 0.5, self.cz + 0.5, 90.0)]

    def preparar(self, partida) -> None:
        partida.datos = {"puntos": {x: 0 for x in partida.xuids}, "puntos_rival": 0, "ronda": 0,
                         "fin_ronda": 0.0, "tic": 0}
        for j in self.m.vivos(partida):
            palo = ItemStack("minecraft:stick")
            meta = palo.item_meta
            meta.display_name = "§6§lPalo del empujón"
            meta.add_enchant("minecraft:knockback", 2, True)
            palo.set_item_meta(meta)
            self.m.dar_item(j, 0, palo)
        self._nueva_ronda(partida)

    def _nueva_ronda(self, partida) -> None:
        d = partida.datos
        d["ronda"] += 1
        partida.fase = "cuenta"
        partida.fin_cuenta = time.monotonic() + 3
        for j, (x, z, yaw) in zip(self.m.vivos(partida), self._salidas()):
            self.m.teletransportar(j, x, self.cy + 1, z, yaw)
            self.m.congelar(j, True)
            self.m.p.avisos().titulo(j, f"§6§lRonda {d['ronda']}", self._marcador(partida), 0, 40, 10, ahora=True)
        if partida.practica:
            self._quitar_rival()
            x, z, _ = self._salidas()[1]
            # Con nombre y tag, de una vez. El efecto va 5 ticks después: recién invocado el
            # selector no lo encuentra ("No targets matched selector")
            self.m.cmd(f'summon husk {x} {self.cy + 1} {z} 90 0 minecraft:entity_spawned "§7Rival de práctica"')
            self.m.p.server.scheduler.run_task(self.m.p, lambda: (
                self.m.cmd(f"tag @e[type=husk,x={self.cx},y={self.cy},z={self.cz},r=10] add {TAG_RIVAL}"),
                self.m.cmd(f"effect @e[tag={TAG_RIVAL}] resistance 9999 4 true")), delay=5)

    def empezar(self, partida) -> None:
        partida.datos["fin_ronda"] = time.monotonic() + self.seg_ronda

    def _rival(self) -> tuple[bool, float]:
        """¿Sigue el rival en la arena? (existe, su altura). Objetos FRESCOS, se leen y se sueltan."""
        for a in self.m.overworld().actors:
            if a.type != "minecraft:husk":
                continue
            loc = a.location
            if abs(loc.x - self.cx) <= 14 and abs(loc.z - self.cz) <= 14 and self.cy - 25 <= loc.y <= self.cy + 10:
                return True, loc.y
        return False, 0.0

    def tic(self, partida) -> None:
        d = partida.datos
        d["tic"] += 1
        vivos = self.m.vivos(partida)
        caidos = [j for j in vivos if j.location.y < self.y_caida()]
        if partida.practica:
            if caidos:
                self._punto(partida, None)  # te caíste: punto para el rival
            elif d["tic"] % 5 == 0:  # el rival se revisa cada 0.5 s (recorre los actores de la dimensión)
                existe, y = self._rival()
                if not existe or y < self.y_caida():
                    self._punto(partida, vivos[0] if vivos else None)
        elif len(caidos) == 1:
            self._punto(partida, next((j for j in vivos if j.xuid != caidos[0].xuid), None))
        elif len(caidos) == 2:
            self._avisar(partida, "§7Se cayeron los dos: otra ronda")
            self._nueva_ronda(partida)

    def segundo(self, partida) -> None:
        if time.monotonic() > partida.datos["fin_ronda"]:
            self._avisar(partida, "§7Nadie se cayó: otra ronda")
            self._nueva_ronda(partida)

    def _punto(self, partida, ganador) -> None:
        d = partida.datos
        if ganador is None:
            d["puntos_rival"] += 1
            self._avisar(partida, "§cEl rival ganó la ronda")
        else:
            d["puntos"][ganador.xuid] += 1
            self._avisar(partida, f"§a{ganador.name} ganó la ronda")
        if d["puntos_rival"] >= self.para_ganar:
            self.m.terminar(partida, [], f"§7Te ganó el rival de práctica ({self._marcador(partida)}§7).")
        elif any(n >= self.para_ganar for n in d["puntos"].values()):
            final = next(x for x in partida.vivos if d["puntos"][x] >= self.para_ganar)
            self.m.terminar(partida, [final], f"§7Marcador final: {self._marcador(partida)}")
        else:
            self._nueva_ronda(partida)

    def _marcador(self, partida) -> str:
        d = partida.datos
        partes = [f"§f{partida.nombre(x)} §e{d['puntos'].get(x, 0)}" for x in partida.xuids]
        if partida.practica:
            partes.append(f"§7Rival §e{d['puntos_rival']}")
        return " §7- ".join(partes)

    def _avisar(self, partida, texto: str) -> None:
        for j in self.m.vivos(partida):
            j.send_message(texto)

    def revisar_fin(self, partida) -> None:
        # Si alguien se sale a media partida, el otro gana
        if partida.fase == "fin":
            return
        if not partida.vivos:
            self.m.terminar(partida, [])
        elif not partida.practica and len(partida.vivos) == 1:
            self.m.terminar(partida, list(partida.vivos), "§7Tu rival se salió.")

    def _quitar_rival(self) -> None:
        self.m.cmd(f"kill @e[tag={TAG_RIVAL}]")

    def al_terminar(self, partida) -> None:
        self._quitar_rival()
