#!/usr/bin/env python3
"""recetario.py — el recetario de la guía web: TODAS las recetas de Minecraft y de los addons, con sus íconos.

    .venv/bin/python scripts/recetario.py        (lo llama scripts/mapa.sh; también a mano antes de publicar)

Salida (web/proyectinescraft/guia/), partida para que el cel baje solo lo que necesita:
    datos/recetario/minecraft.json   los items y recetas de Minecraft (+ categorías y grupos tipo "cualquier tablón")
    datos/recetario/<addon>.json     los de cada addon
    datos/buscar.json                índice chiquito de TODOS los items (nombre en español e inglés) para el buscador
    datos/usos.json                  para qué sirve cada item: en qué recetas se usa (de todas las fuentes)
    iconos/<fuente>-<hash>.png       los íconos de cada fuente en UNA imagen (32×32 cada uno, 256 colores: se ve
                                     igual y pesa la mitad); el hash cambia si cambian, así el caché no estorba

De dónde sale cada cosa:
    Minecraft   las recetas, texturas y nombres oficiales de Mojang (github.com/Mojang/bedrock-samples, la
                misma copia que usa scripts/mapa.py en build/mapa/; se baja sola)
    addons      packs/terceros/<slug>/ (recipes/, items/, blocks/, texts/*.lang) de los que están en alguna
                semana de config/temporada.toml, y el pack del server (packs/zenicraft_bp)

Cómo se hace un ícono: si el item tiene textura de item, esa (16×16 → 32×32 pixelada). Si es un bloque, se
dibuja un cubito en 3D como en el inventario: la textura de arriba y dos lados "chuecos" (transformación
afín) con sombra. Las plantas, antorchas, rieles... van planas, como en el juego.
"""
import hashlib
import json
import re
import sys
import tomllib
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mapa  # noqa: E402  (para bajar las texturas de Mojang y leer JSON de Minecraft)
import temporada  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
GUIA = RAIZ / "web" / "proyectinescraft" / "guia"
SAMPLES = mapa.SAMPLES
TERCEROS = RAIZ / "packs" / "terceros"
PACK_SERVER = RAIZ / "packs" / "zenicraft_bp"
TAM = 32
COLS = 32           # íconos por fila en cada atlas

# ================================================================ nombres e ids viejos

# Algunas recetas usan ids viejos ("dye" con data 15 = harina de hueso). Se pasan al id de hoy.
DYE = {0: "ink_sac", 1: "red_dye", 2: "green_dye", 3: "cocoa_beans", 4: "lapis_lazuli", 5: "purple_dye", 6: "cyan_dye",
       7: "light_gray_dye", 8: "gray_dye", 9: "pink_dye", 10: "lime_dye", 11: "yellow_dye", 12: "light_blue_dye",
       13: "magenta_dye", 14: "orange_dye", 15: "bone_meal", 16: "black_dye", 17: "brown_dye", 18: "blue_dye", 19: "white_dye"}
ALIAS_ID = {"appleenchanted": "enchanted_golden_apple", "carrotonastick": "carrot_on_a_stick", "emptymap": "empty_map",
            "netherstar": "nether_star", "record_5": "music_disc_5", "sealantern": "sea_lantern", "log2": "acacia_log",
            "wood": "oak_wood", "banner": "white_banner", "skull": "skeleton_skull", "boat": "oak_boat",
            "chest_boat": "oak_chest_boat", "planks": "oak_planks", "log": "oak_log", "wool": "white_wool",
            "fence": "oak_fence", "stone_slab": "smooth_stone_slab", "bed": "white_bed",
            "horsearmorgold": "golden_horse_armor", "horsearmoriron": "iron_horse_armor",
            "horsearmorleather": "leather_horse_armor", "horsearmordiamond": "diamond_horse_armor",
            "muttonCooked": "cooked_mutton", "muttonRaw": "mutton", "fish": "cod", "stone_block_slab": "smooth_stone_slab",
            "stone_block_slab2": "red_sandstone_slab", "stone_block_slab3": "end_stone_brick_slab",
            "stone_block_slab4": "mossy_stone_brick_slab"}
COLORES = ["white", "orange", "magenta", "light_blue", "yellow", "lime", "pink", "gray", "light_gray", "cyan", "purple",
           "blue", "brown", "green", "red", "black"]
MADERAS = ["oak", "spruce", "birch", "jungle", "acacia", "dark_oak", "mangrove", "cherry", "pale_oak", "bamboo",
           "crimson", "warped"]
