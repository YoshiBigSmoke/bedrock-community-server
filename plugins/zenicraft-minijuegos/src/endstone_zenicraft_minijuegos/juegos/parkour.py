"""Parkour con récords: cada quien a su ritmo, compitiendo contra los tiempos de los demás.

La pista se GENERA con una semilla (`random.Random(semilla)`): la misma semilla da SIEMPRE la misma
pista, así los tiempos se pueden comparar. Son `tramos` tramos de `saltos_por_tramo` saltos; cada
tramo va en otra dirección, es un poco más difícil y termina en un checkpoint de oro (el último, en
la meta de diamante). Los saltos están medidos para que se puedan hacer en el cel:
    corto = 1 hueco · medio = 2 · largo = 3 (el difícil, solo al final) · sube = +1 de altura

El tiempo arranca al bajarte de la esmeralda y para al pisar el diamante. Si te caes, vuelves al
último checkpoint (el tiempo sigue corriendo). Items: esmeralda = volver al checkpoint,
reloj = empezar de nuevo, tinte rojo = salir.
"""

import hashlib
import math
import random
import time

from .base import YAW, Juego

# tipo: (adelante, sube, de lado)  — "adelante" es de centro a centro
SALTOS = {
    "corto": (2, 0, 0),
    "medio": (3, 0, 0),
    "diagonal": (3, 0, 1),
    "sube": (2, 1, 0),
    "sube_medio": (3, 1, 0),
    "largo": (4, 0, 0),
    "baja_largo": (4, -1, 0),
}
# Pesos de cada tipo de salto por tramo: cada tramo un poquito más difícil
DIFICULTAD = [
    {"corto": 3, "medio": 3, "sube": 2},
    {"corto": 1, "medio": 3, "sube": 2, "diagonal": 2},
    {"medio": 3, "sube": 2, "diagonal": 2, "sube_medio": 1, "baja_largo": 1},
    {"medio": 2, "sube": 1, "diagonal": 2, "sube_medio": 2, "largo": 1, "baja_largo": 1},
]
DIRECCIONES = [(1, 0), (0, 1), (-1, 0), (0, 1)]  # +x, +z, -x, +z: una serpiente que no se cruza
COLORES = ["lime_concrete", "light_blue_concrete", "orange_concrete", "magenta_concrete"]


def generar(semilla: int, tramos: int, saltos: int):
    """La pista en coordenadas RELATIVAS al centro de la salida.
    Devuelve (plataformas, checkpoints, salidas):
      plataformas = [(tipo, (x, y, z), tamaño, bloque)]  tamaño 1 = un bloque, 3 = una de 3x3
      checkpoints = [(x, y, z)]  el 0 es la salida y el último la meta
      salidas     = [(dx, dz)]   hacia dónde se sale de cada checkpoint (para que mires hacia allá)
    """
    rng = random.Random(semilla)
    x = y = z = 0
    plataformas = [("salida", (0, 0, 0), 3, "emerald_block")]
    checkpoints, salidas = [(0, 0, 0)], []
    for t in range(tramos):
        dx, dz = DIRECCIONES[t % len(DIRECCIONES)]
        lx, lz = -dz, dx  # "de lado" = perpendicular a la dirección
        salidas.append((dx, dz))
        pesos = DIFICULTAD[min(t, len(DIFICULTAD) - 1)]
        piso = y        # nunca más abajo del checkpoint: si te caes, caes al vacío y vuelves
        de_lado = 0     # cuánto se ha ido de lado (para no alejarse del camino)
        extra = 1       # el primer salto sale de una plataforma 3x3: su orilla está 1 más adelante
        for i in range(saltos):
            tipo = rng.choices(list(pesos), weights=list(pesos.values()))[0]
            adelante, sube, lado = SALTOS[tipo]
            if y + sube < piso:
                adelante, sube, lado = SALTOS["medio"]
            if lado:
                lado = rng.choice((-1, 1))
                if abs(de_lado + lado) > 2:
                    lado = -lado
                de_lado += lado
            x += dx * (adelante + extra) + lx * lado
            z += dz * (adelante + extra) + lz * lado
            y += sube
            extra = 0
            plataformas.append(("salto", (x, y, z), 1, COLORES[t % len(COLORES)]))
        # El checkpoint (3x3) con un hueco desde el último bloque: centro a 3 → orilla a 2
        x += dx * 3
        z += dz * 3
        meta = t == tramos - 1
        plataformas.append(("meta" if meta else "checkpoint", (x, y, z), 3,
                            "diamond_block" if meta else "gold_block"))
        checkpoints.append((x, y, z))
    salidas.append(salidas[-1])  # en la meta, mirando hacia donde venías
    return plataformas, checkpoints, salidas


