"""Dos inventarios por jugador: el del SPAWN (solo brújula + guía) y el del SURVIVAL (el de verdad).

Lo delicado aquí es no perderle cosas a nadie. Reglas:
1. Nunca se vacía un inventario sin antes haberlo GUARDADO en disco (escritura atómica).
2. Cada guardado también se agrega a un historial (para recuperar a mano si algo sale mal).
3. Después de restaurar, se vuelve a leer el inventario y se compara con lo guardado: si no es
   idéntico, se avisa en el log y el archivo NO se toca.

Cómo se guarda un item "completo" (igual que lo guarda Minecraft):
  {Name: qué item es, Count: cuántos, Damage: su "data", tag: {encantamientos, durabilidad, nombre de
   yunque, contenido de mochilas/shulkers, datos de addons...}}
OJO: en Endstone 0.11, ItemStack.nbt es SOLO el `tag`. Name/Count/Damage salen de item.type.id,
item.amount e item.data. (Hasta el 26-oct se guardaba solo item.nbt y los items regresaban vacíos.)
Lo convertimos a JSON con el TIPO de cada valor, porque NBT distingue byte/short/int/long.
"""

import json
import os
import time
import traceback
from pathlib import Path

from endstone import Player
from endstone.inventory import ItemStack
from endstone.nbt import (
    ByteArrayTag, ByteTag, CompoundTag, DoubleTag, FloatTag, IntArrayTag, IntTag, ListTag, LongTag,
    ShortTag, StringTag,
)

ESCALARES = {"ByteTag": ByteTag, "ShortTag": ShortTag, "IntTag": IntTag, "LongTag": LongTag,
             "FloatTag": FloatTag, "DoubleTag": DoubleTag, "StringTag": StringTag}
ARMADURA = ("helmet", "chestplate", "leggings", "boots")


# ---------------- NBT <-> JSON (con tipos) ----------------

def tag_a_json(tag):
    tipo = type(tag).__name__
    if tipo == "CompoundTag":
        return {"t": "C", "v": {k: tag_a_json(v) for k, v in tag.items()}}
    if tipo == "ListTag":
        # Ojo: iterar el ListTag da TAGS (con su tipo). tag.to_list() da valores de Python (dicts,
        # números...) y pierde los tipos: así reventaba con los items encantados ("ench" es una lista).
        return {"t": "L", "v": [tag_a_json(x) for x in tag]}
    if tipo in ("ByteArrayTag", "IntArrayTag"):
        return {"t": tipo, "v": [int(tag[i]) for i in range(len(tag))]}
    if tipo in ESCALARES:
        return {"t": tipo, "v": tag.value}
    raise ValueError(f"Tipo NBT no soportado: {tipo}")


def json_a_tag(obj):
    t, v = obj["t"], obj["v"]
    if t == "C":
        c = CompoundTag()
        for k, x in v.items():
            c[k] = json_a_tag(x)
        return c
    if t == "L":
        return ListTag([json_a_tag(x) for x in v])
    if t == "ByteArrayTag":
        return ByteArrayTag(v)
    if t == "IntArrayTag":
        return IntArrayTag(v)
    return ESCALARES[t](v)


def item_a_json(item: ItemStack | None):
    # Endstone devuelve un item de "aire" para una mano/armadura vacía: eso es "nada".
    if item is None or item.type.id == "minecraft:air":
        return None
    v = {"Name": {"t": "StringTag", "v": item.type.id}, "Count": {"t": "ByteTag", "v": item.amount}}
    if item.data:
        v["Damage"] = {"t": "ShortTag", "v": item.data}
    tag = tag_a_json(item.nbt)
    if tag["v"]:  # solo si trae algo (encantamientos, durabilidad, datos de addons...)
        v["tag"] = tag
    return {"t": "C", "v": v}