# Pociones: "minecraft:potion_type:swiftness" → nombre y textura
POCIONES = {
    "water": ("Botella de agua", "potion_bottle_drinkable"), "mundane": ("Poción mundana", "potion_bottle_drinkable"),
    "thick": ("Poción espesa", "potion_bottle_drinkable"), "awkward": ("Poción rara", "potion_bottle_drinkable"),
    "nightvision": ("Poción de visión nocturna", "potion_bottle_nightVision"),
    "invisibility": ("Poción de invisibilidad", "potion_bottle_invisibility"),
    "leaping": ("Poción de salto", "potion_bottle_jump"), "fire_resistance": ("Poción de resistencia al fuego", "potion_bottle_fireResistance"),
    "swiftness": ("Poción de rapidez", "potion_bottle_moveSpeed"), "slowness": ("Poción de lentitud", "potion_bottle_moveSlowdown"),
    "water_breathing": ("Poción de respiración acuática", "potion_bottle_waterBreathing"),
    "healing": ("Poción de curación", "potion_bottle_heal"), "harming": ("Poción de daño", "potion_bottle_harm"),
    "poison": ("Poción de veneno", "potion_bottle_poison"), "regeneration": ("Poción de regeneración", "potion_bottle_regeneration"),
    "strength": ("Poción de fuerza", "potion_bottle_damageBoost"), "weakness": ("Poción de debilidad", "potion_bottle_weakness"),
    "turtle_master": ("Poción del maestro tortuga", "potion_bottle_turtleMaster"),
    "slow_falling": ("Poción de caída lenta", "potion_bottle_slowFall"), "wind_charged": ("Poción de carga de viento", "potion_bottle_drinkable"),
    "weaving": ("Poción de tejido", "potion_bottle_drinkable"), "oozing": ("Poción de supuración", "potion_bottle_drinkable"),
    "infested": ("Poción de infestación", "potion_bottle_drinkable"),
}
# Texturas que no se llaman como el item (y no se adivinan cambiando el orden de las palabras)
TEXTURA = {
    "bow": "bow_standby", "crossbow": "crossbow_standby", "glass_bottle": "potion_bottle_empty", "name_tag": "name_tag",
    "minecart": "minecart_normal", "chest_minecart": "minecart_chest", "hopper_minecart": "minecart_hopper",
    "tnt_minecart": "minecart_tnt", "command_block_minecart": "minecart_command_block", "oak_door": "door_wood",
    "iron_door": "door_iron", "clock": "clock_item", "compass": "compass_item", "recovery_compass": "recovery_compass_item",
    "empty_map": "map_empty", "filled_map": "map_filled", "book": "book_normal", "writable_book": "book_writable",
    "written_book": "book_written", "enchanted_book": "book_enchanted", "golden_apple": "apple_golden",
    "enchanted_golden_apple": "apple_golden", "redstone": "redstone_dust", "fire_charge": "fireball", "firework_rocket": "fireworks",
    "firework_star": "fireworks_charge", "cooked_cod": "fish_cooked", "cod": "fish_raw", "salmon": "fish_salmon_raw",
    "cooked_salmon": "fish_salmon_cooked", "tropical_fish": "fish_clownfish_raw", "pufferfish": "fish_pufferfish_raw",
    "beef": "beef_raw", "cooked_beef": "beef_cooked", "porkchop": "porkchop_raw", "cooked_porkchop": "porkchop_cooked",
    "chicken": "chicken_raw", "cooked_chicken": "chicken_cooked", "mutton": "mutton_raw", "cooked_mutton": "mutton_cooked",
    "rabbit": "rabbit_raw", "cooked_rabbit": "rabbit_cooked", "melon_slice": "melon", "glistering_melon_slice": "melon_speckled",
    "pumpkin_seeds": "seeds_pumpkin", "melon_seeds": "seeds_melon", "wheat_seeds": "seeds_wheat", "beetroot_seeds": "seeds_beetroot",
    "bone_meal": "dye_powder_white", "ink_sac": "dye_powder_black", "cocoa_beans": "dye_powder_brown", "lapis_lazuli": "dye_powder_blue",
    "totem_of_undying": "totem", "nether_star": "nether_star", "snowball": "snowball", "leather_horse_armor": "leather_horse_armor",
    "carrot_on_a_stick": "carrot_on_a_stick", "warped_fungus_on_a_stick": "warped_fungus_on_a_stick",
    "heart_of_the_sea": "heartofthesea_closed", "turtle_helmet": "turtle_helmet", "phantom_membrane": "phantom_membrane",
    "dried_kelp": "dried_kelp", "sugar_cane": "reeds", "wheat": "wheat", "nether_wart": "nether_wart",
    "experience_bottle": "experience_bottle", "music_disc_5": "record_5", "disc_fragment_5": "disc_fragment_5",
    "ender_eye": "ender_eye", "ender_pearl": "ender_pearl", "blaze_powder": "blaze_powder", "magma_cream": "magma_cream",
    "fermented_spider_eye": "spider_eye_fermented", "golden_carrot": "carrot_golden", "rabbit_stew": "rabbit_stew",
    "suspicious_stew": "suspicious_stew", "honeycomb": "honeycomb", "shield": "shield", "trident": "trident",
    "skeleton_skull": "skull_skeleton", "bucket": "bucket_empty", "fishing_rod": "fishing_rod_uncast", "oak_sign": "sign",
    "dark_oak_sign": "sign_darkoak", "slime_ball": "slimeball", "turtle_scute": "turtle_shell_piece",
    "glow_ink_sac": "dye_powder_glow", "light_gray_dye": "dye_powder_silver", "dragon_breath": "dragons_breath",
    "potion": "potion_bottle_drinkable", "lodestone_compass": "lodestonecompass_item", "nautilus_shell": "nautilus",
    "water_bucket": "bucket_water", "lava_bucket": "bucket_lava", "milk_bucket": "bucket_milk",
}
# Bloques que en el inventario se ven planos (no cubo)
PLANOS = re.compile(r"(sapling|flower|tulip|orchid|allium|bluet|daisy|poppy|dandelion|cornflower|lily_of|rose|fern|short_grass|"
                    r"tall_grass|bush|torch|rail|ladder|vine|kelp|seagrass|reeds|sugar_cane|cobweb|lever|tripwire|iron_bars|"
                    r"pane|chain|sea_pickle|propagule|roots|sprouts|fungus|mushroom$|candle|pointed_dripstone|lantern|"
                    r"hanging_sign|_sign$|dead_bush|bamboo$|sweet_berry|wither_rose|spore_blossom|azalea$|glow_lichen|"
                    r"hanging_roots|pitcher|torchflower|frogspawn|small_dripleaf|big_dripleaf|cactus_flower|firefly_bush|leaf_litter)")


def leer_lang(p: Path) -> dict:
    res = {}
    if p.exists():
        for l in p.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            if "=" in l and not l.startswith("#"):
                k, v = l.split("=", 1)
                res[k.strip()] = v.split("\t")[0].split("##")[0].strip()
    return res


