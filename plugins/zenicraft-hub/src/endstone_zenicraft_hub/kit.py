"""Kit inicial: con lo que llega cada quien al survival, y NADA más.

- Los regalos que hacen los addons al entrar por primera vez (el martillo de Capytator, libros de
  instrucciones...) están apagados con parches (parches/<slug>/).
- Lo que traiga un jugador NUEVO al entrar no se guarda como su inventario de survival
  (ver Inventarios._empezar_de_cero): empieza vacío.
- Y le damos lo de [[kit_inicial]] de config.toml: UNA vez por jugador (kit_inicial.json).

Si la cosa es de un addon que todavía no abre (p. ej. el celular, en la semana 0), se le da la
primera vez que entre al survival después de que abra. Se da con /give: los items de addon se dan
así (la API nativa con ellos falla).
"""

import json
import os
import random

from endstone import Player


class KitInicial:
    def __init__(self, plugin):
        self.plugin = plugin
        self.cosas: list[dict] = plugin.ajustes.get("kit_inicial", [])
        self._archivo = plugin.data_folder / "kit_inicial.json"
        try:
            self.entregados: dict[str, list[str]] = json.loads(self._archivo.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            self.entregados = {}

    def _abierto(self, addon: str | None) -> bool:
        """¿Ese addon ya está en el server? (en alguna semana <= la actual)"""
        if not addon:
            return True
        semana = self.plugin.semana_actual()
        return any(addon in s.get("addons", [])
                   for n, s in enumerate(self.plugin.temporada["semana"], start=1) if n <= semana)

    def entregar(self, jugador: Player) -> None:
        """Le da lo que le falte del kit. Se llama cada vez que entra al survival."""
        ya = set(self.entregados.get(jugador.xuid, []))
        nuevas = []
        for cosa in self.cosas:
            if cosa["id"] in ya or not self._abierto(cosa.get("addon")):
                continue
            item = random.choice(cosa["items"])  # varios = uno al azar (cada quien su color)
            self.plugin.server.dispatch_command(self.plugin.server.command_sender,
                                                f'give "{jugador.name}" {item} {int(cosa.get("cantidad", 1))}')
            nuevas.append(cosa["id"])
        if not nuevas:
            return
        # UN aviso con todo (antes era una línea de chat por cosa: en el cel llenaba el chat)
        nombres = [c["nombre"] for c in self.cosas if c["id"] in nuevas]
        self.plugin.avisos.toast(jugador, "§aTe llegó", "§f" + "§7, §f".join(nombres))
        self.entregados[jugador.xuid] = sorted(ya | set(nuevas))
        tmp = self._archivo.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.entregados, indent=2), encoding="utf-8")
        os.replace(tmp, self._archivo)
        self.plugin.logger.info(f"Kit inicial para {jugador.name}: {', '.join(nuevas)}")
