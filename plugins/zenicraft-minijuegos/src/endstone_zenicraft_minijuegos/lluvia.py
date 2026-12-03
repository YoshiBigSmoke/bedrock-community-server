"""Lluvia de lucky blocks: a cada conectado le caen lucky blocks.

Cuándo: los [[evento]] tipo "lluvia_lucky" de config/temporada.toml (con avisos antes, en el juego y
en Discord), o a mano con /lluvialucky (ops). Solo les toca a los que están conectados en ese
momento: la idea es que se junten a la misma hora (y de ahí, a los minijuegos).

- Quien está en el survival: le caen del cielo alrededor. Se sueltan con `/loot spawn` y la tabla
  loot_tables/zenicraft/lucky_block.json del behavior pack: así se crean bien los items de un pack.
- Quien está en el spawn: su inventario de survival está guardado en disco, así que se agregan ahí
  (los ve al saltar al pozo). Si se los diéramos en la mano, se perderían al cambiar de inventario.

El horario funciona igual que el de las noches de boss (zenicraft-temporada/bosses.py): "día HH:MM"
en hora de CDMX, y cada aviso se dispara una sola vez.
"""

import math
import random
import traceback
import unicodedata
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .lucky import AIRE, BLOQUE, en_dimension

DIAS = ["lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo"]


def _sin_acentos(t: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", t) if unicodedata.category(c) != "Mn")


def _hoy_a_las(cuando: str, ahora: datetime) -> datetime | None:
    """'miércoles 20:30' → hoy a esa hora, si hoy es miércoles. Si no, None."""
    try:
        dia, hora = cuando.split()
        h, m = (int(x) for x in hora.split(":"))
    except ValueError:
        return None
    dia = _sin_acentos(dia.lower())
    if dia not in DIAS or ahora.weekday() != DIAS.index(dia):
        return None
    return ahora.replace(hour=h, minute=m, second=0, microsecond=0)


class Lluvia:
    def __init__(self, plugin, temporada: dict):
        self.p = plugin
        self.zona = ZoneInfo(temporada["temporada"]["zona"])
        self.eventos = [e for e in temporada.get("evento", []) if e.get("tipo") == "lluvia_lucky"]
        self._hechos: set[str] = set()  # avisos y lluvias que ya se dispararon (para no repetir)

    # ---------- el horario (se revisa cada 10 s) ----------

    def tic(self) -> None:
        try:
            self._revisar()
        except Exception:
            self.p.logger.error(f"Lluvia (horario) tronó:\n{traceback.format_exc()}")

    def _revisar(self) -> None:
        semana = self.p.semana_actual()
        ahora = datetime.now(self.zona)
        for ev in self.eventos:
            if ev.get("semana", 1) > semana:
                continue
            for cuando in ev.get("cuando", []):
                hora = _hoy_a_las(cuando, ahora)
                if hora is None:
                    continue
                clave = f"{ev['id']}|{hora:%Y-%m-%d %H:%M}"
                for mins in ev.get("avisos_min", []):
                    self._una_vez(f"{clave}|aviso{mins}", hora - timedelta(minutes=mins), ahora,
                                  lambda m=mins: self._aviso(m))
                self._una_vez(clave, hora, ahora, lambda e=ev: self.llover(int(e.get("cantidad", 2))))

    def _una_vez(self, clave: str, momento: datetime, ahora: datetime, accion) -> None:
        # Se dispara cuando `ahora` cae en [momento, momento + 25 s): el tic corre cada 10 s
        if 0 <= (ahora - momento).total_seconds() < 25 and clave not in self._hechos:
            self._hechos.add(clave)
            accion()

    def _aviso(self, mins: int) -> None:
        self.p.server.broadcast_message(
            f"§e§lLluvia de lucky blocks§r§e en §l{mins} min§r§e. Solo les toca a los que estén conectados.")
        self.p.avisar_discord(f"🍀 En **{mins} min** llueven lucky blocks en ProyectinesCraft. "
                              f"Solo les tocan a los que estén conectados: ¡éntrenle!")

    # ---------- la lluvia ----------

    def llover(self, cantidad: int) -> int:
        """Le da `cantidad` lucky blocks a cada conectado. Devuelve a cuántos les tocó."""
        hub = self.p.hub()
        if hub is None:
            self.p.logger.warning("Lluvia: sin el plugin del hub no sé quién está en el spawn; no llueve")
            return 0
        tocados = []
        for j in list(self.p.server.online_players):
            modo = hub.inv.modo(j)
            if j.is_dead:
                j.send_message("§7Llovieron lucky blocks mientras estabas muerto. ¡Ni modo!")
                continue
            if modo == "survival" and not hub.jugador_en_hub(j):
                self._caer_sobre(j, cantidad)
            elif modo == "spawn":
                sobra = hub.inv.agregar_item(j.xuid, BLOQUE, cantidad)
                if sobra == cantidad:
                    j.send_message("§cLlovieron lucky blocks pero tu inventario de survival está lleno.")
                    continue
                j.send_message(f"§eTe guardamos §l{cantidad - sobra}§r§e lucky blocks en tu inventario del "
                               f"survival. Salta al pozo para abrirlos.")
            else:
                continue  # sin modo todavía (acaba de entrar): no sabemos a qué inventario dárselos
            # Subtítulo sin negritas: en el cel las dos líneas en negritas tapaban media pantalla
            self.p.avisos().titulo(j, "§e§l¡LLUVIA!", "§ede lucky blocks", 5, 50, 15)
            j.play_sound(j.location, "random.levelup", 1.0, 1.0)
            tocados.append(j.name)
        # Sin anuncio al chat de todos con la lista de nombres: a cada quien ya le salió el título (y a
        # los del spawn, su mensaje de dónde quedaron). Los avisos de antes (_aviso) sí van al chat.
        self.p.logger.info(f"Lluvia de lucky blocks ({cantidad} c/u): {', '.join(tocados) or 'nadie'}")
        return len(tocados)

    def _caer_sobre(self, jugador, cantidad: int) -> None:
        loc = jugador.location
        dim = loc.dimension
        bx, by, bz = math.floor(loc.x), math.floor(loc.y), math.floor(loc.z)
        # Desde qué tan alto caen: hasta 8 bloques arriba si hay aire (bajo techo, más bajito)
        alto = 2
        while alto < 8 and dim.get_block_at(bx, by + alto + 1, bz).type == AIRE:
            alto += 1
        nombre = jugador.name  # el objeto Player NO se guarda para después (ver juegos/base.py)
        for i in range(cantidad):
            x, z = loc.x + random.uniform(-0.8, 0.8), loc.z + random.uniform(-0.8, 0.8)
            comando = en_dimension(dim) + f'loot spawn {x:.2f} {by + alto} {z:.2f} loot "zenicraft/lucky_block"'
            # Uno cada 0.4 s: se ve como lluvia
            self.p.server.scheduler.run_task(self.p, lambda c=comando: self._soltar(c, nombre), delay=1 + i * 8)

    def _soltar(self, comando: str, nombre: str) -> None:
        if self.p.server.dispatch_command(self.p.server.command_sender, comando):
            return
        # Si /loot no jaló, que no se queden sin su lucky block: directo al inventario (si sigue conectado)
        self.p.logger.warning(f"Lluvia: falló '{comando}', se lo doy con /give")
        if self.p.server.get_player(nombre) is not None:
            self.p.server.dispatch_command(self.p.server.command_sender, f'give "{nombre}" {BLOQUE} 1')
