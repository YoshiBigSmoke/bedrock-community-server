#!/usr/bin/env python3
"""mapa.py — dibuja el mapa del mundo para la web: la vista desde arriba + los lugares (estructuras y botín).

    .venv/bin/python scripts/mapa.py <carpeta_del_mundo> [--salida DIR]     (normalmente lo llama scripts/mapa.sh)

<carpeta_del_mundo> es la que tiene level.dat y db/ (una COPIA: no se lee el mundo de un server prendido).
Salida (por defecto web/proyectinescraft/mapa/datos/):
    teselas/<dim>/<zoom>/<x>_<y>.webp    cuadritos de 256 px; zoom 0 = 1 px por bloque, -1 = 2 bloques por px...
    marcadores.json                       qué hay y dónde (lo lee la página del mapa)
    vista.webp                            el overworld completo en chiquito (para la portada de la web)

Cómo está guardado un mundo de Bedrock (lo que aprendes aquí):
  · Es una base de datos LevelDB (clave → valor). Cada chunk (16×16 columnas) tiene varias claves:
    x,z [,dimensión] + un byte que dice qué es: 0x2F = un "subchunk" de 16×16×16 bloques, 0x2B = alturas y
    biomas, 0x31 = block entities (cofres, spawners...), 0x2C = versión (si existe, el chunk existe).
  · Un subchunk no guarda el nombre de cada bloque: guarda una PALETA (la lista de bloques distintos que
    hay en él, en NBT) y 4096 índices empacados en enteros de 32 bits (con los bits justos para la paleta).
  · Las entidades (aldeanos, bosses...) van aparte: "digp"+chunk dice qué ids hay en ese chunk y
    "actorprefix"+id guarda cada una.
  · Un cofre de estructura que NADIE ha abierto guarda su campo "LootTable" (de dónde saldrá su botín);
    al abrirlo se genera el botín y el campo desaparece. Así sabemos cuánto botín queda.

Qué lugares se marcan y cómo se reconocen NO está aquí: está declarado en config/mapa.toml.
Usa el venv del repo (.venv: amulet-leveldb, amulet-nbt, numpy, pillow) y las texturas oficiales de Mojang
(bedrock-samples, se bajan solas a build/mapa/) para sacar el color de cada bloque.
"""
import argparse
import json
import re
import shutil
import struct
import subprocess
import sys
import time
import tomllib
from datetime import datetime
from fnmatch import fnmatch
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
from amulet_nbt import ReadContext, load as nbt_load, load_array
from leveldb import LevelDB
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import temporada  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
CONFIG = RAIZ / "config" / "mapa.toml"
SALIDA = RAIZ / "web" / "proyectinescraft" / "mapa" / "datos"
CACHE = RAIZ / "build" / "mapa"
SAMPLES = CACHE / "bedrock-samples"
SAMPLES_TAG = "v1.26.50.4"        # texturas de la versión de BDS que usamos (Endstone 0.11.14 = 1.26.52; desde el 28-oct el server va en 0.11.15 = 1.26.60)
TERCEROS = RAIZ / "packs" / "terceros"

TESELA = 256
ZOOM_MIN = -4                     # 1 px = 16 bloques
DIMS = {"overworld": 0, "nether": 1}
FONDO = (20, 15, 34)              # --noche de la web: lo que no se ha generado

# ================================================================ colores de los bloques

# Nombres que cambiaron en el juego pero blocks.json de Mojang todavía usa el viejo
ALIAS = {"grass_block": "grass", "dirt_path": "grass_path", "lily_pad": "waterlily", "short_grass": "tallgrass",
         "tall_grass": "double_plant", "large_fern": "double_plant", "sugar_cane": "reeds", "iron_chain": "chain",
         "sea_lantern": "seaLantern", "trip_wire": "tripWire"}
INVISIBLES = {"air", "cave_air", "void_air", "structure_void", "barrier", "light_block", "light", "border_block"}
INVISIBLES |= {f"light_block_{i}" for i in range(16)}
AGUA = {"water", "flowing_water"}
# Texturas grises que el juego pinta con el color del bioma
TINTE_PASTO = {"grass", "grass_block", "short_grass", "tallgrass", "tall_grass", "fern", "large_fern", "reeds",
               "sugar_cane", "bush", "double_plant"}
TINTE_HOJA = {"oak_leaves", "jungle_leaves", "acacia_leaves", "dark_oak_leaves", "mangrove_leaves", "vine"}
TINTE_FIJO = {"birch_leaves": "birch", "spruce_leaves": "evergreen"}   # colormap con un solo color
TIPO = {"normal": 0, "pasto": 1, "hoja": 2, "agua": 3}


def cargar_json(p: Path):
    """JSON de Minecraft: aguanta comentarios // y /* */ y comas de más."""
    t = p.read_text(encoding="utf-8-sig", errors="replace")
    t = re.sub(r"/\*.*?\*/", "", t, flags=re.S)
    t = re.sub(r"(?m)^\s*//.*$", "", t)
    t = re.sub(r",(\s*[}\]])", r"\1", t)
    return json.loads(t)


def bajar_texturas():
    """Clona SOLO lo necesario de github.com/Mojang/bedrock-samples (unos 25 MB), en la versión fija."""
    if (SAMPLES / "resource_pack" / "blocks.json").exists() and (SAMPLES / "behavior_pack" / "recipes").exists():
        return
    print(f"[~] Bajando texturas de Mojang ({SAMPLES_TAG}) a {SAMPLES} ...")
    CACHE.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "clone", "-q", "--depth", "1", "--branch", SAMPLES_TAG, "--filter=blob:none",
                    "--sparse", "https://github.com/Mojang/bedrock-samples.git", str(SAMPLES)], check=True)
    subprocess.run(["git", "-C", str(SAMPLES), "sparse-checkout", "set", "--no-cone",
                    "/resource_pack/blocks.json", "/resource_pack/textures/terrain_texture.json",
                    "/resource_pack/textures/blocks/", "/resource_pack/textures/colormap/",
                    "/resource_pack/biomes/", "/behavior_pack/biomes/",
                    # para el recetario de la guía (scripts/recetario.py)
                    "/behavior_pack/recipes/", "/resource_pack/textures/items/", "/resource_pack/textures/item_texture.json",
                    "/resource_pack/texts/", "/metadata/vanilladata_modules/"], check=True)