def json_a_item(obj) -> ItemStack | None:
    if obj is None:
        return None
    nbt = json_a_tag(obj)
    # Sin "Name" no sabemos qué item es: aire, o un archivo guardado antes del arreglo del 26-oct.
    if "Name" not in nbt:
        return None
    # Creamos el item con su tipo, cantidad y data, y luego le ponemos su `tag` encima
    item = ItemStack(nbt["Name"].value, int(nbt["Count"].value) if "Count" in nbt else 1,
                     int(nbt["Damage"].value) if "Damage" in nbt else 0)
    if "tag" in nbt:
        item.nbt = nbt["tag"]
    return item


def autoprueba() -> str:
    """Ida y vuelta de un item con nombre, descripción y cantidad: item → JSON → item.
    Corre al arrancar el plugin: si una versión nueva de Endstone cambia cómo da el NBT, se ve
    en el log ANTES de que alguien pierda sus cosas. Devuelve el resultado en texto."""
    original = ItemStack("minecraft:iron_sword", 1)
    meta = original.item_meta
    meta.display_name = "Prueba"
    meta.lore = ["linea 1", "linea 2"]
    original.set_item_meta(meta)
    pila = ItemStack("minecraft:oak_log", 37)
    llaves = sorted(original.nbt.keys())
    regreso = json_a_item(json.loads(json.dumps(item_a_json(original))))
    regreso_pila = json_a_item(json.loads(json.dumps(item_a_json(pila))))
    bien = (regreso is not None and regreso.type.id == "minecraft:iron_sword"
            and regreso.item_meta.display_name == "Prueba" and regreso.item_meta.lore == ["linea 1", "linea 2"]
            and regreso_pila is not None and regreso_pila.type.id == "minecraft:oak_log" and regreso_pila.amount == 37)
    return f"{'OK' if bien else 'FALLA'} (item.nbt trae: {llaves})"


# ---------------- el administrador ----------------

