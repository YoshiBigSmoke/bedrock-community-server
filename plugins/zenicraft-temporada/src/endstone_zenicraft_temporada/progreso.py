"""El progreso de las misiones en SQLite (diarias por jugador + semanal del server).

Diarias: 3 por jugador por "día de misión" (el día rueda a las 5am, no a medianoche).
Semanal: una fila por semana, compartida; se guarda cuánto aportó cada quien para premiar
a todos los que ayudaron.
"""

import sqlite3
from pathlib import Path


class Progreso:
    def __init__(self, archivo: Path):
        self.con = sqlite3.connect(archivo, check_same_thread=False)
        self.con.execute("PRAGMA journal_mode=WAL")
        # Se escribe en CADA bloque puesto/roto: con NORMAL no espera al disco (fsync) en cada commit.
        # Con WAL sigue íntegra aunque el server se caiga; solo un apagón podría perder lo último.
        self.con.execute("PRAGMA synchronous=NORMAL")
        self.con.executescript("""
            CREATE TABLE IF NOT EXISTS diarias (
                xuid TEXT, dia TEXT, slot INTEGER, mision TEXT,
                progreso INTEGER NOT NULL DEFAULT 0, completada INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (xuid, dia, slot)
            );
            CREATE TABLE IF NOT EXISTS semanal (
                semana INTEGER PRIMARY KEY, mision TEXT,
                progreso INTEGER NOT NULL DEFAULT 0, completada INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS aporte (
                semana INTEGER, xuid TEXT, aporte INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (semana, xuid)
            );
        """)
        # `premiada`/`premiado`: separar "ya llegué a la meta" de "ya cobré el premio".
        # Así, si la entrega del premio falla (desconexión, etc.), se reintenta y nadie se queda sin premio.
        for tabla, col in (("diarias", "premiada"), ("aporte", "premiado")):
            try:
                self.con.execute(f"ALTER TABLE {tabla} ADD COLUMN {col} INTEGER NOT NULL DEFAULT 0")
            except sqlite3.OperationalError:
                pass  # ya existe
        self.con.commit()

    def cerrar(self) -> None:
        self.con.close()

    # ---------- diarias ----------

    def diarias(self, xuid: str, dia: str) -> list[tuple]:
        """[(slot, mision, progreso, completada)] del día, ordenadas por slot."""
        return self.con.execute(
            "SELECT slot, mision, progreso, completada FROM diarias WHERE xuid=? AND dia=? ORDER BY slot",
            (xuid, dia)).fetchall()

    def crear_diarias(self, xuid: str, dia: str, asignadas: list[tuple]) -> None:
        """asignadas = [(slot, mision_id), ...]. Solo inserta si aún no hay misiones ese día."""
        if self.con.execute("SELECT 1 FROM diarias WHERE xuid=? AND dia=? LIMIT 1", (xuid, dia)).fetchone():
            return
        self.con.executemany(
            "INSERT INTO diarias (xuid, dia, slot, mision) VALUES (?,?,?,?)",
            [(xuid, dia, slot, mid) for slot, mid in asignadas])
        self.con.commit()

    def avanzar_diaria(self, xuid: str, dia: str, mision: str, inc: int, meta: int) -> tuple[int, bool]:
        """Suma inc al progreso (tope meta). Devuelve (progreso_nuevo, recien_completada)."""
        fila = self.con.execute(
            "SELECT progreso, completada FROM diarias WHERE xuid=? AND dia=? AND mision=?",
            (xuid, dia, mision)).fetchone()
        if fila is None or fila[1]:
            return (fila[0] if fila else 0), False
        nuevo = min(fila[0] + inc, meta)
        completa = nuevo >= meta
        self.con.execute(
            "UPDATE diarias SET progreso=?, completada=? WHERE xuid=? AND dia=? AND mision=?",
            (nuevo, int(completa), xuid, dia, mision))
        self.con.commit()
        return nuevo, completa

    def diarias_sin_premio(self, xuid: str, dia: str) -> list[str]:
        """Misiones del día ya completadas pero cuyo premio aún no se entregó (para reintentar)."""
        return [r[0] for r in self.con.execute(
            "SELECT mision FROM diarias WHERE xuid=? AND dia=? AND completada=1 AND premiada=0",
            (xuid, dia)).fetchall()]

    def marcar_diaria_premiada(self, xuid: str, dia: str, mision: str) -> None:
        self.con.execute("UPDATE diarias SET premiada=1 WHERE xuid=? AND dia=? AND mision=?",
                         (xuid, dia, mision))
        self.con.commit()

    # ---------- semanal (del server) ----------

    def semanal(self, semana: int) -> tuple | None:
        """(mision, progreso, completada) o None."""
        return self.con.execute(
            "SELECT mision, progreso, completada FROM semanal WHERE semana=?", (semana,)).fetchone()

    def crear_semanal(self, semana: int, mision: str) -> None:
        self.con.execute("INSERT OR IGNORE INTO semanal (semana, mision) VALUES (?,?)", (semana, mision))
        self.con.commit()

    def avanzar_semanal(self, semana: int, xuid: str, inc: int, meta: int) -> tuple[int, bool]:
        """Suma al progreso compartido y anota el aporte del jugador. (progreso, recien_completada)."""
        fila = self.con.execute("SELECT progreso, completada FROM semanal WHERE semana=?", (semana,)).fetchone()
        if fila is None or fila[1]:
            return (fila[0] if fila else 0), False
        nuevo = min(fila[0] + inc, meta)
        completa = nuevo >= meta
        self.con.execute("UPDATE semanal SET progreso=?, completada=? WHERE semana=?",
                         (nuevo, int(completa), semana))
        self.con.execute(
            "INSERT INTO aporte (semana, xuid, aporte) VALUES (?,?,?) "
            "ON CONFLICT(semana, xuid) DO UPDATE SET aporte = aporte + ?",
            (semana, xuid, inc, inc))
        self.con.commit()
        return nuevo, completa

    def aportantes(self, semana: int) -> list[str]:
        return [r[0] for r in self.con.execute(
            "SELECT xuid FROM aporte WHERE semana=? AND aporte>0", (semana,)).fetchall()]

    def aportantes_sin_premio(self, semana: int) -> list[str]:
        """Aportantes de una semanal YA completada que aún no cobraron (para pagar/reintentar)."""
        return [r[0] for r in self.con.execute(
            "SELECT a.xuid FROM aporte a JOIN semanal s ON s.semana=a.semana "
            "WHERE a.semana=? AND a.aporte>0 AND a.premiado=0 AND s.completada=1", (semana,)).fetchall()]

    def marcar_aporte_premiado(self, semana: int, xuid: str) -> None:
        self.con.execute("UPDATE aporte SET premiado=1 WHERE semana=? AND xuid=?", (semana, xuid))
        self.con.commit()