class Pack:
    """Las texturas de un resource pack: blocks.json + terrain_texture.json + las imágenes."""

    def __init__(self, raiz: Path):
        self.raiz = raiz
        self.blocks = cargar_json(raiz / "blocks.json") if (raiz / "blocks.json").exists() else {}
        tt = raiz / "textures" / "terrain_texture.json"
        self.tt = cargar_json(tt).get("texture_data", {}) if tt.exists() else {}

    def ruta(self, corto: str):
        """Nombre corto de textura → (ruta sin extensión, tinte). None si no la tiene."""
        e = self.tt.get(corto)
        if not e:
            return None
        tex = e.get("textures", e)
        if isinstance(tex, list):
            tex = tex[0] if tex else None
        tinte = None
        if isinstance(tex, dict):
            if "variations" in tex:
                tex = tex["variations"][0]
            tinte = tex.get("tint_color") or tex.get("overlay_color")
            tex = tex.get("path")
        return (tex, tinte) if isinstance(tex, str) else None


class Colores:
    """Color (promedio de la textura de arriba) de cada bloque: vanilla + addons."""

    def __init__(self):
        self.vanilla = Pack(SAMPLES / "resource_pack")
        self.packs = [self.vanilla]
        self.de_addon = {}            # "ns:bloque" → (pack, textura corta) o color del componente map_color
        for rp in sorted(TERCEROS.glob("*/rp_*")):
            self.packs.append(Pack(rp))
        for bp in sorted(TERCEROS.glob("*/bp_*")):
            self._leer_bloques_bp(bp)
        self.promedios = {}
        self.faltan = {}

    def _leer_bloques_bp(self, bp: Path):
        rps = [Pack(rp) for rp in bp.parent.glob("rp_*")]
        for f in bp.glob("blocks/**/*.json"):
            try:
                d = cargar_json(f).get("minecraft:block", {})
            except (ValueError, UnicodeDecodeError):
                continue
            ident = d.get("description", {}).get("identifier")
            comp = d.get("components", {})
            if not ident:
                continue
            mc = comp.get("minecraft:map_color")
            if isinstance(mc, dict):
                mc = mc.get("color")
            if isinstance(mc, str) and mc.startswith("#"):
                self.de_addon[ident] = self._hex(mc)
                continue
            mi = comp.get("minecraft:material_instances", {})
            cara = mi.get("up") or mi.get("*") or next(iter(mi.values()), None)
            if isinstance(cara, str):            # "up": "nombre_de_otra_instancia"
                cara = mi.get(cara)
            if isinstance(cara, dict) and cara.get("texture"):
                for rp in rps:
                    r = rp.ruta(cara["texture"])
                    if r:
                        self.de_addon[ident] = (rp, r)
                        break

    @staticmethod
    def _hex(h: str):
        h = h.lstrip("#")
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))

    def promedio(self, raiz: Path, ruta: str):
        clave = (raiz, ruta)
        if clave not in self.promedios:
            rgb = None
            for ext in (".png", ".tga"):
                f = raiz / (ruta + ext)
                if f.exists():
                    im = np.asarray(Image.open(f).convert("RGBA"), dtype=np.float32)
                    if im.shape[0] > im.shape[1]:          # animada (agua, lava, fuego): primer cuadro
                        im = im[: im.shape[1]]
                    a = im[..., 3:4] / 255.0
                    if a.sum() > 0:
                        rgb = tuple(((im[..., :3] * a).sum((0, 1)) / a.sum()).tolist())
                    break
            self.promedios[clave] = rgb
        return self.promedios[clave]

    def _vanilla(self, nombre: str):
        for n in (ALIAS.get(nombre, nombre), nombre, nombre.removesuffix("_slab"), nombre.removesuffix("_slab") + "s",
                  nombre.replace("_double_slab", ""), nombre.removesuffix("_stairs")):
            b = self.vanilla.blocks.get(n)
            if b and "textures" in b:
                t = b["textures"]
                if isinstance(t, dict):
                    t = t.get("up") or t.get("side") or next(iter(t.values()))
                r = self.vanilla.ruta(t)
                if r:
                    return self.vanilla, r
        return None

    def color(self, nombre_completo: str):
        """→ (rgb, tipo de tinte)."""
        ns, _, nombre = nombre_completo.partition(":")
        if ns == "minecraft":
            r = self._vanilla(nombre)
        else:
            r = self.de_addon.get(nombre_completo)
            if isinstance(r, tuple) and len(r) == 3 and isinstance(r[0], int):
                return r, TIPO["normal"]
            if r is None:                        # algunos addons ponen sus bloques en blocks.json
                for p in self.packs[1:]:
                    b = p.blocks.get(nombre_completo) or p.blocks.get(nombre)
                    if b and isinstance(b.get("textures"), (str, dict)):
                        t = b["textures"]
                        t = t if isinstance(t, str) else (t.get("up") or next(iter(t.values())))
                        if p.ruta(t):
                            r = (p, p.ruta(t))
                            break
        if r is None:
            self.faltan[nombre_completo] = self.faltan.get(nombre_completo, 0) + 1
            return (128, 128, 128), TIPO["normal"]
        pack, (ruta, tinte) = r
        rgb = self.promedio(pack.raiz, ruta) or (128, 128, 128)
        if tinte:
            rgb = tuple(a * b / 255 for a, b in zip(rgb, self._hex(tinte)))
        if nombre in AGUA:
            return rgb, TIPO["agua"]
        if nombre in TINTE_PASTO:
            return rgb, TIPO["pasto"]
        if nombre in TINTE_HOJA:
            return rgb, TIPO["hoja"]
        if nombre in TINTE_FIJO:
            mapa = np.asarray(Image.open(SAMPLES / f"resource_pack/textures/colormap/{TINTE_FIJO[nombre]}.png").convert("RGB"))
            t = mapa.reshape(-1, 3).mean(0)
            rgb = tuple(a * b / 255 for a, b in zip(rgb, t))
        return rgb, TIPO["normal"]


# ================================================================ biomas

