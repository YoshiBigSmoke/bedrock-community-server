"""Mostrar el saldo de Pines SIN crashear el server.

OJO (aprendido a la mala, DOS veces): NO usar el marcador LATERAL (scoreboard en el sidebar).
Poner o quitar el score de un jugador CONECTADO con el sidebar visible crashea el server a nivel
nativo (SIGSEGV en Level::tick, ~1 s después; no es un error de Python atrapable), aunque sea con
comandos vanilla (`scoreboard players set/reset`).
- 25-oct: se quitó el sidebar por esto (commit b31b494) y se regresó al creer que la causa era
  otra (un `event.player` usado tarde: ese era OTRO crash, con otra firma).
- 28-oct: con el sidebar de vuelta, el server tronó en 8 de 8 entradas, siempre justo después de
  "Set [pines] for <jugador>" al entrar o "Reset score pines" al salir. Mismo crash todas las veces
  (data/survival/crash_reports/: #4 0xd0d80e8 ... Level::tick).

Por eso el saldo va en la BARRA DE ACCIÓN (el texto sobre la barra de items) al entrar y cada vez
que cambia. Es estable (el hub ya usa send_tip) y se ve en consola. Plan B para un marcador fijo:
una barra arriba (boss bar), que habría que probar aparte.
"""

OBJETIVO = "pines"


class Tablero:
    def __init__(self, plugin):
        self.plugin = plugin
        self.simbolo = plugin.ajustes["economia"]["simbolo"]

    def iniciar(self) -> None:
        # Quitar el marcador viejo de la PANTALLA (setdisplay sin objetivo = vaciar el lateral).
        # NO borrar el objetivo: borrar uno que tiene jugadores deja referencias colgadas
        # (issue #539 de Endstone) y el server truena cuando ese jugador entra o sale.
        try:
            self.plugin.server.dispatch_command(
                self.plugin.server.command_sender, "scoreboard objectives setdisplay sidebar")
        except Exception:
            pass

    def mostrar(self, jugador, saldo: int) -> None:
        try:
            # Prioridad "info" (la más baja): si la barra la está usando algo más importante (un
            # juego, una cuenta regresiva, el borde), el saldo no lo pisa (ver avisos.py del hub)
            self.plugin.avisos().barra(jugador, f"§6§l{self.simbolo} Pines: §e{int(saldo)}", "info")
        except Exception as e:
            self.plugin.logger.warning(f"no pude mostrar el saldo de {jugador.name}: {e}")

    def quitar(self, jugador) -> None:
        pass  # sin marcador no hay nada que quitar al salir