def ingrediente(x) -> str | None:
    """Un ingrediente de receta → "minecraft:id" o "#tag". Arregla ids viejos con data."""
    if x is None:
        return None
    if isinstance(x, str):
        partes = x.split(":")
        if len(partes) == 3 and partes[2].lstrip("-").isdigit():
            return ingrediente({"item": f"{partes[0]}:{partes[1]}", "data": int(partes[2])})
        if x.lower().startswith("minecraft:potion_type:"):
            return x.lower()
        return ingrediente({"item": x})
    if "tag" in x:
        return "#" + x["tag"]
    item = x.get("item")
    if not item:
        return None
    if ":" not in item:
        item = "minecraft:" + item
    if item.count(":") == 2 and item.rsplit(":", 1)[1].lstrip("-").isdigit():
        item, data = item.rsplit(":", 1)
        x = {**x, "item": item, "data": int(data)}
    ns, corto = item.split(":", 1)
    if ns == "minecraft":
        data = x.get("data", 0) if isinstance(x.get("data", 0), int) else 0
        if corto == "dye" and data in DYE:
            corto = DYE[data]
        elif corto in ("wool", "carpet", "concrete", "concrete_powder", "stained_glass", "stained_glass_pane",
                       "stained_hardened_clay", "shulker_box", "bed") and data and 0 <= data < 16:
            base = {"stained_hardened_clay": "terracotta"}.get(corto, corto)
            corto = f"{COLORES[data]}_{base}"
        elif corto in ("planks", "log", "wooden_slab", "fence", "boat") and data and data < 6:
            corto = f"{MADERAS[data]}_" + {"wooden_slab": "slab", "log": "log"}.get(corto, corto)
        corto = ALIAS_ID.get(corto, corto)
    return f"{ns}:{corto}"


def cantidad(x) -> int:
    return x.get("count", 1) if isinstance(x, dict) else 1


# ================================================================ recetas

ESTACIONES = {"crafting_table": "mesa", "stonecutter": "cortapiedras", "furnace": "horno", "blast_furnace": "alto_horno",
              "smoker": "ahumador", "campfire": "fogata", "soul_campfire": "fogata", "brewing_stand": "pociones",
              "smithing_table": "herreria", "cartography_table": "cartografia"}


def leer_receta(d: dict, fuente: str) -> list[dict]:
    """Un archivo de receta de Bedrock → recetas de la guía (puede salir más de una: una por estación)."""
    tipo = next((k for k in d if k.startswith("minecraft:recipe_")), None)
    if not tipo:
        return []
    r = d[tipo]
    tags = r.get("tags", ["crafting_table"])
    if "deprecated" in tags:
        return []
    salen = []

    def resultado(x):
        if isinstance(x, list):
            x = x[0]
        return [ingrediente(x), cantidad(x)]

    for tag in tags:
        est = ESTACIONES.get(tag, tag)          # estación de addon: el id de su bloque (ej. "ff:workshop_table")
        if tipo == "minecraft:recipe_shaped":
            clave = {k: ingrediente(v) for k, v in r.get("key", {}).items()}
            salen.append({"t": est, "p": r["pattern"], "k": clave, "o": resultado(r["result"]), "f": fuente})
        elif tipo == "minecraft:recipe_shapeless":
            ing = []
            for i in r.get("ingredients", []):
                ing += [ingrediente(i)] * cantidad(i)
            salen.append({"t": est if est != "mesa" else "sin_forma", "g": ing, "o": resultado(r["result"]), "f": fuente})
        elif tipo == "minecraft:recipe_furnace":
            salen.append({"t": est, "in": ingrediente(r["input"]), "o": [ingrediente(r["output"]), 1], "f": fuente})
        elif tipo == "minecraft:recipe_brewing_mix":
            salen.append({"t": "pociones", "in": ingrediente(r["input"]), "re": ingrediente(r["reagent"]),
                          "o": [ingrediente(r["output"]), 1], "f": fuente})
        elif tipo == "minecraft:recipe_smithing_transform":
            salen.append({"t": "herreria", "g": [ingrediente(r["template"]), ingrediente(r["base"]), ingrediente(r["addition"])],
                          "o": [ingrediente(r["result"]), 1], "f": fuente})
    return [s for s in salen if s["o"][0]]


# ================================================================ íconos

def afin(tex: Image.Image, datos) -> Image.Image:
    return tex.transform((TAM, TAM), Image.Transform.AFFINE, datos, resample=Image.Resampling.NEAREST)


def sombra(im: Image.Image, f: float) -> Image.Image:
    a = np.asarray(im, dtype=np.float32).copy()
    a[..., :3] *= f
    return Image.fromarray(a.clip(0, 255).astype(np.uint8), "RGBA")


def cubo(arriba: Image.Image, lado: Image.Image) -> Image.Image:
    """Cubito isométrico de 32×32 (como el ícono de un bloque en el inventario)."""
    arriba, lado = arriba.resize((16, 16), Image.Resampling.NEAREST), lado.resize((16, 16), Image.Resampling.NEAREST)
    lienzo = Image.new("RGBA", (TAM, TAM))
    # (x_entrada, y_entrada) = (a·x + b·y + c, d·x + e·y + f) para cada pixel de salida (x, y)
    izq = afin(sombra(lado, 0.82), (1, 0, 0, -0.5, 1, -8))
    der = afin(sombra(lado, 0.62), (1, 0, -16, 0.5, 1, -24))
    tope = afin(arriba, (0.5, -1, 8, 0.5, 1, -8))
    for capa in (izq, der, tope):
        lienzo.alpha_composite(capa)
    return lienzo


def plano(tex: Image.Image) -> Image.Image:
    if tex.height > tex.width:                       # animada: el primer cuadro
        tex = tex.crop((0, 0, tex.width, tex.width))
    if tex.width != 16:
        tex = tex.resize((16, 16), Image.Resampling.NEAREST)
    return tex.resize((TAM, TAM), Image.Resampling.NEAREST)


def abrir(raiz: Path, ruta: str | None):
    if not ruta:
        return None
    # algunos packs escriben la ruta con extensión ("textures/blocks/x.png") y otros sin ella
    for ext in ("", ".png", ".tga"):
        f = raiz / (ruta + ext)
        if ext == "" and f.suffix not in (".png", ".tga"):
            continue
        if f.exists():
            try:
                im = Image.open(f).convert("RGBA")
            except OSError:
                return None
            if im.height > im.width:
                im = im.crop((0, 0, im.width, im.width))
            return im
    return None


def teñir_si_gris(im: Image.Image, color=(124, 189, 107)) -> Image.Image:
    """Pasto y hojas vienen en gris (el juego los pinta con el color del bioma): les damos un verde."""
    a = np.asarray(im, dtype=np.float32)
    rgb = a[..., :3]
    if (rgb.max(axis=2) - rgb.min(axis=2))[a[..., 3] > 0].mean() < 12:
        a = a.copy()
        a[..., :3] = rgb * (np.array(color) / 255.0)
        return Image.fromarray(a.clip(0, 255).astype(np.uint8), "RGBA")
    return im