class Inventarios:
    def __init__(self, plugin, es_kit, es_kit_spawn):
        self.plugin = plugin
        self.es_kit = es_kit  # función: ¿este item NO se guarda? (kit del spawn, estrella de "volver")
        self.es_kit_spawn = es_kit_spawn  # función: ¿es la brújula o la guía? (solo existen en modo spawn)
        self.carpeta = plugin.data_folder / "inventarios"
        (self.carpeta / "historial").mkdir(parents=True, exist_ok=True)
        self._modos_archivo = plugin.data_folder / "modos.json"
        try:
            self.modos: dict = json.loads(self._modos_archivo.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            self.modos = {}

    # --- modo de cada jugador: "spawn" o "survival" ---

    def modo(self, jugador: Player) -> str | None:
        return self.modos.get(jugador.xuid)

    def _poner_modo(self, jugador: Player, modo: str) -> None:
        self.modos[jugador.xuid] = modo
        self._escribir_atomico(self._modos_archivo, json.dumps(self.modos, indent=2))

    # --- capturar / aplicar / limpiar ---

    def capturar(self, jugador: Player) -> dict:
        inv = jugador.inventory
        slots = {}
        for i in range(inv.size):
            it = inv.get_item(i)
            if it is not None and not self.es_kit(it):
                slots[str(i)] = item_a_json(it)
        datos = {"slots": slots, "mano_izq": item_a_json(inv.item_in_off_hand)}
        for parte in ARMADURA:
            datos[parte] = item_a_json(getattr(inv, parte))
        return datos

    def _capturar_o_avisar(self, jugador: Player) -> dict | None:
        """capturar(), pero si algún item no se puede leer: lo deja en el log y le avisa, en vez de
        tronar a medio camino (y sin tocar su inventario)."""
        try:
            return self.capturar(jugador)
        except Exception:
            self.plugin.logger.error(f"No pude leer el inventario de {jugador.name}:\n{traceback.format_exc()}")
            jugador.send_message("§cNo pude leer tu inventario; por seguridad no te muevo. Avísale al admin.")
            return None

    def aplicar(self, jugador: Player, datos: dict) -> None:
        inv = jugador.inventory
        sin_nombre = [i for i, obj in datos.get("slots", {}).items() if obj and "Name" not in obj.get("v", {})]
        if sin_nombre:
            self.plugin.logger.warning(f"{jugador.name}: {len(sin_nombre)} slots guardados sin nombre de item "
                                       f"(de antes del arreglo del 26-oct): no se pueden regresar")
        for i, obj in datos.get("slots", {}).items():
            inv.set_item(int(i), json_a_item(obj))
        inv.item_in_off_hand = json_a_item(datos.get("mano_izq"))
        for parte in ARMADURA:
            setattr(inv, parte, json_a_item(datos.get(parte)))

    @staticmethod
    def limpiar(jugador: Player) -> None:
        inv = jugador.inventory
        inv.clear()
        inv.item_in_off_hand = None
        for parte in ARMADURA:
            setattr(inv, parte, None)

    # --- disco ---

    @staticmethod
    def _escribir_atomico(ruta: Path, texto: str) -> None:
        # Escribimos a un temporal y luego renombramos: si el server truena a la mitad,
        # queda el archivo viejo completo o el nuevo completo, nunca uno a medias.
        tmp = ruta.with_suffix(ruta.suffix + ".tmp")
        tmp.write_text(texto, encoding="utf-8")
        os.replace(tmp, ruta)

    def _archivo(self, jugador: Player) -> Path:
        return self.carpeta / f"{jugador.xuid}.json"

    def _al_historial(self, jugador: Player, datos: dict, motivo: str) -> None:
        with (self.carpeta / "historial" / f"{jugador.xuid}.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"fecha": time.strftime("%Y-%m-%d %H:%M:%S"), "jugador": jugador.name,
                                "motivo": motivo, "datos": datos}, ensure_ascii=False) + "\n")

    def _guardar(self, jugador: Player, datos: dict, motivo: str) -> bool:
        try:
            texto = json.dumps(datos, ensure_ascii=False)
            self._escribir_atomico(self._archivo(jugador), texto)
            self._al_historial(jugador, datos, motivo)
            return True
        except Exception as e:  # disco lleno, permisos... → NO se toca el inventario
            self.plugin.logger.error(f"No pude guardar el inventario de {jugador.name}: {e}")
            return False

    def _leer(self, jugador: Player) -> dict | None:
        try:
            return json.loads(self._archivo(jugador).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None

    # --- operaciones sobre el inventario GUARDADO de survival (las usa la TIENDA, desde el spawn) ---
    # Cuando alguien está en el spawn, su inventario de survival vive en disco (y el autosave NO lo
    # toca). La tienda compra/vende ahí por xuid; los cambios se ven al volver al survival. Solo para
    # items "simples" (materiales), que se identifican por su Name. No tocar si el jugador NO está en
    # el spawn (en survival su inventario está vivo, no en disco).

    def _ruta_xuid(self, xuid: str) -> Path:
        return self.carpeta / f"{xuid}.json"

    def _leer_xuid(self, xuid: str) -> dict | None:
        try:
            return json.loads(self._ruta_xuid(xuid).read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            return None

    def _guardar_xuid(self, xuid: str, datos: dict, motivo: str) -> bool:
        try:
            self._escribir_atomico(self._ruta_xuid(xuid), json.dumps(datos, ensure_ascii=False))
            with (self.carpeta / "historial" / f"{xuid}.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps({"fecha": time.strftime("%Y-%m-%d %H:%M:%S"), "jugador": xuid,
                                    "motivo": motivo, "datos": datos}, ensure_ascii=False) + "\n")
            return True
        except Exception as e:
            self.plugin.logger.error(f"No pude guardar el inventario (xuid {xuid}): {e}")
            return False

    @staticmethod
    def _nombre_de(obj) -> str | None:
        try:
            return obj["v"]["Name"]["v"]
        except (TypeError, KeyError):
            return None

    @staticmethod
    def _count_de(obj) -> int:
        try:
            return int(obj["v"]["Count"]["v"])
        except (TypeError, KeyError, ValueError):
            return 1

    def contar_item(self, xuid: str, item_id: str) -> int:
        datos = self._leer_xuid(xuid) or {}
        return sum(self._count_de(o) for o in datos.get("slots", {}).values()
                   if self._nombre_de(o) == item_id)

    def agregar_item(self, xuid: str, item_id: str, cantidad: int, max_stack: int = 64) -> int:
        """Mete `cantidad` del item en slots vacíos del inventario principal (0..35).
        Devuelve lo que NO cupo (0 = todo entró)."""
        datos = self._leer_xuid(xuid) or {"slots": {}}
        slots = datos.setdefault("slots", {})
        ocupados = {int(i) for i in slots}
        restante = cantidad
        for i in range(36):
            if restante <= 0:
                break
            if i in ocupados:
                continue
            n = min(max_stack, restante)
            slots[str(i)] = {"t": "C", "v": {"Name": {"t": "StringTag", "v": item_id},
                                             "Count": {"t": "ByteTag", "v": n}}}
            restante -= n
        if restante != cantidad:
            self._guardar_xuid(xuid, datos, f"tienda: +{cantidad - restante} {item_id}")
        return restante

    def quitar_item(self, xuid: str, item_id: str, cantidad: int) -> int:
        """Quita hasta `cantidad` del item. Devuelve cuántos quitó de verdad."""
        datos = self._leer_xuid(xuid)
        if datos is None:
            return 0
        slots = datos.get("slots", {})
        quitado = 0
        for i in list(slots.keys()):
            if quitado >= cantidad:
                break
            obj = slots[i]
            if self._nombre_de(obj) != item_id:
                continue
            tengo = self._count_de(obj)
            quito = min(tengo, cantidad - quitado)
            if quito >= tengo:
                del slots[i]
            else:
                obj["v"]["Count"]["v"] = tengo - quito
            quitado += quito
        if quitado > 0:
            self._guardar_xuid(xuid, datos, f"tienda: -{quitado} {item_id}")
        return quitado

    # --- transiciones ---

    # El modo se escribe en disco AL INSTANTE, pero Minecraft guarda al jugador (inventario, posición)
    # solo de vez en cuando. Si el server se apaga sin guardar, al volver Minecraft lo carga como
    # estaba antes: p. ej. en el spawn con la brújula, mientras modos.json dice "survival".
    # La brújula y la guía solo existen en modo spawn: si alguien en "survival" las trae, es eso.

    def _trae_kit_spawn(self, jugador: Player) -> bool:
        inv = jugador.inventory
        return any(self.es_kit_spawn(inv.get_item(i)) for i in range(inv.size))

    def _corregir_desfase(self, jugador: Player) -> None:
        """Lo pasa a modo spawn SIN tocar su archivo: el inventario de survival bueno es el guardado,
        no lo que Minecraft le cargó. Lo que trae se anota en el historial por si acaso."""
        self.plugin.logger.warning(f"{jugador.name}: el modo decía 'survival' pero trae el kit del spawn "
                                   f"(el server se apagó sin guardar). Lo paso a 'spawn' sin tocar su inventario.")
        try:
            self._al_historial(jugador, self.capturar(jugador), "desfase: lo que traía (NO se usó)")
        except Exception as e:
            self.plugin.logger.error(f"No pude anotar el desfase de {jugador.name}: {e}")
        self._poner_modo(jugador, "spawn")

    def descartar_lo_que_trae(self, jugador: Player, motivo: str) -> None:
        """En modo spawn, quita lo que trae SIN tocar su archivo (el inventario de survival bueno es el
        guardado). Lo que traía se anota en el historial por si acaso."""
        self.plugin.logger.warning(f"{jugador.name}: {motivo}. Le quito lo que trae (queda en el historial).")
        try:
            self._al_historial(jugador, self.capturar(jugador), f"{motivo}: lo que traía (NO se usó)")
        except Exception as e:
            self.plugin.logger.error(f"No pude anotar lo que traía {jugador.name}: {e}")
        self.limpiar(jugador)

    def entrar_spawn(self, jugador: Player) -> bool:
        """Survival → spawn: guarda el inventario de survival y deja solo el kit del spawn."""
        if self.modo(jugador) == "spawn":
            return True
        if self._trae_kit_spawn(jugador):
            # Guardar ahora sobrescribiría su inventario de survival bueno con el del spawn (vacío)
            self._corregir_desfase(jugador)
            return True
        if self.modo(jugador) is None and self._leer(jugador) is None:
            datos = self._empezar_de_cero(jugador)  # jugador nuevo: lo que trae son regalos
        else:
            datos = self._capturar_o_avisar(jugador)
        if datos is None:
            return False
        if not self._guardar(jugador, datos, "al spawn"):
            jugador.send_message("§cNo pude guardar tu inventario; por seguridad no te muevo. Avísale al admin.")
            return False
        self.limpiar(jugador)
        self._poner_modo(jugador, "spawn")
        return True

    def entrar_survival(self, jugador: Player) -> bool:
        """Spawn → survival: quita el kit y regresa el inventario de survival guardado."""
        if self.modo(jugador) == "survival":
            if not self._trae_kit_spawn(jugador):
                return True
            # Si no, lo mandaríamos al survival con la brújula y sin sus cosas
            self._corregir_desfase(jugador)
        datos = self._leer(jugador)
        if datos is None:
            datos = self._empezar_de_cero(jugador)  # primera vez: llega vacío (+ el kit inicial)
            if not self._guardar(jugador, datos, "primera vez"):
                return False
        self.limpiar(jugador)
        self.aplicar(jugador, datos)
        self._poner_modo(jugador, "survival")
        self._verificar(jugador, datos)
        kit = getattr(self.plugin, "kit", None)
        if kit is not None:
            kit.entregar(jugador)  # lo que le falte del kit inicial (una vez por jugador)
        return True

    def _empezar_de_cero(self, jugador: Player) -> dict:
        """Inventario de survival VACÍO para un jugador nuevo. Lo que trae al entrar son regalos de
        los addons (libros, herramientas...): no se le guardan. Se anotan en el historial por si acaso."""
        try:
            traia = self.capturar(jugador)
            if traia["slots"]:
                self._al_historial(jugador, traia, "nuevo: lo que traía al entrar (NO se guardó)")
        except Exception as e:
            self.plugin.logger.error(f"No pude anotar lo que traía {jugador.name}: {e}")
        self.plugin.logger.info(f"{jugador.name} es nuevo: su inventario de survival empieza vacío")
        return {"slots": {}, "mano_izq": None, **{parte: None for parte in ARMADURA}}

    def _verificar(self, jugador: Player, esperado: dict) -> None:
        """Ida y vuelta: lo que quedó en el inventario debe ser idéntico a lo guardado."""
        try:
            real = self.capturar(jugador)
        except Exception:
            self.plugin.logger.error(f"No pude verificar el inventario de {jugador.name}:\n{traceback.format_exc()}")
            return
        if real == esperado:
            self.plugin.logger.info(f"Inventario de {jugador.name} restaurado ✓ ({len(esperado['slots'])} slots)")
        else:
            distintos = [k for k in set(real["slots"]) | set(esperado["slots"])
                         if real["slots"].get(k) != esperado["slots"].get(k)]
            self.plugin.logger.warning(f"Inventario de {jugador.name} NO idéntico tras restaurar. "
                                       f"Slots distintos: {distintos[:10]}. El respaldo sigue en disco.")
