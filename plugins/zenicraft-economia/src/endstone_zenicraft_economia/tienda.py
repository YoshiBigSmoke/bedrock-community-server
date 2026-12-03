"""La tienda: comprar y vender con Pines, todo con menús (sin comandos, sirve en consola).

Se abre desde la brújula del SPAWN. Ahí tu inventario de survival está guardado en disco (lo maneja
el hub), así que la tienda compra/vende sobre ÉL a través del hub (hub.inv.contar_item / agregar_item /
quitar_item). Lo que compras lo ves al saltar al pozo; lo que vendes sale de tus cosas de survival.

El dinero pasa por el plugin de economía (pagar/cobrar), que de paso refresca el marcador.
"""

from endstone import Player
from endstone.form import ActionForm, Button


class Tienda:
    def __init__(self, plugin):
        self.plugin = plugin
        self.simbolo = plugin.ajustes["economia"]["simbolo"]
        self.categorias = plugin.ajustes.get("tienda", {}).get("categoria", [])
        self.precios_venta = plugin.ajustes.get("vender", {})
        self.nombres = plugin.ajustes.get("nombres", {})

    def _hub(self):
        return self.plugin.server.plugin_manager.get_plugin("zenicraft_hub")

    def _nombre(self, item_id: str) -> str:
        return self.nombres.get(item_id, item_id.split(":")[-1].replace("_", " "))

    def _en_spawn(self, jugador: Player, hub) -> bool:
        # La tienda solo opera sobre el inventario GUARDADO, o sea cuando estás en el spawn.
        if hub is None or hub.inv.modo(jugador) != "spawn":
            jugador.send_message("§eLa tienda se abre desde el spawn (toca la brújula).")
            return False
        return True

    # ---------- menús ----------

    def abrir(self, jugador: Player) -> None:
        hub = self._hub()
        if not self._en_spawn(jugador, hub):
            return
        saldo = self.plugin.saldo(jugador)
        botones = [
            Button("§a§lComprar\n§r§8gastar Pines", icon="textures/items/emerald", on_click=self.menu_comprar),
            Button("§e§lVender\n§r§8ganar Pines", icon="textures/items/gold_ingot", on_click=self.menu_vender),
        ]
        jugador.send_form(ActionForm(
            title=f"§6§l{self.simbolo} Tienda",
            content=f"§7Tienes §e{saldo}§7 Pines.\n§8Compras y ventas son de tu inventario de survival.",
            buttons=botones))

    def _visible(self, cosa: dict, semana: int) -> bool:
        """Un item/categoría se muestra si su semana (0 = vanilla, siempre) ya está abierta."""
        return int(cosa.get("semana", 0)) <= semana

    def menu_comprar(self, jugador: Player) -> None:
        semana = self.plugin.semana_actual()
        botones = []
        for i, cat in enumerate(self.categorias):
            # Ocultamos la categoría si su semana no abrió o si no tiene ningún item visible todavía
            if not self._visible(cat, semana) or not any(self._visible(it, semana) for it in cat["item"]):
                continue
            botones.append(Button(cat["nombre"], icon=cat.get("icono"),
                                  on_click=lambda j, idx=i: self.menu_categoria(j, idx)))
        botones.append(Button("§8« Volver", on_click=self.abrir))
        jugador.send_form(ActionForm(title="§a§lComprar", content="§7¿Qué categoría?", buttons=botones))

    def menu_categoria(self, jugador: Player, idx: int) -> None:
        cat = self.categorias[idx]
        semana = self.plugin.semana_actual()
        saldo = self.plugin.saldo(jugador)
        botones = []
        for it in cat["item"]:
            if not self._visible(it, semana):
                continue
            precio = int(it["precio"])
            color = "§a" if saldo >= precio else "§c"
            botones.append(Button(f"{it['nombre']}\n§r{color}{precio} {self.simbolo}", icon=it.get("icono"),
                                  on_click=lambda j, it=it, idx=idx: self.comprar(j, it, idx)))
        botones.append(Button("§8« Volver", on_click=self.menu_comprar))
        jugador.send_form(ActionForm(title=cat["nombre"],
                                     content=f"§7Tienes §e{saldo}§7 Pines.", buttons=botones))

    def menu_vender(self, jugador: Player) -> None:
        hub = self._hub()
        if not self._en_spawn(jugador, hub):
            return
        disponibles = []
        for item_id, precio in self.precios_venta.items():
            n = hub.inv.contar_item(jugador.xuid, item_id)
            if n > 0:
                disponibles.append((item_id, int(precio), n))
        if not disponibles:
            jugador.send_message("§7Ahorita no tienes nada que la tienda compre.")
            return self.abrir(jugador)
        botones = []
        for item_id, precio, n in disponibles:
            total = precio * n
            botones.append(Button(
                f"{self._nombre(item_id)} ×{n}\n§r§eVender todo: {total} {self.simbolo} §8({precio} c/u)",
                on_click=lambda j, iid=item_id, p=precio: self.vender(j, iid, p)))
        botones.append(Button("§8« Volver", on_click=self.abrir))
        jugador.send_form(ActionForm(title="§e§lVender",
                                     content="§7Toca para vender TODO lo de ese tipo.", buttons=botones))

    # ---------- acciones ----------

    def comprar(self, jugador: Player, it: dict, idx: int) -> None:
        hub = self._hub()
        if not self._en_spawn(jugador, hub):
            return
        if not self._visible(it, self.plugin.semana_actual()):
            jugador.send_message("§eEse item todavía no está disponible.")
            return
        precio, cantidad = int(it["precio"]), int(it.get("cantidad", 1))
        item_id, max_stack = it["id"], int(it.get("max_stack", 64))
        if self.plugin.saldo(jugador) < precio:
            jugador.send_message(f"§cNo te alcanza: cuesta §e{precio}§c {self.simbolo}.")
            return self.menu_categoria(jugador, idx)
        # Cobramos primero (atómico). Luego metemos el item; si no cabe TODO, deshacemos y devolvemos.
        if not self.plugin.cobrar(jugador, precio, f"compra {item_id}x{cantidad}"):
            jugador.send_message(f"§cNo te alcanza: cuesta §e{precio}§c {self.simbolo}.")
            return self.menu_categoria(jugador, idx)
        sobra = hub.inv.agregar_item(jugador.xuid, item_id, cantidad, max_stack)
        if sobra > 0:
            entro = cantidad - sobra
            if entro > 0:
                hub.inv.quitar_item(jugador.xuid, item_id, entro)   # deshacer lo que sí entró
            self.plugin.pagar(jugador, precio, "reembolso: inventario lleno")
            jugador.send_message("§cTu inventario de survival está lleno. Te devolví los Pines.")
            return self.menu_categoria(jugador, idx)
        # Lo que salió bien va en toast (arriba); los errores sí van al chat
        self.plugin.avisos().toast(jugador, "§a✔ Compraste", f"§f{it['nombre']} §7por §e{precio} {self.simbolo}")
        self.menu_categoria(jugador, idx)   # reabrimos para seguir comprando

    def vender(self, jugador: Player, item_id: str, precio: int) -> None:
        hub = self._hub()
        if not self._en_spawn(jugador, hub):
            return
        n = hub.inv.contar_item(jugador.xuid, item_id)
        if n <= 0:
            jugador.send_message("§7Ya no tienes eso.")
            return self.menu_vender(jugador)
        quitado = hub.inv.quitar_item(jugador.xuid, item_id, n)
        if quitado <= 0:
            jugador.send_message("§cNo pude vender, intenta de nuevo.")
            return self.menu_vender(jugador)
        ganado = quitado * int(precio)
        self.plugin.pagar(jugador, ganado, f"venta {item_id}x{quitado}")
        self.plugin.avisos().toast(jugador, "§a✔ Vendiste",
                                   f"§f{quitado} × {self._nombre(item_id)} §7por §e{ganado} {self.simbolo}")
        self.menu_vender(jugador)