# Bedrock guarda el bioma como NÚMERO y no trae la tabla: esta es la de la wiki (validada contra los
# nombres de behavior_pack/biomes de Mojang). Los que falten salen con los colores por defecto.
BIOMAS = {
    0: "ocean", 1: "plains", 2: "desert", 3: "extreme_hills", 4: "forest", 5: "taiga", 6: "swampland", 7: "river",
    8: "hell", 9: "the_end", 10: "legacy_frozen_ocean", 11: "frozen_river", 12: "ice_plains", 13: "ice_mountains",
    14: "mushroom_island", 15: "mushroom_island_shore", 16: "beach", 17: "desert_hills", 18: "forest_hills",
    19: "taiga_hills", 20: "extreme_hills_edge", 21: "jungle", 22: "jungle_hills", 23: "jungle_edge",
    24: "deep_ocean", 25: "stone_beach", 26: "cold_beach", 27: "birch_forest", 28: "birch_forest_hills",
    29: "roofed_forest", 30: "cold_taiga", 31: "cold_taiga_hills", 32: "mega_taiga", 33: "mega_taiga_hills",
    34: "extreme_hills_plus_trees", 35: "savanna", 36: "savanna_plateau", 37: "mesa", 38: "mesa_plateau_stone",
    39: "mesa_plateau", 40: "warm_ocean", 41: "deep_warm_ocean", 42: "lukewarm_ocean", 43: "deep_lukewarm_ocean",
    44: "cold_ocean", 45: "deep_cold_ocean", 46: "frozen_ocean", 47: "deep_frozen_ocean", 48: "bamboo_jungle",
    49: "bamboo_jungle_hills", 129: "sunflower_plains", 130: "desert_mutated", 131: "extreme_hills_mutated",
    132: "flower_forest", 133: "taiga_mutated", 134: "swampland_mutated", 140: "ice_plains_spikes",
    149: "jungle_mutated", 151: "jungle_edge_mutated", 155: "birch_forest_mutated",
    156: "birch_forest_hills_mutated", 157: "roofed_forest_mutated", 158: "cold_taiga_mutated",
    160: "redwood_taiga_mutated", 161: "redwood_taiga_hills_mutated", 162: "extreme_hills_plus_trees_mutated",
    163: "savanna_mutated", 164: "savanna_plateau_mutated", 165: "mesa_bryce", 166: "mesa_plateau_stone_mutated",
    167: "mesa_plateau_mutated", 178: "soulsand_valley", 179: "crimson_forest", 180: "warped_forest",
    181: "basalt_deltas", 182: "jagged_peaks", 183: "frozen_peaks", 184: "snowy_slopes", 185: "grove",
    186: "meadow", 187: "lush_caves", 188: "dripstone_caves", 189: "stony_peaks", 190: "deep_dark",
    191: "mangrove_swamp", 192: "cherry_grove", 193: "pale_garden",
}


def tablas_de_biomas():
    """Tres tablas (número de bioma → RGB): pasto, hojas y agua. Salen de los archivos de Mojang:
    resource_pack/biomes/*.client_biome.json (colores) y behavior_pack/biomes/*.biome.json (clima)."""
    mapas = {p.stem: np.asarray(Image.open(p).convert("RGB")) for p in (SAMPLES / "resource_pack/textures/colormap").glob("*.png")}

    def de_mapa(nombre_mapa, temp, lluvia):
        m = mapas.get(nombre_mapa, mapas["grass"])
        t = min(max(temp, 0.0), 1.0)
        ll = min(max(lluvia, 0.0), 1.0) * t
        return m[int((1 - ll) * (m.shape[0] - 1)), int((1 - t) * (m.shape[1] - 1))]

    pasto = np.tile(np.array([121, 192, 90], np.float32), (256, 1))
    hoja = np.tile(np.array([89, 174, 48], np.float32), (256, 1))
    agua = np.tile(np.array([68, 175, 245], np.float32), (256, 1))
    for num, nombre in BIOMAS.items():
        cli = SAMPLES / f"resource_pack/biomes/{nombre}.client_biome.json"
        srv = SAMPLES / f"behavior_pack/biomes/{nombre}.biome.json"
        clima = {}
        if srv.exists():
            clima = cargar_json(srv)["minecraft:biome"]["components"].get("minecraft:climate", {})
        temp, lluvia = clima.get("temperature", 0.8), clima.get("downfall", 0.4)
        comp = cargar_json(cli)["minecraft:client_biome"]["components"] if cli.exists() else {}
        for tabla, clave, mapa_def in ((pasto, "minecraft:grass_appearance", "grass"),
                                       (hoja, "minecraft:foliage_appearance", "foliage")):
            c = comp.get(clave, {}).get("color")
            if isinstance(c, str):
                tabla[num] = Colores._hex(c)
            elif isinstance(c, dict) and "color_map" in c:
                tabla[num] = de_mapa(c["color_map"], temp, lluvia)
            else:
                tabla[num] = de_mapa(mapa_def, temp, lluvia)
        sup = comp.get("minecraft:water_appearance", {}).get("surface_color")
        if sup:
            agua[num] = Colores._hex(sup)
    return pasto, hoja, agua


# ================================================================ leer la LevelDB