class Iconos:
    def __init__(self):
        rp = SAMPLES / "resource_pack"
        self.rp = rp
        self.archivos = {}
        for p in sorted((rp / "textures/items").rglob("*")):     # también subcarpetas (spear/, candles/...)
            if p.suffix in (".png", ".tga") and not p.stem.endswith("_mers"):
                self.archivos.setdefault(p.stem, p)
        self.por_palabras = {}
        for nombre in self.archivos:
            self.por_palabras.setdefault(tuple(sorted(nombre.lower().split("_"))), nombre)
        self.vanilla = mapa.Pack(rp)
        self.item_texture_vanilla = {}
        for k, v in mapa.cargar_json(rp / "textures/item_texture.json").get("texture_data", {}).items():
            t = v.get("textures")
            t = t[0] if isinstance(t, list) else t
            if isinstance(t, dict):
                t = t.get("path")
            if isinstance(t, str):
                self.item_texture_vanilla[k] = (rp, t)
        self.addon_items = {}      # "ns:id" → (raíz del rp, ruta de textura)
        self.addon_bloques = {}    # "ns:id" → (raíz, ruta arriba, ruta lado)
        self.listas: dict[str, list[Image.Image]] = {}
        self.indice: dict[tuple, int] = {}

    # ---- addons
    def leer_addon(self, bp: Path, rps: list[Path]):
        packs = [mapa.Pack(r) for r in rps]
        textura_item = {}
        for r in rps:
            f = r / "textures" / "item_texture.json"
            if f.exists():
                try:
                    for k, v in mapa.cargar_json(f).get("texture_data", {}).items():
                        t = v.get("textures")
                        t = t[0] if isinstance(t, list) else t
                        if isinstance(t, dict):
                            t = t.get("path")
                        if isinstance(t, str):
                            textura_item[k] = (r, t)
                except (ValueError, UnicodeDecodeError):
                    pass
        for f in bp.glob("items/**/*.json"):
            try:
                d = mapa.cargar_json(f).get("minecraft:item", {})
            except (ValueError, UnicodeDecodeError):
                continue
            ident = d.get("description", {}).get("identifier")
            comp = d.get("components", {})
            ic = comp.get("minecraft:icon") or d.get("description", {}).get("icon")
            if isinstance(ic, dict):
                ic = ic.get("texture") or (ic.get("textures") or {}).get("default")
            if ident and isinstance(ic, str) and ic in textura_item:
                self.addon_items[ident] = textura_item[ic]
            elif ident and isinstance(ic, str) and ic in self.item_texture_vanilla:   # usa una de Minecraft
                self.addon_items[ident] = self.item_texture_vanilla[ic]
            bp_bloque = comp.get("minecraft:block_placer", {})
            if ident and isinstance(bp_bloque, dict) and bp_bloque.get("block") and ident in self.addon_items:
                self.addon_items.setdefault(bp_bloque["block"], self.addon_items[ident])
        for f in bp.glob("blocks/**/*.json"):
            try:
                d = mapa.cargar_json(f).get("minecraft:block", {})
            except (ValueError, UnicodeDecodeError):
                continue
            ident = d.get("description", {}).get("identifier")
            mi = d.get("components", {}).get("minecraft:material_instances", {})
            if not ident or not isinstance(mi, dict):
                continue
            def tex(cara):
                c = mi.get(cara)
                if isinstance(c, str):
                    c = mi.get(c)
                return c.get("texture") if isinstance(c, dict) else None
            arriba, lado = tex("up") or tex("*"), tex("north") or tex("side") or tex("*")
            for p in packs + [self.vanilla]:          # algunos usan texturas de Minecraft ("stone"): al final, esas
                ra, rl = p.ruta(arriba) if arriba else None, p.ruta(lado) if lado else None
                if ra or rl:
                    self.addon_bloques[ident] = (p.raiz, (ra or rl)[0], (rl or ra)[0])
                    break

    # ---- vanilla
    def textura_item(self, corto: str):
        nombre = TEXTURA.get(corto, corto)
        if nombre in self.archivos:
            return self.archivos[nombre]
        viejo = re.sub(r"^golden_", "gold_", re.sub(r"^wooden_", "wood_", corto))   # los archivos usan los nombres viejos
        if viejo in self.archivos:
            return self.archivos[viejo]
        llave = tuple(sorted(corto.split("_")))
        if llave in self.por_palabras:
            return self.archivos[self.por_palabras[llave]]
        for c in COLORES:                                   # tintes y camas de color
            if corto == f"{c}_dye":
                for n in (f"dye_powder_{c}_new", f"dye_powder_{c}"):
                    if n in self.archivos:
                        return self.archivos[n]
            if corto == f"{c}_bed" and f"bed_{c}" in self.archivos:
                return self.archivos[f"bed_{c}"]
        for m in MADERAS:                                   # puertas, letreros, botes de cada madera
            for sufijo, nombre in (("_door", f"door_{m}"), ("_sign", f"sign_{m}"), ("_boat", f"boat_{m}"),
                                   ("_chest_boat", f"chest_boat_{m}"), ("_hanging_sign", f"{m}_hanging_sign")):
                if corto == m + sufijo and nombre in self.archivos:
                    return self.archivos[nombre]
        return None

    def textura_bloque(self, corto: str):
        b = None
        for n in (mapa.ALIAS.get(corto, corto), corto, corto.removesuffix("_slab"), corto.removesuffix("_stairs"),
                  corto.removesuffix("_wall"), corto.removesuffix("_fence"), corto.removesuffix("_fence_gate"),
                  corto.replace("_slab", "_planks").replace("_stairs", "_planks")):
            b = self.vanilla.blocks.get(n)
            if b and "textures" in b:
                break
            b = None
        if not b:
            return None
        t = b["textures"]
        if isinstance(t, str):
            arriba = lado = t
        else:
            arriba = t.get("up") or t.get("side") or next(iter(t.values()))
            lado = t.get("front") or t.get("north") or t.get("side") or t.get("south") or arriba
        ra, rl = self.vanilla.ruta(arriba), self.vanilla.ruta(lado)
        return (ra or rl, rl or ra) if (ra or rl) else None

    def icono(self, ident: str) -> Image.Image | None:
        ns, _, corto = ident.partition(":")
        if ident.startswith("minecraft:potion_type:"):
            tex = POCIONES.get(ident.rsplit(":", 1)[1].removeprefix("long_").removeprefix("strong_"), (None, "potion_bottle_drinkable"))[1]
            f = self.archivos.get(tex) or self.archivos.get("potion_bottle_drinkable")
            return plano(Image.open(f).convert("RGBA")) if f else None
        if ns != "minecraft":
            if ident in self.addon_items:
                raiz, ruta = self.addon_items[ident]
                im = abrir(raiz, ruta)
                if im:
                    return plano(im)
            if ident in self.addon_bloques:
                raiz, ra, rl = self.addon_bloques[ident]
                a, l = abrir(raiz, ra), abrir(raiz, rl)
                if a or l:
                    return cubo(a or l, l or a)
            return None
        # con textura de item propia (también puertas, camas, calderos, tolvas...) → plano, como en el juego
        plana = self.textura_item(corto)
        if plana:
            return plano(Image.open(plana).convert("RGBA"))
        tb = self.textura_bloque(corto)
        if tb:
            (ra, ta), (rl, tl) = tb
            a, l = abrir(self.vanilla.raiz, ra), abrir(self.vanilla.raiz, rl)
            if a or l:
                if "leaves" in corto or corto in ("grass_block", "grass"):
                    a = teñir_si_gris(a) if a else a
                    l = teñir_si_gris(l) if l and "leaves" in corto else l
                if PLANOS.search(corto):
                    return plano(a or l)
                return cubo(a or l, l or a)
        return None

    def indice_de(self, ident: str, fuente: str) -> int | None:
        """Índice del ícono dentro del atlas de su fuente ("minecraft" o el slug del addon)."""
        clave = (fuente, ident)
        if clave not in self.indice:
            im = self.icono(ident)
            if im is None:
                self.indice[clave] = None
            else:
                lista = self.listas.setdefault(fuente, [])
                self.indice[clave] = len(lista)
                lista.append(im)
        return self.indice[clave]

    def guardar(self, carpeta: Path) -> dict:
        """Un PNG de 256 colores por fuente. → {fuente: "iconos/<fuente>-<hash>.png"}"""
        carpeta.mkdir(parents=True, exist_ok=True)
        for viejo in carpeta.glob("*.png"):
            viejo.unlink()
        for viejo in carpeta.glob("*.webp"):
            viejo.unlink()
        res = {}
        for fuente, lista in self.listas.items():
            filas = -(-len(lista) // COLS)
            atlas = Image.new("RGBA", (COLS * TAM, max(1, filas) * TAM))
            for i, im in enumerate(lista):
                atlas.paste(im, ((i % COLS) * TAM, (i // COLS) * TAM))
            atlas = atlas.quantize(colors=256, method=Image.Quantize.FASTOCTREE)
            nombre = f"{fuente}-" + hashlib.sha1(atlas.tobytes()).hexdigest()[:10] + ".png"
            atlas.save(carpeta / nombre, optimize=True)
            res[fuente] = f"iconos/{nombre}"
        return res


# ================================================================ categorías de Minecraft

CATEGORIAS = [
    ("herramientas", "Herramientas", "minecraft:iron_pickaxe",
     r"(_pickaxe|_axe|_shovel|_hoe|shears|flint_and_steel|fishing_rod|brush|compass|clock|spyglass|lead$|bucket|bundle|map$|carrot_on_a_stick|warped_fungus_on_a_stick|name_tag)"),
    ("combate", "Armas y armadura", "minecraft:diamond_sword",
     r"(_sword|^bow$|crossbow|arrow|trident|mace|shield|_helmet|_chestplate|_leggings|_boots|horse_armor|wolf_armor|totem|wind_charge)"),
    ("comida", "Comida", "minecraft:bread",
     r"(bread|cake|cookie|_stew|_soup|cooked_|baked_potato|golden_apple|golden_carrot|pumpkin_pie|dried_kelp$|honey_bottle|sugar$|beetroot_soup|apple$|melon_slice|chorus_fruit|popped|sweet_berries|glow_berries)"),
    ("pociones", "Pociones y magia", "minecraft:brewing_stand",
     r"(potion|brewing_stand|enchanting_table|blaze_powder|magma_cream|fermented|ender_eye|glistering|experience_bottle|beacon|conduit|end_crystal|respawn_anchor)"),
    ("redstone", "Redstone y transporte", "minecraft:redstone",
     r"(redstone|repeater|comparator|piston|observer|hopper|dropper|dispenser|lever|_button|pressure_plate|tripwire|daylight|target|note_block|rail|minecart|^tnt$|_boat|_raft|saddle|lightning_rod|sculk_sensor|crafter|copper_bulb|lectern|trapped_chest)"),
    ("estaciones", "Mesas y cofres", "minecraft:crafting_table",
     r"(crafting_table|furnace|smoker|anvil|grindstone|stonecutter|loom|smithing_table|cartography_table|fletching_table|cauldron|composter|barrel|^chest$|ender_chest|shulker_box|jukebox|lodestone|bed$|campfire)"),
    ("decoracion", "Decoración", "minecraft:lantern",
     r"(banner|candle|carpet|flower_pot|lantern|_sign|painting|item_frame|armor_stand|torch|bookshelf|decorated_pot|chain|end_rod|scaffolding|ladder|_pane|bars|_door|trapdoor|fence|wall$|shelf|head$|skull)"),
    ("colores", "Colores y lana", "minecraft:red_wool",
     r"(_dye$|_wool|concrete|terracotta|stained_glass|glazed|^glass$|tinted_glass)"),
    ("materiales", "Materiales", "minecraft:iron_ingot",
     r"(_ingot|_nugget|^diamond$|^emerald$|^stick$|string|paper|^book$|leather|^coal$|charcoal|bone_meal|^bowl$|netherite_scrap|^quartz$|amethyst_shard|blaze_rod|slime_ball|honeycomb|phantom|^flint$|gunpowder|nether_star|prismarine_(shard|crystals)|resin_brick|breeze_rod|_template$)"),
]


def categoria(corto: str, es_bloque: bool) -> str:
    for cid, _, _, patron in CATEGORIAS:
        if re.search(patron, corto):
            return cid
    return "bloques" if es_bloque else "varios"


# ================================================================ todo junto

def main():
    mapa.bajar_texturas()
    t = temporada.cargar()
    abre = temporada.semana_de_addon(t)
    es = leer_lang(SAMPLES / "resource_pack/texts/es_MX.lang")
    en = leer_lang(SAMPLES / "resource_pack/texts/en_US.lang")
    meta_items = {i["name"]: i for i in json.loads((SAMPLES / "metadata/vanilladata_modules/mojang-items.json").read_text())["data_items"]}
    meta_bloques = {b["name"]: b for b in json.loads((SAMPLES / "metadata/vanilladata_modules/mojang-blocks.json").read_text())["data_items"]}
    iconos = Iconos()

    # ---- recetas de Minecraft
    recetas = []
    for f in sorted((SAMPLES / "behavior_pack/recipes").glob("*.json")):
        recetas += leer_receta(json.loads(f.read_text(encoding="utf-8")), "minecraft")

    # Recetas que Bedrock tiene programadas aparte (no vienen en bedrock-samples): las escribimos aquí
    for i, c in enumerate(COLORES):
        recetas.append({"t": "mesa", "p": ["WWW", "PPP"], "k": {"W": f"minecraft:{c}_wool", "P": "#minecraft:planks"},
                        "o": [f"minecraft:{c}_bed", 1], "f": "minecraft"})
    recetas += [
        {"t": "sin_forma", "g": ["minecraft:paper", "minecraft:gunpowder"], "o": ["minecraft:firework_rocket", 3], "f": "minecraft"},
        {"t": "mesa", "p": [" B ", "B B", " B "], "k": {"B": "minecraft:brick"}, "o": ["minecraft:decorated_pot", 1], "f": "minecraft"},
    ]

    # ---- addons de la temporada (y el pack del server)
    nombres_addon, addon_de, visibles = {}, {}, set()
    fuentes = [(slug, sorted((TERCEROS / slug).glob("bp_*")), sorted((TERCEROS / slug).glob("rp_*"))) for slug in abre]
    fuentes.append(("proyectinescraft", [PACK_SERVER], [p for p in (RAIZ / "packs" / "zenicraft_rp_base",) if p.exists()]))
    for slug, bps, rps in fuentes:
        lang_es, lang_en = {}, {}
        for r in rps:
            lang_es |= leer_lang(r / "texts" / "es_MX.lang")
            lang_en |= leer_lang(r / "texts" / "en_US.lang")
        for bp in bps:
            iconos.leer_addon(bp, rps)
            for f in sorted(bp.glob("recipes/**/*.json")):
                try:
                    recetas += leer_receta(mapa.cargar_json(f), slug)
                except (ValueError, UnicodeDecodeError, KeyError, TypeError):
                    continue
            for f in list(bp.glob("items/**/*.json")) + list(bp.glob("blocks/**/*.json")):
                try:
                    d = mapa.cargar_json(f)
                except (ValueError, UnicodeDecodeError):
                    continue
                cosa = d.get("minecraft:item") or d.get("minecraft:block") or {}
                ident = cosa.get("description", {}).get("identifier")
                if not ident:
                    continue
                addon_de.setdefault(ident, slug)
                mc = cosa.get("description", {}).get("menu_category")
                if not (isinstance(mc, dict) and (mc.get("category") == "none" or mc.get("is_hidden_in_commands"))):
                    visibles.add(ident)          # los que el juego muestra (los "none" son técnicos)
                dn = cosa.get("components", {}).get("minecraft:display_name")
                dn = dn.get("value") if isinstance(dn, dict) else dn
                nes = next((lang_es[k] for k in (f"item.{ident}.name", f"tile.{ident}.name", f"item.{ident}", dn or "") if k in lang_es), None)
                nen = next((lang_en[k] for k in (f"item.{ident}.name", f"tile.{ident}.name", f"item.{ident}", dn or "") if k in lang_en), None)
                if dn and not dn.startswith(("item.", "tile.")) and "." not in dn:
                    nes = nes or re.sub(r"§.", "", dn)
                # sin códigos de color y sin caracteres "privados" (íconos propios del addon que en la web salen □)
                limpio = lambda s: re.sub(r"[\ue000-\uf8ff]", "", re.sub(r"§.", "", s)).strip() if s else s
                nombres_addon[ident] = (limpio(nes or nen), limpio(nen or nes))

    # Las "estaciones" propias de los addons vienen como etiquetas ("kc:millstone_craft"): se pasan al bloque
    # de verdad, para que la receta diga "Piedra de molino" con su ícono
    ESTACION_ADDON = {"ff_carpentry_table": "ff:workshop_table", "utilitycraft_workbench": "utilitycraft:workbench"}
    def estacion_real(e):
        if e in ESTACION_ADDON:
            return ESTACION_ADDON[e]
        m = re.fullmatch(r"kc:(\w+)_craft", e)
        return f"kaleidoscope_cookery:{m.group(1)}" if m else e
    for r in recetas:
        r["t"] = estacion_real(r["t"])

    # recetas repetidas (mismo resultado, misma forma) fuera
    vistas, unicas = set(), []
    for r in recetas:
        firma = json.dumps({k: v for k, v in r.items() if k != "f"}, sort_keys=True)
        if firma not in vistas:
            vistas.add(firma)
            unicas.append(r)
    recetas = unicas

    # ---- los items: todo lo que aparece en alguna receta
    ids = set()
    for r in recetas:
        ids.add(r["o"][0])
        for v in list((r.get("k") or {}).values()) + list(r.get("g") or []) + [r.get("in"), r.get("re")]:
            if v and not v.startswith("#"):
                ids.add(v)
    # grupos ("cualquier tablón"): sus miembros, para que la mesa los vaya rotando
    TAGS = {
        "#minecraft:planks": [f"minecraft:{m}_planks" for m in MADERAS],
        "#minecraft:logs": [f"minecraft:{m}_log" for m in MADERAS if m not in ("bamboo", "crimson", "warped")] + ["minecraft:crimson_stem", "minecraft:warped_stem"],
        "#minecraft:wooden_slabs": [f"minecraft:{m}_slab" for m in MADERAS],
        "#minecraft:wool": [f"minecraft:{c}_wool" for c in COLORES],
        "#minecraft:coals": ["minecraft:coal", "minecraft:charcoal"],
        "#minecraft:stone_tool_materials": ["minecraft:cobblestone", "minecraft:cobbled_deepslate", "minecraft:blackstone"],
        "#minecraft:stone_crafting_materials": ["minecraft:cobblestone", "minecraft:cobbled_deepslate", "minecraft:blackstone"],
        "#minecraft:soul_fire_base_blocks": ["minecraft:soul_sand", "minecraft:soul_soil"],
        "#minecraft:mushrooms_for_stew": ["minecraft:red_mushroom", "minecraft:brown_mushroom"],
        "#minecraft:egg": ["minecraft:egg", "minecraft:blue_egg", "minecraft:brown_egg"],
        "#minecraft:metal_nuggets": ["minecraft:iron_nugget", "minecraft:gold_nugget"],
    }
    NOMBRE_TAG = {"#minecraft:planks": "Cualquier tablón", "#minecraft:logs": "Cualquier tronco",
                  "#minecraft:wooden_slabs": "Cualquier losa de madera", "#minecraft:wool": "Cualquier lana",
                  "#minecraft:coals": "Carbón o carbón vegetal", "#minecraft:stone_tool_materials": "Roca (cualquiera)",
                  "#minecraft:stone_crafting_materials": "Roca (cualquiera)", "#minecraft:soul_fire_base_blocks": "Arena o tierra de almas",
                  "#minecraft:mushrooms_for_stew": "Champiñón (rojo o café)", "#minecraft:egg": "Huevo",
                  "#minecraft:metal_nuggets": "Pepita de hierro u oro"}
    for r in recetas:
        for v in list((r.get("k") or {}).values()) + list(r.get("g") or []):
            if v and v.startswith("#") and v not in TAGS:
                TAGS[v] = []
    for miembros in TAGS.values():
        ids.update(miembros)
    # además de lo que sale en recetas: lo que se busca aunque no se craftee (minerales, drops, cosas raras),
    # con su "dónde se consigue" en guia/datos/donde.json
    ids.update(visibles)                 # el catálogo de cada addon: todo lo que trae, se craftee o no
    # lo que vende y compra la tienda del server (config/economia.toml) y lo que regala el kit: con su ícono
    eco = tomllib.loads((RAIZ / "config" / "economia.toml").read_text(encoding="utf-8"))
    ids.update(i["id"] for c in eco.get("tienda", {}).get("categoria", []) for i in c.get("item", []))
    ids.update(eco.get("vender", {}))
    ids.update(k for k, v in addon_de.items() if v == "proyectinescraft")
    donde = json.loads((GUIA / "datos" / "donde.json").read_text(encoding="utf-8"))
    ids.update(k for k in donde if not k.startswith("_"))
    ids.update(f"minecraft:{x}" for x in (
        "grass_block", "dirt", "stone", "deepslate", "netherrack", "end_stone", "coal_ore", "iron_ore", "gold_ore", "copper_ore",
        "diamond_ore", "emerald_ore", "lapis_ore", "redstone_ore", "deepslate_diamond_ore", "deepslate_iron_ore",
        "deepslate_gold_ore", "deepslate_redstone_ore", "deepslate_lapis_ore", "deepslate_emerald_ore", "nether_quartz_ore",
        "nether_gold_ore", "spawner", "bedrock", "elytra", "trident", "dragon_egg", "sponge", "end_portal_frame",
        "budding_amethyst", "turtle_egg", "sniffer_egg", "mob_spawner", "written_book", "compass", "book", "writable_book"))

    def nombre_vanilla(ident, lang):
        if ident.startswith("minecraft:potion_type:"):
            tipo = ident.rsplit(":", 1)[1]
            base = POCIONES.get(tipo.removeprefix("long_").removeprefix("strong_"), (tipo.replace("_", " "), ""))[0]
            return base + (" (larga)" if tipo.startswith("long_") else " II" if tipo.startswith("strong_") else "")
        corto = ident.split(":", 1)[1]
        cands = []
        if ident in meta_bloques:
            cands.append(meta_bloques[ident]["serialization_id"] + ".name")
        if ident in meta_items:
            cands += [meta_items[ident]["serialization_id"] + ".name", meta_items[ident]["serialization_id"]]
        cands += [f"item.{corto}.name", f"tile.{corto}.name", f"item.{corto}"]
        for c in COLORES:
            alt = {"light_blue": "lightBlue", "light_gray": "silver"}.get(c, c)
            if corto == f"{c}_dye":
                cands += [f"item.dye.{alt}_new.name", f"item.dye.{alt}.name"]
        for m in MADERAS:
            if corto == f"{m}_planks":
                cands.append(f"tile.planks.{ {'dark_oak': 'big_oak'}.get(m, m) }.name")
            if corto == f"{m}_fence":
                cands.append(f"tile.fence.{ {'dark_oak': 'big_oak'}.get(m, m) }.name" if m != "oak" else "tile.fence.name")
            if corto == f"{m}_boat":
                cands.append(f"item.boat.{ {'dark_oak': 'big_oak'}.get(m, m) }.name")
            if corto == f"{m}_chest_boat":
                cands.append(f"item.chest_boat.{ {'dark_oak': 'big_oak'}.get(m, m) }.name")
        cands += [{"bone_meal": "item.dye.white.name", "ink_sac": "item.dye.black.name", "cocoa_beans": "item.dye.brown.name",
                   "lapis_lazuli": "item.dye.blue.name", "water_bucket": "item.bucketWater.name",
                   "empty_map": "item.emptyMap.name", "disc_fragment_5": "item.disc_fragment.name",
                   "allium": "tile.red_flower.allium.name"}.get(corto, "")]
        for c in COLORES:                                           # cojines (1.26) y camas: por color
            alt = {"light_blue": "lightBlue", "light_gray": "silver"}.get(c, c)
            if corto == f"{c}_cushion":
                cands.append(f"item.cushion.{c}.name")
            if corto == f"{c}_bed":
                cands.append(f"item.bed.{alt}.name")
        cands += [{"firework_rocket": "item.fireworks.name", "decorated_pot": "tile.decorated_pot.name"}.get(corto, "")]
        for k in cands:
            if k and k in lang:
                return lang[k]
        return None

    items = {}
    for ident in sorted(ids):
        ns, _, corto = ident.partition(":")
        if ns == "minecraft":
            n_es, n_en = nombre_vanilla(ident, es), nombre_vanilla(ident, en)
            fuente = "minecraft"
        else:
            n_es, n_en = nombres_addon.get(ident, (None, None))
            fuente = addon_de.get(ident)
            if fuente is None:
                continue                      # de un addon que no está en la temporada
        bonito = corto.replace("_", " ").capitalize()
        item = {"n": n_es or n_en or bonito, "i": iconos.indice_de(ident, fuente), "a": fuente}
        if n_en and n_en != item["n"]:
            item["e"] = n_en
        if fuente == "minecraft":
            item["c"] = "pociones" if corto.startswith("potion_type") else categoria(corto, ident in meta_bloques)
        items[ident] = item
    recetas = [r for r in recetas if r["o"][0] in items]
    for e in sorted({r["t"] for r in recetas if ":" in r["t"]}):   # estaciones de addons (mesas propias)
        if e not in items and e in addon_de:
            n_es, n_en = nombres_addon.get(e, (None, None))
            items[e] = {"n": n_es or e, "i": iconos.indice_de(e, addon_de[e]), "a": addon_de[e]}
    for e in ("minecraft:crafting_table", "minecraft:furnace", "minecraft:blast_furnace", "minecraft:smoker",
              "minecraft:campfire", "minecraft:stonecutter_block", "minecraft:brewing_stand", "minecraft:smithing_table",
              "minecraft:cartography_table"):
        if e not in items and nombre_vanilla(e, es):
            items[e] = {"n": nombre_vanilla(e, es), "i": iconos.indice_de(e, "minecraft"), "a": "minecraft", "c": "estaciones"}

    atlas = iconos.guardar(GUIA / "iconos")
    salida = GUIA / "datos" / "recetario"
    if salida.exists():
        for f in salida.glob("*.json"):
            f.unlink()
    salida.mkdir(parents=True, exist_ok=True)
    escribir = lambda f, d: f.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    fuentes_usadas = sorted({x["a"] for x in items.values()})
    for fuente in fuentes_usadas:
        suyos = {k: {kk: vv for kk, vv in v.items() if kk != "a"} for k, v in items.items() if v["a"] == fuente}
        # las recetas van con la fuente de su RESULTADO (ej. una receta de un addon que da un item vanilla, con el addon)
        rec = [r for r in recetas if (items[r["o"][0]]["a"] if r["f"] == "minecraft" else r["f"]) == fuente]
        d = {"items": suyos, "recetas": [{k: v for k, v in r.items() if k != "f"} | ({"f": r["f"]} if r["f"] != fuente else {}) for r in rec]}
        if fuente == "minecraft":
            d |= {"categorias": [{"id": c, "nombre": n, "icono": i} for c, n, i, _ in CATEGORIAS]
                                + [{"id": "bloques", "nombre": "Bloques", "icono": "minecraft:stone_bricks"},
                                   {"id": "varios", "nombre": "Varios", "icono": "minecraft:bone"}],
                  "tags": {k: [m for m in v if m in items] for k, v in TAGS.items()}, "nombre_tag": NOMBRE_TAG}
        escribir(salida / f"{fuente}.json", d)
    # índice para buscar: [id, nombre, nombre en inglés, fuente, ícono, categoría]
    escribir(GUIA / "datos" / "buscar.json", {
        "atlas": atlas, "cols": COLS, "tam": TAM,
        "items": [[k, v["n"], v.get("e", ""), v["a"], -1 if v["i"] is None else v["i"], v.get("c", "")] for k, v in items.items()],
    })
    # para qué sirve cada cosa: en qué recetas se usa (máximo 80 por item: la piedra sale en cientos)
    usos = {}
    for r in recetas:
        ings = set(list((r.get("k") or {}).values()) + list(r.get("g") or []) + [r.get("in"), r.get("re")])
        for ing in ings:
            for m in (TAGS.get(ing, []) if ing and ing.startswith("#") else [ing]):
                if m and m in items and r["o"][0] != m:
                    lista = usos.setdefault(m, [])
                    if r["o"][0] not in lista and len(lista) < 80:
                        lista.append(r["o"][0])
    # dónde más se hace cada cosa (ej. un lingote vanilla que una máquina de un addon también saca): así la
    # página del item sabe qué otros archivos bajar
    hechos = {}
    for r in recetas:
        archivo = items[r["o"][0]]["a"] if r["f"] == "minecraft" else r["f"]
        if archivo != items[r["o"][0]]["a"]:
            hechos.setdefault(r["o"][0], set()).add(archivo)
    usos["_hechos"] = {k: sorted(v) for k, v in hechos.items()}
    escribir(GUIA / "datos" / "usos.json", usos)

    sin_icono = [i for i, x in items.items() if x["i"] is None]
    van = [i for i in items if i.startswith("minecraft:")]
    print(f"[+] {len(recetas)} recetas · {len(items)} items ({len(van)} de Minecraft) · {len(fuentes_usadas)} fuentes")
    print(f"[~] sin ícono: {len(sin_icono)} ({len([i for i in sin_icono if i.startswith('minecraft:')])} de Minecraft)")
    if "-v" in sys.argv:
        print("   sin ícono (Minecraft):", [i for i in sin_icono if i.startswith("minecraft:")])


if __name__ == "__main__":
    main()
