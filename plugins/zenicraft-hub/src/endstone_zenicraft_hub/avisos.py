"""Avisos en pantalla: UN canal para cada cosa, para que nada se encime (diseño acordado el 28-oct).

Antes cada plugin mandaba sus textos sin saber qué había en pantalla: al entrar salían a la vez el
título, dos avisos sobre la barra (uno borraba al otro) y varias líneas de chat. Bedrock tiene cuatro
lugares para texto y cada uno sirve para algo distinto:

- TOAST (arriba, como un logro): lo personal que no pide hacer nada. Bono, misión cumplida, compraste,
  premio. No tapa el centro ni la barra. Si en algún cliente no se ve, `[avisos] toasts = false` en
  config.toml y todo regresa al chat.
- BARRA (el texto sobre la barra de items, send_tip): UN aviso a la vez. Cada aviso dice qué tan
  importante es y cuánto ocupa la barra; mientras tanto, uno MENOS importante se descarta (uno igual o
  más importante lo reemplaza). Prioridades: juego > cuenta > zona > info.
- TÍTULO (centro): solo momentos grandes, uno a la vez. Si ya hay uno en pantalla, el siguiente espera
  su turno en una fila (máximo 3; si espera más de 15 s, ya no sale). Los de los juegos (3-2-1, checkpoint,
  ¡GANASTE!) van con `ahora=True`: salen al instante, sin fila.
- CHAT: errores y anuncios que vale la pena leer después. Eso lo sigue mandando cada plugin directo.

Lo usan todos los plugins por `hub.avisos` (si el hub no está, cada uno manda el texto directo).

OJO: entre ticks solo se guardan xuids y textos, NUNCA el objeto Player. Consultar un Player que ya no
existe tumba el server (SIGSEGV dentro de pybind, ver README.md, Lessons learned); la fila de títulos lo busca fresco.
"""

import time
from collections import deque

# Qué tan importante es cada aviso de la barra
PRIORIDAD = {"info": 0, "zona": 1, "cuenta": 2, "juego": 3}
FILA_MAX = 3          # títulos esperando turno, por jugador
FILA_VENCE = 15.0     # segundos: un título que esperó más que esto ya no sale


class Avisos:
    def __init__(self, plugin):
        self.plugin = plugin
        self.toasts = bool(plugin.ajustes.get("avisos", {}).get("toasts", True))
        self._barra: dict[str, tuple[int, float]] = {}   # xuid → (prioridad, hasta cuándo es suya)
        self._titulo_hasta: dict[str, float] = {}         # xuid → hasta cuándo hay un título en pantalla
        self._fila: dict[str, deque] = {}                 # xuid → títulos esperando turno
        self._programado: set[str] = set()                # xuids con un _siguiente ya pendiente

    # ---------- barra de acción ----------

    def barra(self, jugador, texto: str, prioridad: str = "info", segundos: float = 2.0) -> bool:
        """Texto sobre la barra de items. Devuelve False si se descartó porque había algo más importante."""
        nivel = PRIORIDAD.get(prioridad, 0)
        ahora = time.monotonic()
        actual = self._barra.get(jugador.xuid)
        if actual is not None and actual[0] > nivel and ahora < actual[1]:
            return False
        jugador.send_tip(texto)
        self._barra[jugador.xuid] = (nivel, ahora + segundos)
        return True

    # ---------- títulos ----------

    def titulo(self, jugador, titulo: str, subtitulo: str = "", entra: int = 5, dura: int = 60,
               sale: int = 15, ahora: bool = False) -> None:
        """Como send_title (tiempos en ticks), pero uno a la vez. `ahora=True` = sin fila (los juegos)."""
        xuid = jugador.xuid
        libre = time.monotonic() >= self._titulo_hasta.get(xuid, 0.0)
        if ahora or (libre and not self._fila.get(xuid)):
            self._mostrar(jugador, (titulo, subtitulo, entra, dura, sale))
            return
        fila = self._fila.setdefault(xuid, deque())
        if len(fila) >= FILA_MAX:
            return  # demasiados esperando: este ya no sale
        fila.append((time.monotonic(), (titulo, subtitulo, entra, dura, sale)))
        self._programar(xuid)

    def _mostrar(self, jugador, t: tuple) -> None:
        titulo, subtitulo, entra, dura, sale = t
        jugador.send_title(titulo, subtitulo, entra, dura, sale)
        self._titulo_hasta[jugador.xuid] = time.monotonic() + (entra + dura + sale) / 20

    def _programar(self, xuid: str) -> None:
        if xuid in self._programado:
            return
        self._programado.add(xuid)
        falta = self._titulo_hasta.get(xuid, 0.0) - time.monotonic()
        ticks = max(1, int(falta * 20) + 1)
        self.plugin.server.scheduler.run_task(self.plugin, lambda: self._siguiente(xuid), delay=ticks)

    def _siguiente(self, xuid: str) -> None:
        self._programado.discard(xuid)
        fila = self._fila.get(xuid)
        if not fila:
            return
        if time.monotonic() < self._titulo_hasta.get(xuid, 0.0):
            self._programar(xuid)  # mientras esperaba salió uno con ahora=True: otra vuelta
            return
        jugador = self._en_linea(xuid)  # fresco: el de antes pudo haberse ido
        if jugador is None:
            self._fila.pop(xuid, None)
            return
        while fila:
            cuando, t = fila.popleft()
            if time.monotonic() - cuando <= FILA_VENCE:
                self._mostrar(jugador, t)
                break
        if fila:
            self._programar(xuid)

    # ---------- toast ----------

    def toast(self, jugador, titulo: str, texto: str = "") -> None:
        """Aviso arriba, como un logro. Si los toasts están apagados (o fallan), va al chat."""
        if self.toasts:
            try:
                jugador.send_toast(titulo, texto)
                return
            except Exception as e:
                self.plugin.logger.warning(f"Toast falló ({e}): de aquí en adelante los avisos van al chat")
                self.toasts = False
        jugador.send_message(f"{titulo}§r {texto}".strip())

    def _en_linea(self, xuid: str):
        return next((j for j in self.plugin.server.online_players if j.xuid == xuid), None)