def desempacar(data: bytes, pos: int):
    """Arreglo empacado de 4096 valores (formato de paleta de Bedrock).
    Regresa (índices[x][z][y] o None, bits, nueva posición). bits = -1: "igual que el anterior"."""
    cab = data[pos]
    pos += 1
    if cab == 0xFF:
        return None, -1, pos
    bits = cab >> 1
    if bits == 0:
        return None, 0, pos
    por_palabra = 32 // bits
    n = -(-4096 // por_palabra)
    palabras = np.frombuffer(data, "<u4", n, pos)
    desp = np.arange(por_palabra, dtype=np.uint32) * bits
    idx = ((palabras[:, None] >> desp) & ((1 << bits) - 1)).reshape(-1)[:4096]
    return idx.reshape(16, 16, 16), bits, pos + 4 * n


def nbt_lista(data: bytes):
    """Varios NBT seguidos (así se guardan los block entities de un chunk)."""
    out, pos = [], 0
    while pos < len(data):
        ctx = ReadContext()
        try:
            out.append(nbt_load(data[pos:], little_endian=True, read_context=ctx).compound)
        except Exception:
            break
        pos += ctx.offset
    return out


def subchunk(data: bytes):
    """Un subchunk → (índices[x][z][y] o None, lista de nombres de bloque de la paleta). Solo la capa 0."""
    ver = data[0]
    if ver not in (8, 9):
        return None, []
    pos = 3 if ver == 9 else 2
    idx, bits, pos = desempacar(data, pos)
    if bits == 0:
        n = 1
    else:
        n = struct.unpack_from("<I", data, pos)[0]
        pos += 4
    ctx = ReadContext()
    pal = load_array(data[pos:], count=n, little_endian=True, read_context=ctx)
    return idx, [str(p.compound.get_string("name").py_str) for p in pal]


def biomas_3d(data: bytes, cy_min: int):
    """Data3D: 512 bytes de alturas + biomas por subchunk desde abajo. → {cy: arreglo[x][z][y]}."""
    pos, cy, previo, capas = 512, cy_min, None, {}
    while pos < len(data) and cy < cy_min + 32:
        idx, bits, pos = desempacar(data, pos)
        if bits == -1:
            capas[cy] = previo
        elif bits == 0:
            v = struct.unpack_from("<I", data, pos)[0]
            pos += 4
            capas[cy] = previo = np.full((16, 16, 16), v, np.int32)
        else:
            n = struct.unpack_from("<I", data, pos)[0]
            pos += 4
            capas[cy] = previo = np.frombuffer(data, "<i4", n, pos)[idx]
            pos += 4 * n
        cy += 1
    return capas


class Mundo:
    def __init__(self, carpeta: Path):
        self.db = LevelDB(str(carpeta / "db"), create_if_missing=False)

    def clave(self, cx, cz, dim, tag, extra=b""):
        return struct.pack("<ii", cx, cz) + (struct.pack("<i", dim) if dim else b"") + bytes([tag]) + extra

    def get(self, k):
        try:
            return self.db.get(k)
        except Exception:
            return None

    def chunks(self):
        """{dim: [(cx, cz), ...]} de los chunks TERMINADOS. Un chunk existe si tiene la clave de versión
        (0x2C); además el juego anota en 0x36 si ya le puso árboles, flores, etc. (2 = terminado). Los de
        la orilla de lo explorado se quedan a medias (solo piedra) y se verían como franjas grises."""
        res = {d: [] for d in DIMS.values()}
        for k, v in self.db.iterate():
            if len(k) == 9 and k[8] == 0x36:
                d, xz = 0, k[:8]
            elif len(k) == 13 and k[12] == 0x36:
                d, xz = struct.unpack("<i", k[8:12])[0], k[:8]
            else:
                continue
            if d in res and len(v) >= 4 and struct.unpack_from("<i", v)[0] == 2:
                res[d].append(struct.unpack("<ii", xz))
        return res

    def entidades(self):
        """Todas las entidades guardadas: (dim, nbt). Solo se lee el NBT de las que interesan (filtro rápido
        por texto antes de leerlo: leer el NBT de miles de items tirados sería lento)."""
        for k, v in self.db.iterate(b"digp", b"digq"):
            dim = struct.unpack("<i", k[12:16])[0] if len(k) >= 16 else 0
            for i in range(0, len(v), 8):
                raw = self.get(b"actorprefix" + v[i:i + 8])
                if raw:
                    yield dim, raw


# ================================================================ dibujar

class Dibujo:
    """El dibujo de una dimensión: por cada columna, el bloque de arriba, su altura, el bioma y el agua."""

    def __init__(self, lista, colores: Colores, techo=None):
        xs = [c[0] for c in lista]
        zs = [c[1] for c in lista]
        self.cx0, self.cz0 = min(xs), min(zs)
        self.W, self.H = (max(xs) - self.cx0 + 1) * 16, (max(zs) - self.cz0 + 1) * 16
        # Todo en enteros chicos: un mundo de ±2000 son 16 millones de columnas
        self.alto = np.full((self.H, self.W), -9999, np.int16)
        self.color = np.zeros((self.H, self.W, 3), np.uint8)
        self.tipo = np.zeros((self.H, self.W), np.uint8)
        self.fondo = np.zeros((self.H, self.W, 3), np.uint8)     # lo que se ve bajo el agua
        self.prof = np.zeros((self.H, self.W), np.uint8)
        self.bioma = np.zeros((self.H, self.W), np.uint8)
        self.colores = colores
        self.techo = techo
        self.gids = {}
        self.rgb, self.tipos, self.vis, self.agua = [], [], [], []

    def gid(self, nombre):
        g = self.gids.get(nombre)
        if g is None:
            g = self.gids[nombre] = len(self.rgb)
            corto = nombre.partition(":")[2]
            vis = corto not in INVISIBLES
            rgb, tipo = self.colores.color(nombre) if vis else ((0, 0, 0), 0)
            self.rgb.append(rgb)
            self.tipos.append(tipo)
            self.vis.append(vis)
            self.agua.append(tipo == TIPO["agua"])
        return g

    def columnas(self, mundo: Mundo, cx, cz, dim, cy_min, cy_max):
        """Bloques del chunk como gids[x][z][y_relativo], de cy_min a cy_max (subchunks que faltan = aire)."""
        aire = self.gid("minecraft:air")
        g = np.full((16, 16, (cy_max - cy_min + 1) * 16), aire, np.int32)
        for cy in range(cy_min, cy_max + 1):
            data = mundo.get(mundo.clave(cx, cz, dim, 0x2F, struct.pack("b", cy)))
            if not data:
                continue
            idx, nombres = subchunk(data)
            if not nombres:
                continue
            gl = np.array([self.gid(n) for n in nombres], np.int32)
            y0 = (cy - cy_min) * 16
            g[:, :, y0:y0 + 16] = gl[0] if idx is None else gl[np.minimum(idx, len(gl) - 1)]
        return g

    def chunk(self, mundo: Mundo, cx, cz, dim, cy_min, cy_max):
        vis_t, agua_t = np.array(self.vis), np.array(self.agua)
        if self.techo is None:
            # overworld: del cielo para abajo. Para no leer los 24 subchunks, primero buscamos el más alto
            arriba = cy_max
            while arriba > cy_min and not mundo.get(mundo.clave(cx, cz, dim, 0x2F, struct.pack("b", arriba))):
                arriba -= 1
            abajo = max(cy_min, arriba - 5)
            g = self.columnas(mundo, cx, cz, dim, abajo, arriba)
            vis_t, agua_t = np.array(self.vis), np.array(self.agua)
            vis = vis_t[g]
            y_top = vis.shape[2] - 1 - np.argmax(vis[:, :, ::-1], axis=2)
            hay = vis.any(axis=2)
            if not hay.all() and abajo > cy_min:     # columnas huecas (cañones profundos): leer todo
                g = self.columnas(mundo, cx, cz, dim, cy_min, arriba)
                abajo = cy_min
                vis_t, agua_t = np.array(self.vis), np.array(self.agua)
                vis = vis_t[g]
                y_top = vis.shape[2] - 1 - np.argmax(vis[:, :, ::-1], axis=2)
                hay = vis.any(axis=2)
        else:
            # Nether: hay techo de bedrock. Cortamos a la altura `techo`: bajamos hasta encontrar aire y
            # el primer bloque debajo de ese aire es el "piso" que se dibuja.
            abajo = cy_min
            g = self.columnas(mundo, cx, cz, dim, cy_min, cy_max)
            vis_t, agua_t = np.array(self.vis), np.array(self.agua)
            vis = vis_t[g]
            ys = np.arange(vis.shape[2])
            corte = self.techo - cy_min * 16
            aire = ~vis & (ys <= corte)
            hay_aire = aire.any(axis=2)
            y_aire = vis.shape[2] - 1 - np.argmax(aire[:, :, ::-1], axis=2)
            debajo = vis & (ys < y_aire[..., None])
            hay = debajo.any(axis=2) & hay_aire
            y_top = np.where(hay, vis.shape[2] - 1 - np.argmax(debajo[:, :, ::-1], axis=2), corte)
            hay = np.ones_like(hay)
        top = np.take_along_axis(g, y_top[..., None], 2)[..., 0]
        es_agua = agua_t[top] & hay
        # fondo bajo el agua (hasta 24 bloques)
        solido = vis & ~agua_t[g]
        ys = np.arange(vis.shape[2])
        solido &= ys < y_top[..., None]
        hay_fondo = solido.any(axis=2)
        y_fondo = vis.shape[2] - 1 - np.argmax(solido[:, :, ::-1], axis=2)
        fondo = np.take_along_axis(g, y_fondo[..., None], 2)[..., 0]
        prof = np.where(es_agua, np.where(hay_fondo, y_top - y_fondo, 24), 0)

        rgb_t, tipo_t = np.array(self.rgb, np.float32), np.array(self.tipos, np.uint8)
        px, pz = (cx - self.cx0) * 16, (cz - self.cz0) * 16
        sl = (slice(pz, pz + 16), slice(px, px + 16))
        y_abs = y_top + abajo * 16
        self.alto[sl] = np.where(hay, y_abs, -9999).T
        self.color[sl] = np.clip(rgb_t[top], 0, 255).astype(np.uint8).transpose(1, 0, 2)
        self.tipo[sl] = np.where(hay, tipo_t[top], 0).T
        self.fondo[sl] = np.clip(rgb_t[fondo], 0, 255).astype(np.uint8).transpose(1, 0, 2)
        self.prof[sl] = np.clip(prof, 0, 255).T
        # bioma a la altura del bloque de arriba
        d3 = mundo.get(mundo.clave(cx, cz, dim, 0x2B))
        if d3:
            capas = biomas_3d(d3, cy_min)
            cys = np.clip(y_abs // 16, cy_min, cy_min + len(capas) - 1)
            bio = np.zeros((16, 16), np.int32)
            for c in np.unique(cys):
                capa = capas.get(int(c))
                if capa is None:
                    continue
                m = cys == c
                xi, zi = np.nonzero(m)
                bio[xi, zi] = capa[xi, zi, y_abs[xi, zi] % 16]
            self.bioma[sl] = np.clip(bio, 0, 255).T

    def imagen(self, biomas) -> np.ndarray:
        """RGBA final: tintes de bioma + agua con profundidad + relieve (sombra con el vecino de arriba).
        Se hace por franjas de filas para no gastar gigas de memoria en mundos grandes."""
        rgba = np.zeros((self.H, self.W, 4), np.uint8)
        for f0 in range(0, self.H, 512):
            f1 = min(self.H, f0 + 512)
            rgba[f0:f1] = self._franja(biomas, f0, f1)
        return rgba

    def _franja(self, biomas, f0, f1) -> np.ndarray:
        pasto, hoja, agua = biomas
        b = self.bioma[f0:f1]
        img = self.color[f0:f1].astype(np.float32)
        tipo = self.tipo[f0:f1]
        # la textura del pasto es gris (~60% de brillo) y apaga el color del bioma: lo compensamos
        for t, tabla, avivar in ((TIPO["pasto"], pasto, 1.32), (TIPO["hoja"], hoja, 1.18)):
            m = tipo == t
            img[m] *= tabla[b[m]] / 255.0 * avivar
        prof = self.prof[f0:f1].astype(np.float32)
        aguas = prof > 0
        # el agua: su color de bioma sobre el fondo; más profunda = más agua y menos fondo
        a = np.clip(0.42 + prof * 0.045, 0.42, 0.88)[..., None]
        fondo = self.fondo[f0:f1].astype(np.float32)
        img[aguas] = (agua[b] * 0.85 * a + fondo * (1 - a))[aguas]
        # relieve tipo mapa de Minecraft: más claro si sube respecto al norte/oeste, más oscuro si baja
        h = self.alto[f0:f1].astype(np.float32)
        arriba = self.alto[f0 - 1:f0].astype(np.float32) if f0 > 0 else h[:1]
        hn = np.vstack([arriba, h[:-1]])
        ho = np.hstack([h[:, :1], h[:, :-1]])
        d = np.clip(h - hn, -6, 6) * 0.05 + np.clip(h - ho, -6, 6) * 0.025
        sombra = np.clip(1 + d, 0.7, 1.22)
        filas, cols = np.indices(h.shape)
        sombra[aguas] = (1.0 + ((filas + f0 + cols) % 2) * 0.03)[aguas]   # leve tramado en el agua
        img *= sombra[..., None]
        out = np.zeros((f1 - f0, self.W, 4), np.uint8)
        out[..., :3] = np.clip(img, 0, 255)
        out[..., 3] = np.where(h > -9999, 255, 0)
        return out


def teselas(rgba: np.ndarray, x0: int, z0: int, carpeta: Path) -> dict:
    """Corta la imagen en teselas de 256 px para cada zoom (0 = 1 bloque por px; -1, -2... alejado).
    x0, z0 = coordenadas (en bloques) de la esquina de arriba a la izquierda de la imagen."""
    escala_max = 2 ** -ZOOM_MIN
    paso = TESELA * escala_max
    # alinear a teselas del zoom más alejado
    ax0, az0 = (x0 // paso) * paso, (z0 // paso) * paso
    ax1 = -(-(x0 + rgba.shape[1]) // paso) * paso
    az1 = -(-(z0 + rgba.shape[0]) // paso) * paso
    lienzo = np.zeros((az1 - az0, ax1 - ax0, 4), np.uint8)
    lienzo[z0 - az0:z0 - az0 + rgba.shape[0], x0 - ax0:x0 - ax0 + rgba.shape[1]] = rgba
    im = Image.fromarray(lienzo, "RGBA")
    n = 0
    for z in range(0, ZOOM_MIN - 1, -1):
        f = 2 ** -z
        nivel = im if f == 1 else im.reduce(f)
        dz = carpeta / str(z)
        dz.mkdir(parents=True, exist_ok=True)
        t0x, t0y = ax0 // f // TESELA, az0 // f // TESELA
        arr = np.asarray(nivel)
        for ty in range(nivel.height // TESELA):
            for tx in range(nivel.width // TESELA):
                pedazo = arr[ty * TESELA:(ty + 1) * TESELA, tx * TESELA:(tx + 1) * TESELA]
                if pedazo[..., 3].max() == 0:
                    continue
                Image.fromarray(pedazo, "RGBA").save(dz / f"{t0x + tx}_{t0y + ty}.webp", lossless=True, quality=80, method=4)
                n += 1
    return {"teselas": n, "caja": [x0, z0, x0 + rgba.shape[1], z0 + rgba.shape[0]]}


# ================================================================ lugares (marcadores)

class Lugares:
    """Aplica las reglas de config/mapa.toml a lo que hay guardado en el mundo."""

    def __init__(self, reglas: list[dict]):
        self.reglas = reglas
        self.puntos = []          # (id_lugar, dim, x, y, z, clase)  clase: cofre | spawner | señal
        self.bloques = {}         # b"ns:bloque" → id_lugar   (búsqueda rápida en los bytes del subchunk)
        self.ent = {}             # "ns:entidad" → id_lugar
        for r in reglas:
            for b in r.get("bloques", []):
                self.bloques[b.encode()] = r["id"]
            for e in r.get("entidades", []):
                self.ent[e] = r["id"]
        self.cofres = []          # cada cofre sin abrir (para la capa "botín")
        self.volumenes = []       # (nombre de estructura, dim, caja x0 y0 z0 x1 y1 z1) de la clave 0x77

    def de_botin(self, ruta: str):
        for r in self.reglas:
            if any(t in ruta for t in r.get("botin", [])):
                return r["id"]
        return None

    def block_entities(self, data: bytes, dim: int):
        for be in nbt_lista(data):
            ident = str(be.get_string("id").py_str) if "id" in be else ""
            try:
                x, y, z = (int(be.get_int(k).py_int) for k in ("x", "y", "z"))
            except Exception:
                continue
            if "LootTable" in be:
                ruta = str(be.get_string("LootTable").py_str)
                lugar = self.de_botin(ruta)
                if lugar:
                    self.puntos.append((lugar, dim, x, y, z, "cofre"))
                    self.cofres.append((dim, x, y, z, lugar))
            elif ident == "MobSpawner":
                mob = str(be.get_string("EntityIdentifier").py_str) if "EntityIdentifier" in be else ""
                for r in self.reglas:
                    if ident in r.get("block_entities", []) or mob in r.get("spawners", []):
                        self.puntos.append((r["id"], dim, x, y, z, "spawner"))
                        break
            else:
                for r in self.reglas:
                    if ident and ident in r.get("block_entities", []):
                        self.puntos.append((r["id"], dim, x, y, z, "señal"))
                        break

    def subchunk(self, data: bytes, cx, cy, cz, dim):
        """Busca bloques especiales. Primero por texto (rapidísimo); solo si aparece se lee el subchunk.
        Un nombre que termina en * es un prefijo ("ws:waystone_*" = cualquier waystone)."""
        leido = None
        for nombre, lugar in self.bloques.items():
            prefijo = nombre.endswith(b"*")
            buscar = nombre.rstrip(b"*")
            if buscar not in data:
                continue
            if leido is None:
                leido = subchunk(data)
            idx, nombres = leido
            texto = buscar.decode()
            cuales = [i for i, n in enumerate(nombres) if (n.startswith(texto) if prefijo else n == texto)]
            if not cuales:
                continue
            pos = np.array([[8, 8, 8]]) if idx is None else np.argwhere(np.isin(idx, cuales))
            if len(pos):
                x, z, y = pos.mean(0)
                self.puntos.append((lugar, dim, cx * 16 + int(x), cy * 16 + int(y), cz * 16 + int(z), "señal"))

    def entidad(self, raw: bytes, dim: int):
        if not any(e.encode() in raw for e in self.ent) and b"LootTable" not in raw:
            return
        try:
            e = nbt_load(raw, little_endian=True).compound
        except Exception:
            return
        ident = str(e.get_string("identifier").py_str) if "identifier" in e else ""
        try:
            x, y, z = (float(v.py_float) for v in e.get_list("Pos"))
        except Exception:
            return
        if "LootTable" in e:              # carritos con cofre de las minas abandonadas
            lugar = self.de_botin(str(e.get_string("LootTable").py_str))
            if lugar:
                self.puntos.append((lugar, dim, int(x), int(y), int(z), "cofre"))
                self.cofres.append((dim, int(x), int(y), int(z), lugar))
                return
        if ident in self.ent:
            self.puntos.append((self.ent[ident], dim, int(x), int(y), int(z), "señal"))

    def hardcoded(self, data: bytes, dim: int):
        """0x39: cajas de estructuras con mobs especiales (fortaleza del Nether, cabaña de bruja, monumento,
        puesto de saqueadores). Cada una: 6 enteros (caja) + 1 byte (tipo)."""
        n = struct.unpack_from("<i", data, 0)[0]
        for i in range(n):
            x0, y0, z0, x1, y1, z1 = struct.unpack_from("<6i", data, 4 + i * 25)
            tipo = data[4 + i * 25 + 24]
            for r in self.reglas:
                if tipo in r.get("hardcoded", []):
                    self.puntos.append((r["id"], dim, (x0 + x1) // 2, (y0 + y1) // 2, (z0 + z1) // 2, "señal"))

    def estructuras(self, data: bytes, dim: int):
        """0x77: el juego anota en cada chunk qué estructuras tiene y sus cajas. Es la pista más segura (sale
        el nombre exacto, ej. "trek:sleepy_island" o "minecraft:desert_pyramid"). Formato (sacado a mano):
        int32 versión, int32 n de nombres, [int32 índice, uint16 largo, texto]..., int32 n de cajas,
        [int32 id, 6×int32 caja]..., y luego qué caja es de qué nombre (si hay un solo nombre, todas son suyas)."""
        try:
            p = 4
            nn = struct.unpack_from("<i", data, p)[0]
            p += 4
            nombres = {}
            for _ in range(nn):
                i, largo = struct.unpack_from("<iH", data, p)
                p += 6
                nombres[i] = data[p:p + largo].decode("utf-8", "replace")
                p += largo
            nv = struct.unpack_from("<i", data, p)[0]
            p += 4
            cajas = {}
            for _ in range(nv):
                vid = struct.unpack_from("<i", data, p)[0]
                cajas[vid] = struct.unpack_from("<6i", data, p + 4)
                p += 28
            de_quien = {}
            nm = struct.unpack_from("<i", data, p)[0] if p + 4 <= len(data) else 0
            for k in range(nm):
                vid, ni, _ = struct.unpack_from("<3i", data, p + 4 + k * 12)
                de_quien[vid] = ni
        except (struct.error, UnicodeDecodeError):
            return
        for vid, caja in cajas.items():
            if len(nombres) == 1 or vid not in de_quien:
                dueños = nombres.values() if vid not in de_quien else [nombres.get(de_quien[vid], "")]
            else:
                dueños = [nombres.get(de_quien[vid], "")]
            for nombre in dueños:
                if nombre:
                    self.volumenes.append((nombre, dim, caja))

    def regla_de_estructura(self, nombre: str):
        for r in self.reglas:
            if any(fnmatch(nombre, pat) for pat in r.get("estructuras", [])):
                return r["id"]
        return None

    def _estructuras_juntas(self) -> list[dict]:
        """Junta las cajas de la misma estructura (una por chunk) en una sola caja por estructura."""
        por = {}
        for nombre, dim, caja in self.volumenes:
            por.setdefault((nombre, dim), []).append(list(caja))
        res = []
        for (nombre, dim), cajas in por.items():
            grupos = []
            for c in cajas:
                cerca = [g for g in grupos if c[0] <= g[3] + 32 and g[0] <= c[3] + 32 and c[2] <= g[5] + 32 and g[2] <= c[5] + 32]
                nueva = list(c)
                for g in cerca:
                    nueva = [min(nueva[0], g[0]), min(nueva[1], g[1]), min(nueva[2], g[2]),
                             max(nueva[3], g[3]), max(nueva[4], g[4]), max(nueva[5], g[5])]
                    grupos.remove(g)
                grupos.append(nueva)
            for g in grupos:
                res.append({"nombre": nombre, "d": dim, "caja": g})
        return res

    def agrupar(self) -> list[dict]:
        """Junta los puntos del mismo lugar que están cerca (una aldea tiene muchos cofres) en un marcador."""
        radio = {r["id"]: r.get("radio", 48) for r in self.reglas}
        minimo = {r["id"]: r.get("minimo", 1) for r in self.reglas}
        res = []
        # 1) las estructuras con nombre (0x77); lo que cae dentro de su caja es de ellas
        sueltos = []
        estructuras = self._estructuras_juntas()
        for e in estructuras:
            e["cofres"] = e["spawners"] = 0
        for p in self.puntos:
            dentro = None
            for e in estructuras:
                c = e["caja"]
                if e["d"] == p[1] and c[0] - 8 <= p[2] <= c[3] + 8 and c[2] - 8 <= p[4] <= c[5] + 8 and c[1] - 8 <= p[3] <= c[4] + 8:
                    dentro = e
                    break
            if dentro is None:
                sueltos.append(p)
            elif p[5] == "cofre":
                dentro["cofres"] += 1
            elif p[5] == "spawner":
                dentro["spawners"] += 1
        for e in estructuras:
            lugar = self.regla_de_estructura(e["nombre"]) or "estructura"
            c = e["caja"]
            res.append({"l": lugar, "d": e["d"], "x": (c[0] + c[3]) // 2, "y": (c[1] + c[4]) // 2, "z": (c[2] + c[5]) // 2,
                        "e": e["nombre"], "cofres": e["cofres"], "spawners": e["spawners"],
                        "t": [c[3] - c[0] + 1, c[5] - c[2] + 1]})
        # 2) las pistas sueltas (cofres, campanas, entidades...) se juntan por cercanía
        por = {}
        for p in sueltos:
            por.setdefault((p[0], p[1]), []).append(p)
        for (lugar, dim), pts in por.items():
            r = radio[lugar]
            grupos = []
            for p in pts:
                cerca = [g for g in grupos if any(abs(p[2] - q[2]) <= r and abs(p[4] - q[4]) <= r for q in g)]
                if cerca:
                    base = cerca[0]
                    for g in cerca[1:]:
                        base.extend(g)
                        grupos.remove(g)
                    base.append(p)
                else:
                    grupos.append([p])
            for g in grupos:
                señales = [q for q in g if q[5] != "cofre"]
                if len(g) < minimo[lugar] and not any(q[5] == "cofre" for q in g):
                    continue
                centro = señales or g
                res.append({
                    "l": lugar, "d": dim,
                    "x": int(np.mean([q[2] for q in centro])), "y": int(np.median([q[3] for q in centro])),
                    "z": int(np.mean([q[4] for q in centro])),
                    "cofres": sum(1 for q in g if q[5] == "cofre"),
                    "spawners": sum(1 for q in g if q[5] == "spawner"),
                })
        res.sort(key=lambda m: (m["d"], m["l"], m["x"], m["z"]))
        return res


# ================================================================ todo junto

def main():
    ap = argparse.ArgumentParser(description="Dibuja el mapa del mundo para la web")
    ap.add_argument("mundo", type=Path, help="carpeta del mundo (la que tiene db/ y level.dat)")
    ap.add_argument("--salida", type=Path, default=SALIDA)
    ap.add_argument("--dim", choices=list(DIMS) + ["todas"], default="todas")
    a = ap.parse_args()
    if not (a.mundo / "db").is_dir():
        sys.exit(f"[-] {a.mundo} no parece un mundo de Bedrock (no tiene db/)")

    cfg = tomllib.loads(CONFIG.read_text(encoding="utf-8"))
    bajar_texturas()
    t0 = time.time()
    colores = Colores()
    biomas = tablas_de_biomas()
    mundo = Mundo(a.mundo)
    lugares = Lugares(cfg["lugar"])
    todos = mundo.chunks()
    dims = list(DIMS) if a.dim == "todas" else [a.dim]
    info_dims = {}
    salida = a.salida
    if a.dim == "todas" and (salida / "teselas").exists():
        shutil.rmtree(salida / "teselas")       # que no se queden teselas de un mapa anterior
    (salida / "teselas").mkdir(parents=True, exist_ok=True)

    for nombre in dims:
        dim = DIMS[nombre]
        # Solo dentro del borde más grande de la temporada (+ un margen): algunos addons generan
        # chunks sueltos lejísimos (a 7000 bloques) y harían una imagen gigante casi vacía.
        llave = "borde" if dim == 0 else "borde_nether"
        lim = (max(s[llave] for s in temporada.cargar()["semana"]) + cfg["margen"]) // 16
        lista = [(x, z) for x, z in todos[dim] if -lim <= x <= lim and -lim <= z <= lim]
        if not lista:
            print(f"[~] {nombre}: no hay nada generado")
            continue
        cy_min, cy_max = (-4, 19) if dim == 0 else (0, 7)
        dibujo = Dibujo(lista, colores, techo=None if dim == 0 else cfg["nether"]["corte"])
        print(f"[*] {nombre}: {len(lista)} chunks")
        for n, (cx, cz) in enumerate(lista, start=1):
            dibujo.chunk(mundo, cx, cz, dim, cy_min, cy_max)
            be = mundo.get(mundo.clave(cx, cz, dim, 0x31))
            if be:
                lugares.block_entities(be, dim)
            hs = mundo.get(mundo.clave(cx, cz, dim, 0x39))
            if hs:
                lugares.hardcoded(hs, dim)
            vol = mundo.get(mundo.clave(cx, cz, dim, 0x77))
            if vol:
                lugares.estructuras(vol, dim)
            if lugares.bloques:
                for cy in range(cy_min, cy_max + 1):
                    data = mundo.get(mundo.clave(cx, cz, dim, 0x2F, struct.pack("b", cy)))
                    if data and b":" in data:
                        lugares.subchunk(data, cx, cy, cz, dim)
            if n % 2000 == 0:
                print(f"    {n}/{len(lista)} chunks · {time.time() - t0:.0f} s")
        rgba = dibujo.imagen(biomas)
        carpeta = salida / "teselas" / nombre
        if carpeta.exists():
            for f in carpeta.glob("*/*.webp"):
                f.unlink()
        info_dims[nombre] = teselas(rgba, dibujo.cx0 * 16, dibujo.cz0 * 16, carpeta) | {"chunks": len(lista)}
        if dim == 0:
            # la vista chiquita de la portada: solo lo que hay dentro del borde de esta semana
            tem = temporada.cargar()
            b = tem["semana"][max(temporada.semana_por_fecha(tem), 1) - 1]["borde"]
            x0, z0 = dibujo.cx0 * 16, dibujo.cz0 * 16
            caja = (max(0, -b - x0), max(0, -b - z0), min(dibujo.W, b - x0), min(dibujo.H, b - z0))
            vista = Image.fromarray(rgba, "RGBA").crop(caja)
            vista.thumbnail((900, 900), Image.Resampling.BOX)
            vista.save(salida / "vista.webp", quality=85)
        print(f"[+] {nombre}: {info_dims[nombre]['teselas']} teselas · {time.time() - t0:.0f} s")

    print("[*] entidades (aldeanos, bosses, carritos con cofre)...")
    for dim, raw in mundo.entidades():
        lugares.entidad(raw, dim)
    marcadores = lugares.agrupar()

    t = temporada.cargar()
    nombre_dim = {v: k for k, v in DIMS.items()}
    datos = {
        "generado": datetime.now(ZoneInfo(t["temporada"]["zona"])).isoformat(timespec="minutes"),
        "dimensiones": info_dims,
        "lugares": {r["id"]: {k: r[k] for k in ("nombre", "grupo", "icono", "que", "guia", "addon") if k in r}
                    for r in cfg["lugar"]},
        "marcadores": [m | {"d": nombre_dim[m["d"]]} for m in marcadores if m["d"] in nombre_dim],
        "nombres": {m["e"]: cfg.get("nombres", {}).get(m["e"]) for m in marcadores
                    if "e" in m and cfg.get("nombres", {}).get(m["e"])},
        "cofres": [[nombre_dim[d], x, y, z, l] for d, x, y, z, l in lugares.cofres if d in nombre_dim],
        "bordes": [{"semana": n, "borde": s["borde"], "nether": s["borde_nether"]}
                   for n, s in enumerate(t["semana"], start=1)],
    }
    (salida / "marcadores.json").write_text(json.dumps(datos, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    cuenta = {}
    for m in marcadores:
        cuenta[m["l"]] = cuenta.get(m["l"], 0) + 1
    print(f"[+] {len(marcadores)} lugares: " + ", ".join(f"{k} {v}" for k, v in sorted(cuenta.items())))
    print(f"[+] {len(lugares.cofres)} cofres sin abrir")
    if colores.faltan:
        top = sorted(colores.faltan.items(), key=lambda x: -x[1])[:15]
        print("[!] bloques sin color (salen grises): " + ", ".join(k for k, _ in top))
    print(f"[+] Listo en {time.time() - t0:.0f} s → {salida}")


if __name__ == "__main__":
    main()