def tiempo(ms: int) -> str:
    """83456 → '1:23.45'"""
    return f"{ms // 60000}:{(ms % 60000) / 1000:05.2f}"


class Parkour(Juego):
    id = "parkour"
    solo = True
    icono = "textures/items/feather"

    def __init__(self, motor, cfg: dict):
        super().__init__(motor, cfg)
        self.premio_record = int(cfg.get("premio_record", 0))
        ox, oy, oz = motor.zx + 12, motor.y, motor.zz + 12
        rel, cps, self.salidas = generar(int(cfg.get("semilla", 1)), int(cfg.get("tramos", 4)),
                                         int(cfg.get("saltos_por_tramo", 8)))
        # La "huella" de la pista: si la pista cambia (otra semilla), sus récords son otros
        self.pista = hashlib.sha1(repr(rel).encode()).hexdigest()[:10]
        self.plataformas = [(t, (ox + x, oy + y, oz + z), tam, b) for t, (x, y, z), tam, b in rel]
        self.checkpoints = [(ox + x, oy + y, oz + z) for x, y, z in cps]
        # Cada bloque de cada checkpoint → su número (para saber cuál pisaste)
        self.zonas = {(cx + dx, cy, cz + dz): i for i, (cx, cy, cz) in enumerate(self.checkpoints)
                      for dx in (-1, 0, 1) for dz in (-1, 0, 1)}
        sx, _, sz = self.checkpoints[0]
        self.columnas_salida = {(sx + dx, sz + dz) for dx in (-1, 0, 1) for dz in (-1, 0, 1)}
        # xuid → {t0, cp, tip, fin}. SIN el objeto Player: se pide fresco en cada tic (ver base.py)
        self.sesiones: dict[str, dict] = {}

    # ---------- la arena ----------

    def construir(self) -> list[str]:
        from ..arenas import rellenar
        xs = [p[1][0] for p in self.plataformas]
        ys = [p[1][1] for p in self.plataformas]
        zs = [p[1][2] for p in self.plataformas]
        cmds = rellenar(min(xs) - 5, self.m.y - 20, min(zs) - 5, max(xs) + 5, max(ys) + 8, max(zs) + 5, "air")
        for n, (tipo, (x, y, z), tam, bloque) in enumerate(self.plataformas):
            if tam == 3:
                cmds.append(f"fill {x - 1} {y} {z - 1} {x + 1} {y} {z + 1} {bloque}")
                cmds.append(f"setblock {x} {y - 1} {z} sea_lantern")  # luz para jugar de noche
            else:
                cmds.append(f"setblock {x} {y} {z} {bloque}")
                if n % 3 == 0:
                    cmds.append(f"setblock {x} {y - 1} {z} sea_lantern")
        return cmds

    def bloque_prueba(self):
        x, y, z = self.checkpoints[0]
        return x, y, z, "minecraft:emerald_block"

    # ---------- entrar, salir y los items ----------

    def entrar_solo(self, jugador) -> None:
        if not self.m.entrar(jugador, self):
            return
        self.sesiones[jugador.xuid] = {"t0": None, "cp": 0, "tip": 0.0, "fin": False}
        self.m.dar_item(jugador, 0, "checkpoint")
        self.m.dar_item(jugador, 1, "reiniciar")
        if not self._a_checkpoint(jugador, 0):
            self.m.salir(jugador)
            return
        top = self.m.records.parkour_top(self.pista, 1)
        record = f"Récord: {tiempo(top[0][1])} ({top[0][0]})" if top else "¡Nadie lo ha terminado!"
        self.m.p.avisos().titulo(jugador, "§a§lParkour", f"§7{record}", 5, 60, 15, ahora=True)
        # Las reglas en UNA línea sobre la barra (no en el chat): qué hace cada item ya lo dice su nombre
        self.m.p.avisos().barra(jugador, "§aEl tiempo corre al bajarte de la esmeralda", "juego", segundos=4)

    def al_salir(self, partida, xuid: str) -> None:
        self.sesiones.pop(xuid, None)

    def volver(self, jugador) -> None:
        s = self.sesiones.get(jugador.xuid)
        if s and not s["fin"]:
            self._a_checkpoint(jugador, s["cp"])

    def reiniciar(self, jugador) -> None:
        s = self.sesiones.get(jugador.xuid)
        if s and not s["fin"]:
            s.update(t0=None, cp=0)
            self._a_checkpoint(jugador, 0)
            self.m.p.avisos().barra(jugador, "§eDe nuevo: el tiempo empieza al bajarte de la esmeralda", "juego",
                                    segundos=4)

    def _a_checkpoint(self, jugador, i: int) -> bool:
        x, y, z = self.checkpoints[i]
        return self.m.teletransportar(jugador, x + 0.5, y + 1, z + 0.5, YAW[self.salidas[i]])

    # ---------- cada 0.1 s ----------

    def tic_solo(self) -> None:
        ahora = time.monotonic()
        ultimo = len(self.checkpoints) - 1
        for xuid, s in list(self.sesiones.items()):
            if s["fin"]:
                continue
            j = self.m.jugador(xuid)
            if j is None:
                continue
            loc = j.location
            if loc.y < self.checkpoints[s["cp"]][1] - 4:  # se cayó
                self._a_checkpoint(j, s["cp"])
                continue
            bx, bz = math.floor(loc.x), math.floor(loc.z)
            if s["t0"] is None and (bx, bz) not in self.columnas_salida:
                s["t0"] = ahora  # se bajó de la esmeralda: arranca el tiempo
            if j.is_on_ground:
                i = self.zonas.get((bx, math.floor(loc.y + 0.01) - 1, bz))
                if i is not None and i > s["cp"] and s["t0"] is not None:
                    s["cp"] = i
                    if i == ultimo:
                        self._terminar(j, s, ahora)
                        continue
                    self.m.p.avisos().titulo(j, "", f"§6Checkpoint {i}/{ultimo - 1}", 0, 30, 10, ahora=True)
                    j.play_sound(loc, "random.orb", 1.0, 1.2)
            if s["t0"] is not None and ahora - s["tip"] >= 0.5:
                s["tip"] = ahora
                self.m.p.avisos().barra(
                    j, f"§e{tiempo(int((ahora - s['t0']) * 1000))}  §7checkpoint {s['cp']}/{ultimo - 1}", "juego")

    def _terminar(self, j, s: dict, ahora: float) -> None:
        s["fin"] = True
        ms = int((ahora - s["t0"]) * 1000)
        mejor, record = self.m.records.parkour_anotar(self.pista, j.xuid, j.name, ms)
        self.m.p.avisos().titulo(j, "§a§l¡META!", f"§e{tiempo(ms)}", 5, 70, 20, ahora=True)
        j.play_sound(j.location, "random.levelup", 1.0, 1.0)
        if record:
            self.m.p.server.broadcast_message(f"§a[Parkour] §f{j.name}§a rompió el récord: §e§l{tiempo(ms)}")
            self.m.premiar(j, "parkour_record", self.premio_record, limite=99)
        elif mejor:
            j.send_message(f"§a¡Tu mejor tiempo! §e{tiempo(ms)}")
        else:
            j.send_message(f"§7Tiempo: §e{tiempo(ms)}§7 (tu mejor sigue siendo otro).")
        self.m.premiar(j, "parkour", self.premio, limite=1)  # la primera vez del día
        # 4 s para ver el tiempo y de vuelta a la plaza (se pide el jugador fresco, no se guarda `j`)
        xuid = j.xuid

        def regresar():
            jj = self.m.jugador(xuid)
            if jj is not None and self.m.en_juego.get(xuid) == self.id:
                self.m.salir(jj)

        self.m.p.server.scheduler.run_task(self.m.p, regresar, delay=80)
