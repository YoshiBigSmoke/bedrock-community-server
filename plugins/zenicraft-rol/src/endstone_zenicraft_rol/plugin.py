"""ZeniRol: cosas para rolear y reírse en ProyectinesCraft.

- Rocola (rocola.py): agáchate y toca un tocadiscos con la mano vacía → eliges una canción del
  server (config/rocola.toml) → la oyen todos los que estén cerca.
- Memes (memes.py): sonidos del Meme Soundboard al morir, con diamantes, comida asquerosa, el Nether y
  las bodas (config.toml [memes]).
- Bodas (bodas.py): desde la brújula del spawn (botón "Bodas" del hub) le propones matrimonio a
  otro jugador; si acepta, se entera todo el server. Casados pueden ir uno con el otro.

Sin comandos para jugadores (juegan en consola): todo por formularios.
El dinero pasa por cobrar()/pagar() del plugin de economía; el viaje al survival, por el hub.
"""

import tomllib
from importlib import resources

from endstone.plugin import Plugin

from .bodas import Bodas
from .memes import Memes
from .rocola import Rocola


class AvisosDirectos:
    """Si el hub no está (él ordena los avisos en pantalla: ver su avisos.py), cada aviso va directo."""

    @staticmethod
    def barra(jugador, texto: str, prioridad: str = "info", segundos: float = 2.0) -> bool:
        jugador.send_tip(texto)
        return True

    @staticmethod
    def titulo(jugador, titulo: str, subtitulo: str = "", entra: int = 5, dura: int = 60,
               sale: int = 15, ahora: bool = False) -> None:
        jugador.send_title(titulo, subtitulo, entra, dura, sale)

    @staticmethod
    def toast(jugador, titulo: str, texto: str = "") -> None:
        jugador.send_message(f"{titulo}§r {texto}".strip())


class ZeniRol(Plugin):
    prefix = "ZeniRol"
    api_version = "0.11"

    def on_enable(self) -> None:
        # La config y el catálogo de canciones vienen DENTRO de la wheel (viven en git)
        paquete = resources.files(__package__)
        self.ajustes = tomllib.loads(paquete.joinpath("config.toml").read_text(encoding="utf-8"))
        canciones = tomllib.loads(paquete.joinpath("rocola.toml").read_text(encoding="utf-8")).get("cancion", [])
        self.data_folder.mkdir(parents=True, exist_ok=True)

        self.rocola = Rocola(self, canciones, self.ajustes["rocola"])
        self.register_events(self.rocola)
        self.bodas = Bodas(self, self.ajustes["bodas"])
        self.register_events(self.bodas)
        self.memes = Memes(self, self.ajustes["memes"])  # sonidos meme en el survival
        self.register_events(self.memes)
        self.logger.info(f"Rol listo: rocola con {len(canciones)} canciones · "
                         f"{len(self.bodas.parejas) // 2} parejas casadas")

    # ---------- para otros plugins ----------

    def abrir_bodas(self, jugador) -> None:
        """La llama el botón "Bodas" de la brújula del hub."""
        self.bodas.abrir(jugador)

    # ---------- los otros plugins (pueden no estar: get_plugin devuelve None) ----------

    def eco(self):
        return self.server.plugin_manager.get_plugin("zenicraft_economia")

    def hub(self):
        return self.server.plugin_manager.get_plugin("zenicraft_hub")

    def avisos(self):
        """Los avisos en pantalla (barra, títulos, toasts) los ordena el hub para que no se encimen."""
        return getattr(self.hub(), "avisos", None) or AvisosDirectos
