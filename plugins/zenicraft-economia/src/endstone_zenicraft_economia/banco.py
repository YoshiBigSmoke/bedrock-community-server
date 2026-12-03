"""El banco: los saldos de Pines en SQLite. Una sola fuente de verdad, segura ante reinicios.

Por qué SQLite y no un JSON: el dinero es delicado. SQLite hace cada cambio de forma atómica
(o pasa entero o no pasa), así que un apagón a media operación no deja saldos a medias ni corruptos.
Cada movimiento se registra en una bitácora (tabla `movimientos`) por si hay que auditar o revertir.

Todas las consultas usan parámetros (?), nunca se arma SQL pegando texto: así no hay inyección
aunque un nombre de jugador traiga caracteres raros.
"""

import sqlite3
from pathlib import Path


class Banco:
    def __init__(self, archivo: Path):
        # check_same_thread=False: Endstone llama desde su hilo; nosotros serializamos con cuidado.
        self.con = sqlite3.connect(archivo, check_same_thread=False)
        self.con.execute("PRAGMA journal_mode=WAL")   # aguanta mejor cortes a media escritura
        self.con.execute("PRAGMA foreign_keys=ON")
        self._crear_tablas()

    def _crear_tablas(self) -> None:
        self.con.executescript("""
            CREATE TABLE IF NOT EXISTS cuentas (
                xuid        TEXT PRIMARY KEY,
                nombre      TEXT NOT NULL,
                pines       INTEGER NOT NULL DEFAULT 0 CHECK (pines >= 0),
                ultimo_bono TEXT                       -- fecha YYYY-MM-DD del último bono diario
            );
            CREATE TABLE IF NOT EXISTS movimientos (
                id      INTEGER PRIMARY KEY AUTOINCREMENT,
                xuid    TEXT NOT NULL,
                fecha   TEXT NOT NULL,                 -- ISO, hora del server
                delta   INTEGER NOT NULL,              -- + entra, - sale
                motivo  TEXT NOT NULL,
                saldo   INTEGER NOT NULL               -- saldo DESPUÉS del movimiento
            );
            CREATE INDEX IF NOT EXISTS idx_mov_xuid ON movimientos(xuid);
        """)
        self.con.commit()

    def cerrar(self) -> None:
        self.con.close()

    # ---------- cuentas ----------

    def asegurar_cuenta(self, xuid: str, nombre: str, saldo_inicial: int) -> tuple[int, bool]:
        """Devuelve (saldo, es_nueva). Si es nueva, la crea con el saldo inicial."""
        fila = self.con.execute("SELECT pines FROM cuentas WHERE xuid=?", (xuid,)).fetchone()
        if fila is not None:
            # Mantenemos el nombre al día (la gente puede cambiar de gamertag)
            self.con.execute("UPDATE cuentas SET nombre=? WHERE xuid=?", (nombre, xuid))
            self.con.commit()
            return fila[0], False
        self.con.execute("INSERT INTO cuentas (xuid, nombre, pines) VALUES (?,?,?)",
                         (xuid, nombre, saldo_inicial))
        self._anotar(xuid, saldo_inicial, "saldo inicial", saldo_inicial)
        self.con.commit()
        return saldo_inicial, True

    def saldo(self, xuid: str) -> int:
        fila = self.con.execute("SELECT pines FROM cuentas WHERE xuid=?", (xuid,)).fetchone()
        return fila[0] if fila else 0

    def xuid_por_nombre(self, nombre: str) -> str | None:
        fila = self.con.execute("SELECT xuid FROM cuentas WHERE nombre=? COLLATE NOCASE", (nombre,)).fetchone()
        return fila[0] if fila else None

    # ---------- movimientos ----------

    def _anotar(self, xuid: str, delta: int, motivo: str, saldo: int) -> None:
        self.con.execute(
            "INSERT INTO movimientos (xuid, fecha, delta, motivo, saldo) VALUES (?, datetime('now'), ?, ?, ?)",
            (xuid, delta, motivo, saldo))

    def pagar(self, xuid: str, monto: int, motivo: str) -> int:
        """Abona `monto` Pines (monto > 0). Devuelve el saldo nuevo."""
        if monto <= 0:
            return self.saldo(xuid)
        self.con.execute("UPDATE cuentas SET pines = pines + ? WHERE xuid=?", (monto, xuid))
        nuevo = self.saldo(xuid)
        self._anotar(xuid, monto, motivo, nuevo)
        self.con.commit()
        return nuevo

    def cobrar(self, xuid: str, monto: int, motivo: str) -> bool:
        """Intenta descontar `monto` Pines. Devuelve False (sin tocar nada) si no alcanza."""
        if monto <= 0:
            return True
        # El UPDATE con la condición de saldo suficiente es atómico: o descuenta o no hace nada.
        cur = self.con.execute("UPDATE cuentas SET pines = pines - ? WHERE xuid=? AND pines >= ?",
                               (monto, xuid, monto))
        if cur.rowcount == 0:
            self.con.rollback()
            return False
        self._anotar(xuid, -monto, motivo, self.saldo(xuid))
        self.con.commit()
        return True

    def ajustar(self, xuid: str, delta: int, motivo: str) -> int | None:
        """Suma `delta` (puede ser negativo). Para admins. Devuelve el saldo nuevo, o None si no alcanza."""
        if delta < 0:
            return self.saldo(xuid) if self.cobrar(xuid, -delta, motivo) else None
        return self.pagar(xuid, delta, motivo)

    # ---------- bono diario ----------

    def dar_bono_si_toca(self, xuid: str, hoy: str, monto: int) -> int:
        """Da el bono si hoy aún no se dio. Devuelve lo que se abonó (0 si ya le tocaba hoy)."""
        fila = self.con.execute("SELECT ultimo_bono FROM cuentas WHERE xuid=?", (xuid,)).fetchone()
        if fila is None or fila[0] == hoy:
            return 0
        self.con.execute("UPDATE cuentas SET ultimo_bono=? WHERE xuid=?", (hoy, xuid))
        self.pagar(xuid, monto, f"bono diario {hoy}")
        return monto
