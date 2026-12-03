"""Récords y premios de los minijuegos, en data/survival/plugins/zenicraft_minijuegos/records.json.

- parkour: mejor tiempo de cada quien, por PISTA (la huella de la pista: si cambia la semilla, la
  pista es otra y sus récords empiezan de cero).
- victorias: cuántas veces ha ganado cada quien cada juego (la tabla de la brújula).
- premios: cuántos premios se le han pagado hoy a cada quien en cada juego (límite `por_dia`).
Se guarda con escritura atómica (archivo temporal + os.replace), igual que los inventarios.
"""

import json
import os
from pathlib import Path


class Records:
    def __init__(self, ruta: Path):
        self.ruta = ruta
        try:
            self.datos = json.loads(ruta.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            self.datos = {}
        for clave in ("parkour", "victorias", "premios"):
            self.datos.setdefault(clave, {})

    def guardar(self) -> None:
        tmp = self.ruta.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.datos, indent=1, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.ruta)

    # ---------- parkour ----------

    def parkour_top(self, pista: str, n: int = 10) -> list[tuple[str, int]]:
        tiempos = self.datos["parkour"].get(pista, {})
        return sorted(((v["nombre"], v["ms"]) for v in tiempos.values()), key=lambda x: x[1])[:n]

    def parkour_anotar(self, pista: str, xuid: str, nombre: str, ms: int) -> tuple[bool, bool]:
        """Anota un tiempo. Devuelve (¿es su mejor tiempo?, ¿es récord del server?)."""
        tiempos = self.datos["parkour"].setdefault(pista, {})
        record = min((v["ms"] for v in tiempos.values()), default=None)
        anterior = tiempos.get(xuid)
        mejor = anterior is None or ms < anterior["ms"]
        if mejor:
            tiempos[xuid] = {"nombre": nombre, "ms": ms}
            self.guardar()
        return mejor, record is None or ms < record

    # ---------- victorias ----------

    def sumar_victoria(self, juego: str, xuid: str, nombre: str) -> None:
        tabla = self.datos["victorias"].setdefault(juego, {})
        tabla[xuid] = {"nombre": nombre, "n": tabla.get(xuid, {}).get("n", 0) + 1}
        self.guardar()

    def victorias_top(self, juego: str, n: int = 5) -> list[tuple[str, int]]:
        tabla = self.datos["victorias"].get(juego, {})
        return sorted(((v["nombre"], v["n"]) for v in tabla.values()), key=lambda x: -x[1])[:n]

    # ---------- premios del día ----------

    def premios_hoy(self, dia: str, xuid: str, juego: str) -> int:
        return self.datos["premios"].get(dia, {}).get(xuid, {}).get(juego, 0)

    def anotar_premio(self, dia: str, xuid: str, juego: str) -> None:
        # Solo guardamos el día de hoy: los anteriores ya no sirven
        self.datos["premios"] = {dia: self.datos["premios"].get(dia, {})}
        cuenta = self.datos["premios"][dia].setdefault(xuid, {})
        cuenta[juego] = cuenta.get(juego, 0) + 1
        self.guardar()
